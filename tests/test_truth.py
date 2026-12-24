import json
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest
from fpdf import FPDF

from evals.generate import FONT
from evals.truth import _open, check_pack, load_truth, main, true_plan
from kartoteka.models import Cell, ColumnPlan, Table, TablePlan
from kartoteka.read import read

HEADER = ["Jméno", "Příjmení", "Datum narození"]
ROWS = [["Jan", "Novák", "25. 6. 2012"], ["Ema", "Dvořáková", "3. 4. 2014"]]
FIELDS = ["member.first_name", "member.last_name", "member.birth_date"]


def pack(folder):
    text = "".join(";".join(row) + "\n" for row in [HEADER, *ROWS])
    (folder / "clenove.csv").write_text(text, encoding="cp1250", newline="\n")
    cells = [{"file": "clenove.csv", "table": "csv", "at": f"L{line}:{column}", "raw": raw, "field": FIELDS[column - 1],
              "person": line - 1, "payment": None, "ok": True, "label": None}
             for line, row in enumerate(ROWS, start=2) for column, raw in enumerate(row, start=1)]
    people = [{"id": i, "teams": [], "fields": {"first_name": first, "last_name": last, "birth_date": born}}
              for i, (first, last, born) in enumerate([("Jan", "Novák", "2012-06-25"), ("Ema", "Dvořáková", "2014-04-03")], 1)]
    truth = {"people": people, "payments": [], "cells": cells,
             "headers": {"clenove.csv|csv": ["1"]}, "cases": []}
    write(folder, truth)
    return truth


def write(folder, truth):
    (folder / "truth.json").write_text(json.dumps(truth, ensure_ascii=False), encoding="utf-8", newline="\n")


def test_check_pack(tmp_path):
    truth = pack(tmp_path)
    assert check_pack(tmp_path) == []
    truth["cells"][0]["at"] = "L3:1"
    write(tmp_path, truth)
    # the wrong address, and the name it left behind: both lines name an address only
    assert check_pack(tmp_path) == ["clenove.csv|csv|L3:1", "clenove.csv|csv|L2:1: a value not in the key"]


def test_true_plan(tmp_path):
    pack(tmp_path)
    rows = [[Cell(at=f"L{line}:{column}", text=text) for column, text in enumerate(row, start=1)]
            for line, row in enumerate([HEADER, *ROWS], start=1)]
    plan = true_plan(load_truth(tmp_path), "clenove.csv", Table(name="csv", kind="grid", rows=rows))
    assert plan == TablePlan(header_rows=[0], columns=[ColumnPlan(column=i, field=f) for i, f in enumerate(FIELDS)],
                             team_from_name=False)


def test_check_pack_workbook_and_pdf(tmp_path):
    """The other two file kinds, a sheet-name team, and the command's exit code."""
    book = openpyxl.Workbook()
    book.active.title = "Žáci"
    book.active.append(["Jan Novák", date(2012, 6, 25), 1200.0])
    book.save(tmp_path / "platby.xlsx")
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=12)
    pdf.cell(text="Phone: 777 123 456")
    pdf.output(str(tmp_path / "form.pdf"))

    def cell(file, table, at, raw, field, payment=None):
        return {"file": file, "table": table, "at": at, "raw": raw, "field": field, "person": 1,
                "payment": payment, "ok": True, "label": None}

    truth = {"people": [{"id": 1, "teams": ["Žáci"], "fields": {"first_name": "Jan", "last_name": "Novák",
                                                               "phone": "+420777123456"}}],
             "payments": [{"id": 1, "person": 1, "paid_on": "2012-06-25", "amount": 120000}],
             "cells": [cell("platby.xlsx", "Žáci", "A1", "Jan Novák", "member.full_name", 1),
                       cell("platby.xlsx", "Žáci", "B1", "2012-06-25", "payment.paid_on", 1),
                       cell("platby.xlsx", "Žáci", "C1", "1200", "payment.amount", 1),
                       cell("platby.xlsx", "Žáci", "sheet name", "Žáci", "enrolment.team"),
                       cell("form.pdf", "page 1", "p1:L1", "777 123 456", "member.phone")],
             "headers": {}, "cases": [{"id": "c", "kind": "person", "rows": ["form.pdf|page 1|p1"],
                                       "field": None, "right": "1"}]}
    write(tmp_path, truth)
    assert check_pack(tmp_path) == []
    assert main([str(tmp_path)]) == 0

    truth["cells"][2]["payment"] = None
    write(tmp_path, truth)
    assert check_pack(tmp_path) == ["payment 1: no row with name, date and amount"]
    assert main([str(tmp_path)]) == 1


