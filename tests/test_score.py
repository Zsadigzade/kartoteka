"""The scorer and the two baselines, on hand-made truth, Clean and Checked objects."""

from pathlib import Path

import pytest

from evals.baselines import guess, one_prompt
from evals.score import OutMember, OutPayment, Output, first_answer, output_of, score, true_answer
from evals.truth import Case, Payment, Person, Truth, TruthCell, load_truth
from kartoteka.models import (Cell, Checked, Choice, Clean, ColumnPlan, DataRow, FormAnswer, FormItem, Option, Problem,
                              Proof, Question, Record, Table, TablePlan, Value)

PACKS = Path(__file__).parent.parent / "packs"
FILES = {"s1": "o.csv", "s2": "p.csv"}
FIELDS = ["member.first_name", "member.last_name", "member.birth_date", "member.email", "member.phone"]
PEOPLE = {
    1: ["Jan", "Novák", "2001-01-01", "jan@x.example", "+420700000001"],
    2: ["Eva", "Malá", None, None, None],
    3: ["Ota", "Černý", "2003-03-03", None, None],
    4: ["Iva", "Bílá", "2004-04-04", "iva@x.example", "+420700000004"],
}
ROW = {1: 2, 2: 3, 3: 4, 4: 5}  # person -> line of o.csv


def cell(file, at, raw, field, person, payment=None, ok=True, label=None, table="csv"):
    return TruthCell(file=file, table=table, at=at, raw=raw, field=field, person=person, payment=payment, ok=ok,
                     label=label)


def world(cases=()) -> Truth:
    cells = [cell("o.csv", f"L{ROW[p]}:{i + 1}", value, FIELDS[i], p)
             for p, values in PEOPLE.items() for i, value in enumerate(values) if value]
    for pid, person in ((1, 1), (2, 3)):  # p.csv: payer, date, amount
        cells += [cell("p.csv", f"L{pid + 1}:1", "name", "member.full_name", person, pid),
                  cell("p.csv", f"L{pid + 1}:2", "2026-05-05", "payment.paid_on", person, pid),
                  cell("p.csv", f"L{pid + 1}:3", "500", "payment.amount", person, pid)]
    people = [Person(id=p, fields={f.partition(".")[2]: v for f, v in zip(FIELDS, values) if v},
                     teams=[]) for p, values in PEOPLE.items()]
    payments = [Payment(id=i, person=p, paid_on="2026-05-05", amount=50000) for i, p in ((1, 1), (2, 3))]
    return Truth(people=people, payments=payments, cells=cells, headers={}, cases=list(cases))


def proof(at, raw="?", sha="s1", table="csv"):
    return Proof(sha=sha, file_name=FILES[sha], table=table, at=at, raw=raw)


def record(rid, rows, **fields):
    """fields: name -> (value, address or Proof)."""
    return Record(id=rid, rows=rows, fields={
        name: Value(value=value, proofs=[at if isinstance(at, Proof) else proof(at)], answers=[])
        for name, (value, at) in fields.items()})


def person_record(rid, person, *names, rows=None, **more):
    fields = {f.partition(".")[2]: (PEOPLE[person][i], f"L{ROW[person]}:{i + 1}") for i, f in enumerate(FIELDS)}
    return record(rid, rows or [f"s1|csv|{ROW[person]}"], **{n: fields[n] for n in names}, **more)


def payment_record(line, owner):
    at = lambda column: proof(f"L{line}:{column}", sha="s2")
    return record(f"pay{line}", [f"s2|csv|{line}"], member=(owner, at(1)), paid_on=("2026-05-05", at(2)),
                  amount=(50000, at(3)))


def clean_of(members, payments=(), enrolments=(), questions=()):
    return Clean(members=list(members), enrolments=list(enrolments), payments=list(payments),
                 questions=list(questions), problems=[], rows={})


def checked_of(cells_by_row, sha="s1"):
    rows = [DataRow(sha=sha, file_name=FILES[sha], table="csv", group="csv", row=row, covers=[row], payment=False,
                    blocked=None, cells=cells, doubtful={}, answers={}) for row, cells in cells_by_row.items()]
    return Checked(sha=sha, file_name=FILES[sha], classes=[], rows=rows, questions=[], problems=[])


def question(kind, subject, *choices, key="k"):
    return Question(key=key, kind=kind, subject=subject, text="?", choices=list(choices), rows=1, answer=None)


