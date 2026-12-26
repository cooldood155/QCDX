# Releasing QCDX

*How a QCDX release is made, from the version bump to PyPI. A project made
with `pk new` releases its own way: [`RELEASE.md`](../cmake/projectkit/docs/RELEASE.md).*

A release is one tag. Pushing `vX.Y.Z` runs `release.yml`, which builds the
files, tests them and then publishes those very files:

| Where | What |
| :-- | :-- |
| PyPI | `qcdx-X.Y.Z-py3-none-any.whl` and `qcdx-X.Y.Z.tar.gz` |
| GitHub release | the same two, `pk.pyz` and `SHA256SUMS`, each with a build provenance attestation |
| QCDX-template | regenerated from the tagged commit by `template-sync.yml` |

GitHub releases on this repository are immutable: once published, a release
and its tag can't be changed or moved. A mistake is fixed by the next patch
release, never by editing one.

## Which number

[`DISTRIBUTION.md`](DISTRIBUTION.md) says what each bump promises. Before 1.0,
a breaking change is a minor bump (`0.3.1` to `0.4.0`); fixes and additions
that change nothing existing are a patch. Read `## [Unreleased]` in
`CHANGELOG.md`: anything under **Changed** or **Removed** that breaks an
existing project means a minor bump.

## Steps

### 1. Start from a green main

```bash
git switch main
git pull --ff-only
git status                  # nothing to commit
python -m pytest -q
```

The latest `ci` run on `main` must have passed. Docs-only commits don't run
it; when in doubt, run it by hand (Actions, ci, Run workflow).

### 2. Bump the version

One file holds it, everything else reads it:

```bash
echo X.Y.Z > cmake/projectkit/VERSION
```

### 3. Date the changelog

In `CHANGELOG.md`:

- rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (today, UTC) and put a
  new, empty `## [Unreleased]` above it
- drop the empty `### ...` headings from the new section
- a long section starts with a short version: what is new in a few lines, and
  what somebody has to change in a project made with the last release
- at the bottom, point `[Unreleased]` at `compare/vX.Y.Z...HEAD` and add
  `[X.Y.Z]: https://github.com/cooldood155/QCDX/releases/tag/vX.Y.Z` above the
  previous version's line

`tests/test_changelog.py` checks all of it:

```bash
python -m pytest -q tests/test_changelog.py
```

### 4. Commit, and test that commit

`main` only takes what `ci` passed on, so the commit has a pull request first:

```bash
git switch -c release-X.Y.Z
git add cmake/projectkit/VERSION CHANGELOG.md
git commit -m "Release X.Y.Z"
git push -u origin release-X.Y.Z
gh pr create --fill
gh workflow run stress.yml --ref release-X.Y.Z
```

The second one is the stress test, which `ci` doesn't run because it takes two
hours or more. Look at every red job in it. A failure found now costs a commit
instead of a tag.

When both are green, move `main` to that very commit instead of pressing
**Merge**. The merge would be a commit after the release, and the release's page
would say "1 commit to main since this release":

```bash
git push origin release-X.Y.Z:main      # GitHub marks the pull request as merged
git push origin --delete release-X.Y.Z
git switch main && git pull --ff-only
```

If `main`'s ruleset insists on a pull request, merge it and tag the merge: what
counts is that the tag is on the last commit.

### 5. Tag

```bash
git log -1 origin/main                  # what is released
git tag -s vX.Y.Z -m "QCDX X.Y.Z" origin/main
git push origin vX.Y.Z
```

The tag must be `v` plus exactly what `VERSION` says, or the `plan` job stops
the release. `vX.Y.Z-rc.1` (anything after a `-`) is published as a
pre-release.

When this very commit passed `ci` in its pull request, the release's own run
builds the files and tests only those, on Linux and Windows: five minutes, and no
Mac to wait for. For any other commit it runs all of `ci`.

### 6. Approve the upload

The `pypi` job waits on the `pypi` environment when it has required reviewers:
approve it under the run's **Review deployments**. PyPI gets the files through
trusted publishing (no token), then the `github` job creates the release with
the notes, the install line, the FetchContent snippet and the checksums.

### 7. Check it

```bash
pipx install --force qcdx==X.Y.Z
pk --version                         # QCDX X.Y.Z
pk new probe --no-git && cd probe && pk build
gh attestation verify pk.pyz -R cooldood155/QCDX     # after downloading it
```

`template-sync` starts when `release` finishes and pushes the regenerated
template to QCDX-template as one commit; its own `verify` workflow then runs
there.

## When something fails

| Where | What to do |
| :-- | :-- |
| `plan` | the tag doesn't match `VERSION`. Delete the tag (`git push origin :vX.Y.Z`, `git tag -d vX.Y.Z`), fix, tag again. Nothing was published |
| `ci` | nothing was published, so the tag can still move (see below). When GitHub only had no machine for a job, leave it alone (below that) |
| `pypi` | nothing reached PyPI if the upload itself failed: re-run the job. PyPI never accepts the same file name twice, so a version that did reach PyPI can't be uploaded again; fix forward with the next patch |
| `github` | PyPI has the release already: re-run the job; it only creates the GitHub release |
| `template-sync` | re-run it, or run it by hand with the tag as `ref`. Its token (`TEMPLATE_REPO_TOKEN`) may have expired |

The fix for a red `ci` gets a pull request like any other. When that is green,
take the old tag away, then move `main` and tag again as in steps 4 and 5:

```bash
git push origin :vX.Y.Z
git tag -d vX.Y.Z
```

A run for a tag isn't quite the same as one for a pull request: GitHub tells it
the tag's name, and pk goes by that name when it makes a release. The tests
don't get to see it (`tests/conftest.py`), for the tag is QCDX's and not their
projects'.

GitHub gives a job up when it finds no machine for it in 15 minutes: `The job
was not acquired by Runner of type hosted`. It is short of arm64 Macs, at times
for hours, so the one macOS job of `ci` asks for an Intel one. When there is none
of those either, nothing is wrong and there is nothing to do. `ci-gate` starts
`retry.yml`, which runs the job again until it gets its Mac, every second time
an arm64 one (GitHub allows 50 tries, about 12 hours). It is the same for the
stress test, which has one job on each kind.

## One-time setup

Already done for `cooldood155/QCDX`, and needed again only for a fork:

- **PyPI**: a trusted publisher for project `qcdx`: owner `cooldood155`,
  repository `QCDX`, workflow `release.yml`, environment `pypi`
- **GitHub**: an environment named `pypi` (Settings, Environments), optionally
  with required reviewers to approve each upload
- **QCDX-template**: a fine-grained token with *Contents: Read and write* on
  `cooldood155/QCDX-template` only, stored as the secret `TEMPLATE_REPO_TOKEN`
- **Immutable releases**: turned on in the repository's settings
