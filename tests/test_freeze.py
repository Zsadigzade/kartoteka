"""The held-out packs were frozen before the code they measure was written."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TAG = "heldout-frozen"


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8")


def test_freeze():
    if not shutil.which("git"):  # a downloaded zip on a machine without git
        pytest.skip("git is not installed")
    tag = git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}^{{commit}}")
    if tag.returncode:
        pytest.skip(f"no tag {TAG} yet")
    for module in ("plan", "check", "build"):
        added = git("log", "--diff-filter=A", "--reverse", "--format=%H", "--", f"src/kartoteka/{module}.py")
        if first := added.stdout.split():
            assert first[0] != tag.stdout.strip(), module
            assert git("merge-base", "--is-ancestor", TAG, first[0]).returncode == 0, module
    packs = [f"packs/{name}" for name in ("heldout-1", "heldout-2", "heldout-3", "independent")]
    assert all(git("ls-tree", TAG, pack).stdout for pack in packs)
    assert git("diff", "--quiet", TAG, "--", *packs).returncode == 0