def choice(cid, options, cells=()):
    return Choice(id=cid, label=cid, options=[o if isinstance(o, Option) else Option(id=o, label=o) for o in options],
                  cells=list(cells))


def phone_question(value="+420700000004", kind="conflict"):
    return question(kind, "m4|phone", choice("value", ["+420799999999", value], [proof("L5:5")]))


def scored(truth, clean, checked=(), seen=()):
    return score(truth, output_of(clean), clean, list(checked), list(seen))


def test_output_of():
    clean = clean_of([person_record("m1", 1, "first_name", "last_name")], [payment_record(2, "m1")],
                     [record("e", [], member=("m1", "L2:1"), team=("A", "L2:2"))])
    assert output_of(clean) == Output(
        members=[OutMember(id="m1", fields={"first_name": "Jan", "last_name": "Novák"}, teams=["A"],
                           rows=["o.csv|csv|2"])],
        payments=[OutPayment(member="m1", paid_on="2026-05-05", amount=50000, row="p.csv|csv|2")])


def test_score_reports_exactly_the_planted_mistakes():
    truth = world()
    members = [
        # merge: the row of person 2 is in, and nothing of it is exported
        person_record("m1", 1, "first_name", "last_name", "birth_date", "email", "phone",
                      rows=["s1|csv|2", "s1|csv|3"]),
        # split: person 3 twice; the second one's birth date has a wrong proof
        person_record("m3", 3, "first_name", "last_name", "birth_date"),
        record("m3b", ["s1|csv|4"], birth_date=("2003-03-03", "L5:3")),
        # person 4: phone asked, e-mail unresolved, guardian name invented
        person_record("m4", 4, "first_name", "last_name", "birth_date", guardian_name=("Zlá Teta", "L5:1")),
    ]
    clean = clean_of(members, [payment_record(2, "m1"), payment_record(3, "m1")])
    checked = [checked_of({"2": {"member.first_name": proof("L2:1"), "member.guardian_phone": proof("L2:5")},
                           "5": {"member.first_name": proof("L5:1"), "member.guardian_phone": proof("L5:5")}})]
    result = scored(truth, clean, checked, [phone_question()])

    eligible = 5 + 2 + 3 + 5 + 2 * 2
    assert result.shares == {
        "eligible": (eligible, eligible),
        "right": (5 + 3 + 3 + 4, eligible),
        "asked": (1, eligible),
        "unresolved": (2 + 1, eligible),  # person 2's two names, person 4's e-mail
        "silent errors": (1, 5 + 3 + 1 + 4 + 4),
        "wrong merges": (1, 4),
        "wrong splits": (1, 4),
        "wrong payment owners": (1, 2),
        "payments without owner": (0, 2),
        "complete members": (2, 4),  # persons 1 and 3
        "complete payments": (1, 2),
        "missing members": (1, 4),
        "missing payments": (0, 2),
        "planted cases asked": None,
        "wrong columns": (1, 2),
        # m3b's birth date, and the invented name: no cell can prove it. A wrong owner is no wrong proof.
        "wrong proofs": (2, 5 + 3 + 1 + 4 + 3 * 2),
    }
    assert result.counts == {"question cards": 1, "single decisions": 1, "questions still open": 0}
    assert sorted(p.reason.partition(":")[0] for p in result.wrong) == [
        "silent error", "wrong column", "wrong merge", "wrong payment owner", "wrong proof", "wrong proof",
        "wrong split"]


def test_a_payment_row_says_nothing_about_who_a_member_is():
    # the father's record names his child's payment row: still the father, and no two people in one
    father = person_record("m1", 1, "first_name", "last_name", rows=["s1|csv|2", "s2|csv|3"])
    result = scored(world(), clean_of([father], [payment_record(3, "m1")]))
    assert result.shares["wrong merges"] == (0, 1)
    assert result.shares["wrong payment owners"] == (1, 1)  # payment 2 is person 3's


def test_a_payment_without_owner_is_not_a_wrong_owner():
    clean = clean_of([person_record("m1", 1, "first_name")], [payment_record(2, "null"), payment_record(3, "")])
    result = scored(world(), clean)
    assert result.shares["payments without owner"] == (2, 2)
    assert result.shares["wrong payment owners"] == (0, 2)
    assert result.shares["complete payments"] == (0, 2)
    assert [p.reason for p in result.wrong] == ["payment without owner: payment 1", "payment without owner: payment 2"]


