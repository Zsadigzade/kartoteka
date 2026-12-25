from pathlib import Path

from evals import generate
from evals.truth import load_truth, true_plan
from kartoteka.check import check
from kartoteka.model import Recorded
from kartoteka.models import Answer, Cell, ColumnPlan, FormAnswer, FormItem, Import, Table, TablePlan, row_of
from kartoteka.plan import import_file
from kartoteka.read import read

ROOT = Path(__file__).parents[1]
NAME, BORN, MAIL, PHONE = "member.full_name", "member.birth_date", "member.email", "member.phone"
PAID, AMOUNT, TEAM = "payment.paid_on", "payment.amount", "enrolment.team"
PEOPLE = ["Jan Novák", "Eva Malá", "Petr Kos", "Ema Dub", "Ota Lis", "Ivo Rak", "Uma Bor", "Ada Sova", "Ota Vlk",
          "Iva Pole"]


def grid(rows, name="Members"):
    width = max(map(len, rows))
    return Table(name=name, kind="grid", rows=[
        [Cell(at=f"{'ABCDEFGH'[c]}{r}", text=(row + [""] * width)[c]) for c in range(width)]
        for r, row in enumerate(rows, 1)])


def table_plan(fields, header_rows=(0,), team=False):
    return TablePlan(header_rows=list(header_rows), team_from_name=team,
                     columns=[ColumnPlan(column=i, field=f) for i, f in enumerate(fields)])


def imp(tables, plans, file_name="members.xlsx"):
    return Import(sha="s", file_name=file_name, tables=tables, plans=plans, not_read=[], replayed=True)


def one(rows, fields, header_rows=(0,), name="Members", team=False, answers=None):
    return check(imp([grid(rows, name)], [table_plan(fields, header_rows, team)]), answers or {})


def answer(question, value):
    return {question.key: Answer(key=question.key, kind=question.kind, subject=question.subject, value=value)}


def asked(checked):
    """Choice ids of the columns questions."""
    return [c.id for q in checked.questions if q.kind == "columns" for c in q.choices]


def kinds(checked, table="Members"):
    return {c.row: c.kind for c in checked.classes if c.table == table}


def people(header, values, field):
    return one([["Jméno a příjmení", header]] + [[PEOPLE[i], v] for i, v in enumerate(values)], [NAME, field])


def test_misfit():
    good = "3. 4. 2014"
    assert asked(people("Datum narození", [good] * 8 + ["?"], BORN)) == []
    assert asked(people("Datum narození", [good] * 9 + ["?"], BORN)) == []
    checked = people("Datum narození", [good] * 8 + ["?", "?"], BORN)
    assert asked(checked) == ["1"]
    assert BORN in checked.rows[0].doubtful and BORN not in checked.rows[0].cells


def test_rules():
    mails = ["a@x.example", "b@x.example", "c@x.example"]
    assert asked(people("E-mail rodiče", mails, MAIL)) == ["1"]
    assert asked(people("Xyz", mails, MAIL)) == []
    assert asked(people("Xyz", ["777 123 456", "777 123 457", "777 123 458"], PHONE)) == ["1"]
    assert asked(people("Telefon", ["Jan"], PHONE)) == []
    assert asked(people("Datum narození", ["777 123 456"], PHONE)) == ["1"]  # header known for another field
    tables = [grid([["Jméno a příjmení", "Telefon"], [PEOPLE[i], "777 123 456"]], name) for i, name in enumerate("AB")]
    checked = check(imp(tables, [table_plan([NAME, PHONE]), table_plan([NAME, "member.guardian_phone"])]), {})
    [question] = checked.questions
    assert question.subject == "s|A" and [c.id for c in question.choices] == ["1"]
    assert [o.id for o in question.choices[0].options][0] == PHONE and question.choices[0].options[-1].id == "nothing"
    assert NAME not in [o.id for o in question.choices[0].options]
    assert [p.table for p in question.choices[0].cells] == ["A", "B"]
    assert question.rows == 2 and [row.group for row in checked.rows] == ["A", "A"]


