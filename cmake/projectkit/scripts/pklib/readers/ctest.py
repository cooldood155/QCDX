"""ctest, the test step: passing tests go to the status line, failing ones
are printed with their output, and the summary names them."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..problems import fix_run
from . import Context, Diagnosis, LineFilter, line_filter, reader

RESULT = re.compile(r"^\s*\d+/\d+ Test\s+#\d+: (.+?) \.{2,}\s*\**([^*].*?)\s+[\d.]+ sec")


@line_filter("ctest")
class CTestFilter(LineFilter):
    running: List[str] = []  # the tests that started and didn't end

    def line(self, text: str) -> Tuple[bool, str]:
        result = RESULT.match(text)
        if result:
            self.running = [name for name in self.running if name != result.group(1)]
            passed = result.group(2).strip() == "Passed"
            self.block = "" if passed else "failing"
            return not passed, text.strip()
        start = re.match(r"^\s*Start\s+\d+: (.+?)\s*$", text)
        if start:
            self.block = ""
            self.running = [*self.running, start.group(1)]
            return False, f"running {start.group(1)}"
        if re.match(r"^\s*Test\s+#\d+: |^Total Tests: ", text):  # 'pk test -- -N' lists them
            return True, ""
        if re.match(r"^\d+% tests passed", text) or text.startswith("The following tests"):
            self.block = "summary"
            return True, ""
        if text.startswith(("Test project ", "Total Test time", "Label Time Summary", "Errors while running")):
            self.block = "labels" if text.startswith("Label") else ""
            return False, ""
        if self.block == "labels":
            return False, ""
        return self.block in ("failing", "summary") and bool(text.strip()), ""


@reader("test", "ctest")
def failed_tests(text: str, context: Context) -> Optional[Diagnosis]:
    names = re.findall(r"^\s*\d+ - (.+?) \(([^()]*)\)(?:\s+\S+)*\s*$", text.split("The following tests FAILED:")[-1],
                       re.MULTILINE) if "The following tests FAILED:" in text else []
    why = (f"{len(names)} failed: " + ", ".join(f"{name} ({how})" for name, how in names[:6])
           + (" ..." if len(names) > 6 else "")) if names else ""
    given = context.get("argv") or ["test"]
    own = [str(word) for word in given]  # type: ignore[attr-defined]
    again = ["pk", *own[:own.index("--") if "--" in own else len(own)], "--", "--rerun-failed"]
    return Diagnosis("PK700", why, [fix_run(again, "run only the failed tests again", rerun=False)], [])
