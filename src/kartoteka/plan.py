"""One model call per table or form page: what its columns or lines hold. Check decides what to trust.

python -m kartoteka.plan FOLDER [--live] plans every file there; it prints addresses and counts only.
"""

import argparse
import hashlib
import sys
import unicodedata
from pathlib import Path

from kartoteka.model import ClaudeCli, Model, Recorded, data_dir
from kartoteka.models import ColumnPlan, FormAnswer, Import, NotRead, Table, TablePlan
from kartoteka.read import club_files, read

FIRST_ROWS = 15
RECORDINGS = Path(__file__).parents[2] / "recordings"

_FIELDS = """The fields:
- member.first_name: the given name alone
- member.last_name: the family name alone
- member.full_name: the whole name in one piece, given name first
- member.full_name_reversed: the whole name in one piece, family name first (often with a comma after the family name, or with the family name in capitals)
- member.birth_date: the date of birth
- member.email
- member.phone
- member.guardian_name: the name of a parent or legal guardian
- member.guardian_phone: the phone of a parent or legal guardian
- enrolment.team: the team, squad, section or training group
- payment.paid_on: the day a payment was made
- payment.amount: a sum of money paid or to be paid"""

GRID_TASK = f"""You get one table from a file of a sports or hobby club, to be imported into its list of members: the file name, the name of the table (sheet), then the first rows of the table, one per line, written as "row number: cell | cell | cell". Rows and columns are counted from 0: the first cell of a line is column 0. An empty cell is empty between the bars.

The club may write in Czech, English or any other European language. Headers may be shortened, misspelt, vague or missing. There may be no header row, one, or several on top of each other, and title rows or notes may stand above them or between the data.

Answer with:
- header_rows: the numbers of all rows that hold column headers, also an upper row that groups several columns. A title, a note, a sum or a row with the data of a person or a payment is not a header row. Empty if the table has no header.
- columns: one entry for every column of the table, with its number and its field, or null.
- team_from_name: true when the table name is the name of one team or training group and no column holds the team, so that everyone listed in the table belongs to the group the table is named after. Clubs often name a group by its age, level or section: such a name is a group name. False for a default sheet name, a year or date, or a name that says what kind of list this is.

{_FIELDS}

How to choose:
- Choose by what the cells hold, not only by the header. A header can be wrong, vague or cut short.
- The person a row is about is the member, also in a list of payments: the name of a payer goes into a member name field.
- A name or phone that belongs to a parent or legal guardian is always a guardian field, never a member field.
- An e-mail column is member.email. When a table has both the member's own e-mail and a parent's, only the member's own one is.
- null for every other column: running numbers, member numbers, payment symbols, addresses, notes, remarks, consents and anything else."""

FORM_TASK = f"""You get one page of a form filled in for a sports or hobby club: the file name, the page name, then every line of text on the page, written as "line number: text", counted from 0.

The form may be in Czech, English or any other European language.

Answer with items: one for every filled-in value on the page that is one of the fields below. For each item:
- field
- label: the words of the form that name this value, copied exactly from the line of the value or the line above it, without the value
- value: the value copied exactly as it is written on its line, without its label
- line: the number of the line on which the value stands

{_FIELDS}

How to choose:
- Choose by what the value is and whom it belongs to. A name or phone that belongs to a parent or legal guardian is always a guardian field, never a member field.
- Never join, split, translate or correct a value: it must stand on one line exactly as you give it.
- Leave out empty fields, signatures, consents, addresses, the club's own contact details and everything that is none of the fields."""


def _text(file_name: str, table: Table) -> str:
    if table.kind == "form":
        rows = [row[0].text for row in table.rows]
    else:  # one line per row and no bar inside a cell, or the column numbers would shift
        rows = [" | ".join(" ".join(cell.text.split()).replace("|", "/") for cell in row)
                for row in table.rows[:FIRST_ROWS]]
    return "\n".join([f"File: {file_name}", f"Table: {table.name}", *(f"{i}: {row}" for i, row in enumerate(rows))])


def plan_file(file_name: str, tables: list[Table], model: Model) -> tuple[list[TablePlan | FormAnswer], list[NotRead]]:
    plans, not_read = [], []

    def there(table: Table, what: str, number: int, count: int) -> bool:
        if 0 <= number < count:
            return True
        not_read.append(NotRead(table=table.name, at="",
                                reason=f"The reading plan named {what} {number + 1}, which is not there."))
        return False

    for table in tables:
        if table.kind == "form":
            answer = model.ask(FORM_TASK, _text(file_name, table), FormAnswer)
            plans.append(FormAnswer(items=[i for i in answer.items if there(table, "line", i.line, len(table.rows))]))
        else:
            answer = model.ask(GRID_TASK, _text(file_name, table), TablePlan)
            width = max(map(len, table.rows), default=0)
            columns, twice = {}, set()
            for column in answer.columns:
                if there(table, "column", column.column, width):
                    if columns.setdefault(column.column, column).field != column.field:
                        twice.add(column.column)
            for i in sorted(twice):
                columns[i] = ColumnPlan(column=i, field=None)
                not_read.append(NotRead(table=table.name, at="", reason=(
                    f"The reading plan gave column {i + 1} two different fields, so it has none.")))
            plans.append(TablePlan(
                header_rows=sorted({r for r in answer.header_rows if there(table, "row", r, len(table.rows))}),
                columns=[columns[i] for i in sorted(columns)], team_from_name=answer.team_from_name))
    return plans, not_read


def import_file(file_name: str, data: bytes, model: Model) -> Import:
    file_name = unicodedata.normalize("NFC", file_name)  # the name is part of what the model reads
    tables, not_read = read(file_name, data)
    before = model.live_calls
    plans, dropped = plan_file(file_name, tables, model)
    return Import(sha=hashlib.sha256(data).hexdigest(), file_name=file_name, tables=tables, plans=plans,
                  not_read=not_read + dropped, replayed=model.live_calls == before)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m kartoteka.plan")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--live", action="store_true", help="ask the model when no answer is saved")
    args = parser.parse_args(argv)
    model = Recorded(RECORDINGS, ClaudeCli() if args.live else None, data_dir() / "recordings")
    for name, path in club_files(args.folder):
        imp = import_file(name, path.read_bytes(), model)
        for table, found in zip(imp.tables, imp.plans):
            if isinstance(found, FormAnswer):
                summary = f"{len(found.items)} values on {len(table.rows)} lines"
            else:
                mapped = sum(column.field is not None for column in found.columns)
                summary = f"{len(found.header_rows)} header rows, {mapped} of {len(table.rows[0])} columns with a field"
            print(f"{name} {table.name}: {summary}", flush=True)
        for skipped in imp.not_read:
            print(f"{name} {skipped.table} {skipped.at}: {skipped.reason}")
    print(f"live calls: {model.live_calls}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
