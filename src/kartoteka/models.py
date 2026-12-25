"""The shared contracts: stored data, model answers and web answers. Unknown keys are refused."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

Field = Literal["member.first_name", "member.last_name", "member.full_name", "member.full_name_reversed",
                "member.birth_date", "member.email", "member.phone", "member.guardian_name", "member.guardian_phone",
                "enrolment.team", "payment.paid_on", "payment.amount"]
Order = Literal["DMY", "MDY"]
Kind = Literal["rows", "columns", "date_order", "person", "conflict"]
RowKind = Literal["header", "total", "title", "note", "skipped", "used", "waiting"]
Box = tuple[float, float, float, float]  # left, top, right, bottom, each 0 to 1


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cell(Strict):
    at: str
    text: str  # "" = blank
    formula: bool = False  # the text is a value the file stored for a formula
    unstored: bool = False  # the text is the formula itself, shown but never used as a value
    page: int | None = None
    box: Box | None = None
    foreign: bool = False  # the cell is formatted as another currency than crowns


class Table(Strict):
    name: str
    kind: Literal["grid", "form"]
    rows: list[list[Cell]]


class NotRead(Strict):
    table: str
    at: str
    reason: str


class ColumnPlan(Strict):
    column: int
    field: Field | None


class TablePlan(Strict):
    header_rows: list[int]
    columns: list[ColumnPlan]
    team_from_name: bool


class FormItem(Strict):
    field: Field
    label: str
    value: str
    line: int


class FormAnswer(Strict):
    items: list[FormItem]


class Import(Strict):
    sha: str
    file_name: str
    tables: list[Table]
    plans: list[TablePlan | FormAnswer]
    not_read: list[NotRead]
    replayed: bool


class Proof(Strict):
    sha: str
    file_name: str
    table: str
    at: str
    raw: str
    page: int | None = None
    box: Box | None = None


class Option(Strict):
    id: str
    label: str
    cells: list[Proof] = []


class Choice(Strict):
    id: str
    label: str
    options: list[Option]  # the first one is the tool's suggestion
    cells: list[Proof]


class Question(Strict):
    key: str
    kind: Kind
    subject: str
    text: str
    choices: list[Choice]
    rows: int
    answer: dict[str, str] | None
    suggest: bool = True  # the page tags the first option "suggested"


class Answer(Strict):
    key: str
    kind: Kind
    subject: str
    value: dict[str, str]  # Choice.id -> Option.id


class Problem(Strict):
    reason: str
    cells: list[Proof]


class RowClass(Strict):
    table: str
    row: str
    kind: RowKind
    reason: str


class DataRow(Strict):
    sha: str
    file_name: str
    table: str
    group: str
    row: str
    covers: list[str]
    payment: bool
    blocked: str | None
    cells: dict[Field, Proof]
    doubtful: dict[Field, Proof]
    answers: dict[Field, list[str]]
    not_paid: str | None = None  # why the amount of this payment row is not money received in crowns


class Checked(Strict):
    sha: str
    file_name: str
    classes: list[RowClass]
    rows: list[DataRow]
    questions: list[Question]
    problems: list[Problem]


class Value(Strict):
    value: str | int
    proofs: list[Proof]
    answers: list[str]  # keys of the answers that decided it


class Record(Strict):
    id: str
    rows: list[str]  # "sha|table|row" of every row assembled into it, agreeing or not
    fields: dict[str, Value]


class Clean(Strict):
    members: list[Record]
    enrolments: list[Record]
    payments: list[Record]
    questions: list[Question]
    problems: list[Problem]
    rows: dict[str, list[RowClass]]  # by sha


class FileSummary(Strict):
    sha: str
    name: str
    active: bool
    replayed: bool
    rows_read: int
    not_read: list[NotRead]


class Event(Strict):
    id: int
    at: str
    actor: str
    kind: Literal["import", "answer", "undo"]
    text: str


class State(Strict):
    files: list[FileSummary]
    clean: Clean
    history: list[Event]
    sample: bool = False  # this is the made-up sample club, which has a history of its own
    holds_sample: bool = False  # the own history holds files of the sample, from an earlier version


def row_of(at: str) -> str:
    """"C7" -> "7", "L12:3" -> "12", "p3:L7" -> "p3"."""
    head, colon, _ = at.partition(":")
    if colon:
        return head if head.startswith("p") else head.removeprefix("L")
    return head.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def make_question(kind: Kind, subject: str, text: str, choices: list[Choice], rows: int,
                  answers: dict[str, Answer]) -> Question:
    shape = sorted([choice.id, sorted(option.id for option in choice.options)] for choice in choices)
    raw = json.dumps([kind, subject, shape], ensure_ascii=False)
    key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    answer = answers[key].value if key in answers else None
    return Question(key=key, kind=kind, subject=subject, text=text, choices=choices, rows=rows, answer=answer)
