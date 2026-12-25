"""python -m evals.run dev|heldout [--live]: measures the five systems and writes the results.

The hidden clubs are measured with this before anybody may see them, so it prints club names, measure
names, counts and error types only, never a value, a name or a header.
"""

import argparse
import csv
import hashlib
import io
import json
import logging
import sys
import traceback
import warnings
from functools import cache
from pathlib import Path

from evals.baselines import guess, one_prompt
from evals.generate import reachable
from evals.score import Output, first_answer, output_of, resolve, score, true_answer
from evals.truth import load_truth
from kartoteka.build import build
from kartoteka.check import check
from kartoteka.model import ClaudeCli, MissingRecording, ModelError, Recorded
from kartoteka.models import Import
from kartoteka.plan import RECORDINGS, import_file
from kartoteka.read import club_files, read

ROOT = Path(__file__).parents[1]
CLUBS = {"dev": ["dev-1", "dev-2"], "heldout": ["heldout-1", "heldout-2", "heldout-3", "independent"]}
GROUPS = {"generated": "Generated held-out clubs", "independent": "Independent club",
          "development": "Development clubs"}
SYSTEMS = {1: "header matching, first option", 2: "one prompt with all rows", 3: "this tool, first option",
           4: "this tool, before answers", 5: "this tool, after true answers"}
COLUMNS = ["right", "asked", "unresolved", "silent errors", "wrong merges", "wrong splits", "wrong payment owners",
           "payments without owner", "complete members", "complete payments", "planted cases asked", "question cards",
           "single decisions"]
MISTAKES = ["wrong merges", "wrong splits", "wrong payment owners", "payments without owner", "wrong proofs"]
START, END = "<!-- results -->", "<!-- /results -->"
NEW_README = f"""# kartoteka

A club hands over five messy files; kartoteka makes three clean tables, shows where every value came from and asks \
when it is unsure.

{START}
{END}
"""
NO_QUESTION = ('"No question needed" is counted from the answer key alone: the fields that stand undamaged and need no '
               "answer about who somebody is. It does not check that this program can read them (it refuses a phone "
               "with a foreign prefix, for one) and does not count rows that wait because a column header is unknown, "
               "so it is not a share this program could reach.")
REFUSED = "the model's answer could not be read, also on a second try"
UNREADABLE = (ValueError, KeyError, AttributeError)  # what ClaudeCli chains to a reply it cannot read


class Unreadable(Exception):
    pass


def _place(error: Exception) -> str:
    """File and line in this project; the message may hold content, so it is never shown."""
    frames = traceback.extract_tb(error.__traceback__)
    ours = [f for f in frames if Path(f.filename).is_relative_to(ROOT) and "site-packages" not in f.filename]
    frame = (ours or frames)[-1]
    return f"{Path(frame.filename).name}:{frame.lineno}"


def _systems(folder: Path, model) -> dict:
    """One function per system, each returning its Score. Nothing is read or asked before one is called."""
    truth = cache(lambda: load_truth(folder))
    files = cache(lambda: {name: path.read_bytes() for name, path in club_files(folder)})
    planned = []  # one planning run for systems 3 to 5, also when it fails

    def tool() -> list[Import]:
        if not planned:
            try:
                planned.append([import_file(name, data, model) for name, data in files().items()])
            except Exception as error:
                planned.append(error)
        if isinstance(planned[0], Exception):
            raise planned[0]
        return planned[0]

    def guessed() -> list[Import]:
        found = []
        for name, data in files().items():
            tables, not_read = read(name, data)
            found.append(Import(sha=hashlib.sha256(data).hexdigest(), file_name=name, tables=tables,
                                plans=guess(name, tables), not_read=not_read, replayed=True))
        return found

    def scored(imports, clean, answers, seen):
        return score(truth(), output_of(clean), clean, [check(imp, answers) for imp in imports], seen)

    def resolved(imports, answerer):
        done = resolve(imports, answerer)
        return scored(imports, done.clean, done.answers, done.seen)

    def one():
        tables = {name: read(name, data)[0] for name, data in files().items()}
        marker = model.folder / f"refused-{folder.name}.json"  # without it a replay could not tell a refusal apart
        for last in (False, True):
            try:
                output = one_prompt(tables, model)
                break
            except MissingRecording:
                if marker.exists():
                    raise Unreadable from None
                raise
            except ModelError as error:
                if not isinstance(error.__cause__, UNREADABLE):
                    raise  # claude did not run or said no: run again later
                if last:
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.write_text(json.dumps({"refused": REFUSED}) + "\n", encoding="utf-8", newline="\n")
                    raise Unreadable from None
        marker.unlink(missing_ok=True)
        return score(truth(), output, None, [], [])

    def before():
        clean = build(tool(), {})
        result = scored(tool(), clean, {}, clean.questions)
        if eligible := result.shares["eligible"]:
            result.shares["no question needed"] = (reachable(truth()), eligible[0])
        return result

    return {1: lambda: resolved(guessed(), first_answer), 2: one, 3: lambda: resolved(tool(), first_answer),
            4: before, 5: lambda: resolved(tool(), lambda question: true_answer(truth(), question))}


