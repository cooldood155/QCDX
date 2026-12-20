"""The package managers themselves, end to end: a project made with 'pk new'
takes fmt from one manager, builds and runs. They need that manager and the
network, so they only run for the managers QCDX_REAL_MANAGERS names
(QCDX_REAL_MANAGERS=vcpkg,conda, or all); CI's managers job runs each one."""

import os

import pytest

from conftest import requires_cmake
from test_managers import read, requires_ninja

WANTED = [name.strip() for name in os.environ.get("QCDX_REAL_MANAGERS", "").split(",") if name.strip()]

pytestmark = [pytest.mark.slow, requires_cmake, requires_ninja]

CASES = {
    "vcpkg": ["fmt/11.0.2"],
    "cpm": ["fmt/11.0.2", "--entry", "source=gh:fmtlib/fmt#11.0.2", "--entry", "options=FMT_DOC OFF,FMT_TEST OFF"],
    "conda": ["fmt/[>=9]"],
    "xrepo": ["fmt/[>=10]"],
    "spack": ["fmt/[>=10]"],
}


@pytest.mark.parametrize("manager", sorted(CASES))
def test_fmt_from(pk, tmp_path, manager, monkeypatch):
    if manager not in WANTED and "all" not in WANTED:
        pytest.skip(f"QCDX_REAL_MANAGERS does not name {manager}")
    monkeypatch.setenv("PK_VCPKG_BASELINE", "")  # the real one: Visual Studio's vcpkg needs it
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    ref, *entries = CASES[manager]
    code, out = pk("dep", "add", ref, "--manager", manager, *entries, "--cmake-package", "fmt",
                   "--target", "fmt::fmt", cwd=project)
    assert code == 0, out
    apps = project / "apps" / "CMakeLists.txt"
    apps.write_text(read(apps).replace("LINK_PRIVATE rocket::rocket)", "LINK_PRIVATE rocket::rocket\n  DEPS fmt)"),
                    encoding="utf-8")
    main = project / "apps" / "rocket" / "main.cpp"
    main.write_text("#include <fmt/core.h>\n" + read(main).replace(
        "    return 0;", '    fmt::print("fmt says {}\\n", 6 * 7);\n    return 0;'), encoding="utf-8")

    code, out = pk("build", "--no-tests", "-v", cwd=project)
    assert code == 0, out
    code, out = pk("run", cwd=project)
    assert code == 0 and "fmt says 42" in out, out
    code, out = pk("dep", "check", cwd=project)
    assert code == 0, out
