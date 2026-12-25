import csv
import io
import json
import threading
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from kartoteka.app import _cell, create_app
from kartoteka.model import ModelError, Recorded
from kartoteka.models import ColumnPlan, TablePlan
from kartoteka.plan import RECORDINGS
from kartoteka.store import Store

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "packs" / "dev-1"
FIVE = ["clenove.xlsx", "platby.xlsx", "prihlasky.pdf", "stolni_tenis.csv", "treneri.xlsx"]


class Hand:
    """A model whose one-table plans are written by hand, by the file name in the text."""

    live_calls = 0

    def __init__(self, **plans):
        self.plans = plans
        self.saved = Recorded(RECORDINGS)

    def ask(self, task, text, answer):
        name = text.split("\n")[0].removeprefix("File: ").partition(".")[0]
        if name not in self.plans:
            return self.saved.ask(task, text, answer)
        if isinstance(self.plans[name], Exception):
            raise self.plans[name]
        columns = [ColumnPlan(column=i, field=field) for i, field in enumerate(self.plans[name])]
        return TablePlan(header_rows=[0], columns=columns, team_from_name=False)


def client(folder, model=None, results=None):
    store = Store(folder / "k.db")
    app = create_app(store, model or Recorded(RECORDINGS), "Jana", SAMPLE, results or folder / "results.json")
    return TestClient(app, base_url="http://127.0.0.1:8000"), store


def upload(web, *files):
    """Each file is a dev-1 name or (name, bytes)."""
    parts = [("files", (f, (SAMPLE / f).read_bytes()) if isinstance(f, str) else f) for f in files]
    reply = web.post("/api/files", files=parts)
    assert reply.status_code == 200, reply.text
    return reply.json()


def state(web):
    return web.get("/api/state").json()


def answer(web, question, value=None, sample=False):
    value = value or {choice["id"]: choice["options"][0]["id"] for choice in question["choices"]}
    return web.post("/api/answers?sample=1" if sample else "/api/answers", json={"key": question["key"], "value": value})


def sample_store(folder):
    return Store(folder / "k-sample.db")


def kinds(store):
    return [event.kind for event in store.history()]


def table(rows):
    return "".join(";".join(row) + "\n" for row in rows).encode("utf-8")


def test_drop_five_files(tmp_path):
    web, _ = client(tmp_path)
    reply = upload(web, *FIVE)
    assert reply["refused"] == []
    found = reply["state"]
    assert [f["name"] for f in found["files"]] == FIVE and all(f["replayed"] and f["active"] for f in found["files"])
    assert found["clean"]["members"] and found["clean"]["payments"] and found["clean"]["questions"]
    assert [e["actor"] for e in found["history"]] == ["Jana"] * 5
    assert found == state(web)


def test_sample_twice(tmp_path):
    web, _ = client(tmp_path)
    first = web.post("/api/sample").json()
    assert first["refused"] == [] and [f["name"] for f in first["state"]["files"]] == FIVE
    # pressed again (after a reload of the page, say), the button only opens the sample
    again = web.post("/api/sample").json()
    assert again == first and kinds(sample_store(tmp_path)) == ["import"] * 5


def test_broken_file_beside_good_ones(tmp_path):
    web, store = client(tmp_path, Hand(cut=ModelError("claude gave no usable answer"), odd=RuntimeError("boom")))
    reply = upload(web, ("notes.docx", b"x"), ("broken.xlsx", b"not a workbook"), ("new.csv", table([["a", "b"]])),
                   ("cut.csv", table([["c", "d"]])), ("odd.csv", table([["e", "f"]])),
                   ("big.csv", b"a;b\n" * (3 * 1024 * 1024)), "platby.xlsx")
    refused = {r["name"]: r["reason"] for r in reply["refused"]}
    assert list(refused) == ["notes.docx", "broken.xlsx", "new.csv", "cut.csv", "odd.csv", "big.csv"]
    assert all(reason.startswith(f"{name}: ") for name, reason in refused.items())
    assert "--live" in refused["new.csv"] and "over 10 MB" in refused["big.csv"]
    assert [f["name"] for f in reply["state"]["files"]] == ["platby.xlsx"] and kinds(store) == ["import"]


def test_too_much_at_once(tmp_path):
    web, store = client(tmp_path)
    reply = web.post("/api/files", files=[("files", ("big.csv", b"a" * (52 * 1024 * 1024)))])
    assert reply.status_code == 413 and kinds(store) == []