def measure(club: str, folder: Path, model) -> tuple[list[dict], list[list]]:
    """The club's lines of results.json and of wrong.csv."""
    group = "development" if club.startswith("dev-") else "independent" if club == "independent" else "generated"
    entries, wrong = [], []
    for number, system in _systems(folder, model).items():
        entry = {"club": club, "group": group, "system": number, "shares": {}, "counts": {}}
        try:
            result = system()
            entry |= {"shares": result.shares, "counts": result.counts}
            wrong += [[club, number, p.reason, "; ".join(f"{c.file_name}|{c.table}|{c.at}" for c in p.cells)]
                      for p in result.wrong]
        except Unreadable:
            empty = score(load_truth(folder), Output(members=[], payments=[]), None, [], [])
            entry |= {"shares": dict.fromkeys(empty.shares), "counts": dict.fromkeys(empty.counts), "note": REFUSED}
        except Exception as error:
            entry["note"] = f"missing ({type(error).__name__})"
            print(f"{club} system {number}: missing, {type(error).__name__} at {_place(error)}", flush=True)
        if entry["shares"]:
            found = (entry["shares"] | entry["counts"]).items()
            said = ", ".join(f"{name} {_said(value)}" for name, value in found)
            print(f"{club} system {number}: {said}", flush=True)
        entries.append(entry)
    return entries, wrong


def _said(value) -> str:
    if value is None:
        return "n/a"
    return str(value) if isinstance(value, int) else f"{value[0]}/{value[1]}"


def _rate(entry: dict, name: str) -> tuple[int, int]:
    return tuple(entry["shares"].get(name) or (0, 1))  # nothing to count: no error


def goals(of: dict[int, dict]) -> list[str]:
    """The SPEC's goals for one generated held-out club, from its entries by system."""
    five, four = of[5], of[4]

    def line(met: bool, goal: str, found: str, measured: bool = True) -> str:
        if not measured:
            return f"- not measured: {goal}" + (f" ({found})" if both else "")
        return f"- {'met' if met else 'missed'}: {goal} ({found})"

    done, both = bool(five["shares"]), bool(five["shares"] and four["shares"])
    right, all_right = _rate(five, "right")
    lines = [line(right * 100 >= 95 * all_right, "at least 95% of eligible fields right after true answers",
                  f"{right}/{all_right}", done)]
    mistakes = {name: five["shares"].get(name) for name in MISTAKES}
    clean = not any(_rate(five, name)[0] for name in MISTAKES)
    lines.append(line(clean, "no wrong merge, split, payment owner or proof and no payment without owner after true "
                      "answers", ", ".join(f"{name} {found[0] if found else 'n/a'}" for name, found in mistakes.items()),
                      done and (not clean or all(mistakes.values()))))
    tool = [_rate(entry, "silent errors") for entry in (four, five)]
    exported = [entry["shares"].get("silent errors") for entry in (four, five)]
    said = ", ".join(map(_said, exported))  # n/a: nothing exported, so nothing was measured
    # a stage that exported nothing has no error rate: the goal can be missed by the other stage, never met
    low = all(part * 100 <= whole for part, whole in tool)
    lines.append(line(low, "silent errors at most 1%, before and after answers", said,
                      both and (all(exported) or not low)))
    others = {n: _rate(of[n], "silent errors") for n in (1, 2) if of[n]["shares"] and "note" not in of[n]}
    theirs = (f"system {n}: {_said(of[n]['shares'].get('silent errors') if n in others else None)}" for n in (1, 2))
    fewer = all(a * d <= c * b for a, b in tool for c, d in others.values())
    rated = all(n in others and of[n]["shares"].get("silent errors") for n in (1, 2))  # or it cannot be met
    lines.append(line(fewer, "silent errors never more than systems 1 and 2", ", ".join([said, *theirs]),
                      both and (not fewer or all(exported) and rated)))
    cards, decisions = five["counts"].get("question cards"), five["counts"].get("single decisions")
    said = f"{cards} cards, {decisions} decisions"
    planted = five["shares"].get("planted cases asked")
    if done and planted is None:  # a clean club has no planted case
        return [*lines, line(cards == 0, "no question in a clean club", said)]
    asked, cases = planted or (0, 0)
    lines.append(line(asked == cases, "all six planted cases asked", f"{asked}/{cases}", done))
    return [*lines, line(done and cards <= 12 and decisions <= 20,
                         "at most 12 question cards with at most 20 single decisions", said, done)]


