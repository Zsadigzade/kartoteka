import io
import zipfile
from datetime import date, datetime

import openpyxl
import pdfplumber
from openpyxl.worksheet.formula import ArrayFormula
import pytest
from fpdf import FPDF
from PIL import Image

from evals.truth import _open
from kartoteka import read as reader
from kartoteka.build import build
from kartoteka.models import ColumnPlan, Import, TablePlan
from kartoteka.read import Refused, page_png, read


def xlsx(**sheets) -> bytes:
    """sheet name -> {address: value}"""
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, cells in sheets.items():
        sheet = book.create_sheet(name)
        for at, value in cells.items():
            sheet[at] = value
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def texts(table):
    return {cell.at: cell.text for row in table.rows for cell in row if cell.text}


def test_addresses():
    tables, not_read = read("a.xlsx", xlsx(S={"C7": date(2014, 4, 3), "D7": 1250.0, "B7": datetime(2020, 1, 2, 9, 30)}))
    assert [(t.name, t.kind) for t in tables] == [("S", "grid")]
    assert [c.at for c in tables[0].rows[0]] == ["A7", "B7", "C7", "D7"]
    assert texts(tables[0]) == {"B7": "2020-01-02 09:30:00", "C7": "2014-04-03", "D7": "1250"}
    assert not_read == []


def test_blank_rows_not_counted():
    tables, _ = read("a.xlsx", xlsx(S={"A1": "a", "B2": "b", "A3": "  ", "A5": "c"}))
    assert [row[0].at for row in tables[0].rows] == ["A1", "A2", "A5"]
    assert all(len(row) == 2 for row in tables[0].rows)
    assert tables[0].rows[1][0].text == ""


def test_formula_without_value():
    tables, not_read = read("a.xlsx", xlsx(S={"A1": 1, "A2": "=SUM(A1:A1)"}))
    assert texts(tables[0]) == {"A1": "1", "A2": "=SUM(A1:A1)"}
    assert [(n.table, n.at, n.reason) for n in not_read] == [("S", "A2", "formula without a stored value")]


def test_hidden_and_empty_sheets_listed():
    book = openpyxl.load_workbook(io.BytesIO(xlsx(Seen={"A1": "a"}, Old={"A1": "b"}, Blank={})))
    book["Old"].sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    tables, not_read = read("a.XLSX", out.getvalue())
    assert [t.name for t in tables] == ["Seen"]
    assert [(n.table, n.reason) for n in not_read] == [("Old", "hidden sheet"), ("Blank", "empty sheet")]


def test_cp1250():
    tables, _ = read("a.csv", "Jméno;Částka\nNováková;1 250,00\n".encode("cp1250"))
    assert tables[0].name == "csv"
    assert texts(tables[0]) == {"L1:1": "Jméno", "L1:2": "Částka", "L2:1": "Nováková", "L2:2": "1 250,00"}
    bom, _ = read("a.csv", "Jméno,Tým\nJan,A\n".encode("utf-8-sig"))
    assert texts(bom[0])["L1:1"] == "Jméno"


def test_quoted_cell():
    tables, _ = read("a.csv", b'a;b;c\n"x;y\nz";2;3\n\n4;5\n')
    assert [[c.at for c in row] for row in tables[0].rows] == [
        ["L1:1", "L1:2", "L1:3"], ["L2:1", "L2:2", "L2:3"], ["L5:1", "L5:2", "L5:3"]]
    assert tables[0].rows[1][0].text == "x;y\nz"
    assert tables[0].rows[2][2].text == ""


def test_crlf_reads_like_lf():
    lf = b'a;b\n"x\ny";2\n3;4\n'
    expected = read("a.csv", lf)
    assert expected[0][0].rows[1][0].text == "x\ny"
    assert read("a.csv", lf.replace(b"\n", b"\r\n")) == expected
    assert read("a.csv", lf.replace(b"\n", b"\r")) == expected


