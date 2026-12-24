import json
import subprocess

import pytest

from kartoteka import model
from kartoteka.models import Strict


class Reply(Strict):
    word: str


class Fake:
    live_calls = 0

    def ask(self, task, text, answer):
        self.live_calls += 1
        return answer(word="Vrba")


def no_subprocess(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("claude was called")

    monkeypatch.setattr(subprocess, "run", fail)


def test_replay(tmp_path, monkeypatch):
    no_subprocess(monkeypatch)
    with pytest.raises(model.MissingRecording, match="--live"):
        model.Recorded(tmp_path).ask("plan", "text", Reply)

    fake = Fake()
    recording = model.Recorded(tmp_path, live=fake)
    assert recording.ask("plan", "Šimek", Reply) == recording.ask("plan", "Šimek", Reply) == Reply(word="Vrba")
    assert fake.live_calls == recording.live_calls == 1

    [path] = tmp_path.iterdir()
    assert len(path.stem) == 16 and b"\r" not in path.read_bytes()
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "model": model.MODEL, "task": "plan", "text": "Šimek", "answer": {"word": "Vrba"}}
    replay = model.Recorded(tmp_path)
    assert replay.ask("plan", "Šimek", Reply) == Reply(word="Vrba") and replay.live_calls == 0
    with pytest.raises(model.MissingRecording):
        replay.ask("plan", "other text", Reply)


def test_claude_cli_command(monkeypatch):
    """The command the PLAN names: no tools, no settings, no memory, an empty folder, text on stdin."""
    seen = {}

    def run(command, **kwargs):
        seen.update(kwargs, command=command, files=list(__import__("os").listdir(kwargs["cwd"])))
        out = json.dumps({"is_error": False, "structured_output": {"word": "Vrba"}})
        return subprocess.CompletedProcess(command, 0, out, "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    cli = model.ClaudeCli()
    assert cli.ask("Do it.", "Šimek", Reply) == Reply(word="Vrba") and cli.live_calls == 1
    command = seen["command"]
    assert command[1] == "-p" and seen["input"] == "Do it.\n\nŠimek" and seen["files"] == []
    for flag, value in [("--model", model.MODEL), ("--output-format", "json"), ("--system-prompt", model.SYSTEM),
                        ("--tools", ""), ("--setting-sources", "")]:
        assert command[command.index(flag) + 1] == value
    assert {"--strict-mcp-config", "--no-session-persistence", "--json-schema"} <= set(command)
    assert seen["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" and "ANTHROPIC_API_KEY" not in seen["env"]
    assert seen["encoding"] == "utf-8"


@pytest.mark.parametrize("code, out", [(1, ""), (0, "not json"), (0, '{"is_error": true, "result": "limit"}'), (0, "{}")])
def test_claude_cli_failure(monkeypatch, code, out):
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, code, out, ""))
    with pytest.raises(model.ModelError):
        model.ClaudeCli().ask("t", "x", Reply)
