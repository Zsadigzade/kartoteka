import json
from datetime import date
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
    truth = {"people": [{"id": i, "fields": {}, "teams": []} for i in (1, 2)], "payments": [], "cells": cells,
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
    assert check_pack(tmp_path) == ["clenove.csv|csv|L3:1"]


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

    truth = {"people": [{"id": 1, "fields": {}, "teams": ["Žáci"]}],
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