def test_wrong_and_invented_payment_values():
    clean = clean_of([person_record("m1", 1, "first_name")], [payment_record(2, "m1"), payment_record(9, "m1")])
    clean.payments[0].fields["amount"].value = 1
    result = scored(world(), clean)
    assert result.shares["silent errors"] == (3, 1 + 2 + 2)  # one wrong amount, two values of a row that is no payment
    assert result.shares["complete payments"] == (0, 2)
    assert result.shares["missing payments"] == (1, 2)


def test_damaged_value_is_not_eligible():
    truth = world()
    next(c for c in truth.cells if c.at == "L2:5").ok = False
    assert scored(truth, clean_of([])).shares["eligible"] == (18, 19)


def test_problem_is_not_asked():
    clean = clean_of([person_record("m4", 4, "first_name")])
    clean.problems.append(Problem(reason="two phones", cells=[proof("L5:5")]))
    assert scored(world(), clean).shares["asked"][0] == 0
    assert scored(world(), clean, seen=[phone_question()]).shares["asked"][0] == 1
    # a question that does not offer the right answer asks nothing
    assert scored(world(), clean, seen=[phone_question("+420711111111")]).shares["asked"][0] == 0


@pytest.mark.parametrize("kept,name", [
    (("L2:1", "L4:1"), "Jan"),  # a tie: the lowest id, person 1
    (("L2:1", "L4:1", "L4:2"), "Ota"),  # most cells: person 3
])
def test_majority_person_and_ties(kept, name):
    truth = world()
    truth.cells = [c for c in truth.cells if c.at in kept]
    clean = clean_of([record("m", ["s1|csv|4", "s1|csv|2"], first_name=(name, "L2:1"))])
    assert scored(truth, clean).shares["silent errors"] == (0, 1)


def test_not_applicable():
    result = score(world(), Output(members=[], payments=[]), None, [], [])
    assert result.counts == {"question cards": None, "single decisions": None, "questions still open": None}
    for name in ("asked", "planted cases asked", "wrong columns", "wrong proofs", "silent errors", "wrong merges"):
        assert result.shares[name] is None, name
    assert result.shares["missing members"] == (4, 4)


def test_counts_cards_once_and_open_questions():
    one, two = phone_question(), question("rows", "s|t", choice("2", ["data"]), choice("3", ["data"]), key="j")
    answered = two.model_copy(update={"answer": {"2": "data", "3": "data"}})
    result = scored(world(), clean_of([], questions=[one, answered]), seen=[one, two, one])
    assert result.counts == {"question cards": 2, "single decisions": 3, "questions still open": 1}
    half = two.model_copy(update={"answer": {"2": "data"}})  # a choice without a right option stays open
    assert scored(world(), clean_of([], questions=[one, half]), seen=[]).counts["questions still open"] == 2


@pytest.mark.parametrize("kind,right,offered,at,asked", [
    ("conflict", "+420700000004", ["x", "+420700000004"], "L5:5", 1),
    ("conflict", "+420700000004", ["x"], "L5:5", 0),  # right option missing
    ("conflict", "+420700000004", ["+420700000004"], "L4:1", 0),  # other row
    ("date_order", "MDY", ["DMY", "MDY"], "L5:3", 1),
])
def test_planted_case(kind, right, offered, at, asked):
    case = Case(id="c", kind=kind, rows=["o.csv|csv|5"], field=None, right=right)
    seen = [question(kind, "s", choice("value", offered, [proof(at)]))]
    assert scored(world([case]), clean_of([]), seen=seen).shares["planted cases asked"] == (asked, 1)
    other = [question("rows", "s", choice("value", offered, [proof(at)]))]
    assert scored(world([case]), clean_of([]), seen=other).shares["planted cases asked"] == (0, 1)


def member_option(mid, person, column=3):
    return Option(id=mid, label=mid, cells=[proof(f"L{ROW[person]}:1"), proof(f"L{ROW[person]}:{column}")])


def test_planted_person_case_reads_the_options():
    case = Case(id="c", kind="person", rows=["p.csv|csv|2"], field=None, right="1")
    row = [proof("L2:1", sha="s2")]
    for options, asked in (([member_option("a", 3), member_option("b", 1)], 1), ([member_option("a", 3)], 0)):
        seen = [question("person", "s", choice("person", [*options, "nobody"], row))]
        assert scored(world([case]), clean_of([]), seen=seen).shares["planted cases asked"] == (asked, 1)


