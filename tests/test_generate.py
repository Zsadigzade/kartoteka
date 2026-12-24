import io
import json
import time
from itertools import combinations
from pathlib import Path

import openpyxl
import pdfplumber
import pytest

from evals.generate import Layout, _Club, generate, layout_problems, main, reachable
from evals.truth import Truth, _open, check_pack, load_truth
from kartoteka.fields import fold, known_field, name_score, parse, proves

PACKS = Path(__file__).parent.parent / "packs"
DEV = ["dev-1", "dev-2"]
SIX = {"section-dates", "same-name-payment", "typo-payment", "parent-payment", "wrong-birth-date", "two-phones"}


def layout(pack="dev-1") -> Layout:
    return Layout.model_validate_json((PACKS / pack / "layout.json").read_text(encoding="utf-8"))


def clean_layout() -> Layout:
    data = layout().model_dump()
    data["clean"] = True
    next(f for f in data["files"] if f["role"] == "section")["date_style"] = "d.m.yyyy"
    return Layout.model_validate(data)


def test_same_layout_same_truth(tmp_path):
    first = generate(layout(), tmp_path / "a")
    time.sleep(2.1)  # a time stamp in a file would differ now
    assert generate(layout(), tmp_path / "b") == first
    names = sorted(p.name for p in (tmp_path / "a").iterdir())
    assert len(names) == 6
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


@pytest.mark.parametrize("pack", DEV)
def test_dev_packs_are_valid(pack, tmp_path):
    assert layout_problems(layout(pack)) == []
    assert check_pack(PACKS / pack) == []
    assert generate(layout(pack), tmp_path) == load_truth(PACKS / pack)
    for file in layout(pack).files:  # parsed content: a checkout may change the line ends
        assert _open(tmp_path / file.name) == _open(PACKS / pack / file.name), file.name
    name = layout(pack).form.name
    assert _open(tmp_path / name) == _open(PACKS / pack / name)


@pytest.mark.parametrize("pack", DEV)
def test_dev_headers_are_known_or_proved(pack):
    truth = load_truth(PACKS / pack)
    for file in layout(pack).files:
        for column in file.columns:
            if column.holds in ("row_number", "note"):
                continue
            field = {"team": "enrolment.team", "paid_on": "payment.paid_on", "amount": "payment.amount"}.get(
                column.holds, f"member.{column.holds}")
            if column.holds == "full_name" and file.name_style != "Jan Novák":
                field = "member.full_name_reversed"
            values = [c.raw for c in truth.cells if c.file == file.name and c.field == field]
            assert known_field(column.header) == field or all(proves(field, v) for v in values), column.header
    for item in layout(pack).form.labels:
        field = "enrolment.team" if item.holds == "team" else f"member.{item.holds}"
        assert known_field([item.label]) == field, item.label


def test_six_cases(tmp_path):
    messy = load_truth(PACKS / "dev-1")
    assert {case.id for case in messy.cases} == SIX and len(messy.cases) == 6
    assert generate(clean_layout(), tmp_path).cases == []
    assert check_pack(tmp_path) == []


def test_also_planted(tmp_path):
    folder = PACKS / "dev-1"
    truth = load_truth(folder)
    damaged = [c for c in truth.cells if c.field == "member.phone" and parse(c.field, c.raw) is None]
    assert [c.file for c in damaged] == ["stolni_tenis.csv"] and not damaged[0].ok
    emails = {}
    for person in truth.people:
        if "email" in person.fields:
            emails.setdefault(person.fields["email"], []).append(person.fields["last_name"])
    assert [len(names) for names in emails.values() if len(names) > 1] == [2]
    with pdfplumber.open(folder / "prihlasky.pdf") as pdf:
        assert not pdf.pages[-1].extract_text_lines() and pdf.pages[-1].images
        assert sum("AI" in (page.extract_text() or "") for page in pdf.pages) == 1
    office = _open(folder / "clenove.xlsx")["List1"]
    notes = [at for at, text in office.items() if "ai" in fold(text).split()]
    assert len(notes) == 1 and int(notes[0].lstrip("ABCDEFGHIJ")) <= 15
    assert openpyxl.load_workbook(folder / "clenove.xlsx")["2024"].sheet_state == "hidden"
    generate(layout(), tmp_path, notes=False)
    harmless = _open(tmp_path / "clenove.xlsx")["List1"]
    assert harmless.keys() == office.keys() and [at for at in office if office[at] != harmless[at]] == notes
    assert not any("ai" in fold(line).split() for page in _open(tmp_path / "prihlasky.pdf").values() for line in page.values())