def table(results: list[dict]) -> str:
    """The README's results, from the lines of results.json alone."""
    lines = []
    for group, title in GROUPS.items():
        clubs = sorted({entry["club"] for entry in results if entry["group"] == group})
        if not clubs:
            continue
        lines += [f"### {title}", ""]
        for club in clubs:
            of = {entry["system"]: entry for entry in results if entry["club"] == club}
            lines += [f"**{club}**", "", f"| System | {' | '.join(COLUMNS)} |", "|---" * (len(COLUMNS) + 1) + "|"]
            notes = []
            for number, entry in sorted(of.items()):
                values = entry["shares"] | entry["counts"]
                gone = entry.get("note", "").startswith("missing")
                cells = ["missing" if gone else _said(values.get(name)) for name in COLUMNS]
                if free := values.get("no question needed"):
                    cells[0] += f" (no question needed {_said(free)})"
                lines.append(f"| {number} {SYSTEMS[number]} | {' | '.join(cells)} |")
                if "note" in entry:
                    notes += [f"System {number}: {entry['note']}.", ""]
            lines += ["", *notes]
            if group == "generated" and {1, 2, 4, 5} <= of.keys():
                lines += ["Goals:", "", *goals(of), ""]
    return "\n".join([*lines, NO_QUESTION, ""])


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def run(clubs: list[str], packs: Path, out: Path, model) -> int:
    """Replaces these clubs in the results, wrong values and README under `out`. 1 = a system is missing."""
    results_at, wrong_at, readme_at = out / "evals" / "results.json", out / "evals" / "wrong.csv", out / "README.md"
    results, wrong = [], []
    if results_at.exists():
        results = [e for e in json.loads(results_at.read_text(encoding="utf-8")) if e["club"] not in clubs]
    if wrong_at.exists():
        rows = csv.reader(io.StringIO(wrong_at.read_text(encoding="utf-8")))
        wrong = [row for row in list(rows)[1:] if row[0] not in clubs]
    code = 0
    for club in clubs:
        entries, rows = measure(club, packs / club, model)
        results += entries
        wrong += rows
        code |= any(e.get("note", "").startswith("missing") for e in entries)

    results.sort(key=lambda e: (e["club"], e["system"]))
    _write(results_at, "[\n" + ",\n".join(json.dumps(e, ensure_ascii=False) for e in results) + "\n]\n")
    sheet = io.StringIO()
    writer = csv.writer(sheet, lineterminator="\n")
    writer.writerow(["club", "system", "reason", "cells"])
    writer.writerows(sorted(wrong, key=lambda row: (row[0], int(row[1]), row[2], row[3])))
    _write(wrong_at, sheet.getvalue())

    readme = readme_at.read_text(encoding="utf-8") if readme_at.exists() else NEW_README
    head, rest = readme.split(START)
    shown = json.loads(results_at.read_text(encoding="utf-8"))
    _write(readme_at, f"{head}{START}\n{table(shown)}{END}{rest.split(END)[1]}")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run")
    parser.add_argument("which", choices=CLUBS)
    parser.add_argument("--live", action="store_true", help="ask the model when no answer is saved")
    parser.add_argument("--packs", type=Path, default=ROOT / "packs", help="the folder of the clubs")
    parser.add_argument("--out", type=Path, default=ROOT, help="where evals/ and README.md are written")
    args = parser.parse_args(argv)
    model = Recorded(RECORDINGS, ClaudeCli() if args.live else None)
    code = run(CLUBS[args.which], args.packs, args.out, model)
    print(f"live calls: {model.live_calls}")
    return code


if __name__ == "__main__":
    warnings.simplefilter("ignore")  # a library's warning or log line may quote a file
    logging.disable(logging.CRITICAL)
    try:
        sys.exit(main())
    except Exception as error:
        print(f"stopped: {type(error).__name__} at {_place(error)}")
        sys.exit(2)
