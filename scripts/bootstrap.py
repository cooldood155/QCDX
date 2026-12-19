#!/usr/bin/env python3
"""Runs pklib.bootstrap of the kit. The project root is the nearest folder above with a
CMakePresets.json. The kit is cmake/projectkit/ (or wherever .pk/tree.conf puts it),
or the shared kit .pk/kit.conf names, with the files pulled into the project laid
over it ('pk kit')."""
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = HERE
while not os.path.isfile(os.path.join(ROOT, "CMakePresets.json")) and os.path.dirname(ROOT) != ROOT:
    ROOT = os.path.dirname(ROOT)
if not os.path.isfile(os.path.join(ROOT, "CMakePresets.json")):
    ROOT = os.path.dirname(HERE)


def setting(name, key):
    value = ""
    try:
        with open(os.path.join(ROOT, ".pk", name), encoding="utf-8") as file:
            for line in file:
                match = re.match(r"\s*(?:PK_TREE_)?" + key + r"\s*=\s*([^\s#]+)", line, re.IGNORECASE)
                if match:
                    value = match.group(1).strip("\"'")
    except OSError:
        pass
    return value


KIT = os.path.join(ROOT, *(setting("tree.conf", "kit") or "cmake/projectkit").split("/"))
SHARED = setting("kit.conf", "kit")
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