@pytest.mark.parametrize("end", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_check_pack_line_ends(tmp_path, end):
    """A Windows checkout gives CRLF, also inside a quoted cell."""
    truth = pack(tmp_path)
    path = tmp_path / "clenove.csv"
    # the first name gets a line break, so it now takes lines 2 and 3 and Ema moves to line 4
    data = path.read_bytes().replace(b"Jan;", b'"Jan\nPetr";', 1)
    path.write_bytes(data.replace(b"\n", end))
    truth["people"][0]["fields"]["first_name"] = "Jan Petr"
    for cell in truth["cells"]:
        if cell["raw"] == "Jan":
            cell["raw"] = "Jan\nPetr"
        cell["at"] = cell["at"].replace("L3:", "L4:")
    write(tmp_path, truth)
    assert check_pack(tmp_path) == []


def test_true_plan_form_lines_count_from_0():
    """A plan's list positions count from 0 (PLAN), an address counts from 1."""
    folder = Path(__file__).parent.parent / "packs" / "dev-2"
    truth = load_truth(folder)
    tables, _ = read("applications.pdf", (folder / "applications.pdf").read_bytes())
    assert tables
    for table in tables:
        items = true_plan(truth, "applications.pdf", table).items
        assert items
        for item in items:
            assert item.value in table.rows[item.line][0].text, (table.name, item.line)


def test_delimiter_tie(tmp_path):
    header = "Jmeno, cele\tDatum\tTelefon\n"
    data = header + "Novakova, Jana\t3. 4. 2014\t777\nMaly, Jan\t5. 6. 2012\t778\n"
    (tmp_path / "a.csv").write_text(data, encoding="utf-8", newline="\n")
    assert _open(tmp_path / "a.csv")["csv"]["L2:2"] == "3. 4. 2014"
    (tmp_path / "a.csv").write_text("a;b,c\nd;e,f\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="cannot tell which sign separates the columns"):
        _open(tmp_path / "a.csv")


def form_pack(folder, raw, line, label="Telefon", field="member.phone", right=False):
    """A one-line form; the key says `raw` stands on it."""
    pdf = FPDF()
    pdf.add_font("dejavu", "", str(FONT))
    pdf.add_page()
    pdf.set_font("dejavu", size=11)
    if right:  # starts near the right edge: the end of the line is not on the page
        pdf.set_x(180)
    pdf.cell(text=line)
    pdf.output(str(folder / "form.pdf"))
    write(folder, {"people": [{"id": 1, "teams": [], "fields": {
        "first_name": "Jan", "last_name": "Novák", "birth_date": "2014-04-03", "phone": "+420777123456"}}],
        "payments": [], "headers": {}, "cases": [], "cells": [{
            "file": "form.pdf", "table": "page 1", "at": "p1:L1", "raw": raw, "field": field, "person": 1,
            "payment": None, "ok": True, "label": label}]})
    return check_pack(folder)


@pytest.mark.parametrize("raw, line, label", [
    ("777 123 456", "Telefon: 777 123 456", "Telefon"),
    ("777 123 456", "Telefon: 777 123 456 (matka)", "Telefon"),
    ("777 123 456", "Jméno: Jan Novák  Telefon: 777 123 456", "Telefon"),
    ("777 123 456", "Telefon 2 ...... 777 123 456", "Telefon 2"),
    ("+420 777 123 456", "+420 777 123 456", "Telefon"),  # the label stands above
])
def test_form_value_whole(tmp_path, raw, line, label):
    assert form_pack(tmp_path, raw, line, label) == []


@pytest.mark.parametrize("raw, line", [
    ("777 123 45", "Telefon: 777 123 456"),
    ("777 123", "Telefon: 777 123 456"),
    ("123 456", "Telefon: 777 123 456"),
    ("777 123 456", "Telefon: +420 777 123 456"),
])
def test_form_value_cut(tmp_path, raw, line):
    assert form_pack(tmp_path, raw, line) == ["form.pdf|page 1|p1:L1"]


def test_form_line_off_the_page(tmp_path):
    assert form_pack(tmp_path, "777 123 456", "Telefon: 777 123 456", right=True) == ["form.pdf|page 1|p1:L1"]


OFFICE, PAID, SECTION = "office.xlsx|Členové|", "platby.xlsx|Platby|", "oddil.csv|csv|"


def club(folder):
    """An honest club that follows the brief in unusual but allowed ways."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Členové"
    header = ["Jméno", "Příjmení", "Datum narození", "E-mail", "Telefon", "Zákonný zástupce"]
    for row in [["Členská evidence 2026"], header,
                ["JAN", "NOVÁK", date(2012, 6, 25), "Jan.Novak@Klub.example", "777-123-456", "Petr Novák"],
                ["Ema", "Malá", "3. dubna 2014"],  # half filled, a date nobody's reader knows
                header,
                ["Ota", "Dvořák", "3/4/2014", None, "608 111 222"],
                ["Celkem", "3 členové"],
                ["Pozn.: Jan Novák zaplatí do 5. 5."],
                ["Poznámka", "Jan Novák", "zaplatí příště"],
                ["Nejlepší střelec", "Jan Novák", "12 gólů"],
                ["Zapsal", "Jan Novák", "1. 2. 2026"]]:
        sheet.append(row)
    old = book.create_sheet("staré")
    old.append(["Ema", "Malá", "1. 1. 2000"])
    old.sheet_state = "hidden"
    book.save(folder / "office.xlsx")

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Platby"
    for row in [["Plátce", "Za koho", "Datum", "Částka"],
                ["Petr Novák", "Jan Novák", date(2026, 2, 1), "1.200,- Kč"],  # a parent pays
                ["Ota Dvořák", "Ota Dvořák", "15.3.2026", "500 Kč hotově"],  # a father named like the son
                ["Sponzor s.r.o.", None, "2.2.2026", 10000],
                ["Celkem", None, None, 11700]]:
        sheet.append(row)
    book.save(folder / "platby.xlsx")

    (folder / "oddil.csv").write_text(
        "Příjmení a jméno;Nar.;Kontakt\n"
        "NOVÁK Jan;25.6.2012;00420 777 123 456 (matka)\n"
        "Dvorak Ota;4. 3. 2014;608 111 223\n"
        "Zapsala: Jana Malá, 1. 2. 2026\n", encoding="utf-8", newline="\n")

    pdf = FPDF()
    pdf.add_font("dejavu", "", str(FONT))
    pdf.add_page()
    pdf.set_font("dejavu", size=11)
    for line in ["Jméno: Ema Malá", "Datum narození: 3. 4. 2014", "Telefon: +420 603 000 111"]:
        pdf.cell(text=line, new_x="LMARGIN", new_y="NEXT", h=8)
    pdf.add_page()  # first name and surname on two lines
    for line in ["Jméno: Ota", "Příjmení: Dvořák", "Datum narození: 4. 3. 2014"]:
        pdf.cell(text=line, new_x="LMARGIN", new_y="NEXT", h=8)
    pdf.output(str(folder / "form.pdf"))

    def cell(where, at, raw, field, person, ok=True, payment=None, label=None):
        file, table, _ = where.split("|")
        return {"file": file, "table": table, "at": at, "raw": raw, "field": field, "person": person,
                "payment": payment, "ok": ok, "label": label}

    first, last, born, mail, phone = (f"member.{f}" for f in ("first_name", "last_name", "birth_date", "email", "phone"))
    form = "form.pdf|page 1|"
    cells = [
        cell(OFFICE, "A3", "JAN", first, 1), cell(OFFICE, "B3", "NOVÁK", last, 1),
        cell(OFFICE, "C3", "2012-06-25", born, 1), cell(OFFICE, "D3", "Jan.Novak@Klub.example", mail, 1),
        cell(OFFICE, "E3", "777-123-456", phone, 1), cell(OFFICE, "F3", "Petr Novák", "member.guardian_name", 1),
        cell(OFFICE, "A4", "Ema", first, 2), cell(OFFICE, "B4", "Malá", last, 2),
        cell(OFFICE, "C4", "3. dubna 2014", born, 2),
        cell(OFFICE, "A6", "Ota", first, 3), cell(OFFICE, "B6", "Dvořák", last, 3),
        cell(OFFICE, "C6", "3/4/2014", born, 3), cell(OFFICE, "E6", "608 111 222", phone, 3),
        cell(PAID, "A2", "Petr Novák", "member.full_name", 1, False, 1),
        cell(PAID, "B2", "Jan Novák", "member.full_name", 1, True, 1),
        cell(PAID, "C2", "2026-02-01", "payment.paid_on", 1, True, 1),
        cell(PAID, "D2", "1.200,- Kč", "payment.amount", 1, True, 1),
        cell(PAID, "A3", "Ota Dvořák", "member.full_name", 3, False, 2),
        cell(PAID, "B3", "Ota Dvořák", "member.full_name", 3, True, 2),
        cell(PAID, "C3", "15.3.2026", "payment.paid_on", 3, True, 2),
        cell(PAID, "D3", "500 Kč hotově", "payment.amount", 3, True, 2),
        cell(SECTION, "L2:1", "NOVÁK Jan", "member.full_name_reversed", 1),
        cell(SECTION, "L2:2", "25.6.2012", born, 1),
        cell(SECTION, "L2:3", "00420 777 123 456 (matka)", phone, 1),
        cell(SECTION, "L3:1", "Dvorak Ota", "member.full_name_reversed", 3, False),
        cell(SECTION, "L3:2", "4. 3. 2014", born, 3),
        cell(SECTION, "L3:3", "608 111 223", phone, 3, False),
        cell(form, "p1:L1", "Ema Malá", "member.full_name", 2, label="Jméno"),
        cell(form, "p1:L2", "3. 4. 2014", born, 2, label="Datum narození"),
        cell(form, "p1:L3", "+420 603 000 111", phone, 2, label="Telefon"),
        cell("form.pdf|page 2|", "p2:L1", "Ota", first, 3, label="Jméno"),
        cell("form.pdf|page 2|", "p2:L2", "Dvořák", last, 3, label="Příjmení"),
        cell("form.pdf|page 2|", "p2:L3", "4. 3. 2014", born, 3, label="Datum narození")]

    def person(number, first, last, born, **more):
        return {"id": number, "teams": [], "fields": {"first_name": first, "last_name": last, "birth_date": born, **more}}

    def case(kind, rows, right, field=None):
        return {"id": f"{kind} {right}", "kind": kind, "rows": rows, "field": field, "right": right}

    truth = {
        "people": [person(1, "Jan", "Novák", "2012-06-25", email="jan.novak@klub.example", phone="+420777123456",
                          guardian_name="Petr Novák"),
                   person(2, "Ema", "Malá", "2014-04-03", phone="+420603000111"),
                   person(3, "Ota", "Dvořák", "2014-03-04", phone="+420608111222")],
        "payments": [{"id": 1, "person": 1, "paid_on": "2026-02-01", "amount": 120000},
                     {"id": 2, "person": 3, "paid_on": "2026-03-15", "amount": 50000}],
        "cells": cells,
        "headers": {"office.xlsx|Členové": ["2"], "platby.xlsx|Platby": ["1"], "oddil.csv|csv": ["1"]},
        "cases": [case("person", [PAID + "2"], "1"),
                  case("date_order", [OFFICE + "6"], "MDY"),
                  case("rows", [OFFICE + "7"], "not_data"),
                  case("rows", [OFFICE + "4"], "data"),
                  case("columns", [SECTION + "1"], "member.phone"),
                  case("conflict", [OFFICE + "6", SECTION + "3"], "608 111 222", "phone"),
                  case("person", [OFFICE + "3", OFFICE + "4"], "two")]}
    write(folder, truth)
    return truth


def test_check_pack_honest_club(tmp_path):
    club(tmp_path)
    assert check_pack(tmp_path) == []


def cell_at(truth, where, at):
    file = where.split("|")[0]
    return next(c for c in truth["cells"] if c["file"] == file and c["at"] == at)


def drop(truth, where, start):
    file = where.split("|")[0]
    truth["cells"] = [c for c in truth["cells"] if not (c["file"] == file and c["at"].startswith(start))]


NOT_OK, NOT_CANDIDATE = ": ok does not match the key's value", ": right is not one of the case's answers"


def owner(truth):
    truth["payments"][0]["person"] = 999


def removed_payment(truth):
    truth["payments"].pop()
    truth["cells"] = [c for c in truth["cells"] if c["payment"] != 2]


def header_value(truth):
    truth["cells"].append({**cell_at(truth, OFFICE, "A3"), "at": "A5", "raw": "Jméno", "ok": False})


def twice(key):
    def spoil(truth):
        truth[key].append(dict(truth[key][0]))
    return spoil


def moved_damaged(truth):
    cell_at(truth, SECTION, "L3:3")["person"] = 2


def team_sheets(folder):
    """A coach's workbook: one sheet per team, the sheet's name is the only place that says it."""
    truth = club(folder)
    book = openpyxl.Workbook()
    book.active.title = "Žáci"
    book.active.append(["Jan Novák"])
    book.active.append(["Ema Malá"])
    book.save(folder / "treneri.xlsx")
    for person, name in ((1, "Jan Novák"), (2, "Ema Malá")):
        truth["people"][person - 1]["teams"] = ["Žáci"]
        base = {"file": "treneri.xlsx", "table": "Žáci", "person": person, "payment": None, "ok": True, "label": None}
        truth["cells"] += [{**base, "at": f"A{person}", "raw": name, "field": "member.full_name"},
                           {**base, "at": "sheet name", "raw": "Žáci", "field": "enrolment.team"}]
    write(folder, truth)
    return truth


def sheet_cell(truth, person):
    return next(c for c in truth["cells"] if c["at"] == "sheet name" and c["person"] == person)


TEAM = {
    "other team than the sheet": (lambda t: t["people"][0].update(teams=["Dorost"]),
                                  ["treneri.xlsx|Žáci|sheet name" + NOT_OK]),
    "sheet team not ok": (lambda t: sheet_cell(t, 1).update(ok=False), ["treneri.xlsx|Žáci|sheet name" + NOT_OK]),
    "no sheet name cell": (lambda t: t["cells"].remove(sheet_cell(t, 2)),
                           ["treneri.xlsx|Žáci|2: no sheet name cell"]),
}


@pytest.mark.parametrize("name", TEAM)
def test_check_pack_wrong_team(tmp_path, name):
    truth = team_sheets(tmp_path)
    assert check_pack(tmp_path) == []
    spoil, expected = TEAM[name]
    spoil(truth)
    write(tmp_path, truth)
    assert check_pack(tmp_path) == expected


BAD = {
    "payment owner": (owner, ["payment 1: unknown person"] + [f"{PAID}{c}2: payment of another person" for c in "ABCD"]),
    "damaged phone ok": (lambda t: cell_at(t, SECTION, "L3:3").update(ok=True), [SECTION + "L3:3" + NOT_OK]),
    "right value not ok": (lambda t: cell_at(t, OFFICE, "B3").update(ok=False), [OFFICE + "B3" + NOT_OK]),
    "wrong birth date ok": (lambda t: t["people"][1]["fields"].update(birth_date="2014-04-13"),
                            [OFFICE + "C4" + NOT_OK, "form.pdf|page 1|p1:L2" + NOT_OK]),
    "wrong amount ok": (lambda t: t["payments"][0].update(amount=12000), [PAID + "D2" + NOT_OK]),
    "person case": (lambda t: t["cases"][0].update(right="3"), ["case 1" + NOT_CANDIDATE]),
    "two people": (lambda t: t["cases"][0].update(right="two"), ["case 1" + NOT_CANDIDATE]),
    "date order": (lambda t: t["cases"][1].update(right="DMY"), ["case 2" + NOT_CANDIDATE]),
    "rows": (lambda t: t["cases"][2].update(right="data"), ["case 3" + NOT_CANDIDATE]),
    "columns": (lambda t: t["cases"][4].update(right="telefon"), ["case 5" + NOT_CANDIDATE]),
    "conflict": (lambda t: t["cases"][5].update(right="608 111 223"), ["case 6" + NOT_CANDIDATE]),
    "removed payment": (removed_payment, [PAID + "3: row not in the key"]),
    "removed row": (lambda t: drop(t, SECTION, "L2:"), [SECTION + "2: row not in the key"]),
    "removed form": (lambda t: drop(t, "form.pdf|page 1|", "p1:"), ["form.pdf|page 1|p1: row not in the key"]),
    "removed form, name on two lines": (lambda t: drop(t, "form.pdf|page 2|", "p2:"),
                                        ["form.pdf|page 2|p2: row not in the key"]),
    "value in a header": (header_value, [OFFICE + "A5: a value in a header row"]),
    "repeated header": (lambda t: t["headers"]["office.xlsx|Členové"].append("5"),
                        ["header " + OFFICE + "5: a repeated header row"]),
    "person twice": (twice("people"), ["people: an id used twice"]),
    "payment twice": (twice("payments"), ["payments: an id used twice"]),
    "case twice": (twice("cases"), ["cases: an id used twice"]),
    "removed e-mail": (lambda t: drop(t, OFFICE, "D3"), [OFFICE + "D3: a value not in the key"]),
    "removed birth date": (lambda t: drop(t, OFFICE, "C3"), [OFFICE + "C3: a value not in the key"]),
    "removed first name": (lambda t: drop(t, OFFICE, "A3"), [OFFICE + "A3: a value not in the key"]),
    "damaged value of another person": (moved_damaged, [SECTION + "L3:3: a damaged value of a person not in the row"]),
}


@pytest.mark.parametrize("name", BAD)
def test_check_pack_wrong_key(tmp_path, name):
    truth = club(tmp_path)
    spoil, expected = BAD[name]
    spoil(truth)
    write(tmp_path, truth)
    problems = check_pack(tmp_path)
    assert sorted(problems) == sorted(expected)
    for cell in truth["cells"]:  # addresses and rule names only, never what a cell holds
        assert not any(cell["raw"] in line for line in problems if len(cell["raw"]) > 3)


def test_commas_in_title_rows(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("SK Vrba, z. s.\nOddíl, sezona\nA;B;C;D\n" + "Nová, Jana;1;2;3\n" * 5,
                    encoding="utf-8", newline="\n")
    assert _open(path)["csv"]["L8:4"] == "3"


KOS, VRBA = {"first_name": "Petr", "last_name": "Kos"}, {"first_name": "Jan", "last_name": "Vrba", "guardian_name": "Petr Kos"}
NAME, TEAM_CELL, MAIL = "member.full_name", "enrolment.team", "member.email"


def one_sheet(folder, sheet, rows, people, sheet_team=(), payments=(), cases=()):
    """A truth from one sheet. A cell with an answer is (stored, field, person, ok[, payment[, raw]]); row 1 is the header."""
    book = openpyxl.Workbook()
    book.active.title = sheet
    cells = []
    for line, row in enumerate(rows, 1):
        for column, value in enumerate(row, 1):
            stored, *key = value if isinstance(value, tuple) else (value,)
            at = book.active.cell(line, column, stored).coordinate
            if key:
                field, person, ok, payment, raw = [*key, None, None][:5]
                cells.append({"file": "o.xlsx", "table": sheet, "at": at, "raw": raw or str(stored), "field": field,
                              "person": person, "payment": payment, "ok": ok, "label": None})
    book.save(folder / "o.xlsx")
    cells += [{"file": "o.xlsx", "table": sheet, "at": "sheet name", "raw": sheet, "field": TEAM_CELL, "person": person,
               "payment": None, "ok": True, "label": None} for person in sheet_team]
    write(folder, {"people": [{"id": i, "fields": fields, "teams": teams} for i, (fields, teams) in enumerate(people, 1)],
                   "payments": list(payments), "cells": cells, "headers": {f"o.xlsx|{sheet}": ["1"]}, "cases": list(cases)})
    return check_pack(folder)


PETR, JAN = ("Petr Kos", NAME, 1, True), ("Jan Vrba", NAME, 2, True)
JANUARY = [{"id": 1, "person": 2, "paid_on": "2026-01-05", "amount": 50000}]


def paid(name, day=("5.1.2026", "payment.paid_on", 2, True, 1)):
    return [name, day, (500, "payment.amount", 2, True, 1)]


HONEST = {
    "attendance marks like the team": dict(sheet="A", people=[(KOS, ["A"]), (VRBA, ["A"])], sheet_team=[1, 2], rows=[
        ["Jméno", "1.9.", "8.9."], [PETR, "A", "N"], [JAN, "N", "A"]]),
    "row number like the team": dict(sheet="1", people=[(KOS, ["1"]), (VRBA, ["1"])], sheet_team=[1, 2], rows=[
        ["Č.", "Jméno"], [1, PETR], [2, JAN]]),
    "the trainer is a parent": dict(sheet="L", people=[(KOS, ["Muži"]), (VRBA, ["Žáci"])], rows=[
        ["Jméno", "Tým", "Trenér"], [PETR, ("Muži", TEAM_CELL, 1, True)], [JAN, ("Žáci", TEAM_CELL, 2, True), "Petr Kos"]]),
    "mistyped e-mail of a parent": dict(sheet="L", people=[({**KOS, "email": "petr@k.example"}, []), (VRBA, [])], rows=[
        ["Jméno", "E-mail", "E-mail rodiče"], [PETR, ("petr@k.example", MAIL, 1, True)],
        [JAN, None, ("petr@k.exmaple", MAIL, 1, False)]]),
    "payment with a surname only": dict(sheet="L", people=[(KOS, []), (VRBA, [])], payments=JANUARY, rows=[
        ["Kdo", "Datum", "Kč"], [PETR], paid(("Vrba", "member.last_name", 2, True, 1))]),
    "payment with a time of day": dict(sheet="L", people=[(KOS, []), (VRBA, [])], payments=JANUARY, rows=[
        ["Kdo", "Datum", "Kč"], [PETR], paid(("Jan Vrba", NAME, 2, True, 1), (
            datetime(2026, 1, 5, 14, 32), "payment.paid_on", 2, True, 1, "2026-01-05"))]),
    "hyphen lost": dict(sheet="L", people=[({"first_name": "Eva", "last_name": "Malá-Horká"}, [])], rows=[
        ["Jméno"], [("Eva Malá Horká", NAME, 1, False)]]),
    "surname conflict in whole names": dict(sheet="L", people=[({"first_name": "Eva", "last_name": "Malá"}, [])], rows=[
        ["Jméno"], [("Eva Malá", NAME, 1, True)], [("Eva Maláá", NAME, 1, False)]],
        cases=[{"id": "k", "kind": "conflict", "rows": ["o.xlsx|L|2", "o.xlsx|L|3"], "field": "last_name", "right": "Malá"}]),
}


@pytest.mark.parametrize("name", HONEST)
def test_check_pack_accepts_honest_oddity(tmp_path, name):
    assert one_sheet(tmp_path, **HONEST[name]) == []


def test_check_pack_split_name_without_its_first_name(tmp_path):
    """A surname alone names a payment, but not when the first name stands beside it."""
    row = paid(("Vrba", "member.last_name", 2, True, 1))
    problems = one_sheet(tmp_path, "L", [["Kdo", "Datum", "Kč"], [PETR], [*row, "Jan"]], [(KOS, []), (VRBA, [])],
                         payments=JANUARY)
    assert problems == ["payment 1: no row with name, date and amount"]
