#!/usr/bin/env python3
"""Runs pklib.bootstrap of the kit. The project root is the nearest folder above with a
CMakePresets.json. The kit is cmake/projectkit/ (or wherever .pk/tree.conf puts it),
or the shared kit .pk/kit.conf names, with the files pulled into the project laid
over it ('pk kit')."""
import os
import re
import sys

if sys.version_info < (3, 9):  # an old system's python3: run in a newer one that is here too
    import subprocess

    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for minor in range(20, 8, -1):
            newer = os.path.join(folder, "python3.%d" % minor)
            # a shim of pyenv's is there for a Python that isn't switched on, too
            if os.name != "nt" and os.access(newer, os.X_OK) and \
                    subprocess.call([newer, "-c", ""], stderr=open(os.devnull, "w")) == 0:
                os.execv(newer, [newer] + sys.argv)
    sys.stderr.write("error[PK300]: pk needs Python 3.9 or newer, and this is %d.%d\n"
                     "   why  %s\n"
                     "   fix  install a newer Python, then: python3.12 %s\n"
                     "  docs  https://www.python.org/downloads/\n"
                     % (sys.version_info[0], sys.version_info[1], sys.executable, " ".join(sys.argv)))
    sys.exit(2)

FILE = os.path.abspath(__file__)
if os.name != "nt" or os.path.islink(FILE):  # Windows' realpath() names what is behind a network or subst drive
    FILE = os.path.realpath(FILE)
HERE = os.path.dirname(FILE)
ROOT = HERE
while not os.path.isfile(os.path.join(ROOT, "CMakePresets.json")) and os.path.dirname(ROOT) != ROOT:
    ROOT = os.path.dirname(ROOT)
if not os.path.isfile(os.path.join(ROOT, "CMakePresets.json")):
    ROOT = os.path.dirname(HERE)


def setting(name, key):
    value = ""
    try:
        with open(os.path.join(ROOT, ".pk", name), "rb") as file:
            data = file.read()
    except OSError:
        return value
    # PowerShell's '>' saves UTF-16, Notepad's UTF-8 can start with a mark
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
    for line in text.splitlines():
        match = re.match(r"\s*(?:PK_TREE_)?" + key + r"\s*=\s*([^\s#]+)", line, re.IGNORECASE)
        if match:
            value = match.group(1).strip("\"'")
    return value


WANTED = setting("tree.conf", "kit") or "cmake/projectkit"
KIT = os.path.join(ROOT, *WANTED.split("/"))
SHARED = setting("kit.conf", "kit")
for PLACE in ("cmake/projectkit", ".pk/projectkit"):  # a tree.conf that can't be read: 'pk tree reset' mends it
    if not os.path.isfile(os.path.join(KIT, "ProjectKit.cmake")):
        KIT = os.path.join(ROOT, *PLACE.split("/"))
if not SHARED and not os.path.isfile(os.path.join(KIT, "ProjectKit.cmake")):
    sys.stderr.write("error[PK201]: the kit is gone from this project\n"
                     "   why  there is no %s/ProjectKit.cmake\n"
                     "   fix  git restore %s    (when it was committed)\n"
                     "    or  cp -r \"$(pk cmake-dir)/projectkit\" %s    (the installed pk's own kit)\n"
                     % (WANTED, WANTED, WANTED))
    sys.exit(2)
if SHARED:
    STORE = os.environ.get("PK_KITS") or os.path.join(
        os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk"), "kits")
    KIND = "stock" if re.match(r"[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.+-]+)?$", SHARED) else "saved"
    BASE = os.path.join(STORE, KIND, SHARED, "cmake", "projectkit")
    FINDER = os.path.join(BASE, "scripts", "pklib", "kits.py")
    if not os.path.isfile(FINDER):
        FIX = "pk kit install " + SHARED if KIND == "stock" else \
            "pk kit import FILE    (FILE from 'pk kit export %s FILE' where it is saved)" % SHARED
        sys.stderr.write("error[PK206]: this project uses the shared kit '%s', which is not installed here\n"
                         "   why  .pk/kit.conf names it, and %s is not there\n"
                         "   fix  %s\n"
                         "  docs  pk explain PK206\n" % (SHARED, os.path.dirname(os.path.dirname(BASE)), FIX))
        sys.exit(2)
    import importlib.util

    SPEC = importlib.util.spec_from_file_location("pk_kits", FINDER)
    KITS = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(KITS)
    try:
        KIT = KITS.locate(ROOT)
    except KITS.KitError as error:
        sys.stderr.write(KITS.render(error))
        sys.exit(2)
sys.path.insert(0, os.path.join(KIT, "scripts"))

from pklib import bootstrap  # noqa: E402

sys.exit(bootstrap.main(sys.argv[1:], ROOT))