def test_old_tab(tmp_path):
    web, _ = client(tmp_path)
    found = web.post("/api/sample").json()["state"]
    store = sample_store(tmp_path)
    question = next(q for q in found["clean"]["questions"] if q["kind"] == "date_order")
    sha = next(f["sha"] for f in found["files"] if f["name"] == "stolni_tenis.csv")
    assert web.post(f"/api/files/{sha}/undo?sample=1").status_code == 200
    before = kinds(store)
    reply = answer(web, question, sample=True)
    assert reply.status_code == 409 and kinds(store) == before
    assert web.post(f"/api/files/{sha}/undo?sample=1").status_code == 404
    assert web.post("/api/files/nothing/undo?sample=1").status_code == 404
    assert kinds(store) == before


def test_history_is_readable_and_counts_what_comes_back(tmp_path):
    web, _ = client(tmp_path)
    found = upload(web, "stolni_tenis.csv")["state"]
    question = next(q for q in found["clean"]["questions"] if q["kind"] == "date_order")
    assert answer(web, question).status_code == 200
    web.post(f"/api/files/{found['files'][0]['sha']}/undo")
    texts = [e["text"] for e in upload(web, "stolni_tenis.csv")["state"]["history"]]
    assert texts == ["Imported stolni_tenis.csv (replay)", "Answered a question about the order of day and month",
                     "Undid stolni_tenis.csv", "Imported stolni_tenis.csv (replay), answers brought back: 1"]


def test_two_columns_one_field(tmp_path):
    web, store = client(tmp_path, Hand(two=["member.first_name", "member.first_name", "member.birth_date"]))
    rows = [["Jméno", "Druhé", "Datum narození"], ["Jan", "Novák", "3. 4. 2014"]]
    question = next(q for q in upload(web, ("two.csv", table(rows)))["state"]["clean"]["questions"]
                    if q["kind"] == "columns")
    reply = answer(web, question, {c["id"]: "member.first_name" for c in question["choices"]})
    assert reply.status_code == 422 and isinstance(reply.json()["detail"], str)
    assert answer(web, question, {"nothing": "here"}).status_code == 422
    # a card is one answer: a choice left out would count as decided
    assert answer(web, question, {question["choices"][0]["id"]: "nothing"}).status_code == 422
    assert kinds(store) == ["import"]


MEMBERS = ["member.first_name", "member.last_name", "member.birth_date", "member.phone", "enrolment.team",
           "payment.amount"]


def test_csv(tmp_path):
    web, _ = client(tmp_path, Hand(list=MEMBERS[:5]))
    rows = [["Jméno", "Příjmení", "Datum narození", "Telefon", "Tým"],
            ["Jan", "Novák", "3. 4. 2014", "777 123 456", "=1+1"],
            ["Eva", "Malá", "5. 6. 2015", "", '"@A;=2"'],
            ["Ota", "Bez", "", "", "A"]]
    upload(web, ("list.csv", table(rows)))

    def export(name):
        reply = web.get(f"/api/export/{name}.csv")
        assert reply.status_code == 200 and reply.content.startswith(b"\xef\xbb\xbf")
        assert reply.headers["content-disposition"] == f'attachment; filename="{name}.csv"'
        return list(csv.reader(io.StringIO(reply.content.decode("utf-8-sig"), newline="")))

    assert export("members") == [
        ["first_name", "last_name", "birth_date", "email", "phone", "guardian_name", "guardian_phone"],
        ["Eva", "Malá", "2015-06-05", "", "", "", ""],
        ["Jan", "Novák", "2014-04-03", "", "+420777123456", "", ""]]
    assert sorted(export("enrolments")[1:]) == [["Eva Malá", "2015-06-05", "'@A;'=2"],
                                                 ["Jan Novák", "2014-04-03", "'=1+1"]]
    assert export("payments") == [["member", "member_birth_date", "paid_on", "amount_czk"]]
    # quoted, so that a spreadsheet that splits at semicolons finds no formula inside a cell
    assert b'"\'@A;\'=2"' in web.get("/api/export/enrolments.csv").content
    assert web.get("/api/export/events.csv").status_code == 404


