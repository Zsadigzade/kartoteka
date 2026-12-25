"""The evaluation run: results.json, wrong.csv and the README table. Only development clubs or copies of one."""

import json
import random
import shutil
import unicodedata
from pathlib import Path

import pytest
from test_generate import PACKS

from evals import run
from evals.baselines import TASK
from evals.score import Output
from evals.truth import load_truth
from kartoteka.model import MissingRecording, ModelError, Recorded
from kartoteka.plan import RECORDINGS
from kartoteka.read import club_files, file_order

ROOT = Path(__file__).parents[1]
FILES = ("evals/results.json", "evals/wrong.csv", "README.md")


def lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")  # a checkout may change the line ends


def committed() -> list[dict]:
    return json.loads((ROOT / "evals" / "results.json").read_text(encoding="utf-8"))


def of(results: list[dict], club: str) -> dict[int, dict]:
    return {entry["system"]: entry for entry in results if entry["club"] == club}


def copy_club(folder: Path, club: str) -> Path:
    shutil.copytree(PACKS / "dev-1", folder / club)
    return folder


def measure(tmp_path, clubs, packs=PACKS, model=None) -> tuple[list[dict], int]:
    code = run.run(clubs, packs, tmp_path, model or Recorded(RECORDINGS))
    return json.loads((tmp_path / "evals" / "results.json").read_text(encoding="utf-8")), code


def test_readme_equals_results():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.split(run.START)[1].split(run.END)[0] == f"\n{run.table(committed())}"


def test_replay_rebuilds_results(tmp_path):
    clubs = sorted({entry["club"] for entry in committed()})  # a club is in the file once its answers are recorded
    shutil.copy(ROOT / "README.md", tmp_path / "README.md")
    measure(tmp_path, clubs)
    for name in FILES:
        assert lf(tmp_path / name) == lf(ROOT / name), name


def test_counts():
    entries = committed()
    assert {(e["club"], e["system"]) for e in entries} >= {(c, s) for c in ("dev-1", "dev-2") for s in range(1, 6)}
    for entry in entries:
        shares = entry["shares"]
        if not shares or shares["eligible"] is None or shares["right"] is None:
            continue
        eligible = shares["eligible"][0]
        counted = sum((shares[name] or (0, 0))[0] for name in ("right", "asked", "unresolved"))
        wrong = eligible - counted  # eligible fields that only got a wrong value
        assert 0 <= wrong <= (shares["silent errors"] or (0, 0))[0], (entry["club"], entry["system"])


def test_heldout_prints_no_value(tmp_path, capsys):
    packs = copy_club(tmp_path / "packs", "heldout-1")
    keep = {"club": "dev-2", "group": "development", "system": 1, "shares": {}, "counts": {}}
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "results.json").write_text(json.dumps([keep]), encoding="utf-8", newline="\n")
    results, code = measure(tmp_path, run.CLUBS["heldout"], packs)
    out = capsys.readouterr().out
    assert code == 1  # three of the four clubs are not there
    assert [e for e in results if e["club"] == "dev-2"] == [keep]  # only the clubs asked for are replaced
    assert {e["group"] for e in results if e["club"] == "heldout-1"} == {"generated"}
    assert all(e["shares"] for e in of(results, "heldout-1").values())
    assert all(not e["shares"] and "missing" in e["note"] for e in of(results, "independent").values())
    truth = load_truth(PACKS / "dev-1")
    secret = {value for person in truth.people for value in [*person.fields.values(), *person.teams]}
    secret |= {cell.raw for cell in truth.cells} | {cell.label for cell in truth.cells if cell.label}
    secret |= {path.name for path in (PACKS / "dev-1").iterdir()}
    assert [value for value in secret if len(value) > 3 and value in out] == []
    assert "heldout-1 system 5: eligible" in out


