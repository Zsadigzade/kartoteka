"""All parts together on the development clubs, with the true plans of evals.truth."""

import hashlib
from functools import cache
from pathlib import Path

import pytest
from pydantic import BaseModel
from test_generate import DEV, PACKS, clean_layout, layout

from evals.generate import Layout, generate, reachable
from evals.score import _asked_case, _Book, output_of, resolve, score, true_answer
from evals.truth import _open, load_truth, true_plan
from kartoteka.build import build
from kartoteka.check import check
from kartoteka.models import Answer, ColumnPlan, Import, Proof, TablePlan, row_of
from kartoteka.read import read
from kartoteka.store import Store

NO_MISTAKE = ("silent errors", "wrong merges", "wrong splits", "wrong payment owners", "wrong columns", "wrong proofs")


def imports_of(folder: Path) -> list[Import]:
    truth, found = load_truth(folder), []
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() in (".xlsx", ".csv", ".pdf"):
            data = path.read_bytes()
            tables, not_read = read(path.name, data)
            found.append(Import(sha=hashlib.sha256(data).hexdigest(), file_name=path.name, tables=tables,
                                plans=[true_plan(truth, path.name, table) for table in tables], not_read=not_read,
                                replayed=True))
    return found


@cache
def club(folder: Path):
    """(truth, imports, build before any answer, resolve after the true answers)."""
    truth, imports = load_truth(folder), imports_of(folder)
    return truth, imports, build(imports, {}), resolve(imports, lambda question: true_answer(truth, question))


def scored(truth, imports, clean, answers, seen):
    return score(truth, output_of(clean), clean, [check(imp, answers) for imp in imports], seen)


def part(result, name: str) -> int:
    return (result.shares[name] or (0, 0))[0]


def whole(result, name: str) -> int:
    return result.shares[name][1]


def one_date() -> Import:
    """A list whose only birth date can be read two ways: one date_order question."""
    tables, _ = read("a.csv", "Jméno;Příjmení;Datum narození\nJan;Novák;03/04/2014\n".encode("utf-8"))
    fields = ["member.first_name", "member.last_name", "member.birth_date"]
    plan = TablePlan(header_rows=[0], columns=[ColumnPlan(column=i, field=f) for i, f in enumerate(fields)],
                     team_from_name=False)
    return Import(sha="a", file_name="a.csv", tables=tables, plans=[plan], not_read=[], replayed=True)


def test_resolve_answers_until_nothing_new_is_asked():
    done = resolve([one_date()], lambda question: {"order": "MDY"})
    assert [q.kind for q in done.seen] == ["date_order"] and done.seen[0].answer is None
    assert list(done.answers) == [done.seen[0].key] and done.left == []
    assert done.clean.members[0].fields["birth_date"].value == "2014-03-04"


def test_resolve_leaves_open_what_nobody_answers():
    for done in (resolve([one_date()], lambda question: None),
                 resolve([one_date()], lambda question: {"order": "MDY"}, rounds=0)):
        assert done.answers == {} and [q.kind for q in done.left] == ["date_order"] and done.clean.members == []


@pytest.mark.parametrize("pack", DEV)
def test_nothing_wrong_and_only_the_six_questions(pack):
    truth, imports, before, done = club(PACKS / pack)
    first = scored(truth, imports, before, {}, before.questions)
    after = scored(truth, imports, done.clean, done.answers, done.seen)
    for result in (first, after):
        assert [p.reason for p in result.wrong] == []
        assert {name: part(result, name) for name in NO_MISTAKE} == dict.fromkeys(NO_MISTAKE, 0)
    assert {q.key for q in before.questions} == {q.key for q in done.seen} and len(done.seen) == 6
    book = _Book(truth)
    asking = [[q.key for q in done.seen if _asked_case(book, case, [q])] for case in truth.cases]
    assert [len(keys) for keys in asking] == [1] * 6  # each case is one question, and each question one case
    assert {keys[0] for keys in asking} == {q.key for q in done.seen}
    assert part(first, "right") == reachable(truth)
    assert part(after, "right") == whole(after, "right") >= reachable(truth)  # every eligible field
    assert done.left == [] and after.counts["questions still open"] == 0
    assert build(imports[::-1], done.answers) == done.clean  # the order of the files says nothing


def test_a_clean_club_gets_no_question(tmp_path):
    generate(clean_layout(), tmp_path)
    truth, imports, before, done = club(tmp_path)
    assert before.questions == [] and done.seen == []
    result = scored(truth, imports, before, {}, [])
    assert [p.reason for p in result.wrong] == []
    assert part(result, "right") == whole(result, "right")
    for name in ("complete members", "complete payments"):
        assert part(result, name) == whole(result, name), name


GERMAN = {"First name": "Vorname", "Surname": "Nachname", "Date of birth": "Geburtsdatum", "Phone": "Handy",
          "Guardian name": "Erziehungsberechtigter", "Guardian phone": "Telefon Eltern", "Born": "geb. am",
          "Mobile": "Handy", "Team": "Mannschaft", "Paid on": "Buchungstag", "Payer": "Einzahler", "Amount": "Betrag"}


