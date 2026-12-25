"""A file to tables of cells with addresses. No model: what stands in the file, as text."""

import csv
import io
import re
import unicodedata
import zipfile
from collections import Counter
from datetime import date, datetime, time
from math import prod
from pathlib import Path
from xml.etree import ElementTree

import openpyxl
import pdfplumber
from openpyxl.styles.numbers import BUILTIN_FORMATS
from openpyxl.utils import get_column_letter, range_boundaries

from kartoteka.fields import FOREIGN
from kartoteka.models import Cell, NotRead, Table

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 5000
# rows x width, all sheets together: every one becomes an object, blank or not, about 1 KB each with its JSON
MAX_CELLS = 200_000
MAX_TEXT = 10_000_000  # characters, in all sheets
# checked before the work, because a small file can grow into gigabytes (there is no process limit behind them)
MAX_UNPACKED = 50 * 1024 * 1024  # all parts of a workbook
MAX_BOOK_CELLS = 500_000  # cells openpyxl would make, in all sheets
MAX_PAGES = 300
MAX_SIDE = 1700  # points, a little over A2: a page is drawn at 150 dots per inch
MAX_PIXELS = 40_000_000  # one picture on a page: A4 scanned at 600 dots per inch


class Refused(Exception):
    pass


def file_order(name: str) -> tuple[str, str]:
    """One order on every system: without case, as Windows lists files and as the saved answers have them."""
    return name.lower(), name


def club_files(folder: Path) -> list[tuple[str, Path]]:
    """(name, path) of a folder's files that can be read. A name is composed (NFC): macOS may give it apart."""
    found = [(unicodedata.normalize("NFC", path.name), path) for path in folder.iterdir()
             if path.suffix.lower() in (".xlsx", ".csv", ".pdf")]
    return sorted(found, key=lambda one: file_order(one[0]))


def read(file_name: str, data: bytes) -> tuple[list[Table], list[NotRead]]:
    reader = {".xlsx": _xlsx, ".csv": _csv, ".pdf": _pdf}.get(Path(file_name).suffix.lower())
    if reader is None:
        raise Refused(f"{file_name}: only .xlsx, .csv and .pdf files can be read")
    if len(data) > MAX_BYTES:
        raise Refused(f"{file_name}: over 10 MB")
    try:
        tables, not_read = reader(data)
    except Refused as error:
        raise Refused(f"{file_name}: {error}") from None
    except Exception as error:  # any library error: the file is the problem
        raise Refused(f"{file_name}: cannot be opened, the file may be broken") from error
    if sum(len(table.rows) for table in tables) > MAX_ROWS:
        raise Refused(f"{file_name}: over 5,000 rows")
    return tables, not_read


def page_png(data: bytes, page: int) -> bytes:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if not 1 <= page <= len(pdf.pages):
            raise Refused(f"no page {page}")
        out = io.BytesIO()
        pdf.pages[page - 1].to_image(resolution=150).save(out)
        return out.getvalue()


def _foreign(number_format: str) -> bool:
    """The format shows the number as another currency than crowns."""
    if number_format in BUILTIN_FORMATS.values():  # Excel shows these in the currency of whoever opens the file
        return False
    # "[$€-1]" holds the sign; other brackets are colours and "_€" or "*x" only pad
    return bool(FOREIGN.search(re.sub(r"\[\$([^\]-]*)[^\]]*\]|\[[^\]]*\]|[_*].", r"\1", number_format)))


def _grid(name: str, found: dict[tuple[int, int], str], address, computed=frozenset(), foreign=frozenset(),
          unstored=frozenset()) -> Table:
    """found: (row, column) -> non-blank text. Keeps the filled rows and pads them to one width."""
    rows = sorted({row for row, _ in found})
    width = max(column for _, column in found)
    return Table(name=name, kind="grid", rows=[
        [Cell(at=address(row, column), text=found.get((row, column), ""), formula=(row, column) in computed,
              foreign=(row, column) in foreign, unstored=(row, column) in unstored)
         for column in range(1, width + 1)]
        for row in rows])


def _check_size(sheets: list[dict]) -> None:
    """One budget for all sheets, counted on the grids as they will be padded, before any is made."""
    rows = [len({row for row, _ in found}) for found in sheets]
    if sum(rows) > MAX_ROWS:
        raise Refused("over 5,000 rows")
    if sum(count * max(column for _, column in found) for count, found in zip(rows, sheets)) > MAX_CELLS:
        raise Refused("too many cells")
    if sum(len(text) for found in sheets for text in found.values()) > MAX_TEXT:  # one shared text can fill every cell
        raise Refused("too much text")