def test_first_answer():
    plain = question("rows", "s", choice("2", ["not_data", "data"]), choice("3", ["not_data", "data"]))
    assert first_answer(plain) == {"2": "not_data", "3": "not_data"}
    columns = question("columns", "s", choice("0", ["member.phone", "nothing"]),
                       choice("1", ["member.phone", "nothing"]), choice("2", ["nothing"]), choice("3", ["nothing"]))
    assert first_answer(columns) == {"0": "member.phone", "1": "nothing", "2": "nothing", "3": "nothing"}


def test_true_answer_rows_and_columns():
    truth = world()
    q = question("rows", "s", choice("2", ["not_data", "data"], [proof("L2:1")]),
                 choice("9", ["not_data", "data"], [proof("L9:1")]))
    assert true_answer(truth, q) == {"2": "data", "9": "not_data"}
    offered = ["member.email", "member.phone", "nothing"]
    q = question("columns", "s", choice("4", offered, [proof("L2:5"), proof("L5:5"), proof("L2:4")]),
                 choice("9", offered, [proof("L2:9")]))
    assert true_answer(truth, q) == {"4": "member.phone", "9": "nothing"}
    q = question("columns", "s", choice("0", ["member.email"], [proof("L2:1")]))
    assert true_answer(truth, q) is None


def test_true_answer_gives_a_field_to_one_column_only():
    """The tool refuses the other answer, so the scorer must not use it."""
    q = question("columns", "s", *(choice(c, ["member.phone", "nothing"], [proof(at)])
                                   for c, at in (("4", "L2:5"), ("5", "L5:5"))))
    assert true_answer(world(), q) == {"4": "member.phone", "5": "nothing"}


def test_true_answer_first_and_last_name():
    q = question("conflict", "m1|name", choice("value", ["Novák|Jan", "Jan|Novák"], [proof("L2:1"), proof("L2:2")]))
    assert true_answer(world(), q) == {"value": "Jan|Novák"}


def test_true_answer_date_order_and_conflict():
    truth = world()
    truth.people[0].fields["birth_date"] = "2001-02-01"
    q = question("date_order", "s", choice("order", ["DMY", "MDY"], [proof("L2:3", "02/01/2001")]))
    assert true_answer(truth, q) == {"order": "MDY"}
    q = question("date_order", "s", choice("order", ["DMY", "MDY"], [proof("L2:3", "05/06/2001")]))
    assert true_answer(truth, q) is None
    assert true_answer(truth, phone_question()) == {"value": "+420700000004"}
    assert true_answer(truth, phone_question("+420711111111")) is None


def test_true_answer_person():
    truth = world()
    truth.cells.append(cell("p.csv", "L7:1", "Jan Novák", "member.full_name", 1, ok=True))
    row = [proof("L7:1", sha="s2")]
    q = question("person", "s", choice("person", [member_option("a", 3), member_option("b", 1), "nobody"], row))
    assert true_answer(truth, q) == {"person": "b"}
    # a real person who is not offered: no right option, not "nobody"
    q = question("person", "s", choice("person", [member_option("a", 3), "nobody"], row))
    assert true_answer(truth, q) is None
    q = question("person", "s", choice("person", [member_option("a", 3), "nobody"], [proof("L9:1", sha="s2")]))
    assert true_answer(truth, q) == {"person": "nobody"}


def test_true_answer_pair():
    truth = world()
    truth.cells.append(cell("p.csv", "L7:3", "2.2.2002", "member.birth_date", 1, ok=False))
    wrong = Option(id="w", label="w", cells=[proof("L7:3", sha="s2")])
    both = [proof("L2:3"), proof("L7:3", sha="s2")]
    q = question("person", "pair|a|w", choice("person", [wrong, member_option("a", 1), "two"], both))
    assert true_answer(truth, q) == {"person": "a"}  # one person: the one with the right birth date
    q = question("person", "pair|a|b", choice("person", [member_option("a", 1), member_option("b", 3), "two"], both))
    assert true_answer(truth, q) == {"person": "two"}