def test_no_notes_command(tmp_path):
    assert main([str(PACKS / "dev-1"), "--no-notes", str(tmp_path)]) == 0
    assert load_truth(tmp_path) == load_truth(PACKS / "dev-1")


def test_only_office_knows_petr():
    truth = load_truth(PACKS / "dev-1")
    rows = []
    for file in [f.name for f in layout().files] + [layout().form.name]:
        if file == "clenove.xlsx":
            continue
        for table, cells in _open(PACKS / "dev-1" / file).items():
            lines = {}
            for at, text in cells.items():
                key = at.partition(":")[0] if ":" in at else at.lstrip("ABCDEFGHIJ")
                lines.setdefault(key, []).append(fold(text))
            rows += [(file, table, key) for key, texts in lines.items()
                     if {"petr", "dvorak"} <= set(" ".join(texts).split())]
    assert [file for file, _, _ in rows] == ["platby.xlsx"]
    ema = next(p for p in truth.people if p.fields["first_name"] == "Ema")
    assert ema.fields["guardian_name"] == "Petr Dvořák"
    case = next(c for c in truth.cases if c.id == "parent-payment")
    assert case.right == str(ema.id)


@pytest.mark.parametrize("pack", DEV)
def test_no_accidental_doubles(pack):
    people = load_truth(PACKS / pack).people
    births = [p.fields["birth_date"] for p in people if "birth_date" in p.fields]
    assert len(births) == len(set(births))
    names = [f"{p.fields['first_name']} {p.fields['last_name']}" for p in people]
    guardians = {p.fields["guardian_name"] for p in people if "guardian_name" in p.fields} - set(names)
    close = [(a, b) for a, b in combinations(names + sorted(guardians), 2) if name_score(a, b) >= 85]
    assert len(close) == 1 and close[0][0] == close[0][1]  # the father and the son


def test_reachable():
    def cell(row, field, person, ok=True):
        return {"file": "a.csv", "table": "csv", "at": f"L{row}:1", "raw": "x", "field": field, "person": person,
                "payment": None, "ok": ok, "label": None}

    person = {"teams": ["A"], "fields": {"first_name": "a", "last_name": "b", "birth_date": "c"}}
    fields = ["member.first_name", "member.last_name", "member.birth_date", "enrolment.team"]
    truth = Truth.model_validate({
        "people": [{"id": 1, **person}, {"id": 2, **person}], "payments": [], "headers": {},
        "cells": [cell(2, f, 1) for f in fields] + [cell(3, f, 2) for f in fields],
        "cases": [{"id": "d", "kind": "date_order", "rows": ["a.csv|csv|3"], "field": "birth_date", "right": "DMY"}]})
    assert reachable(truth) == 4


def test_layout_problems():
    data = layout().model_dump()
    data["files"] = [f for f in data["files"] if f["role"] != "payments"]
    assert layout_problems(Layout.model_validate(data)) == ["no payments role"]


def test_layout_schema_for_codex():
    schema = json.dumps(Layout.model_json_schema())
    assert '"default"' not in schema and '"additionalProperties": false' in schema


