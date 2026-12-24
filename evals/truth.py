"""A test club's right answers and their cells. Opens the pack's files itself, never through kartoteka.read.

check_pack prints addresses and ids only: nobody may see the values of a held-out pack.
"""

import csv
import io
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, time, timedelta
from functools import cache
from math import prod
from pathlib import Path
from typing import get_args

import openpyxl
import pdfplumber
from pydantic import ValidationError

from kartoteka.fields import fold, read_date
from kartoteka.models import (ColumnPlan, Field, FormAnswer, FormItem, Kind, Strict, Table, TablePlan, row_of)


class Person(Strict):
    id: int
    fields: dict[str, str]  # short names, right values
    teams: list[str]


class Payment(Strict):
    id: int
    person: int  # the member it is for
    paid_on: str
    amount: int


class TruthCell(Strict):
    file: str
    table: str
    at: str
    raw: str
    field: Field
    person: int
    payment: int | None
    ok: bool
    label: str | None


class Case(Strict):
    id: str
    kind: Kind
    rows: list[str]  # "file|table|row"
    field: str | None
    right: str


class Truth(Strict):
    people: list[Person]
    payments: list[Payment]
    cells: list[TruthCell]
    headers: dict[str, list[str]]  # "file|table" -> rows
    cases: list[Case]


def load_truth(folder) -> Truth:
    return Truth.model_validate_json((Path(folder) / "truth.json").read_text(encoding="utf-8"))


def _stored(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == time():
        value = value.date()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def _open(path: Path) -> dict[str, dict[str, str]]:
    """table -> address -> stored text, non-blank only."""
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        book = openpyxl.load_workbook(path, data_only=True)
        return {sheet.title: {cell.coordinate: _stored(cell.value) for row in sheet.iter_rows() for cell in row
                              if _stored(cell.value).strip()} for sheet in book.worksheets}
    if suffix == ".pdf":
        with pdfplumber.open(path) as pdf:
            # a line that leaves the page keeps its address but holds nothing anyone can read
            return {f"page {n}": {f"p{n}:L{i}": line["text"] if -1 <= line["x0"] and line["x1"] <= page.width + 1 else ""
                                  for i, line in enumerate(page.extract_text_lines(), start=1)}
                    for n, page in enumerate(pdf.pages, start=1)}
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1250")
    # A Windows checkout gives CRLF: the cells and line numbers must not depend on it.
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    def records(delimiter):
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        start = 1
        for row in reader:
            yield start, row
            start = reader.line_num + 1

    def evenness(delimiter):  # (most rows of one equal width above 1, that width): on a tie the wider wins
        widths = Counter(len(row) for _, row in records(delimiter) if len(row) > 1)
        return max(((rows, width) for width, rows in widths.items()), default=(0, 0))

    layouts = {delimiter: evenness(delimiter) for delimiter in ";,\t"}
    delimiter = max(layouts, key=layouts.get)
    if delimiter == ",":  # commas in titles and names make many narrow rows: a wider table of more cells wins
        rows, width = layouts[","]
        delimiter = max((d for d in ";\t" if layouts[d][1] > width and prod(layouts[d]) > rows * width),
                        key=layouts.get, default=",")

    def heads(d):  # d splits at least half of the lines alike, and the comma breaks the first of them, the header
        lines = [(line, len(row)) for line, row in records(d) if any(map(str.strip, row))]
        head = next((line for line, width in lines if width == layouts[d][1]), None)
        return (layouts[d][1] > 2 and layouts[d][0] * 2 >= len(lines)
                and dict((line, len(row)) for line, row in records(",")).get(head) != layouts[","][1])

    # an address or a decimal comma in every row makes the comma as even as the real sign
    if layouts[","][0] and (real := [d for d in ";\t" if heads(d)]):
        delimiter = max(real, key=layouts.get)
    elif layouts[delimiter] > (0, 0) and list(layouts.values()).count(layouts[delimiter]) > 1:
        raise ValueError("cannot tell which sign separates the columns")
    return {"csv": {f"L{line}:{column}": value for line, row in records(delimiter)
                    for column, value in enumerate(row, start=1) if value.strip()}}


def _on_line(raw: str, line: str, label: str | None) -> bool:
    """The whole value stands on the form line, not a piece of a longer word or number."""
    if label and line.casefold().startswith(label.casefold()):
        line = line[len(label):]
    for found in re.finditer(f"(?={re.escape(raw)})", line):
        before, after = line[:found.start()], line[found.start() + len(raw):]
        word = (before[-1:].isalnum() and raw[:1].isalnum()) or (after[:1].isalnum() and raw[-1:].isalnum())
        number = (raw[:1].isdigit() and before.rstrip(" .")[-1:].isdigit()
                  or raw.rstrip(" .")[-1:].isdigit() and after.lstrip(" .")[:1].isdigit())
        if not word and not number:
            return True
    return False


def _words(text: str) -> Counter:
    return Counter(re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold()))


