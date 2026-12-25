"""The web program for this machine only: the page, its API and the CSV files."""

import csv
import hashlib
import io
import json
import logging
import re
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from kartoteka.build import build, check_answer
from kartoteka.model import MissingRecording, Model, ModelError
from kartoteka.models import Answer, Clean, State, Table
from kartoteka.plan import import_file
from kartoteka.read import MAX_BYTES, Refused, page_png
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

    def current() -> Clean:
        return build(*store.active())

    def state() -> State:
        history = [event if event.kind != "answer" else event.model_copy(update={
            # the stored text names the question by its ids
            "text": f"Answered a question about {ASKED_ABOUT[event.text.split()[2]]}"})
            for event in store.history()]
        return State(files=store.summaries(), clean=current(), history=history)

    def add_one(name: str, data: bytes) -> None:
        imports, answers = store.active()
        if hashlib.sha256(data).hexdigest() in {imp.sha for imp in imports}:
            raise Refused(f"{name}: this file is already imported")
        imp = import_file(name, data, model)
        # built before it is saved: a file that cannot be built must not get into the history
        back = _applied(build([*imports, imp], answers)) - _applied(build(imports, answers))
        store.add_import(imp, data, actor, returned=len(back))

    def add(files) -> dict:
        """files: (name, bytes). One file that fails never stops the others."""
        refused = []
        with lock:
            for name, data in files:
                try:
                    add_one(name, data)
                    continue
                except Refused as error:
                    reason = str(error)
                except MissingRecording:
                    reason = f"{name}: there is no saved answer for this file. Start the program with --live to read it."
                except ModelError:
                    logging.exception("the model failed on an upload")
                    reason = f"{name}: the model could not read this file. Try again."
                except Exception:
                    logging.exception("an upload failed")
                    reason = f"{name}: the program could not work with this file."
                refused.append({"name": name, "reason": reason})
            return {"state": state(), "refused": refused}

    def page_file(file: str, kind: str):
        return lambda: FileResponse(PAGE / file, media_type=kind)

    for path, (file, kind) in PAGE_FILES.items():
        app.get(path)(page_file(file, kind))

    @app.get("/api/state")
    def get_state() -> State:
        with lock:
            return state()

    @app.post("/api/files")
    def post_files(files: list[UploadFile]):
        # one byte over the limit is enough for the reader to refuse the file
        return add((upload.filename or "file", upload.file.read(MAX_BYTES + 1)) for upload in files)

    @app.post("/api/sample")
    def post_sample():
        return add((path.name, path.read_bytes()) for path in sorted(sample.iterdir())
                   if path.suffix.lower() in (".xlsx", ".csv", ".pdf"))

    @app.post("/api/answers")
    def post_answer(given: Given) -> State:
        with lock:
            question = next((q for q in current().questions if q.key == given.key), None)
            if question is None:
                raise HTTPException(409, "That question is no longer open.")
            if message := check_answer(question, given.value):
                raise HTTPException(422, message)
            if len(given.value) < len(question.choices):  # a choice left out would count as decided
                raise HTTPException(422, "Pick an option for every line, then save.")
            if given.value != question.answer:  # a second click must not add a second event
                store.add_answer(Answer(key=question.key, kind=question.kind, subject=question.subject,
                                        value=given.value), actor)
            return state()

    @app.post("/api/files/{sha}/undo")
    def post_undo(sha: str) -> State:
        with lock:
            try:
                store.undo(sha, actor)
            except KeyError:
                raise HTTPException(404, "That file is not there.") from None
            return state()

    def imported(sha: str, table: str) -> Table:
        for imp in store.active()[0]:
            for found in imp.tables:
                if imp.sha == sha and found.name == table:
                    return found
        raise HTTPException(404, "That table is not there.")

    @app.get("/api/files/{sha}/tables/{name}")
    def get_table(sha: str, name: str) -> Table:
        with lock:
            return imported(sha, name)

    @app.get("/api/files/{sha}/pages/{n}.png")
    def get_page(sha: str, n: int):
        with lock:
            if imported(sha, f"page {n}").kind != "form":  # a sheet may be called "page 1"
                raise HTTPException(404, "That page is not there.")
            return Response(page_png(store.file_bytes(sha), n), media_type="image/png")

    @app.get("/api/accuracy")
    def get_accuracy():
        return json.loads(results.read_text(encoding="utf-8")) if results.exists() else []

    @app.get("/api/export/{table}.csv")
    def get_csv(table: str):
        if table not in CSV_COLUMNS:
            raise HTTPException(404, "That table is not there.")
        with lock:
            data = _csv(current(), table)
        return Response(data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})

    return app
