# Working on QCDX (for AI agents and contributors)

QCDX is three things kept in one version (`cmake/projectkit/VERSION`):

| Part | Where | What it is |
| :-- | :-- | :-- |
| the global `pk` | `src/qcdx/` | `pk new`, `pk workspace`, `pk list`, `pk tree`, `pk config`, `pk kit`, `pk adopt`, `pk eject`; inside a project it runs the project's own `pk.py` |
| the kit | `cmake/projectkit/`, `scripts/*.py` | CMake modules and `pklib/` (Python): what every project vendors and `pk sync` updates |
| the template | `template/` | what `pk new` copies before renaming it |

## Rules

- Python is standard library only, 3.9+, LF endings, ASCII, 120 columns.
- A user-visible change goes in `CHANGELOG.md` under `## [Unreleased]` in the
  same change.
- Errors go through `pklib/problems.py`: a `PKnnn` code with `why`, `fix` and
  `docs`, and a catalog entry; a new tool's output gets a reader in
  `pklib/readers/`.
- `pk` stays quiet by default: one line per step, everything else in
  `build/pk-logs/`; `-v` shows it all.
- Don't break existing projects: a kit change has to work on a project that
  ran `pk sync` without its template files changing (profiles, presets).
- `pklib/kits.py`, `pklib/tree.py` and `pklib/tools.py` import nothing from
  `pklib`: the global pk and the launchers load them by path. The store
  layout (`~/.pk/kits`) and `.pk/kit.conf` are read by every QCDX version, so
  they only ever grow.

## Checking a change

```bash
python -m pip install pytest pytest-xdist pyyaml  # once
python -m pytest -q -n auto               # everything, in parallel (run it from the repo root)
python -m pytest -q -n auto -m "not slow" # without the tests that build projects
pre-commit run --all-files                # lint, ASCII, whitespace, workflows
pipx install -e . --suffix=_dev           # once: this clone as pk_dev
pk_dev new probe --no-git && cd probe && pk_dev test && pk_dev stage
```

`tests/` has a file per area (`test_managers.py`, `test_generators.py`,
`test_frameworks.py`, `test_toolchains.py`, `test_std.py`, `test_config.py`,
...). Tests that build are marked `slow`, need CMake and Ninja and are skipped
without them; none of them need the network. Every test has its own
`PK_HOME`, so they run in parallel safely, and the quick ones a `tmp_path` with
a space in it: some people have one in their user name.

On GitHub `ci.yml` runs the tests and builds real projects on every system, and
a pull request needs its `ci-gate`. GitHub is short of Macs, and every job waits
for one of its own. So whatever needs a Mac goes into `smoke`'s `macos`, never
into another job. That one runs on an Intel Mac, or on an arm64 one when GitHub
has none: its steps work on both (`$TARGET`) and leave Homebrew alone, which has
no packages for Intel any more. `retry.yml` runs the jobs again that GitHub had
no machine for.

## Docs

User docs are in `docs/` (QCDX) and `cmake/projectkit/docs/` (the kit, also
in every project). Releasing: `docs/RELEASING.md`. What a version promises:
`docs/DISTRIBUTION.md`.