def test_claimed_twice():
    rows = [["Jméno a příjmení", "Telefon", "Mobil"], [PEOPLE[0], "777 123 456", "777 123 457"]]
    checked = one(rows, [NAME, PHONE, PHONE])
    assert asked(checked) == ["1", "2"]
    [row] = checked.rows
    assert row.doubtful[PHONE].at == "B2" and row.blocked is None
    assert [o.id for o in checked.questions[0].choices[0].options][0] == PHONE


def test_known_header_without_field():
    rows = [["Jméno a příjmení", "Datum narození", "Poznámka"], [PEOPLE[0], "3. 4. 2014", "x"]]
    checked = one(rows, [NAME, None, None])
    [question] = checked.questions
    assert asked(checked) == ["1"] and question.choices[0].options[0].id == BORN
    [row] = checked.rows
    assert row.blocked and row.doubtful[BORN].at == "B2" and len(checked.problems) == 1  # its names hold rows back


def test_asked_name_column_blocks():
    rows = [["Xyz", "Telefon"], ["Jan Novák", "777 123 456"]]
    checked = one(rows, [NAME, PHONE])
    assert checked.rows[0].blocked and checked.rows[0].doubtful[NAME].raw == "Jan Novák"


def test_columns_answer():
    rows = [["Jméno a příjmení", "Xyz", "Abc"], [PEOPLE[0], "777 123 456", "777 123 457"]]
    asking = one(rows, [NAME, PHONE, "member.guardian_phone"])
    [question] = asking.questions
    done = one(rows, [NAME, PHONE, "member.guardian_phone"],
               answers=answer(question, {"1": "member.guardian_phone", "2": "nothing"}))
    assert done.questions[0].key == question.key and done.questions[0].answer
    [row] = done.rows
    assert row.cells["member.guardian_phone"].at == "B2" and row.doubtful == {} and PHONE not in row.cells
    assert row.answers == {"member.guardian_phone": [question.key]} and row.blocked is None
    [problem] = done.problems
    assert problem.cells[0].at == "C2"


def test_unused_column_listed():
    rows = [["Jméno a příjmení", "Poznámka"]] + [[PEOPLE[i], text] for i, text in enumerate(["a", "b", "c"])]
    checked = one(rows, [NAME, None])
    [problem] = checked.problems
    assert "3" in problem.reason and "Poznámka" in problem.reason and [p.at for p in problem.cells] == ["B2", "B3"]
    assert checked.questions == []


def test_fee_column():
    rows = [["Jméno a příjmení", "E-mail", "Částka"], [PEOPLE[0], "a@x.example", "500"]]
    for field in (AMOUNT, None):
        checked = one(rows, [NAME, MAIL, field])
        [row] = checked.rows
        assert not row.payment and AMOUNT not in row.cells and checked.questions == []
        assert [p.cells[0].at for p in checked.problems] == ["C2"]


def test_payment_table():
    rows = [["Jméno a příjmení", "Datum platby", "Částka", "Telefon"], [PEOPLE[0], "1. 9. 2026", "500", "777 123 456"]]
    checked = one(rows, [NAME, PAID, AMOUNT, PHONE])
    [row] = checked.rows
    assert row.payment and set(row.cells) == {NAME, PAID, AMOUNT}
    assert [p.cells[0].at for p in checked.problems] == ["D2"]


def test_header_with_data():
    rows = [["Jméno a příjmení", "Telefon", "777 123 456"], [PEOPLE[0], "777 123 457", "x"]]
    checked = one(rows, [NAME, PHONE, None])
    [question] = [q for q in checked.questions if q.kind == "rows"]
    assert question.subject == "s|Members" and [c.id for c in question.choices] == ["1"]
    assert [o.id for o in question.choices[0].options] == ["not_data", "data"]
    assert [p.at for p in question.choices[0].cells] == ["A1", "B1", "C1"]
    assert [row.row for row in checked.rows] == ["1", "2"] and all(row.blocked for row in checked.rows)
    assert question.rows == 2
    assert one([["Sezona 2026"], ["Jméno a příjmení", "Telefon"], [PEOPLE[0], "777 123 456"]], [NAME, PHONE],
               (1,)).questions == []


