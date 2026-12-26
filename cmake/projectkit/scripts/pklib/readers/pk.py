"""Another project's pk, which a build in a workspace starts: its steps are what this one's line shows meanwhile, and
its error is part of this pk's own (workspace.py)."""

from __future__ import annotations

from typing import Tuple

from . import LineFilter, line_filter


@line_filter("pk")
class PkFilter(LineFilter):
    holds_errors = True

    def line(self, text: str) -> Tuple[bool, str]:
        return False, text[4:] if text.startswith("==> ") else ""
