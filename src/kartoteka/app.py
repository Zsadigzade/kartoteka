"""The web program for this machine only: the page, its API and the CSV files."""

import csv
import hashlib
import io
import json
import logging
import re
import threading
import traceback
from contextlib import nullcontext
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from kartoteka.build import build, check_answer
from kartoteka.model import MissingRecording, Model, ModelError, Recorded
from kartoteka.models import Answer, Clean, State, Table
from kartoteka.plan import import_file
from kartoteka.read import MAX_BYTES, Refused, club_files, page_png
from kartoteka.store import Store

PAGE = Path(__file__).parent / "page"
PAGE_FILES = {"/": ("index.html", "text/html"), "/app.mjs": ("app.mjs", "text/javascript"),
              "/view.mjs": ("view.mjs", "text/javascript"), "/style.css": ("style.css", "text/css")}
# all files of one upload together; a single file is held to MAX_BYTES by the reader
MAX_BODY = 5 * MAX_BYTES + 1024 * 1024
ASKED_ABOUT = {"rows": "which rows are data", "columns": "what some columns hold",
               "date_order": "the order of day and month", "person": "who somebody is",
               "conflict": "two different values"}
CSV_COLUMNS = {
    "members": ["first_name", "last_name", "birth_date", "email", "phone", "guardian_name", "guardian_phone"],
    "enrolments": ["member", "member_birth_date", "team"],
    "payments": ["member", "member_birth_date", "paid_on", "amount_czk"],
}


class Given(BaseModel):
    key: str
    value: dict[str, str]


def _applied(clean: Clean) -> set[str]:
    return {question.key for question in clean.questions if question.answer is not None}


def _where(error: BaseException) -> str:
    """The type and place of an error, never its message: that may quote the file or the model's answer."""
    frame = traceback.extract_tb(error.__traceback__)[-1]
    return f"{type(error).__name__} at {Path(frame.filename).name}:{frame.lineno}"


def _cell(value) -> str:
    """No text may start a formula in a spreadsheet; a phone is only + and digits."""
    # Excel with ";" as its list separator ignores our quotes, so what follows a split inside a cell is guarded too
    text = re.sub(r"""([;\t\r\n])(?=[ "]*[=+\-@])""", r"\1'", str(value))
    if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) and not (text[0] == "+" and text[1:].isdigit()):
        return "'" + text
    return text


def _csv(clean: Clean, table: str) -> bytes:
    members = {record.id: {name: value.value for name, value in record.fields.items()} for record in clean.members}
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(CSV_COLUMNS[table])
    for record in getattr(clean, table):
        row = {name: value.value for name, value in record.fields.items()}
        if "member" in row:  # two people may share a name, so the birth date goes with it
            person = members[row["member"]]
            row["member"] = f"{person['first_name']} {person['last_name']}"
            row["member_birth_date"] = person["birth_date"]
        if "amount" in row:
            row["amount_czk"] = f"{row['amount'] // 100}.{row['amount'] % 100:02d}"
        writer.writerow([_cell(row.get(column, "")) for column in CSV_COLUMNS[table]])
    return out.getvalue().encode("utf-8-sig")