def test_no_formula_where_a_spreadsheet_splits_inside_a_cell():
    # Excel with ";" as its list separator ignores our quotes, so no piece of a cell may start a formula
    assert _cell("U11;=1+1;x") == "U11;'=1+1;x"
    assert _cell('x; "=1+1') == "x;' \"=1+1"
    assert _cell("Žáci\n=2+3") == "Žáci\n'=2+3"
    assert _cell("a\t-b\r\n@c;+420777123456") == "a\t'-b\r\n'@c;'+420777123456"
    assert _cell("=1;=2") == "'=1;'=2"
    assert _cell("U11; Praha - A") == "U11; Praha - A"
    assert _cell("+420777123456") == "+420777123456"


def test_csv_payments(tmp_path):
    web, _ = client(tmp_path)
    web.post("/api/sample")
    reply = web.get("/api/export/payments.csv?sample=1").content.decode("utf-8-sig")
    header, first, *_ = list(csv.reader(io.StringIO(reply, newline="")))
    assert header == ["member", "member_birth_date", "paid_on", "amount_czk"]
    assert " " in first[0] and first[3].endswith(".00") and float(first[3]) > 0


def test_foreign_origin(tmp_path):
    web, store = client(tmp_path)
    paths = [("GET", "/"), ("GET", "/app.mjs"), ("GET", "/api/state"), ("GET", "/api/accuracy"),
             ("GET", "/api/export/members.csv"), ("GET", "/api/files/x/tables/y"), ("GET", "/api/files/x/pages/1.png"),
             ("POST", "/api/files"), ("POST", "/api/sample"), ("POST", "/api/answers"), ("POST", "/api/files/x/undo")]
    for method, path in paths:
        for headers in ({"origin": "http://evil.example"}, {"origin": "null"}, {"origin": "http://127.0.0.1:9999"},
                        {"host": "evil.example"}, {"host": "127.0.0.1.evil.example:8000"}):
            assert web.request(method, path, headers=headers).status_code == 403, (method, path, headers)
    assert kinds(store) == []
    assert web.get("/api/state", headers={"origin": "http://127.0.0.1:8000"}).status_code == 200
    local = {"host": "localhost:8000", "origin": "http://localhost:8000"}
    assert web.get("/api/state", headers=local).status_code == 200
    assert web.get("/docs").status_code == 404 and web.get("/openapi.json").status_code == 404


def test_undo_middle(tmp_path):
    three = ["clenove.xlsx", "stolni_tenis.csv", "platby.xlsx"]
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    web, store = client(tmp_path / "a")
    upload(web, *three)
    for _ in range(3):  # an answer can bring a new question
        for question in state(web)["clean"]["questions"]:
            if question["answer"] is None:
                answer(web, question)
    before = state(web)
    middle = next(f["sha"] for f in before["files"] if f["name"] == three[1])
    undone = web.post(f"/api/files/{middle}/undo").json()["clean"]

    other, without = client(tmp_path / "b")
    upload(other, three[0], three[2])
    for given in store.active()[1].values():
        without.add_answer(given, "Jana")
    assert undone == state(other)["clean"] != before["clean"]
    assert upload(web, three[1])["state"]["clean"] == before["clean"]