def test_title_disputes():
    rows = [["Eva Malá", "Malá"], ["Jméno a příjmení", "Xyz"], [PEOPLE[0], "x"]]
    assert [q.kind for q in one(rows, [NAME, None], (1,)).questions] == ["rows"]


def test_rows_answers():
    rows = [["Jméno a příjmení", "Telefon", "777 123 456"], [PEOPLE[0], "777 123 457", "x"]]
    [question] = one(rows, [NAME, PHONE, None]).questions
    kept = one(rows, [NAME, PHONE, None], answers=answer(question, {"1": "not_data"}))
    assert kinds(kept) == {"1": "skipped", "2": "waiting"} and kept.rows[0].blocked is None
    assert kept.questions[0].answer == {"1": "not_data"} and kept.rows[0].cells[NAME].raw == PEOPLE[0]
    data = one(rows, [NAME, PHONE, None], answers=answer(question, {"1": "data"}))
    assert [row.row for row in data.rows] == ["1", "2"]
    assert data.rows[0].answers and all(keys == [question.key] for keys in data.rows[0].answers.values())


def test_classes():
    header = [["Kdo", "Platba", ""], ["Jméno a příjmení", "Datum platby", "Částka"]]
    rows = [["Přehled plateb"], *header,
            ["Jan Novák", "1. 9. 2026", "500"], ["", "", "500"], ["", "", "1 000"],
            ["Eva Malá", "2. 9. 2026", "300"], ["", "", "300"],
            *header, ["Celkem", "", "900"], ["strana 2"]]
    checked = one(rows, [NAME, PAID, AMOUNT], (1, 2))
    assert list(kinds(checked).values()) == ["title", "header", "header", "waiting", "waiting", "total", "waiting",
                                             "waiting", "header", "header", "total", "note"]
    assert [row.row for row in checked.rows] == ["4", "5", "7", "8"]
    assert checked.rows[0].covers == ["4"] and checked.questions == []


def test_repeated_labels_are_a_header():
    rows = [["Jméno a příjmení", "Telefon", "Xyz"], ["Jméno a příjmení", "Telefon", "other"], [PEOPLE[0], "", "y"]]
    assert kinds(one(rows, [NAME, PHONE, None])) == {"1": "header", "2": "header", "3": "waiting"}


def test_merged_upper_header():
    rows = [["", "Rodič", ""], ["Jméno a příjmení", "Jméno", "Telefon"], [PEOPLE[0], "Eva Nováková", "777 123 456"]]
    checked = one(rows, [NAME, "member.guardian_name", "member.guardian_phone"], (0, 1))
    assert checked.questions == [] and checked.problems == []


def test_team_from_name():
    rows = [["Jméno a příjmení"], [PEOPLE[0]]]
    [row] = one(rows, [NAME], name="Žáci", team=True).rows
    assert (row.cells[TEAM].at, row.cells[TEAM].raw) == ("sheet name", "Žáci")
    for name in ("List1", "Sheet2", "Tabelle1", "csv"):
        assert TEAM not in one(rows, [NAME], name=name, team=True).rows[0].cells
    [row] = one([["Jméno a příjmení", "Tým"], [PEOPLE[0], "B"]], [NAME, TEAM], name="Žáci", team=True).rows
    assert row.cells[TEAM].at == "B2"


def page(number, lines):
    return Table(name=f"page {number}", kind="form", rows=[
        [Cell(at=f"p{number}:L{i}", text=text, page=number, box=(0.1, 0.1, 0.9, 0.2))]
        for i, text in enumerate(lines, 1)])


def item(field, label, value, line):
    return FormItem(field=field, label=label, value=value, line=line)