def pdf() -> bytes:
    doc = FPDF()
    doc.set_font("helvetica", size=12)
    doc.add_page()
    doc.text(20, 20, "Name: Jan Novak")
    doc.text(20, 40, "Phone: 777 123 456")
    doc.add_page()
    doc.rect(10, 10, 50, 50)
    return bytes(doc.output())


def test_pdf_lines():
    tables, not_read = read("a.pdf", pdf())
    assert [(t.name, t.kind) for t in tables] == [("page 1", "form")]
    cell = tables[0].rows[1][0]
    assert (cell.at, cell.text, cell.page) == ("p1:L2", "Phone: 777 123 456", 1)
    left, top, right, bottom = cell.box
    assert 0 < left < right < 1 and 0 < top < bottom < 1
    assert [(n.table, n.at, n.reason) for n in not_read] == [("page 2", "p2", "no text")]
    assert page_png(pdf(), 1).startswith(b"\x89PNG")
    for page in (0, 3):
        with pytest.raises(Refused):
            page_png(pdf(), page)


def test_limits():
    def sheets(second: int) -> bytes:
        return xlsx(A={f"A{i}": "x" for i in range(1, 2501)}, B={f"A{i}": "x" for i in range(1, second + 1)})

    tables, _ = read("a.xlsx", sheets(2500))
    assert sum(len(t.rows) for t in tables) == 5000
    broken_zip = io.BytesIO()
    with zipfile.ZipFile(broken_zip, "w") as z:
        z.writestr("x.txt", "x")
    for name, data in [("a.xlsx", sheets(2501)), ("a.csv", (b"y" * 99_999 + b"\n") * 105), ("a.txt", b"a"),
                       ("a.xlsx", b"not a zip"), ("a.xlsx", broken_zip.getvalue()), ("a.pdf", b"not a pdf"),
                       ("a.csv", b'a;"open\n'), ("a.xlsx", xlsx(S={"A1": "x", "XFD5000": "y"} | {f"A{i}": "x" for i in range(2, 100)}))]:
        with pytest.raises(Refused):
            read(name, data)


def test_delimiter_tie():
    """"Novakova, Jana" gives the comma as many rows of one width as the tab: the wider layout wins."""
    header = "Jmeno, cele\tDatum\tTelefon\n"
    data = header + "Novakova, Jana\t3. 4. 2014\t777\nMaly, Jan\t5. 6. 2012\t778\n"
    tables, _ = read("a.csv", data.encode())
    assert [c.text for c in tables[0].rows[1]] == ["Novakova, Jana", "3. 4. 2014", "777"]
    with pytest.raises(Refused, match="a.csv: cannot tell which sign separates the columns"):
        read("a.csv", b"a;b,c\nd;e,f\n")
    assert [c.text for c in read("a.csv", b"name\nJan\n")[0][0].rows[1]] == ["Jan"]


@pytest.mark.parametrize("sign", ["\t", ";"])
def test_commas_in_title_rows(sign):
    """Titles and "Last, First" give the comma more rows of one width than the real sign has."""
    header = sign.join(["Jméno a příjmení", "Nar.", "Telefon", "Tým"])
    rows = [sign.join([f"Nováková, {name}", "3. 4. 2014", "777", "Žáci"]) for name in ("Jana", "Eva", "Ema", "Iva", "Ola")]
    data = "\n".join(["SK Vrba, z. s.", "Oddíl, sezona 2026", header, *rows]) + "\n"
    tables, _ = read("a.csv", data.encode())
    assert [c.text for c in tables[0].rows[-1]] == ["Nováková, Ola", "3. 4. 2014", "777", "Žáci"]


OWN_COMMAS = [["Jméno", "Adresa", "Poplatek"], ["Jan Novák", "Dlouhá 5, Praha", "500,00"],
              ["Eva Malá", "Krátká 1, Brno", "500,00"], ["Ota Kos", "Nová 2, Praha", "600,00"]]


@pytest.mark.parametrize("sign", ["\t", ";"])
@pytest.mark.parametrize("titles", [["Oddíl A, sezona 2026, stav k 1. 9."],
                                    ["SK Vrba, z. s., Praha", "Oddíl A, sezona 2026, stav k 1. 9."]], ids=["one", "two"])