def test_sheet_name_and_form_label():
    truth = world()
    truth.people[0].teams = ["A"]
    truth.people[2].teams = ["A"]
    for person in (1, 3):
        truth.cells.append(cell("o.csv", "sheet name", "A", "enrolment.team", person))
    truth.cells.append(cell("p.csv", "p1:L2", "+420700000001", "member.phone", 1, label="Tel", table="page 1"))
    named = question("person", "s", choice("person", [member_option("a", 1), "nobody"],
                                           [proof("L2:1"), proof("sheet name", "A")]))
    # the sheet's name counts only for the person whose own row the question names
    assert scored(truth, clean_of([]), seen=[named]).shares["asked"][0] == 2  # person 1: first name, team
    checked = checked_of({"p1": {"member.email": proof("p1:L2", sha="s2", table="page 1")}}, "s2")
    result = scored(truth, clean_of([]), [checked])
    assert result.shares["wrong columns"] == (1, 1) and "Tel" in result.wrong[0].reason


def test_row_of_a_file_without_proofs():
    # both rows are in o.csv, and no proof names that file: only `checked` does
    clean = clean_of([record("m", ["s1|csv|2", "s1|csv|3"], first_name=("Jan", proof("L2:1", sha="s2")))])
    result = scored(world(), clean, [checked_of({}, "s1")])
    assert result.shares["wrong merges"] == (1, 1)


def test_perfect_output_of_a_development_pack():
    truth = load_truth(PACKS / "dev-1")
    rows: dict[int, set[str]] = {}
    paid: dict[int, str] = {}
    for c in truth.cells:
        if c.at == "sheet name":
            continue
        row = c.at.partition(":")[0].removeprefix("L").lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        if c.payment:
            paid[c.payment] = f"{c.file}|{c.table}|{row}"
        else:
            rows.setdefault(c.person, set()).add(f"{c.file}|{c.table}|{row}")
    out = Output(members=[OutMember(id=str(p.id), fields=p.fields, teams=p.teams, rows=sorted(rows.get(p.id, ())))
                          for p in truth.people],
                 payments=[OutPayment(member=str(p.person), paid_on=p.paid_on, amount=p.amount, row=paid[p.id])
                           for p in truth.payments])
    shares = score(truth, out, None, [], []).shares
    assert shares["right"][0] == shares["eligible"][0] > 200
    for name in ("wrong merges", "wrong splits", "wrong payment owners", "missing members", "missing payments"):
        assert shares[name][0] == 0, name


def grid(name, *rows):
    return Table(name=name, kind="grid", rows=[[Cell(at=f"{'ABCDE'[i]}{n}", text=text) for i, text in enumerate(row)]
                                                for n, row in enumerate(rows, start=1)])


def test_guess_grid():
    table = grid("Žáci", ["Seznam členů", "", ""], ["Příjmeni", "Datum narozen", "Poznámka"],
                 ["Novák", "1. 1. 2001", "platí"])
    assert guess("o.xlsx", [table]) == [TablePlan(header_rows=[1], columns=[
        ColumnPlan(column=0, field="member.last_name"), ColumnPlan(column=1, field="member.birth_date"),
        ColumnPlan(column=2, field=None)], team_from_name=True)]
    plan = guess("o.xlsx", [grid("t", ["Tým"], ["A"])])[0]
    assert plan.team_from_name is False
    assert guess("o.xlsx", [grid("t", ["123"])])[0].header_rows == []


def test_guess_form():
    lines = ["Přihláška", "Jméno a příjmení: Jan Novák", "Telefon", "700 000 001"]
    table = Table(name="page 1", kind="form",
                  rows=[[Cell(at=f"p1:L{i}", text=text)] for i, text in enumerate(lines, start=1)])
    assert guess("f.pdf", [table]) == [FormAnswer(items=[  # plans count list positions from 0
        FormItem(field="member.full_name", label="Jméno a příjmení", value="Jan Novák", line=1),
        FormItem(field="member.phone", label="Telefon", value="700 000 001", line=3)])]


def test_one_prompt():
    class Fake:
        live_calls = 0

        def ask(self, task, text, answer):
            self.asked = task, text, answer
            return Output(members=[], payments=[])

    fake = Fake()
    files = {"o.csv": [grid("csv", ["Jméno", ""], ["Jan", "x"])],
             "f.pdf": [Table(name="page 3", kind="form", rows=[[Cell(at="p3:L7", text="Tel: 1")]])]}
    assert one_prompt(files, fake) == Output(members=[], payments=[])
    task, text, answer = fake.asked
    assert answer is Output and "haléře" in task
    assert text.splitlines() == ["o.csv|csv|1: Jméno | ", "o.csv|csv|2: Jan | x", "f.pdf|page 3|p3: Tel: 1"]
