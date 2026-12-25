import io
import random
from pathlib import Path

import openpyxl
import pytest

from evals import generate
from evals.truth import load_truth, true_plan
from kartoteka.build import assemble
from kartoteka.check import check
from kartoteka.fields import parse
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


def test_answer_cannot_bring_in_an_unjudged_amount():
    head = ["Jméno a příjmení", "E-mail", "Datum platby", "Předpis", "Zaplaceno"]
    rows = [head, [PEOPLE[0], "a@x.example", "3. 4. 2026", "1500", "700"]]
    fields = [NAME, MAIL, None, AMOUNT, AMOUNT]
    asking = one(rows, fields)
    assert asked(asking) == ["2", "3", "4"]  # the date column can make it a payment table
    assert asking.rows[0].cells[MAIL].at == "B2"
    done = one(rows, fields, answers=answer(asking.questions[0], {"2": PAID}))
    [row] = done.rows
    assert row.payment and AMOUNT not in row.cells and MAIL not in row.cells
    done = one([head[:4], rows[1][:4]], fields[:4])  # one money column, header unknown
    assert asked(done) == ["2", "3"]
    # a money header the plan missed is asked about too
    assert asked(one([["Jméno a příjmení", "E-mail", "Datum platby", "Částka"], rows[1][:4]],
                     [NAME, MAIL, None, None])) == ["2", "3"]


def test_left_out_amount_brings_in_no_unjudged_column():
    rows = [["Jméno a příjmení", "E-mail rodiče", "Telefon", "Mobil", "Poplatek", "Datum platby"],
            [PEOPLE[0], "p@x.example", "777 123 456", "601 222 333", "1200", "1. 9. 2026"]]
    fields = [NAME, MAIL, PHONE, PHONE, AMOUNT, PAID]
    asking = one(rows, fields)
    assert asked(asking) == ["4"]
    done = one(rows, fields, answers=answer(asking.questions[0], {"4": "nothing"}))
    [row] = done.rows
    assert not row.payment and set(row.cells) == {NAME}
    assert [p.cells[0].at for p in done.problems] == ["B2", "C2", "D2", "E2", "F2"]


def test_left_out_contact_column_keeps_the_members():
    rows = [["Jméno a příjmení", "Kontakt", "Částka"], [PEOPLE[0], "777 123 456", "1200"]]
    fields = [NAME, PHONE, AMOUNT]
    asking = one(rows, fields)
    [row] = one(rows, fields, answers=answer(asking.questions[0], {"1": "nothing"})).rows
    assert not row.payment and row.cells[NAME].at == "A2"


def test_sheet_without_any_field_still_shows_its_columns():
    rows = [["Jméno a příjmení", "Datum narození", "Xyz"], [PEOPLE[0], "3. 4. 2014", "x"], [PEOPLE[1], "5. 6. 2013", "y"]]
    for fields in ([None, None, None], []):
        checked = one(rows, fields)
        assert asked(checked) == ["0", "1"]
        [problem] = checked.problems
        assert "Xyz" in problem.reason and [p.at for p in problem.cells] == ["C2", "C3"]
        done = one(rows, fields, answers=answer(checked.questions[0], {"0": NAME, "1": BORN}))
        assert [row.row for row in done.rows] == ["2", "3"] and done.rows[0].cells[BORN].at == "B2"


def test_no_sheet_team_beside_a_team_column():
    rows = [["Jméno a příjmení", "Tým"], [PEOPLE[0], "Dorost"], [PEOPLE[1], "Junioři"]]
    asking = one(rows, [NAME, None], name="Žáci", team=True)
    assert asked(asking) == ["1"] and not any(TEAM in row.cells for row in asking.rows)
    done = one(rows, [NAME, None], name="Žáci", team=True, answers=answer(asking.questions[0], {"1": "nothing"}))
    assert not any(TEAM in row.cells for row in done.rows)  # the header still says it is the team column
    rows[0][1] = "Xyz"
    asking = one(rows, [NAME, TEAM], name="Žáci", team=True)
    done = one(rows, [NAME, TEAM], name="Žáci", team=True, answers=answer(asking.questions[0], {"1": "nothing"}))
    assert done.rows[0].cells[TEAM].raw == "Žáci"  # only the plan took it for a team column


@pytest.mark.parametrize("line, field, label, value", [
    ("E-mail: jan.novak@x.example", MAIL, "E-mail", "novak@x.example"),
    ("E-mail: jan@x.example.org", MAIL, "E-mail", "jan@x.example"),
    ("Příjmení: Novák-Dvořák", "member.last_name", "Příjmení", "Dvořák"),
    ("Příjmení: Novák-Dvořák", "member.last_name", "Příjmení", "Novák"),
])
def test_form_value_is_not_part_of_a_word(line, field, label, value):
    checked = forms([page(1, [line])], [[item(field, label, value, 0)]])
    assert checked.rows == [] and len(checked.problems) == 1