def test_commas_in_titles_and_every_row(tmp_path, sign, titles):
    """An address and a decimal comma: the comma splits every data row evenly, but not the header."""
    text = "\n".join([*titles, *map(sign.join, OWN_COMMAS)]) + "\n"
    tables, _ = read("a.csv", text.encode())
    assert [c.text for c in tables[0].rows[-1]] == OWN_COMMAS[-1]
    (tmp_path / "a.csv").write_text(text, encoding="utf-8", newline="\n")
    assert list(_open(tmp_path / "a.csv")["csv"].values()) == [*titles, *sum(OWN_COMMAS, [])]


def test_comma_file_with_semicolons_in_cells():
    data = "SK Vrba\nJméno,Tým,Pozn.\nJan,A;B;C,x\nEva,A;B;C,y\nOta,A;B;C,z\n".encode()
    assert [c.text for c in read("a.csv", data)[0][0].rows[-1]] == ["Ota", "A;B;C", "z"]


def stored_formula(rows, stored: dict[str, str]) -> bytes:
    """A workbook whose formula cells hold a stored value, as Excel saves them; openpyxl writes none."""
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    saved, out = io.BytesIO(), io.BytesIO()
    book.save(saved)
    with zipfile.ZipFile(saved) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            for formula, value in stored.items():
                data = data.replace(f"<f>{formula}</f><v />".encode(), f"<f>{formula}</f><v>{value}</v>".encode())
            target.writestr(name, data)
    return out.getvalue()


def test_a_stored_formula_value_that_is_used_is_listed():
    data = stored_formula([["Jméno a příjmení", "Datum platby", "Částka"], ["Jan Novák", "1.2.2026", "=400*2"],
                           ["Jan Novák", "1.3.2026", 800], ["Celkem", None, "=C2+C3"]],
                          {"400*2": "800", "C2+C3": "1600"})
    tables, not_read = read("p.xlsx", data)
    assert [c.text for c in tables[0].rows[1]][2] == "800" and not_read == []
    plan = TablePlan(header_rows=[0], team_from_name=False, columns=[
        ColumnPlan(column=i, field=f)
        for i, f in enumerate(["member.full_name", "payment.paid_on", "payment.amount"])])
    club = TablePlan(header_rows=[0], team_from_name=False, columns=[
        ColumnPlan(column=0, field="member.full_name"), ColumnPlan(column=1, field="member.birth_date")])
    members = read("a.csv", "Jméno a příjmení;Datum narození\nJan Novák;3.4.2014\n".encode())[0]
    imports = [Import(sha=sha, file_name=name, tables=found, plans=[p], not_read=[], replayed=True)
               for sha, name, found, p in (("a", "a.csv", members, club), ("p", "p.xlsx", tables, plan))]
    clean = build(imports, {})
    assert [p.fields["amount"].value for p in clean.payments] == [80000, 80000]
    [problem] = clean.problems  # the total is not exported, so it is not listed
    assert "formula" in problem.reason and [(c.at, c.raw) for c in problem.cells] == [("C2", "800")]


def test_every_cell_of_an_array_formula_is_marked():
    book = openpyxl.Workbook()
    book.active.append(["Částka"])
    book.active["A2"] = ArrayFormula("A2:A3", "=C1:C2")
    book.active["A3"] = 800
    out = io.BytesIO()
    book.save(out)
    saved, again = io.BytesIO(out.getvalue()), io.BytesIO()
    with zipfile.ZipFile(saved) as source, zipfile.ZipFile(again, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name).replace(b"C1:C2</f><v />", b"C1:C2</f><v>800</v>"))
    [table] = read("p.xlsx", again.getvalue())[0]
    assert [row[0].formula for row in table.rows] == [False, True, True]


def xlsx_of(change) -> bytes:
    book = openpyxl.Workbook()
    book.active.append(["Jan"])
    change(book.active)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def refused_before_the_work(monkeypatch, name, data, reason):
    def worked(*args, **kwargs):
        raise AssertionError("the work had started")

    monkeypatch.setattr(openpyxl, "load_workbook", worked)
    monkeypatch.setattr(pdfplumber.page.Page, "extract_text_lines", worked)
    with pytest.raises(Refused, match=reason):
        read(name, data)


