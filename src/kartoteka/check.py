"""Decides which parts of a plan to trust: one class per row, the data rows, and what to ask."""

from kartoteka.models import Answer, Checked, Import


def check(imp: Import, answers: dict[str, Answer]) -> Checked:
    raise NotImplementedError