@pytest.mark.parametrize("line, value", [
    ("Telefon:777 123 456.", "777 123 456"), ("Telefon ......777 123 456......", "777 123 456"),
    ("Telefon (777 123 456), mobil", "777 123 456"),
])
def test_form_value_between_separators(line, value):
    checked = forms([page(1, [line])], [[item(PHONE, "Telefon", value, 0)]])
    assert checked.problems == [] and checked.rows[0].cells[PHONE].raw == value


@pytest.mark.parametrize("line", [
    "Telefon: 603 12 34 56, 777 65 43 21", "Telefon: 603\u00a0123\u00a0456, 777\u00a0654\u00a0321",
])
def test_form_line_with_two_phones_in_any_grouping(line):
    checked = forms([page(1, [line])], [[item(PHONE, "Telefon", line[-12:].strip(" ,"), 0)]])
    assert checked.rows == [] and len(checked.problems) == 1


@pytest.mark.parametrize("lines", [["Telefon matky: 603 123 456"], ["Telefon matky", "603 123 456"]])
def test_form_label_cut_short_of_the_parent(lines):
    checked = forms([page(1, lines)], [[item(PHONE, "Telefon", "603 123 456", len(lines) - 1)]])
    [question] = checked.questions
    assert [c.id for c in question.choices] == ["Telefon (parent)"]
    [row] = checked.rows
    assert PHONE not in row.cells and row.doubtful[PHONE].raw == "603 123 456"


def test_every_asked_form_line_waits():
    lines = ["Telefon: 777 123 456", "Mobil: 608 111 222"]
    checked = forms([page(1, lines)], [[item(PHONE, "Telefon", "777 123 456", 0), item(PHONE, "Mobil", "608 111 222", 1)]])
    assert kinds(checked, "page 1") == {"p1:L1": "waiting", "p1:L2": "waiting"}
    assert checked.rows[0].covers == ["p1:L1", "p1:L2"]


def test_sheets_without_labels_are_not_one_group():
    tables = [grid([[PEOPLE[0], "3. 4. 2014"]], "A"), grid([["a@x.example", PEOPLE[1]]], "B")]
    checked = check(imp(tables, [table_plan([NAME, BORN], ()), table_plan([MAIL, NAME], ())]), {})
    assert [row.group for row in checked.rows] == ["A", "B"]
    assert [q.subject for q in checked.questions] == ["s|A", "s|B"]


def test_names_that_show_their_order_need_no_question():
    """"Plátce" over "Nováková, Jana": the header does not say the order, every value does."""
    def payers(header, names, field):
        rows = [[header, "Datum platby", "Částka"]] + [[n, "2026-03-04", "500"] for n in names]
        return one(rows, [field, PAID, AMOUNT])

    reverse = "member.full_name_reversed"
    assert asked(payers("Plátce", ["Nováková, Jana", "MALÁ Eva", "Kos, Petr"], reverse)) == []
    assert asked(payers("Plátce", ["Nováková, Jana", "Malá Eva", "Kos, Petr"], reverse)) == ["0"]
    assert asked(payers("Plátce", ["Novák Jan", "Malá Eva", "Kos Petr"], reverse)) == ["0"]


def test_part_of_a_phone_number_is_not_used():
    for text, value in (("Telefon: +421 905 123 456", "905 123 456"), ("Telefon: +421 905 123 456", "+421 905 123")):
        table = Table(name="page 1", kind="form", rows=[[Cell(at="p1:L1", text=text, page=1)]])
        for field in (PHONE, "member.guardian_phone"):
            checked = check(imp([table], [FormAnswer(items=[FormItem(field=field, label="Telefon", value=value,
                                                                     line=0)])], "f.pdf"), {})
            assert checked.rows == [] and [p.cells[0].at for p in checked.problems] == ["p1:L1"]


def test_title_above_a_single_column():
    """In a one-column table every title is as wide as the header; only one that reads as a name is in doubt."""
    names = [["Jméno a příjmení"], ["Jan Novák"], ["Eva Malá"]]
    assert one([["Trénink 2026"], *names], [NAME], header_rows=[1]).questions == []
    [question] = one([["Petr Kos"], *names], [NAME], header_rows=[1]).questions
    assert question.kind == "rows"


def test_part_of_an_amount_or_of_a_date_is_not_used():
    # every piece of random lines offered as the value: what is used reads as the whole amount or date on the line
    pick = random.Random(7)
    amounts = ["1 200,50 Kč", "1 200 Kč", "800,- Kč", "1200.5 CZK", "800 EUR", "€ 800", "-800 Kč", "12,50"]
    days = ["12. 3. 2026", "2. 3. 2026", "21.02.2026", "11/12/2026", "2026-11-21"]
    used = 0
    for _ in range(40):
        for field, label, written in (("payment.amount", "Částka", pick.choice(amounts)),
                                      ("payment.paid_on", "Datum", pick.choice(days))):
            line = f"{label}: {written}{pick.choice(['', '.', ' za rok', ', hotově'])}"
            table = Table(name="page 1", kind="form", rows=[[Cell(at="p1:L1", text=line, page=1)]])
            for value in {line[i:j].strip() for i in range(len(label) + 1, len(line))
                          for j in range(i + 1, len(line) + 1)}:
                if (read := parse(field, value)) is None:
                    continue
                checked = check(imp([table], [FormAnswer(items=[FormItem(field=field, label=label, value=value,
                                                                         line=0)])], "f.pdf"), {})
                if checked.rows:
                    used += 1
                    assert read == parse(field, written), (line, value)
    assert used > 20