def test_at_once(tmp_path):
    web, store = client(tmp_path)

    def together(work):
        threads = [threading.Thread(target=work) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    with web:
        together(lambda: upload(web, "stolni_tenis.csv"))
        question = next(q for q in state(web)["clean"]["questions"] if q["kind"] == "date_order")
        together(lambda: answer(web, question))
    assert kinds(store) == ["import", "answer"]


def test_source_of_a_value(tmp_path):
    web, _ = client(tmp_path)
    files = {f["name"]: f["sha"] for f in web.post("/api/sample").json()["state"]["files"]}
    grid = web.get(f"/api/files/{files['clenove.xlsx']}/tables/List1?sample=1").json()
    assert grid["kind"] == "grid" and grid["rows"][0][0]["at"].startswith("A")
    page = web.get(f"/api/files/{files['prihlasky.pdf']}/pages/1.png?sample=1")
    assert page.headers["content-type"] == "image/png" and page.content.startswith(b"\x89PNG")
    for path in (f"/api/files/{files['clenove.xlsx']}/tables/no", "/api/files/no/tables/List1",
                 f"/api/files/{files['prihlasky.pdf']}/pages/99.png", f"/api/files/{files['clenove.xlsx']}/pages/1.png",
                 "/api/files/no/pages/1.png"):
        assert web.get(path + "?sample=1").status_code == 404, path


def test_page_files_and_accuracy(tmp_path):
    web, _ = client(tmp_path)
    for path, kind in (("/", "text/html"), ("/app.mjs", "text/javascript"), ("/view.mjs", "text/javascript"),
                       ("/style.css", "text/css")):
        reply = web.get(path)
        assert reply.status_code == 200 and reply.headers["content-type"].startswith(kind), path
    # another page must not show this one in a frame, where a click would undo a file
    assert web.get("/").headers["content-security-policy"] == "frame-ancestors 'none'"
    assert web.get("/api/accuracy").json() == []
    shown = [{"club": "dev-1", "group": "development", "system": 1, "shares": {}, "counts": {}}]
    (tmp_path / "results.json").write_text(json.dumps(shown), encoding="utf-8", newline="\n")
    assert web.get("/api/accuracy").json() == shown


def own_csv(name="Zora"):
    rows = [["Jméno", "Příjmení", "Datum narození"], [name, "Vlastní", "3. 4. 2014"]]
    return ("own.csv", table(rows))


OWN = dict(own=["member.first_name", "member.last_name", "member.birth_date"])


def members(found):
    return sorted(m["fields"]["last_name"]["value"] for m in found["clean"]["members"])


def test_sample_and_own_files_never_share_tables(tmp_path):
    web, store = client(tmp_path, Hand(**OWN))
    sample = web.post("/api/sample").json()["state"]
    assert sample["sample"] is True
    found = upload(web, own_csv())["state"]  # with the sample open, an upload goes into the own history
    assert found["sample"] is False and [f["name"] for f in found["files"]] == ["own.csv"]
    assert members(found) == ["Vlastní"] and kinds(store) == ["import"]
    assert "Vlastní" not in web.get("/api/export/members.csv?sample=1").content.decode("utf-8-sig")
    assert "Vlastní" not in members(web.get("/api/state?sample=1").json())
    # own files first, then the sample button
    again = web.post("/api/sample").json()["state"]
    assert again["sample"] is True and [f["name"] for f in again["files"]] == FIVE
    assert state(web) == found


def test_a_sample_file_does_not_join_a_real_club(tmp_path):
    web, store = client(tmp_path, Hand(**OWN))
    upload(web, own_csv())
    reply = upload(web, "platby.xlsx")
    assert [r["name"] for r in reply["refused"]] == ["platby.xlsx"] and kinds(store) == ["import"]


def test_history_that_already_holds_the_sample(tmp_path):
    web, store = client(tmp_path, Hand(**OWN))
    upload(web, *FIVE)  # as an earlier version's sample button left it
    found = state(web)
    assert found["holds_sample"] is True and found["sample"] is False
    reply = upload(web, own_csv())
    assert "sample" in reply["refused"][0]["reason"] and "Undo" in reply["refused"][0]["reason"]
    assert kinds(store) == ["import"] * 5  # nothing is removed without being asked
    for file in found["files"]:
        web.post(f"/api/files/{file['sha']}/undo")
    after = upload(web, own_csv())
    assert after["refused"] == [] and members(after["state"]) == ["Vlastní"]
    assert after["state"]["holds_sample"] is False


class Live:
    """A live model that reads `good` tables and then fails with a message that quotes the file."""

    def __init__(self, good):
        self.good, self.live_calls = good, 0

    def ask(self, task, text, answer):
        self.live_calls += 1
        if self.live_calls > self.good:
            raise ModelError(f"not a plan: {text}")
        return TablePlan(header_rows=[0], columns=[], team_from_name=False)


def test_a_failed_live_import_leaves_no_answer_and_logs_nothing_of_the_file(tmp_path, caplog):
    book = openpyxl.Workbook()
    book.active.append(["Jméno", "Tajný"])
    book.create_sheet("Druhý").append(["Jméno", "Skrytá"])
    out = io.BytesIO()
    book.save(out)
    for good, saved in ((1, 0), (2, 2)):
        live = tmp_path / f"live{good}"
        (tmp_path / str(good)).mkdir()
        web, store = client(tmp_path / str(good), Recorded(tmp_path / "none", Live(good), live))
        reply = upload(web, ("secret.xlsx", out.getvalue()))
        assert len(list(live.glob("*.json"))) == saved and len(kinds(store)) == saved // 2
        assert bool(reply["refused"]) == (saved == 0)
    assert "ModelError at " in caplog.text and "Tajný" not in caplog.text and "Skrytá" not in caplog.text