def test_one_failing_system_is_missing_and_prints_no_content(tmp_path, capsys, monkeypatch):
    def broken(truth):
        raise ValueError("Petr Dvořák")

    monkeypatch.setattr(run, "reachable", broken)  # only system 4 needs it
    results, code = measure(tmp_path, ["dev-1"])
    out = capsys.readouterr().out
    assert code == 1 and "Petr" not in out and "ValueError at test_results.py:" in out
    assert of(results, "dev-1")[4] == {"club": "dev-1", "group": "development", "system": 4, "shares": {},
                                       "counts": {}, "note": "missing (ValueError)"}
    assert all(of(results, "dev-1")[n]["shares"] for n in (1, 2, 3, 5))
    assert "missing (ValueError)" in (tmp_path / "README.md").read_text(encoding="utf-8")


class NoOnePrompt:
    """The recorded model, but the one-prompt call fails."""

    live_calls = 0

    def __init__(self, folder: Path, error: Exception):
        self.folder, self.error, self.saved, self.asked = folder, error, Recorded(RECORDINGS), 0

    def ask(self, task, text, answer):
        if answer is not Output:
            return self.saved.ask(task, text, answer)
        self.asked += 1
        raise self.error


def test_unreadable_one_prompt_is_tried_twice_then_na(tmp_path, capsys):
    error = ModelError("claude gave no usable answer")
    error.__cause__ = ValueError("Petr Dvořák")
    model = NoOnePrompt(tmp_path / "recordings", error)
    results, code = measure(tmp_path, ["dev-1"], model=model)
    two = of(results, "dev-1")[2]
    assert model.asked == 2 and code == 0 and two["note"] == run.REFUSED
    assert set(two["shares"].values()) == set(two["counts"].values()) == {None}
    assert "Petr" not in capsys.readouterr().out
    first = lf(tmp_path / "evals" / "results.json")
    replay = NoOnePrompt(tmp_path / "recordings", MissingRecording("no saved answer"))
    measure(tmp_path, ["dev-1"], model=replay)  # a replay knows it was refused
    assert lf(tmp_path / "evals" / "results.json") == first


def test_a_model_that_did_not_run_is_missing_not_refused(tmp_path):
    model = NoOnePrompt(tmp_path / "recordings", ModelError("claude did not run"))
    results, code = measure(tmp_path, ["dev-1"], model=model)
    assert model.asked == 1 and code == 1 and not (tmp_path / "recordings").exists()
    assert of(results, "dev-1")[2]["note"] == "missing (ModelError)"


def shares(**given) -> dict:
    found = {"right": [95, 100], "silent errors": [1, 100], "wrong merges": [0, 9], "wrong splits": [0, 9],
             "wrong payment owners": None, "payments without owner": None, "wrong proofs": [0, 9],
             "planted cases asked": [6, 6]}
    return found | {name.replace("_", " "): value for name, value in given.items()}


def goals(five: dict, one: dict | None = None, counts=(12, 20), four: dict | None = None) -> list[str]:
    counts = dict(zip(("question cards", "single decisions"), counts))
    entries = {1: one or shares(silent_errors=[1, 100]), 2: shares(), 3: shares(), 4: four or shares(), 5: five}
    of_club = {n: {"club": "heldout-1", "group": "generated", "system": n, "shares": s, "counts": counts}
               for n, s in entries.items()}
    return run.goals(of_club)


@pytest.mark.parametrize("case, missed", [
    (dict(five=shares()), []),
    (dict(five=shares(right=[94, 100])), [0]),
    (dict(five=shares(wrong_splits=[1, 9])), [1]),
    (dict(five=shares(payments_without_owner=[1, 9])), [1]),
    (dict(five=shares(), four=shares(silent_errors=[2, 100])), [2, 3]),
    (dict(five=shares(), one=shares(silent_errors=None)), [3]),  # a system that exported nothing made no error
    (dict(five=shares(planted_cases_asked=[5, 6])), [4]),
    (dict(five=shares(), counts=(13, 20)), [5]),
    (dict(five=shares(), counts=(12, 21)), [5]),
    (dict(five=shares(planted_cases_asked=None), counts=(0, 0)), []),
    (dict(five=shares(planted_cases_asked=None), counts=(1, 1)), [4]),
])
def test_goals(case, missed):
    lines = goals(**case)
    assert [i for i, line in enumerate(lines) if line.startswith("- missed")] == missed
    assert all(line.startswith(("- met: ", "- missed: ", "- not measured: ")) for line in lines)