def create_app(store: Store, model: Model, actor: str, sample: Path, results: Path) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # the made-up sample club has a history of its own: nothing of it can reach a real club's tables
    demo = Store(store.path.with_name(f"{store.path.stem}-sample.db"))
    # one request at a time reads or changes the history; pdfium is not thread safe either
    # shortcut: in live mode the page waits while the model reads an upload; lock only the saving if that hurts
    lock = threading.Lock()

    app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_BODY)

    @app.middleware("http")  # added last, so it runs first
    async def only_this_machine(request: Request, call_next):
        host = request.headers.get("host", "")
        if (host.partition(":")[0] not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") not in (None, f"http://{host}")):
            return JSONResponse({"detail": "This address is not allowed."}, status_code=403)
        response = await call_next(request)
        # no other page may frame this one: a click there would undo a file
        response.headers["content-security-policy"] = "frame-ancestors 'none'"
        return response

    def pick(sample_open: bool) -> Store:
        return demo if sample_open else store

    def sample_files() -> list[tuple[str, bytes]]:
        return [(name, path.read_bytes()) for name, path in club_files(sample)] if sample.is_dir() else []

    def sample_shas() -> set[str]:
        return {hashlib.sha256(data).hexdigest() for _, data in sample_files()}

    def state(sample_open: bool) -> State:
        store = pick(sample_open)
        holds = not sample_open and any(imp.sha in sample_shas() for imp in store.active()[0])
        history = [event if event.kind != "answer" else event.model_copy(update={
            # the stored text names the question by its ids
            "text": f"Answered a question about {ASKED_ABOUT[event.text.split()[2]]}"})
            for event in store.history()]
        return State(files=store.summaries(), clean=build(*store.active()), history=history,
                     sample=sample_open, holds_sample=holds)

    def add_one(store: Store, name: str, data: bytes) -> None:
        imports, answers = store.active()
        sha = hashlib.sha256(data).hexdigest()
        if sha in {imp.sha for imp in imports}:
            raise Refused(f"{name}: this file is already imported")
        # the own history too never holds both, and one from an earlier version may already hold the sample
        club = sample_shas()
        if any((imp.sha in club) != (sha in club) for imp in imports):
            raise Refused(f"{name}: " + (
                "this is a file of the made-up sample club, so it is not added to your own files." if sha in club else
                "your history holds files of the made-up sample club. Press Undo on each of them, then add yours."))
        with model.staged() if isinstance(model, Recorded) else nullcontext():
            imp = import_file(name, data, model)
            # built before it is saved: a file that cannot be built must not get into the history
            back = _applied(build([*imports, imp], answers)) - _applied(build(imports, answers))
            store.add_import(imp, data, actor, returned=len(back))

    def add(files, sample_open: bool = False) -> dict:
        """files: (name, bytes). One file that fails never stops the others."""
        refused = []
        with lock:
            store = pick(sample_open)
            if sample_open:  # pressed again, the button just opens the sample
                there = {imp.sha for imp in store.active()[0]}
                files = [(name, data) for name, data in files if hashlib.sha256(data).hexdigest() not in there]
            for name, data in files:
                try:
                    add_one(store, name, data)
                    continue
                except Refused as error:
                    reason = str(error)
                except MissingRecording:
                    reason = f"{name}: there is no saved answer for this file. Start the program with --live to read it."
                except ModelError as error:
                    logging.error("the model failed on an upload: %s", _where(error))
                    reason = f"{name}: the model could not read this file. Try again."
                except Exception as error:
                    logging.error("an upload failed: %s", _where(error))
                    reason = f"{name}: the program could not work with this file."
                refused.append({"name": name, "reason": reason})
            return {"state": state(sample_open), "refused": refused}

    def page_file(file: str, kind: str):
        return lambda: FileResponse(PAGE / file, media_type=kind)

    for path, (file, kind) in PAGE_FILES.items():
        app.get(path)(page_file(file, kind))

    @app.get("/api/state")
    def get_state(sample: bool = False) -> State:
        with lock:
            return state(sample)

    @app.post("/api/files")
    def post_files(files: list[UploadFile]):
        # one byte over the limit is enough for the reader to refuse the file
        return add((upload.filename or "file", upload.file.read(MAX_BYTES + 1)) for upload in files)

    @app.post("/api/sample")
    def post_sample():
        return add(sample_files(), sample_open=True)

    @app.post("/api/answers")
    def post_answer(given: Given, sample: bool = False) -> State:
        with lock:
            store = pick(sample)
            question = next((q for q in build(*store.active()).questions if q.key == given.key), None)
            if question is None:
                raise HTTPException(409, "That question is no longer open.")
            if message := check_answer(question, given.value):
                raise HTTPException(422, message)
            if given.value != question.answer:  # a second click must not add a second event
                store.add_answer(Answer(key=question.key, kind=question.kind, subject=question.subject,
                                        value=given.value), actor)
            return state(sample)

    @app.post("/api/files/{sha}/undo")
    def post_undo(sha: str, sample: bool = False) -> State:
        with lock:
            try:
                pick(sample).undo(sha, actor)
            except KeyError:
                raise HTTPException(404, "That file is not there.") from None
            return state(sample)

    def imported(sha: str, table: str, sample: bool) -> Table:
        for imp in pick(sample).active()[0]:
            for found in imp.tables:
                if imp.sha == sha and found.name == table:
                    return found
        raise HTTPException(404, "That table is not there.")

    @app.get("/api/files/{sha}/tables/{name}")
    def get_table(sha: str, name: str, sample: bool = False) -> Table:
        with lock:
            return imported(sha, name, sample)

    @app.get("/api/files/{sha}/pages/{n}.png")
    def get_page(sha: str, n: int, sample: bool = False):
        with lock:
            if imported(sha, f"page {n}", sample).kind != "form":  # a sheet may be called "page 1"
                raise HTTPException(404, "That page is not there.")
            return Response(page_png(pick(sample).file_bytes(sha), n), media_type="image/png")

    @app.get("/api/accuracy")
    def get_accuracy():
        return json.loads(results.read_text(encoding="utf-8")) if results.exists() else []

    @app.get("/api/export/{table}.csv")
    def get_csv(table: str, sample: bool = False):
        if table not in CSV_COLUMNS:
            raise HTTPException(404, "That table is not there.")
        with lock:
            data = _csv(build(*pick(sample).active()), table)
        return Response(data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})

    return app
