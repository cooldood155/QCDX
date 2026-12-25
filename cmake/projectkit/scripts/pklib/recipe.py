"""conanfile.py in a folder of its own ('recipe = conan/conanfile.py' in
.pk/tree.conf).

Conan exports files from the recipe's folder down, and builds there. A recipe
that isn't in the project's folder has methods for that instead, which start
from the folders above it. Everything else that pk changes in a recipe is
written for one that is in the project's folder: to_root() gives that form,
from_root() the other one.

This module stands alone (it imports nothing of pklib).
"""

from __future__ import annotations

import re
from typing import List

EXPORTS = re.compile(r"^([ \t]*)exports_sources[ \t]*=[ \t]*\(([^)]*)\)", re.MULTILINE)
_EXPORT = '  exports = "@DEPS@"\n'
_EXPORT_MOVED = """\
  def export(self):
    copy(self, "@DEPS@", path.join(self.recipe_folder, "@UP@"), self.export_folder)
"""
_SOURCES_MOVED = re.compile(r"^  def export_sources\(self\):\n    root = path\.join\(self\.recipe_folder, \"[./]+\"\)\n"
                            r"    for pattern in \(\n(?P<entries>[^)]*)\):\n"
                            r"      copy\(self, pattern, root, self\.export_sources_folder(?:,\n?\s*"
                            r"excludes=\((?P<out>[^)]*)\))?\)\n", re.MULTILINE)
_VERSION = 'path.join(self.recipe_folder, "CMakeLists.txt")'
_VERSION_MOVED = 'path.join(self.recipe_folder, "@UP@", "CMakeLists.txt")'
_DEPS = '    deps_json = path.join(self.recipe_folder, "@DEPS@")\n'
_DEPS_MOVED = """\
    deps_json = path.join(self.recipe_folder, "@UP@", "@DEPS@")
    if not path.isfile(deps_json):  # in Conan's cache it is below the recipe
      deps_json = path.join(self.recipe_folder, "@DEPS@")
"""
_LAYOUT = "  def layout(self):\n    cmake_layout(self)\n"
_LAYOUT_MOVED = "  def layout(self):\n    self.folders.root = \"@UP@\"\n    cmake_layout(self)\n"
_IMPORT = "from conan.tools.files import save, load\n"
_IMPORT_MOVED = "from conan.tools.files import copy, save, load\n"
PIECES = ((_EXPORT, _EXPORT_MOVED), (_VERSION, _VERSION_MOVED), (_DEPS, _DEPS_MOVED), (_LAYOUT, _LAYOUT_MOVED),
          (_IMPORT, _IMPORT_MOVED))


class RecipeError(Exception):
    """A line of the recipe isn't what the template wrote."""


def up(recipe: str) -> str:
    """From the recipe's folder to the project's: '' for one that is in it."""
    return "/".join([".."] * recipe.count("/"))


def _entries(body: str) -> List[str]:
    return re.findall(r'"([^"]*)"', body)


def _swap(text: str, pairs, deps: str, above: str) -> str:
    for old, new in pairs:
        old, new = (each.replace("@DEPS@", deps).replace("@UP@", above) for each in (old, new))
        if old not in text:
            raise RecipeError(old.strip().splitlines()[0].strip())
        text = text.replace(old, new, 1)
    return text


def to_root(text: str, recipe: str, deps: str) -> str:
    """The recipe as it is in the project's folder."""
    if not up(recipe):
        return text
    text = _swap(text, [(new, old) for old, new in PIECES], deps, up(recipe))
    found = _SOURCES_MOVED.search(text)
    if not found:
        raise RecipeError("def export_sources(self):")
    entries = _entries(found.group("entries")) + [f"!{entry}" for entry in _entries(found.group("out") or "")]
    body = ",\n".join(f'    "{entry}"' for entry in entries)
    return text[:found.start()] + f"  exports_sources = (\n{body})\n" + text[found.end():]


def from_root(text: str, recipe: str, deps: str) -> str:
    """... and as it is in the folder of `recipe`."""
    above = up(recipe)
    if not above:
        return text
    found = EXPORTS.search(text)
    if not found or found.group(1) != "  ":
        raise RecipeError("exports_sources = (")
    entries = _entries(found.group(2))
    body = ",\n".join(f'        "{entry}"' for entry in entries if not entry.startswith("!"))
    out = ", ".join(f'"{entry[1:]}"' for entry in entries if entry.startswith("!"))
    excludes = f",\n           excludes=({out})" if out else ""
    text = text[:found.start()] + (
        f'  def export_sources(self):\n    root = path.join(self.recipe_folder, "{above}")\n'
        f"    for pattern in (\n{body}):\n"
        f"      copy(self, pattern, root, self.export_sources_folder{excludes})") + text[found.end():]
    return _swap(text, PIECES, deps, above)