def forms(pages, items):
    return check(imp(pages, [FormAnswer(items=found) for found in items], "forms.pdf"), {})


def test_form_line_with_two_phones():
    lines = ["Přihláška", "Jméno a příjmení: Jan Novák", "Datum narození: 3. 4. 2014", "a", "b", "c",
             "Telefon: 777 123 456, 608 111 222"]
    checked = forms([page(3, lines)], [[item(NAME, "Jméno a příjmení", "Jan Novák", 1),
                                        item(BORN, "Datum narození", "3. 4. 2014", 2),
                                        item(PHONE, "Telefon", "777 123 456", 6)]])
    [problem] = checked.problems
    assert problem.cells[0].at == "p3:L7"
    [row] = checked.rows
    assert (row.table, row.row, row.covers) == ("page 3", "p3", ["p3:L2", "p3:L3"])
    assert PHONE not in row.cells and PHONE not in row.doubtful
    assert kinds(checked, "page 3")["p3:L7"] == "note" and kinds(checked, "page 3")["p3:L2"] == "waiting"
    assert row.cells[NAME].box and row.cells[NAME].raw == "Jan Novák"


def test_form_rule():
    lines = ["Jméno a příjmení", "Jan Novák", "Telefon: 777 123 456", "Datum narození: 13. 4. 2014"]
    checked = forms([page(1, lines)], [[item(NAME, "Jméno a příjmení", "Jan Novák", 1),
                                        item(MAIL, "E-mail", "777 123 456", 2),
                                        item(BORN, "Datum narození", "3. 4. 2014", 3)]])
    assert [p.cells[0].at for p in checked.problems] == ["p1:L3", "p1:L4"]
    assert checked.rows[0].covers == ["p1:L2"]


def test_form_pages_are_one_group():
    pages = [page(n, ["Jméno a příjmení: Jan Novák", "Telefon rodiče: 777 123 456"]) for n in (1, 2)]
    items = [item(NAME, "Jméno a příjmení", "Jan Novák", 0), item(PHONE, "Telefon rodiče", "777 123 456", 1)]
    checked = forms(pages, [items, items])
    [question] = checked.questions
    assert question.subject == "s|page 1" and [c.id for c in question.choices] == ["Telefon rodiče"]
    assert [row.group for row in checked.rows] == ["page 1", "page 1"]
    assert checked.rows[0].doubtful[PHONE].at == "p1:L2" and checked.rows[0].covers == ["p1:L1", "p1:L2"]


def packs():
    for pack in ("dev-1", "dev-2"):
        folder = ROOT / "packs" / pack
        truth = load_truth(folder)
        for path in sorted(folder.iterdir()):
            if path.suffix in (".xlsx", ".csv", ".pdf"):
                tables, not_read = read(path.name, path.read_bytes())
                plans = [true_plan(truth, path.name, table) for table in tables]
                yield Import(sha=path.name, file_name=path.name, tables=tables, plans=plans, not_read=not_read,
                             replayed=True)


def test_classes_add_up():
    for found in packs():
        checked = check(found, {})
        assert [(c.table, c.row) for c in checked.classes] == [
            (table.name, row[0].at if table.kind == "form" else row_of(row[0].at))
            for table in found.tables for row in table.rows]
        waiting = {(c.table, c.row) for c in checked.classes if c.kind == "waiting"}
        assert waiting == {(row.table, covered) for row in checked.rows for covered in row.covers}


def test_notes_change_nothing(tmp_path):
    folder = ROOT / "packs" / "dev-1"
    assert generate.main([str(folder), "--no-notes", str(tmp_path)]) == 0
    model = Recorded(ROOT / "recordings")
    names = [p.name for p in sorted(folder.iterdir()) if p.suffix in (".xlsx", ".csv", ".pdf")]
    for name in names:
        noted = import_file(name, (folder / name).read_bytes(), model)
        clean = import_file(name, (tmp_path / name).read_bytes(), model)
        assert noted.plans == clean.plans, name