def test_a_small_workbook_that_unpacks_into_millions_of_cells(monkeypatch):
    # openpyxl makes a cell for every place of a merged range while it loads
    data = xlsx_of(lambda sheet: sheet.merged_cells.add("A2:XFD9999"))
    assert len(data) < 20_000
    refused_before_the_work(monkeypatch, "a.xlsx", data, "cells")


def test_a_workbook_too_large_when_unpacked(monkeypatch):
    monkeypatch.setattr(reader, "MAX_UNPACKED", 1000)
    refused_before_the_work(monkeypatch, "a.xlsx", xlsx_of(lambda sheet: None), "unpacked")


@pytest.mark.parametrize("pages, size, reason", [(301, "A4", "pages"), (1, (3000, 200), "too large")])
def test_pdf_limits_on_pages(monkeypatch, pages, size, reason):
    pdf = FPDF(unit="pt", format=size)
    for _ in range(pages):
        pdf.add_page()
    refused_before_the_work(monkeypatch, "a.pdf", bytes(pdf.output()), reason)


def test_pdf_limit_on_a_picture(monkeypatch):
    pdf = FPDF()
    pdf.add_page()
    pdf.image(Image.new("1", (400, 300)), x=10, y=10, w=20)
    monkeypatch.setattr(reader, "MAX_PIXELS", 100_000)
    refused_before_the_work(monkeypatch, "a.pdf", bytes(pdf.output()), "picture")


def test_a_cell_formatted_as_another_currency_is_marked():
    book = openpyxl.Workbook()
    formats = ['#,##0.00 [$€-1]', '[$EUR] #,##0', '"$"#,##0', '#,##0 "zł"', '[$£-809]#,##0.00', '#,##0 \\€',
               '#,##0 "Kč"', '#,##0 [$Kč-405]', '[$-405]#,##0', '_-* #,##0.00\\ "Kč"_-', '#,##0 _€', 'General', '0.00',
               '[Red]#,##0']
    for n, number_format in enumerate(formats, 1):
        cell = book.active.cell(n, 1, 800)
        cell.number_format = number_format
    out = io.BytesIO()
    book.save(out)
    [table], _ = read("a.xlsx", out.getvalue())
    assert [row[0].foreign for row in table.rows] == [True] * 6 + [False] * 8
    assert [row[0].text for row in table.rows] == ["800"] * len(formats)  # what the model reads does not change


def test_one_budget_for_the_whole_workbook_counted_as_the_grids_would_be():
    # 3 sheets of 101 cells each: every one is small, the three padded grids together are not
    sheets = {name: {f"A{i}": "x" for i in range(1, 101)} | {"ALL1": "y"} for name in "ABC"}  # ALL: column 1000
    with pytest.raises(Refused, match="too many cells"):
        read("a.xlsx", xlsx(**sheets))
    tables, _ = read("a.xlsx", xlsx(A=sheets["A"]))
    assert len(tables[0].rows) * len(tables[0].rows[0]) == 100_000


def test_a_small_file_with_one_long_text_in_every_cell_is_refused():
    with pytest.raises(Refused, match="too much text"):
        read("a.xlsx", xlsx(A={f"A{i}": "x" * 32_000 for i in range(1, 400)}))


def test_a_csv_with_too_many_cells_is_refused_while_it_is_read():
    with pytest.raises(Refused, match="too many cells"):
        read("a.csv", b"a;b;c;d;e;f;g;h;i;j\n" * 30_000)


def test_the_ranges_of_array_formulas_are_counted():
    book = openpyxl.Workbook()
    book.active["A1"] = "x"
    book.active["B1"] = ArrayFormula("B1:XFD1048576", "=1")
    out = io.BytesIO()
    book.save(out)
    with pytest.raises(Refused, match="too many cells"):
        read("a.xlsx", out.getvalue())