def _stored(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == time():
        value = value.date()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value.isoformat() if type(value) is date else str(value)


def _check_book(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        if sum(part.file_size for part in book.infolist()) > MAX_UNPACKED:  # zipfile never reads past file_size
            raise Refused("too large when unpacked")
        cells = 0
        for part in book.infolist():
            try:
                with book.open(part) as stream:
                    for _, element in ElementTree.iterparse(stream):
                        tag = element.tag.rpartition("}")[2]
                        if tag == "c":
                            cells += 1
                        # openpyxl fills a merged or linked range; _xlsx walks the range of an array formula
                        elif element.get("ref") and (tag in ("mergeCell", "hyperlink")
                                                     or tag == "f" and element.get("t") in ("array", "dataTable")):
                            left, top, right, bottom = range_boundaries(element.get("ref"))
                            cells += (right - left + 1) * (bottom - top + 1)
                        element.clear()
                        if cells > MAX_BOOK_CELLS:
                            raise Refused("too many cells")
            except ElementTree.ParseError:
                continue  # a picture or another part that is not XML


def _xlsx(data: bytes) -> tuple[list[Table], list[NotRead]]:
    _check_book(data)
    values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    formulas = openpyxl.load_workbook(io.BytesIO(data))
    grids, not_read = [], []  # (the arguments of _grid)
    for sheet in formulas.worksheets:
        name = sheet.title
        if sheet.sheet_state != "visible":
            not_read.append(NotRead(table=name, at="", reason="hidden sheet"))
            continue
        stored = values[name]
        found, listed, computed, arrays, foreign, unstored = {}, [], set(), [], set(), set()
        # _cells: only the cells the file holds; iter_rows would create every cell up to the far corner
        for (row, column), cell in sorted(sheet._cells.items()):
            value = cell.value
            if cell.data_type == "f":
                value = stored.cell(row, column).value
                if value is None:
                    value = getattr(cell.value, "text", cell.value)  # an array formula is an object
                    unstored.add((row, column))
                    listed.append(NotRead(table=name, at=cell.coordinate, reason="formula without a stored value"))
                else:
                    computed.add((row, column))
                    if ref := getattr(cell.value, "ref", None):  # an array formula fills a range from its first cell
                        arrays.append(range_boundaries(ref))
            if (text := _stored(value)).strip():
                found[row, column] = text
                if _foreign(cell.number_format):
                    foreign.add((row, column))
        if found:
            computed |= {(row, column) for left, top, right, bottom in arrays for row in range(top, bottom + 1)
                         for column in range(left, right + 1) if (row, column) in found}
            grids.append((name, found, lambda row, column: f"{get_column_letter(column)}{row}", computed, foreign,
                          unstored))
            not_read += listed
        else:
            not_read.append(NotRead(table=name, at="", reason="empty sheet"))
    _check_size([found for _, found, *_ in grids])
    return [_grid(*grid) for grid in grids], not_read


def _csv(data: bytes) -> tuple[list[Table], list[NotRead]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1250")
    # A Windows checkout gives CRLF: the cells and line numbers must not depend on it.
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    def records(delimiter, strict=False):
        """(first line, cells) of each record."""
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=strict)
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
        raise Refused("cannot tell which sign separates the columns")
    found = {}
    for line, row in records(delimiter, strict=True):  # strict: a broken quote refuses
        found.update({(line, column): value for column, value in enumerate(row, start=1) if value.strip()})
        if len(found) > MAX_CELLS:  # 10 MB hold millions of values
            raise Refused("too many cells")
    if not found:
        return [], [NotRead(table="csv", at="", reason="empty file")]
    _check_size([found])
    return [_grid("csv", found, lambda line, column: f"L{line}:{column}")], []


def _pdf(data: bytes) -> tuple[list[Table], list[NotRead]]:
    tables, not_read = [], []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise Refused(f"over {MAX_PAGES} pages")
        for number, page in enumerate(pdf.pages, start=1):
            if max(page.width, page.height) > MAX_SIDE:
                raise Refused(f"page {number} is too large")
            if any(width * height > MAX_PIXELS for width, height in (image["srcsize"] for image in page.images)):
                raise Refused(f"page {number} holds a picture that is too large")
            left, top = page.bbox[0], page.bbox[1]
            rows = []
            for i, line in enumerate(page.extract_text_lines(return_chars=False), start=1):
                box = tuple(min(max(part, 0.0), 1.0) for part in (
                    (line["x0"] - left) / page.width, (line["top"] - top) / page.height,
                    (line["x1"] - left) / page.width, (line["bottom"] - top) / page.height))
                rows.append([Cell(at=f"p{number}:L{i}", text=line["text"], page=number, box=box)])
            if rows:
                tables.append(Table(name=f"page {number}", kind="form", rows=rows))
            else:
                not_read.append(NotRead(table=f"page {number}", at=f"p{number}", reason="no text"))
    return tables, not_read
