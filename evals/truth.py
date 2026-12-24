"""A test club's right answers and their cells. Opens the pack's files itself, never through kartoteka.read.

check_pack prints addresses and ids only: nobody may see the values of a held-out pack.
"""

import csv
import io
import re
import sys
from collections import Counter
from datetime import datetime, time
from functools import cache
from pathlib import Path

import openpyxl
import pdfplumber
from pydantic import ValidationError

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
    if layouts[delimiter] > (0, 0) and list(layouts.values()).count(layouts[delimiter]) > 1:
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

    def has_row(key):
        file, table, row = key.split("|") if key.count("|") == 2 else ("", "", "")
        return bool(file) and row in rows(file, table)

    problems = []
    people = {person.id for person in truth.people}
    payments = {payment.id for payment in truth.payments}
    in_payment_row: dict[tuple, set[str]] = {}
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
                _on_line(cell.raw, text, cell.label) if form else cell.raw == text)
        if not right:
            problems.append(where)
        if cell.person not in people or (cell.payment is not None and cell.payment not in payments):
            problems.append(f"{where}: unknown person or payment")
        if cell.payment is not None:
            row = (cell.payment, cell.file, cell.table, row_of(cell.at))
            in_payment_row.setdefault(row, set()).add(cell.field)

    seen = {cell.person for cell in truth.cells}
    problems += [f"person {i}: no cell" for i in sorted(people - seen)]
    whole = [{"member.full_name"}, {"member.full_name_reversed"}, {"member.first_name", "member.last_name"}]
    complete = {key[0] for key, fields in in_payment_row.items()
                if {"payment.paid_on", "payment.amount"} <= fields and any(name <= fields for name in whole)}
    problems += [f"payment {i}: no row with name, date and amount" for i in sorted(payments - complete)]
    problems += [f"header {key}|{row}: no such row" for key, numbers in truth.headers.items()
                 for row in numbers if not has_row(f"{key}|{row}")]
    problems += [f"case {case.id}: no row {key}" for case in truth.cases for key in case.rows if not has_row(key)]
    problems += [f"case {case.id}: no rows" for case in truth.cases if not case.rows]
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