def _national(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    digits = digits[2:] if digits.startswith("00") else digits
    return digits[3:] if len(digits) == 12 and digits.startswith("420") else digits


def _hellers(text: str) -> int | None:
    text = re.sub(r"kč|czk|,-|\.-|\s|'", "", text.casefold())
    found = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?", text)
    return int(re.sub(r"\D", "", found[1])) * 100 + int((found[2] or "0").ljust(2, "0")) if found else None


def _writes(field: str, raw: str, value, clean: bool) -> bool:
    """Does `raw` write `value` (hellers for an amount)? clean=False: in any usual way, what ok=true needs.
    clean=True: as nothing but that value, what ok=false must not be."""
    short = field.partition(".")[2]
    if short.endswith(("first_name", "last_name", "guardian_name")) or short.startswith("full_name"):
        if clean:
            return _words(raw) == _words(value) and raw.count("-") == value.count("-")
        return Counter(fold(value).split()) <= Counter(fold(raw).split())
    if short.endswith("phone"):
        number = _national(value)
        if clean:
            return bool(re.fullmatch(r"[+\d\s\-./()]+", raw)) and _national(raw) == number
        gap = r"[\s\-./()]*"
        return bool(number and re.search(rf"(?<!\d)(?:(?:\+|00)?{gap}420{gap})?{gap.join(number)}(?!\d)", raw))
    if short == "email":
        if clean:
            return raw.casefold() == value.casefold()
        return bool(re.search(rf"(?<![\w.+-]){re.escape(value.casefold())}(?![\w-]|\.\w)", raw.casefold()))
    if short in ("birth_date", "paid_on"):
        readings = set(read_date(raw, field).values())
        if clean:
            return readings == {value}
        if readings:
            return value in readings
        # a writing read_date does not know: "3. dubna 2014", "3.4.14", a date stored as an Excel number
        try:
            day = date.fromisoformat(value)
        except ValueError:
            return False
        if re.fullmatch(r"\d{5}", raw) and date(1899, 12, 30) + timedelta(int(raw)) == day:
            return True
        parts = re.findall(r"\d+", raw)
        parts += [p[a:b] for p in parts if len(p) == 8 for a, b in ((0, 4), (4, 6), (6, 8), (0, 2), (2, 4), (4, 8))]
        years = (str(day.year), f"{day.year % 100:02}")
        return any(int(p) == day.day for p in parts) and any(p in years for p in parts)
    hellers = _hellers(raw)
    if clean or hellers is not None:
        return hellers == value
    return str(value // 100) in re.sub(r"[\s.,']", "", raw)


def _value(field: str, person: Person | None, payment: Payment | None):
    """The key's right value for a cell of this field; "" or None if it names none. Teams are not values."""
    table, _, short = field.partition(".")
    if table == "payment":
        return getattr(payment, short) if payment else None
    if person is None:
        return None
    if short.startswith("full_name"):
        return " ".join(filter(None, [person.fields.get("first_name"), person.fields.get("last_name")]))
    return person.fields.get(short, "")


def _ok_fault(cell: TruthCell, person: Person | None, payment: Payment | None) -> bool:
    if cell.field == "enrolment.team":
        if person is None:
            return False
        return not person.teams if cell.ok else fold(cell.raw) in {fold(team) for team in person.teams}
    value = _value(cell.field, person, payment)
    if value is None:
        return False
    if cell.ok:
        return value == "" or not _writes(cell.field, cell.raw, value, clean=False)
    # a payer's own data in a payment row may well equal the member's (a father and son of one name)
    if cell.payment is not None and cell.field.startswith("member."):
        return False
    return value != "" and _writes(cell.field, cell.raw, value, clean=True)


def _answers(case: Case, cells: list[TruthCell], people: dict, payments: dict) -> bool:
    """Is the case's right answer one of the answers its own rows allow?"""
    right = case.right

    def value(c, field):
        return _value(field, people.get(c.person), payments.get(c.payment))

    if case.kind == "person":
        ids = {c.person for c in cells}
        return len(ids) > 1 if right == "two" else right in {str(i) for i in ids & people.keys()}
    if case.kind == "date_order":
        if right not in ("DMY", "MDY"):
            return False
        unclear = []  # per ok slash date that both orders read differently: does `right` give the key's date?
        for c in cells:
            readings = read_date(c.raw, c.field) if c.ok and c.field.endswith(("birth_date", "paid_on")) else {}
            if len(set(readings.values())) == 2:
                unclear.append(readings[right] == value(c, c.field))
        return not unclear or any(unclear)
    if case.kind == "rows":
        return right in ("data", "not_data") and bool(cells) == (right == "data")
    if case.kind == "columns":
        fields = [f for f in get_args(Field) if right in (f, f.partition(".")[2])]
        return right == "nothing" or bool(fields) and (not cells or any(c.field in fields for c in cells))
    whole = case.field in ("first_name", "last_name")  # a whole name holds both
    held = [c.model_copy(update={"field": f"member.{case.field}"}) if whole and c.field.startswith("member.full_name") else c
            for c in cells]
    held = [c for c in held if c.field.partition(".")[2] == case.field]
    if case.field == "team":
        return any(fold(right) == fold(team) for c in held if c.person in people for team in people[c.person].teams)
    stored = [(c, value(c, c.field)) for c in held]
    return (any(v not in (None, "") and (right == str(v) or _writes(c.field, right, v, clean=False)) for c, v in stored)
            and any(v not in (None, "") and _writes(c.field, c.raw, v, clean=False) for c, v in stored))


def _member_row(texts: list[str], people: list[Person], form: bool) -> bool:
    """A row (on a form: a page) with a member's whole name and member data elsewhere in it: an e-mail, a phone,
    a birth year, or a date beside another number. A note about a member ("12 gólů", a signed date) is none.
    A guardian's name counts too where a date stands beside another number: a payment by a parent."""
    folded = [fold(t) for t in texts]
    numbers = {i for i, t in enumerate(texts) if re.search(r"\d", t)}
    data = {i for i, t in enumerate(texts)
            if "@" in t or re.search(r"\b(19[3-9]\d|20[01]\d|202[0-2])\b", t) or len(re.sub(r"\D", "", t)) >= 9}
    dates = {i for i, t in enumerate(texts) if read_date(t, "payment.paid_on")}
    paid = any(numbers - {i} for i in dates)
    for person in people:
        first, last, guardian = (fold(person.fields.get(k, "")) for k in ("first_name", "last_name", "guardian_name"))
        names = [f"{first} {last}", f"{last} {first}"] if first and last else []
        if paid and guardian:
            names += [guardian, " ".join(guardian.split()[::-1])]
        if form:
            def lines(words):
                return {i for i, text in enumerate(folded) if f" {words} " in f" {text} "}

            held = {i for name in names for i in lines(name)}
            if first and last and lines(first) and lines(last):
                held |= lines(first) | lines(last)
        else:
            held = {i for i, text in enumerate(folded) if text in names}
            if first and last and first in folded and last in folded:
                held |= {folded.index(first), folded.index(last)}
        if held and (data - held or paid):
            return True
    return False


def _column(at: str) -> str:
    return at.partition(":")[2] or at.rstrip("0123456789")


def _left_out(row: dict[str, str], cells: list[TruthCell], person: Person, columns: set[tuple[str, str]]) -> list[str]:
    """Addresses of a member's row that hold, as nothing else, a value of theirs the row has no cell for.
    A name or a team only in a column where the key has this field: a mark "A" is no team, a trainer no guardian."""
    held = {cell.field.partition(".")[2] for cell in cells}
    if any(short.startswith("full_name") for short in held):
        held |= {"first_name", "last_name"}
    values = [(f"member.{short}", person.fields.get(short)) for short in
              ("first_name", "last_name", "guardian_name", "birth_date", "email", "phone", "guardian_phone")
              if short not in held]
    if not held & {"first_name", "last_name"}:
        values.append(("member.full_name", _value("member.full_name", person, None)))
    teams = set() if "team" in held else {fold(team) for team in person.teams}
    keyed = {cell.at for cell in cells}
    return [at for at, text in row.items() if at not in keyed and (
        fold(text) in teams and (_column(at), "enrolment.team") in columns
        or any(value and _writes(field, text, value, clean=True)
               and (not field.endswith("name") or (_column(at), field) in columns) for field, value in values))]


def _unseen(path: Path) -> set[tuple[str, str]]:
    """(sheet, row) of the hidden sheets and rows of a workbook."""
    if path.suffix.lower() != ".xlsx":
        return set()
    book = openpyxl.load_workbook(path, data_only=True)
    return {(sheet.title, str(n)) for sheet in book.worksheets for n in range(1, sheet.max_row + 1)
            if sheet.sheet_state != "visible" or sheet.row_dimensions[n].hidden}


def check_pack(folder) -> list[str]:
    folder = Path(folder)
    try:
        truth = load_truth(folder)
    except ValidationError as error:  # its own message would print the values
        return [f"truth.json: {'.'.join(map(str, e['loc']))}: {e['type']}" for e in error.errors()]

    @cache
    def tables(file):
        try:
            return _open(folder / file)
        except Exception:  # any library error: the file is the problem
            return None

    @cache
    def rows(file, table):
        return {row_of(at) for at in (tables(file) or {}).get(table, {})}

    def texts(file, table, row):
        return [t for at, t in (tables(file) or {}).get(table, {}).items() if row_of(at) == row]

    def header_texts(key):
        file, _, table = key.partition("|")
        return [[fold(t) for t in texts(file, table, row)] for row in truth.headers.get(key, [])]

    def has_row(key):
        file, table, row = key.split("|") if key.count("|") == 2 else ("", "", "")
        return bool(file) and row in rows(file, table)

    def is_guardian(one, persons):
        name = _value("member.full_name", people.get(one), None)
        return bool(name) and any(_words(people[i].fields.get("guardian_name", "")) == _words(name)
                                  for i in persons if i in people)

    def names_payment(key, fields):
        number, file, table, row = key
        if any(name <= fields for name in whole):
            return True
        person = people.get(payments[number].person) if number in payments else None
        first = person and person.fields.get("first_name")
        # a surname alone is a name, unless the first name stands beside it and is not in the key
        return "member.last_name" in fields and not (first and fold(first) in map(fold, texts(file, table, row)))

    problems = []
    people = {person.id: person for person in truth.people}
    payments = {payment.id: payment for payment in truth.payments}
    in_payment_row: dict[tuple, set[str]] = {}
    problems += [f"{name}: an id used twice" for name, items in
                 (("people", truth.people), ("payments", truth.payments), ("cases", truth.cases))
                 if len({item.id for item in items}) < len(items)]
    # a sheet's name that is the team of somebody on that sheet is the team of everybody on it
    named: dict[tuple, set[str]] = {}
    sheet_cells = set()
    for cell in truth.cells:
        if cell.at == "sheet name":
            sheet_cells.add((cell.file, cell.table, cell.person))
            if cell.person in people:
                named.setdefault((cell.file, cell.table), set()).update(map(fold, people[cell.person].teams))
    for cell in truth.cells:
        found = tables(cell.file)
        where = f"{cell.file}|{cell.table}|{cell.at}"
        if found is None:
            problems.append(f"{cell.file}: cannot open")
            continue
        if cell.at == "sheet name":
            right = cell.table in found and cell.raw == cell.table
        else:
            text = found.get(cell.table, {}).get(cell.at)
            form = cell.file.lower().endswith(".pdf")
            right = text is not None and bool(cell.raw) and (
                _on_line(cell.raw, text, cell.label) if form else cell.raw == text
                or re.fullmatch(rf"{re.escape(cell.raw)} \d\d:\d\d:\d\d(\.\d+)?", text))  # a date with its time of day
        if not right:
            problems.append(where)
        elif _ok_fault(cell, people.get(cell.person), payments.get(cell.payment)) or (
                cell.at == "sheet name" and cell.ok and cell.person in people
                and fold(cell.raw) in named[cell.file, cell.table] - set(map(fold, people[cell.person].teams))):
            problems.append(f"{where}: ok does not match the key's value")
        if cell.payment in payments and payments[cell.payment].person != cell.person:
            problems.append(f"{where}: payment of another person")
        if cell.at != "sheet name" and cell.field != "enrolment.team":
            key, row = f"{cell.file}|{cell.table}", row_of(cell.at)
            if row in truth.headers.get(key, []) or [fold(t) for t in texts(cell.file, cell.table, row)] in header_texts(key):
                problems.append(f"{where}: a value in a header row")
        if cell.person not in people or (cell.payment is not None and cell.payment not in payments):
            problems.append(f"{where}: unknown person or payment")
        if cell.payment is not None:
            row = (cell.payment, cell.file, cell.table, row_of(cell.at))
            in_payment_row.setdefault(row, set()).add(cell.field)

    seen = {cell.person for cell in truth.cells}
    problems += [f"person {i}: no cell" for i in sorted(people.keys() - seen)]
    whole = [{"member.full_name"}, {"member.full_name_reversed"}, {"member.first_name", "member.last_name"}]
    complete = {key[0] for key, fields in in_payment_row.items()
                if {"payment.paid_on", "payment.amount"} <= fields and names_payment(key, fields)}
    problems += [f"payment {i}: no row with name, date and amount" for i in sorted(payments.keys() - complete)]
    problems += [f"payment {p.id}: unknown person" for p in truth.payments if p.person not in people]
    problems += [f"header {key}|{row}: no such row" for key, numbers in truth.headers.items()
                 for row in numbers if not has_row(f"{key}|{row}")]
    for key in truth.headers:
        found = header_texts(key)
        problems += [f"header {key}|{row}: a repeated header row"
                     for i, row in enumerate(truth.headers[key]) if found[i] and found[i] in found[:i]]
    # cases are named by their place in the list: an id is the author's text
    keyed_cells: dict[str, list[TruthCell]] = {}
    for cell in truth.cells:
        keyed_cells.setdefault(f"{cell.file}|{cell.table}|{row_of(cell.at)}", []).append(cell)
    for number, case in enumerate(truth.cases, start=1):
        problems += [f"case {number}: no row {key}" for key in case.rows if not has_row(key)]
        if not case.rows:
            problems.append(f"case {number}: no rows")
        elif not _answers(case, [c for key in case.rows for c in keyed_cells.get(key, [])], people, payments):
            problems.append(f"case {number}: right is not one of the case's answers")

    # and the other way round: a row with a member's data is in the key
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in (".xlsx", ".csv", ".pdf"):
            continue
        if tables(path.name) is None:
            problems.append(f"{path.name}: cannot open")
            continue
        unseen, form = _unseen(path), path.suffix.lower() == ".pdf"
        for table, found in tables(path.name).items():
            key = f"{path.name}|{table}"
            headers = header_texts(key)
            first = min((int(n) for n in truth.headers.get(key, []) if n.isdigit()), default=0)
            columns = {(_column(c.at), c.field.removesuffix("_reversed")) for c in truth.cells
                       if (c.file, c.table) == (path.name, table)}
            rows: dict[str, dict[str, str]] = {}
            for at, text in found.items():
                rows.setdefault(row_of(at), {})[at] = text
            for row, by_address in rows.items():
                held = list(by_address.values())
                cells = keyed_cells.get(f"{key}|{row}", [])
                if (cells and not form and (table, row) not in unseen and row not in truth.headers.get(key, [])
                        and all(c.payment is None for c in cells)):
                    persons = {c.person for c in cells}
                    person = people.get(cells[0].person)
                    if len(persons) == 1 and person:
                        problems += [f"{key}|{at}: a value not in the key"
                                     for at in _left_out(by_address, cells, person, columns)]
                        if (fold(table) in map(fold, person.teams) and (path.name, table, person.id) not in sheet_cells
                                and all(c.field != "enrolment.team" for c in cells)):
                            problems.append(f"{key}|{row}: no sheet name cell")
                    problems += [f"{key}|{c.at}: a damaged value of a person not in the row" for c in cells
                                 if not c.ok and c.field.endswith(("birth_date", "email", "phone"))
                                 and [o.person for o in cells].count(c.person) == 1 and any(o.ok for o in cells)
                                 and len(persons) > 1 and not is_guardian(c.person, persons)]
                if (f"{key}|{row}" in keyed_cells or (table, row) in unseen or row in truth.headers.get(key, [])
                        or (not form and int(row) < first) or [fold(t) for t in held] in headers):
                    continue
                if _member_row(held, truth.people, form):
                    problems.append(f"{key}|{row}: row not in the key")
    return list(dict.fromkeys(problems))


def true_plan(truth: Truth, file_name: str, table: Table) -> TablePlan | FormAnswer:
    cells = [c for c in truth.cells if c.file == file_name and c.table == table.name]
    if table.kind == "form":
        items = [FormItem(field=c.field, label=c.label or "", value=c.raw, line=int(c.at.partition(":L")[2]) - 1)
                 for c in cells]
        return FormAnswer(items=sorted(items, key=lambda item: item.line))
    fields = {c.at: c.field for c in cells}
    columns = []
    for i in range(max(map(len, table.rows), default=0)):
        votes = Counter(fields[row[i].at] for row in table.rows if i < len(row) and row[i].at in fields)
        columns.append(ColumnPlan(column=i, field=votes.most_common(1)[0][0] if votes else None))
    headers = set(truth.headers.get(f"{file_name}|{table.name}", []))
    return TablePlan(header_rows=[i for i, row in enumerate(table.rows) if row and row_of(row[0].at) in headers],
                     columns=columns, team_from_name=any(c.at == "sheet name" for c in cells))


def main(folders: list[str]) -> int:
    failed = 0
    for folder in folders:
        for problem in check_pack(folder):
            print(f"{folder}: {problem}")
            failed = 1
    return failed


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