def test_goals_say_na_where_nothing_was_exported():
    nothing = shares(silent_errors=None)
    lines = goals(five=shares(silent_errors=[0, 100]), one=nothing, four=nothing)
    # before answers nothing was exported, so the goal "before and after" is not met: it was not measured
    assert lines[2].endswith("(n/a, 0/100)") and lines[2].startswith("- not measured: ")
    assert lines[3].endswith("(n/a, 0/100, system 1: n/a, system 2: 1/100)") and lines[3].startswith("- not measured: ")
    broken = goals(five=shares(silent_errors=[2, 100]), four=nothing)  # a measured stage that fails is still missed
    assert [line.startswith("- missed: ") for line in broken[2:4]] == [True, True]
    assert "wrong payment owners n/a" in lines[1] and "0/1," not in "".join(lines)
    none = goals(five=nothing, four=nothing)
    assert [line.startswith("- not measured: ") for line in none[2:4]] == [True, True]


def test_readme_parts():
    text = run.table([{"club": club, "group": group, "system": 4, "shares": {"right": [1, 2], "no question needed": [2, 2]},
                       "counts": {}} for club, group in (("dev-1", "development"), ("independent", "independent"))])
    assert text.index("independent") < text.index("dev-1") and "generated" not in text.lower()
    assert "1/2 (no question needed 2/2)" in text


ORDERED = ["Atletika.xlsx", "Evidence členů.xlsx", "orientak.csv", "Přihlášky.pdf", "Uhrazené.xlsx"]


def test_a_clubs_files_have_one_order_on_every_system(tmp_path, monkeypatch):
    for name in ORDERED:  # as macOS may hand them over: a letter and its accent apart
        (tmp_path / unicodedata.normalize("NFD", name)).write_bytes(b"x")
    (tmp_path / "truth.json").write_bytes(b"{}")
    listed, pick = Path.iterdir, random.Random(9)
    monkeypatch.setattr(Path, "iterdir", lambda folder: iter(pick.sample(list(listed(folder)), 6)))
    for _ in range(20):
        assert [name for name, path in club_files(tmp_path) if path.read_bytes() == b"x"] == ORDERED


def test_the_saved_one_prompt_answers_have_that_order():
    found = 0
    for path in RECORDINGS.glob("*.json"):
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("task") != TASK:
            continue
        names = list(dict.fromkeys(line.partition("|")[0] for line in saved["text"].split("\n") if "|" in line))
        names = [name for name in names if Path(name).suffix in (".xlsx", ".csv", ".pdf")]
        assert names == sorted(names, key=file_order), path.name
        found += 1
    assert found >= 6


def test_the_page_names_the_systems_as_the_readme_does():
    page = (ROOT / "src" / "kartoteka" / "page" / "view.mjs").read_text(encoding="utf-8")
    for number, name in run.SYSTEMS.items():
        assert f'{number}: "{name}"' in page


@pytest.mark.parametrize("missing", [{1: True}, {2: True}, {1: True, 2: True}])
def test_fewer_silent_errors_is_not_met_without_both_baselines(missing):
    entries = {n: {"club": "heldout-1", "group": "generated", "system": n, "shares": shares(),
                   "counts": {"question cards": 0, "single decisions": 0}} for n in range(1, 6)}
    for n in missing:
        entries[n] |= {"shares": {}, "note": "missing (MissingRecording)"}
    assert run.goals(entries)[3].startswith("- not measured: ")
    for n in (4, 5):
        entries[n]["shares"] = shares(silent_errors=[0, 100])
    entries[2] = entries[1] | {"system": 2, "shares": shares(silent_errors=None)}  # exported nothing: no rate either
    entries[1] = entries[3] | {"system": 1}
    assert run.goals(entries)[3].startswith("- not measured: ")


def test_no_mistake_is_not_met_when_there_was_nothing_to_count():
    entries = {n: {"club": "heldout-1", "group": "generated", "system": n, "shares": shares(),
                   "counts": {"question cards": 0, "single decisions": 0}} for n in range(1, 6)}
    entries[5]["shares"] = shares() | {"wrong payment owners": None, "payments without owner": None}
    assert run.goals(entries)[1].startswith("- not measured: ")