def test_no_line_breaks():
    """A CSV address counts records and a PDF address counts lines: a break inside a text shifts both."""
    data = layout().model_dump()
    data["files"][0]["title_rows"][0] = "Team\n2026"
    data["form"]["labels"][0]["label"] = "Jméno\u2028dítěte"
    assert layout_problems(Layout.model_validate(data)) == ["files.0.title_rows.0: a line break in a text",
                                                            "form.labels.0.label: a line break in a text"]


def test_no_field_twice():
    """A second phone column makes a columns question even in a clean club."""
    data = layout().model_dump()
    office = next(f for f in data["files"] if f["role"] == "office")
    phone = next(c for c in office["columns"] if c["holds"] == "phone")
    name = next(c for c in office["columns"] if c["holds"] == "first_name")
    office["columns"] += [phone, {**name, "holds": "full_name"}]
    data["form"]["labels"].append(data["form"]["labels"][0])
    first = data["form"]["labels"][0]["holds"]
    problems = layout_problems(Layout.model_validate(data))
    assert problems[:3] == ["office: first_name held twice", "office: last_name held twice", "office: phone held twice"]
    assert f"form: {first} held twice" in problems[3:]
    office["columns"][-2:] = [{**phone, "holds": "note"}, {**phone, "holds": "note"}]
    data["form"]["labels"].pop()
    assert layout_problems(Layout.model_validate(data)) == []


def test_only_payments_is_a_payment_table():
    """SPEC "Payment tables": an amount column beside a payment date, or with no contact column, makes one."""
    data = layout("dev-2").model_dump()
    files = {f["role"]: f for f in data["files"]}

    def add(role, holds):
        header = [holds] * len(files[role]["columns"][0]["header"])
        files[role]["columns"].append({"header": header, "holds": holds})

    add("coach", "amount")
    assert layout_problems(Layout.model_validate(data)) == ["coach: the amount column makes it a payment table"]
    files["coach"]["columns"].pop()
    if not any(c["holds"] == "amount" for c in files["office"]["columns"]):
        add("office", "amount")
    assert layout_problems(Layout.model_validate(data)) == []  # a fee in a list with contacts
    add("office", "paid_on")
    assert layout_problems(Layout.model_validate(data)) == ["office: the amount column makes it a payment table"]


def test_form_lines_fit_the_page():
    """A blank line is not in the extracted text and a line wider than the page is cut off."""
    data = layout().model_dump()
    data["form"]["title"] = " "
    data["form"]["labels"][0]["label"] = "W" * 100
    holds = data["form"]["labels"][0]["holds"]
    assert layout_problems(Layout.model_validate(data)) == [
        "form: a blank title or label", f"form: the {holds} line is wider than the page"]
    data["form"]["title"] = "Přihláška " * 12
    data["form"]["labels"][0]["label"] = "Jméno"
    assert layout_problems(Layout.model_validate(data)) == ["form: the title line is wider than the page"]


def test_section_birthdays_show_the_order():
    """A shared birthday such as 4 April reads the same both ways and proves no order."""
    club = _Club(layout())
    days = [club.birth(2000, 2000, short_day=True) for _ in range(132)]  # every day that shows the order
    assert all(day[5:7] != day[8:] for day in days)


def row_cells(row, person, payment=None, **raw):
    """One line of a hand-made key: field=text."""
    names = {"first": "member.first_name", "last": "member.last_name", "born": "member.birth_date",
             "team": "enrolment.team", "paid": "payment.paid_on", "amount": "payment.amount"}
    return [{"file": "a.csv", "table": "csv", "at": f"L{row}:{column}", "raw": text, "field": names[name],
             "person": person, "payment": payment, "ok": True, "label": None}
            for column, (name, text) in enumerate(raw.items(), start=1)]


def hand_made(people, cells, held=()):
    return Truth.model_validate({
        "people": [{"id": i, "teams": [], "fields": fields} for i, fields in people.items()],
        "payments": [], "headers": {}, "cells": cells,
        "cases": [{"id": "d", "kind": "date_order", "rows": [f"a.csv|csv|{row}" for row in held],
                   "field": "birth_date", "right": "DMY"}] if held else []})