@pytest.mark.parametrize("names", [True, False])
def test_headers_the_word_list_does_not_know(names, tmp_path):
    """The forms are readable before the office list is: what they say wrongly must not go out before an answer."""
    data = layout("dev-2").model_dump()
    for file in data["files"]:
        for column in file["columns"]:
            if names or "name" not in column["holds"]:
                column["header"] = [GERMAN.get(text, text) for text in column["header"]]
    generate(Layout.model_validate(data), tmp_path)
    truth, imports, before, done = club(tmp_path)
    first = scored(truth, imports, before, {}, before.questions)
    after = scored(truth, imports, done.clean, done.answers, done.seen)
    assert [p.reason for p in first.wrong + after.wrong] == []
    assert part(after, "right") == whole(after, "right") and part(after, "planted cases asked") == 6
    assert after.counts["question cards"] <= 12 and after.counts["single decisions"] <= 20 and done.left == []


def proofs_in(thing):
    if isinstance(thing, Proof):
        yield thing
        return
    if isinstance(thing, BaseModel):
        thing = list(thing.__dict__.values())
    elif isinstance(thing, dict):
        thing = list(thing.values())
    if isinstance(thing, list):
        for item in thing:
            yield from proofs_in(item)


@pytest.mark.parametrize("pack", DEV)
def test_proofs(pack):
    """Acceptance check 1: the original file, opened without read.py, has the raw text at the address."""
    _, imports, before, done = club(PACKS / pack)
    files = {imp.sha: (imp.file_name, _open(PACKS / pack / imp.file_name)) for imp in imports}
    seen = set()
    for proof in proofs_in([before, done.clean, done.seen]):
        name, tables = files[proof.sha]
        assert proof.file_name == name
        if proof.at == "sheet name":
            assert proof.raw == proof.table and proof.table in tables
            seen.add("sheet")
        elif proof.at.startswith("p"):
            assert proof.raw in tables[proof.table][proof.at], (name, proof.at)
            seen.add("form")
        else:
            assert tables[proof.table][proof.at] == proof.raw, (name, proof.at)
            seen.add("grid")
    assert seen == {"sheet", "form", "grid"}


@pytest.mark.parametrize("pack", DEV)
def test_the_classes_add_up_to_the_rows_of_each_file(pack):
    """Acceptance check 2."""
    _, imports, before, done = club(PACKS / pack)
    for imp in imports:
        opened = _open(PACKS / pack / imp.file_name)
        rows = [(table.name, at if table.kind == "form" else row_of(at))
                for table in imp.tables for at in opened[table.name]]
        for clean in (before, done.clean):
            classes = [(c.table, c.row) for c in clean.rows[imp.sha]]
            assert len(classes) == len(set(classes)) == sum(len(table.rows) for table in imp.tables)
            assert set(classes) == set(rows), imp.file_name


@pytest.mark.parametrize("pack", DEV)
def test_the_parents_payment_step_by_step(pack, tmp_path):
    """Acceptance check 6."""
    truth, imports, before, _ = club(PACKS / pack)
    case = next(case for case in truth.cases if case.id == "parent-payment")
    book = _Book(truth)

    def asked(clean):
        return [q for q in clean.questions if q.answer is None and _asked_case(book, case, [q])]

    def paid(clean, key):
        return [p for p in clean.payments if key in p.fields["member"].answers]

    store = Store(tmp_path / "db.sqlite")
    for imp in imports:
        store.add_import(imp, (PACKS / pack / imp.file_name).read_bytes(), "test")

    [question] = asked(before)  # the payment is asked
    answer = Answer(key=question.key, kind=question.kind, subject=question.subject,
                    value=true_answer(truth, question))
    store.add_answer(answer, "test")

    clean = build(*store.active())  # it follows the answer
    [payment] = paid(clean, question.key)
    assert payment.fields["member"].value == answer.value["person"] and asked(clean) == []

    office_name = next(f.name for f in layout(pack).files if f.role == "office")
    office = next(imp for imp in imports if imp.file_name == office_name)
    store.undo(office.sha, "test")
    without = build(*store.active())  # it waits: the office list alone knows the father
    assert paid(without, question.key) == []
    assert len(without.payments) < len(clean.payments)

    store.add_import(office, (PACKS / pack / office_name).read_bytes(), "test")
    assert build(*store.active()) == clean  # it returns

    # changed candidates ask again, even when one is left: the office list without the father's own row
    father = next(o for o in question.choices[0].options if o.id not in (answer.value["person"], "nobody"))
    his = {row_of(c.at) for c in truth.cells if c.file == office_name and c.person == book.option_person(father)}
    smaller = office.model_copy(update={"sha": "smaller", "tables": [
        table.model_copy(update={"rows": [row for row in table.rows if row_of(row[0].at) not in his]})
        for table in office.tables]})
    smaller.plans = [true_plan(truth, office_name, table) for table in smaller.tables]
    left = build([smaller if imp is office else imp for imp in imports], {answer.key: answer})
    assert paid(left, question.key) == []
    [again] = asked(left)
    assert again.key != question.key
    assert [o.id for o in again.choices[0].options] == [answer.value["person"], "nobody"]