def test_part_of_an_amount_is_listed():
    table = Table(name="page 1", kind="form", rows=[[Cell(at="p1:L1", text="Částka: 1 200,50 Kč", page=1)]])
    checked = check(imp([table], [FormAnswer(items=[FormItem(field="payment.amount", label="Částka", value="200",
                                                             line=0)])], "f.pdf"), {})
    assert checked.rows == [] and [p.cells[0].at for p in checked.problems] == ["p1:L1"]


def payments(header="Částka", value="800", title=None, note="", foreign=False):
    """What one payment row of a member gives, after "amount" is chosen for its column if that is asked."""
    rows = [["Plátce", "Datum platby", header, "Poznámka"], ["Jan Novák", "1. 2. 2026", value, note]]
    table = grid(([["", "", title]] if title else []) + rows, "Platby")
    table.rows[-1][2].foreign = foreign
    paid = imp([table], [table_plan([NAME, PAID, AMOUNT, None], header_rows=[1 if title else 0])])
    checked = check(paid, {})
    for question in checked.questions:
        checked = check(paid, answer(question, {c.id: AMOUNT for c in question.choices}))
    office = imp([grid([["Jméno a příjmení", "Datum narození"], ["Jan Novák", "1. 2. 2014"]])],
                 [table_plan([NAME, BORN])]).model_copy(update={"sha": "m"})
    clean = assemble([checked, check(office, {})], {})
    return [p.fields["amount"].value for p in clean.payments]


@pytest.mark.parametrize("given", [
    *(dict(header=f"Částka ({mark})") for mark in ("€", "EUR", "$", "USD", "PLN", "zł", "£", "GBP")),
    dict(title="Platby v EUR"), dict(foreign=True),
    *(dict(note=note) for note in ("vráceno", "vratka", "Storno", "platba vrácena", "STORNOVÁNO", "vracíme")),
    dict(header="Vratka"),
])
def test_an_amount_that_is_not_crowns_received_is_not_paid(given):
    assert payments(**given) == []


def test_an_amount_that_is_not_crowns_received_in_its_own_cell():
    for value in ("- 800", "800-", "800 -", "(800)", "€ 800", "800 EUR", "800 Kč vráceno"):
        assert payments(value=value) == [], value
    for given in (dict(), dict(header="Částka (Kč)"), dict(header="Částka CZK"), dict(note="za září"),
                  dict(title="Příspěvky 2026"), dict(value="800,- Kč"), dict(note="Vratimov"), dict(note="Vracov")):
        assert payments(**given) == [80000], given


def form_amount(line, above=None, value="800", label="Částka"):
    lines = ([above] if above else []) + [line]
    table = Table(name="page 1", kind="form",
                  rows=[[Cell(at=f"p1:L{n}", text=text, page=1)] for n, text in enumerate(lines, 1)])
    item = FormItem(field=AMOUNT, label=label, value=value, line=len(lines) - 1)
    return check(imp([table], [FormAnswer(items=[item])], "f.pdf"), {})


@pytest.mark.parametrize("line", [
    "Částka: - 800 Kč", "Částka: − 800 Kč", "Částka: -Kč 800", "Částka: 800 Kč -", "Částka: 800-", "Částka: (800 Kč)",
    "Částka: ( 800 )", "Částka: 800 Kč (vráceno)", "Vratka, Částka: 800 Kč", "Částka: 800 Kč STORNO",
    "Částka (€): 800", "Částka: 800 Kč (32 EUR)", "Částka v PLN: 800",
])
def test_an_amount_on_a_form_that_is_not_crowns_received_is_not_used(line):
    checked = form_amount(line)
    assert checked.rows == [] and [p.cells[0].raw for p in checked.problems] == [line]


def test_the_label_above_an_amount_on_a_form_counts_too():
    assert form_amount("800", above="Částka (EUR)").rows == []
    assert form_amount("800 Kč", above="Vrácená částka", label="částka").rows == []
    for line in ("Částka: 800 Kč", "Částka: 800,- Kč", "Částka: 800,-", "Částka: 800 Kč - hotově", "Částka: 800 Kč (hotově)"):
        assert len(form_amount(line).rows) == 1, line


def test_a_formula_without_a_stored_value_gives_no_value():
    book = openpyxl.Workbook()
    book.active.append(["Jméno a příjmení", "Datum narození", "Tým"])
    book.active.append(["Jan Novák", "3. 4. 2014", '="Žá"&"ci"'])
    out = io.BytesIO()
    book.save(out)
    [table], not_read = read("a.xlsx", out.getvalue())
    assert table.rows[1][2].text == '="Žá"&"ci"' and [n.at for n in not_read] == ["C2"]  # kept, to look at
    clean = assemble([check(imp([table], [table_plan([NAME, BORN, TEAM])]), {})], {})
    assert len(clean.members) == 1 and clean.enrolments == []