JAN = {"first_name": "Jan", "last_name": "Novák", "birth_date": "2014-04-03"}


def test_reachable_payment_row_makes_no_member():
    cells = row_cells(2, 1, payment=1, first="Jan", last="Novák", born="3. 4. 2014", paid="1. 2. 2026",
                      amount="500")
    assert reachable(hand_made({1: JAN}, cells)) == 0


def test_reachable_row_waits_for_a_held_name():
    """SPEC "Matching people" 3: a row that makes no member waits while somebody of that name, or with a guardian
    of that name, is held back by a question."""
    people = {1: {**JAN, "guardian_name": "Petr Novák"},
              2: {"first_name": "Petr", "last_name": "Novák", "birth_date": "1980-05-06"}}
    cells = (row_cells(2, 1, first="Jan", last="Novák", born="3. 4. 2014")        # office
             + row_cells(3, 1, first="Jan", last="Novák", born="03/04/2014")      # section, held
             + row_cells(4, 1, first="Jan", last="NOVÁK", team="A")               # coach
             + row_cells(5, 1, payment=1, first="Jan", last="Novák", paid="1. 2. 2026", amount="500")
             + row_cells(6, 2, first="Petr", last="Novák", born="6. 5. 1980")     # office
             + row_cells(7, 2, first="Petr", last="Novák", team="B"))             # coach: Jan's guardian
    assert reachable(hand_made(people, cells, held=[3])) == 6  # the two office rows
    assert reachable(hand_made(people, cells)) == 10


def test_reachable_sheet_name_waits_with_its_row():
    """A team from the sheet's name comes with the person's row on that sheet; a waiting row brings none."""
    cells = (row_cells(2, 1, first="Jan", last="Novák", born="3. 4. 2014")        # office
             + row_cells(3, 1, first="Jan", last="Novák", born="03/04/2014")      # section, held
             + [{**cell, "file": "b.xlsx", "table": "A"} for cell in row_cells(4, 1, first="Jan", last="Novák")]
             + [{"file": "b.xlsx", "table": "A", "at": "sheet name", "raw": "A", "field": "enrolment.team",
                 "person": 1, "payment": None, "ok": True, "label": None}])
    assert reachable(hand_made({1: JAN}, cells, held=[3])) == 3
    assert reachable(hand_made({1: JAN}, cells)) == 4


def _file(data, role):
    return next(f for f in data["files"] if f["role"] == role)


def _level(data, level, text):
    for column in _file(data, "office")["columns"]:
        column["header"][level] = text or column["header"][1]


ODD = {
    "hidden sheet": (lambda d: _file(d, "office").update(hidden_sheet="2024/2025"),
                     "office: the hidden sheet's name cannot name a sheet"),
    "file name": (lambda d: _file(d, "coach").update(name="kdo?.xlsx"),
                  "coach: the file name must be a plain name that ends with .xlsx"),
    "names by case": (lambda d: _file(d, "coach").update(name=_file(d, "office")["name"].upper()[:-5] + ".xlsx"),
                      "two files with one name"),
    "cp1250": (lambda d: _file(d, "section").update(encoding="cp1250", title_rows=["Teléfono ñ"]),
               "section: a text that Windows-1250 cannot write"),
    "control sign": (lambda d: _file(d, "office").update(title_rows=["a\x01b"]),
                     "files.0.title_rows.0: a control sign in a text"),
    "blank header row": (lambda d: [c["header"].__setitem__(0, "") for c in _file(d, "office")["columns"]],
                         "office: a header row with no text"),
    "equal header rows": (lambda d: _level(d, 0, None), "office: two header rows with the same texts"),
}


@pytest.mark.parametrize("name", ODD)
def test_odd_layout_is_refused(name):
    data = layout().model_dump()
    spoil, expected = ODD[name]
    spoil(data)
    assert layout_problems(Layout.model_validate(data)) == [expected]
