# `release.py` Script

Exclusively builds what a release should ship: one archive per target, plus
checksums and *notes* (a dynamic list of strings used to collect crucial
compatibility metadata about compiled binaries). Each archive is tested, and has
to run on a clean machine that knows nothing about the build toolchain. The
release jobs of GitHub, GitLab and Azure only set up their machines and call the
`release.py` script, so all steps run locally. This page is about GitHub's;
[`CI.md`](CI.md) has what is different on the other two.

### Important files

```plaintext
cmake/projectkit/scripts/pklib/release.py  // the implementation
cmake/projectkit/scripts/pklib/targets.py  // target registry, shared with verify.py
cmake/projectkit/scripts/pklib/sbom.py     // the licenses of libraries, and the SBOM ('pk sbom')
.github/actions/pk-setup/action.yml        // toolchain + Conan per target, shared with verify.yml
.github/workflows/release.yml              // CI release pipeline
.gitlab-ci.yml, azure-pipelines.yml        // the same on GitLab and Azure ('pk ci add')
scripts/release.py                         // release.py implementation wrapper
scripts/helpers/release/release.conf       // project settings
scripts/helpers/release/NOTES.md           // release notes template (optional)
```

## Releasing

```bash
pk bump 1.2.0                 # project(VERSION) in CMakeLists.txt, or: pk bump minor
git commit -am "Release 1.2.0"
pk abi                                   # shared libraries: is 1.2.0 the right number for what changed?
git tag -s v1.2.0 -m "myproject 1.2.0"
git push origin main v1.2.0
```

The CI release workflow will then build every release target and create a
**draft** release. Check it on GitHub Releases page and *Publish* it when
ready. A tag with a suffix (`v1.2.0-rc.1`) will become a pre-release.

Before building, the release is planned; the `plan` job catches issues early:

- the tag does not match `project(VERSION *.*.* ...)`
- a target is unknown, or a cross target has no profile
- signing is enabled, however, a repository variable or secret is missing
- `RELEASES_REPO` points to another repository but `RELEASES_TOKEN` is not set

If a tag is pushed *again* via `git tag -f v...` and `git push -f origin v...`,
the release workflow re-runs and updates the previous draft made.

To test a pipeline change without releasing it, manually invoke the workflow on
GitHub (*Actions > release > Run workflow*). It will build and upload the
artifacts, **signing nothing**.

## Commands

#### plan [--tag=TAG] [--targets=LIST] [--ci=CI] [--pipeline=FILE]

- check TAG against project(VERSION) and print the matrix (on GitHub and Azure
it's also an output of the step). `--ci=gitlab` plans for GitLab's machines, and
`--pipeline` writes GitLab's pipeline, with a job for every target

#### stage \<target>

- build, test and install \<target> into build/release/TARGET/stage, then run
the hook and portability checks, and write the [licenses](#licenses-and-sbom) of
the libraries in it

#### pack \<target> [--plain]

- archive the staged \<target> into build/release/dist/, with its SBOM beside
it; --plain keeps PK_RELEASE_ASSETS names as they are

#### finalize [--tag=TAG]

- add PK_RELEASE_EXTRA, write SHA256SUMS and build/release/notes.md

#### publish [--tag=TAG]

- in a GitLab job: upload build/release/dist/ to the project's package registry
and make the release that links the files. GitHub's workflow makes its own

#### manifests [--tag=TAG] [--repository=OWNER/NAME]

- a Homebrew formula (the macOS and Linux `.tar.gz` archives, per OS and
  CPU) and winget's three manifests (the Windows `.zip`s, as portable
  programs: every `bin/*.exe`) for the release, in build/release/manifests/.
  The download URLs are the release's on OWNER/NAME (default
  `PK_RELEASES_REPO`, then `GITHUB_REPOSITORY`; in a GitLab job the GitLab
  release's). Copy them into your tap
  (`Formula/<name>.rb`) and a fork of `microsoft/winget-pkgs`
  (`manifests/...`); pk doesn't push them anywhere.

#### list [--ci=CI]

- every target, its CI runner and if it's capable of building here

Without `--tag` it is the tag the CI runs for. Without `--ci` it is the CI the
command runs on, or the first one the project has files for.

#### help

- show this message

### **Examples:**

```bash
$release = ./scripts/release.py
$release list
$release plan --tag=v1.2.0
$release stage linux-x86_64
$release pack linux-x86_64
$release finalize --tag=v1.2.0
```

## CI Pipeline

| job | runs on | does |
| :-- | :-- | :-- |
| `plan` | ubuntu | `release.py plan` |
| `build` (one per target) | the target's runner | setup, `stage`, sign (Windows, optional), `pack`, upload |
| `publish` (tags only) | ubuntu | download, `finalize`, attest, create/update the draft, sync files to the releases repository |

Time and storage saved:

- `plan` catches tag and settings mistakes before any build starts.
- `fail-fast`: one failing target cancels the whole CI, no release.
- Conan cache is **restored only** from the entries `verify.yml` saved on
  `main` (tags are able to read them). Releases never store a second copy of
  the Conan as a result.
- Cross targets build without tests (they cannot run them).
- Intermediate artifacts are stored uncompressed (archives already are) and
  expire after one day.
- apt only runs when a package is missing and `verify.yml` skips commits that
  only change the release files.

## Release Settings

All settings reside within the file `scripts/helpers/release/release.conf`.
Every key is optional (as you can see if you view the file). A key not set by
the file is read from the environment. With `_GITHUB`, `_GITLAB` or `_AZURE` at
its end a key is for that CI only ([`CI.md`](CI.md#settings-of-one-ci)).

| key | default | meaning |
| :-- | :-- | :-- |
| `PK_RELEASE_TARGETS` | `linux-x86_64 linux-armv8 macos-armv8 windows-ucrt64 windows-clangarm64` | targets released on a tag |
| `PK_RELEASE_TYPE` | `Release` | CMake build type |
| `PK_RELEASE_TESTS` | `ON` | run ctest on native targets before shipping |
| `PK_RELEASE_STRIP` | `ON` | `cmake --install --strip` |
| `PK_RELEASE_ARCHIVE` | `ON` | one archive per target |
| `PK_RELEASE_RUNTIME` | `bundle` | Windows toolchain DLLs: `bundle`, `forbid`, `ignore` |
| `PK_RELEASE_NAME` | `{project}-{version}-{target}` | archive name (and top folder) |
| `PK_RELEASE_FILES` | `LICENSE` | repository files added to every archive |
| `PK_RELEASE_NOTES` | `scripts/helpers/release/NOTES.md` | notes template, built-in one when missing |
| `PK_RELEASE_DRAFT` | `ON` | create the release as a draft |
| `PK_RELEASE_RUNNERS` | | `TARGET=RUNNER` overrides of the runner table ([targets and runners](#targets-and-runners)) |
| `PK_RELEASE_PK_FLAGS` | | extra `pk build` flags, e.g. `--lto` |
| `PK_RELEASE_EXCLUDE` | | globs removed from the install tree |
| `PK_RELEASE_HOOK` | | Python script run on the install tree |
| `PK_RELEASE_MACOS_MIN` | | `MACOSX_DEPLOYMENT_TARGET` for macOS targets |
| `PK_RELEASE_ASSETS` | | install-tree files also attached on their own |
| `PK_RELEASE_EXTRA` | | repository files attached once |
| `PK_RELEASE_THIRD_PARTY` | `licenses sbom` | what is made about the libraries of others: their `licenses` in every archive and installer, an `sbom` beside it, both, or `OFF` ([licenses and SBOM](#licenses-and-sbom)) |
| `PK_RELEASE_LICENSE_FILES` | | `NAME=FILE` or `NAME@VERSION=FILE`: license texts pk doesn't find, and libraries it doesn't know of |
| `PK_RELEASE_HASH_LINK` | | `{sha256}` URL each hash in the notes links to |
| `PK_RELEASE_README` | | file synced to the releases repository's `README.md` |
| `PK_RELEASE_SYNC` | | repository files synced to the releases repository using their own names |
| `PK_RELEASE_INSTALLERS` | | CPack installers `pack` makes too, for the targets of their OS: `DEB`, `RPM` (Linux), `WIX`, `NSIS` (Windows), `DragNDrop`, `productbuild` (macOS); named like the archive (`rocket-1.2.0-linux-x86_64.deb`). CMakeLists.txt needs `pk_enable_cpack()` |
| `PK_RELEASE_PUBLISHER` | the repository's owner | winget's `Publisher` and the first part of its `PackageIdentifier` |
| `PK_RELEASE_LICENSE` | | an SPDX id, for Homebrew's `license` and winget's `License` |
| `PK_RELEASE_DESCRIPTION` | the project's name | Homebrew's `desc` and winget's `ShortDescription` |
| `PK_RELEASE_HOMEPAGE` | the repository's page | Homebrew's `homepage` and winget's `PackageUrl` |

### Licenses and SBOM

Most licenses ask that their text comes with the program. So `stage` lists every
library of others that is in the target, and `pack` ships the list twice:

- `THIRD_PARTY_LICENSES.txt`, with each one's name, version, license and its whole
  text. It is at the top of the archive, and in the installers: at the top of WiX,
  NSIS and DMG ones, in `share/doc/<project>/` of DEB, RPM and `.pkg` ones.
- `rocket-1.2.0-linux-x86_64.cdx.json`, an SBOM in
  [CycloneDX](https://cyclonedx.org) 1.6, beside the archive on the release's page.
  Tools that look for known holes read it (Grype, Trivy, Dependency-Track).

`pk sbom` writes both for the tree you build, and prints what it found:

```text
LIBRARY  VERSION  LICENSE  FROM
fmt      11.0.2   MIT      conan
stb      2.30     ?        source
warning: no license text for stb 2.30: its source has no LICENSE, COPYING or NOTICE
```

What is listed is what the libraries and apps link, with what that needs in turn.
Test packages (`"kind": "test"`), the build's tools and packages of `deps.json`
that nothing links are not. It comes from

| manager | names, versions and licenses | texts |
| :-- | :-- | :-- |
| `conan` | Conan's graph | each package's `licenses/` folder |
| `vcpkg` | `vcpkg_installed/vcpkg/status`, `share/NAME/vcpkg.spdx.json` | `share/NAME/copyright` |
| `fetch`, `cpm` | the pin in `deps.json` | `LICENSE*`, `COPYING*`, `NOTICE*` of the source, whose text says which license it is |
| `conda` | the environment's `conda-meta/` | the packages' `info/licenses/`, in conda's cache |
| `spack` | `spack.lock`, the recipes' `license()` | `share/doc/NAME`, `share/licenses/NAME` of the view |
| `xrepo`, `system` | what `find_package()` found | the same folders of its prefix |

A source in the build that isn't in `deps.json` counts too: what a fetched package
fetches itself, a git submodule, a copy in the project. A folder of the project is
such a copy when it has a license file of its own and something that ships compiles
or includes from it. The toolchain's libraries that `PK_RELEASE_RUNTIME=bundle` put
in are in the list as well.

A missing text is a warning and stops nothing; the file says it is missing. Give it
yourself, and with it libraries that pk can't see (a header copied into one of your
folders, a font):

```ini
PK_RELEASE_LICENSE_FILES="hello=licenses/hello.txt stb@2.30=licenses/stb.txt"
```

A project that installs a `THIRD_PARTY_LICENSES.txt` of its own, or names one in
`PK_RELEASE_FILES`, keeps that. With no library of others there is only the SBOM,
and it says so. The same sources give the same two files: they are sorted, have no
path of the build machine in them, and their date is `SOURCE_DATE_EPOCH` or the
commit's.

Look the list over before a release. pk knows what is linked, not what a license
asks of you, and it can't know of code that was copied without its license.

### Installers

`pk_enable_cpack()` gives CPack's installer generators what they need when the
project doesn't: DEB's maintainer (`CPACK_PACKAGE_CONTACT`, else the vendor)
and the *target's* architecture for DEB and RPM (cross builds included), a
WiX upgrade GUID that stays the same for every version of the project (an
install upgrades the one before), the project's `LICENSE` as a `.txt` WiX and
the DMG can show, the DMG's volume name. Set any of them before
`pk_enable_cpack()` to have your own. `pack` checks each installer's tool
first: `rpmbuild` for RPM, WiX (`wix`, v4+, with CMake 3.30 or newer, or v3's
`candle`) for WIX, `makensis` for NSIS. A DMG gets three tries: `hdiutil` fails
with `Resource busy` when macOS scans the files just then.

### Targets and runners

A target is what is built, a runner the CI's machine that builds it. `release.py
list` shows every target with its runner, and marks the ones that are released.
Leave out what you don't ship, and give a target another machine:

```ini
PK_RELEASE_TARGETS="linux-x86_64 linux-armv8 windows-ucrt64 cross-aarch64-mingw-llvm-w64"
PK_RELEASE_RUNNERS="linux-x86_64=ubuntu-22.04 linux-armv8=ubuntu-22.04-arm"
```

An older Ubuntu makes binaries that run on older systems. A `cross-*` target
needs its profile (`profiles/aarch64-mingw-llvm-w64`), and is built without its
tests.

### Notes template

`scripts/helpers/release/NOTES.md`, or the file `PK_RELEASE_NOTES` names, is the
text of the release. Without one it is the table of the files and how to check
them.

| In the template | Becomes |
| :-- | :-- |
| `{project}`, `{version}`, `{tag}` | `rocket`, `1.2.0`, `v1.2.0` |
| `{repository}` | `owner/rocket` |
| `{assets}` | a table of every file with its size and SHA-256 |

```markdown
{project} {version} for Windows, Linux and macOS.
What is new: [CHANGELOG](https://github.com/{repository}/blob/{tag}/CHANGELOG.md)

{assets}
```

### Hook

`PK_RELEASE_HOOK` names a Python script of yours. It runs after the install and
before the checks, the signing and the archive, once for each target:

```bash
python scripts/helpers/release/hook.py linux-x86_64 build/release/linux-x86_64/stage
```

`PK_RELEASE_TARGET`, `PK_RELEASE_STAGE`, `PK_RELEASE_PROJECT`,
`PK_RELEASE_VERSION` and `PK_REPO_ROOT` are in its environment. What it adds,
changes or deletes in the folder is what ships; an exit code other than 0 stops
the release.

```python
import shutil
import sys

target, stage = sys.argv[1:]
shutil.copytree("assets", f"{stage}/share/assets")
if target.startswith("windows"):
    shutil.copy2("packaging/readme-windows.txt", stage)
```

## Portability checks

Ran via `stage` on the installed tree; a failure stops the release. What each release binary needs to function is written to the job summary.

| system | checked | reported |
| :-- | :-- | :-- |
| Windows | Every imported DLL is shipped, a system DLL, or a toolchain runtime handled by `PK_RELEASE_RUNTIME`. | DLLs that were bundled |
| Linux | `ldd`: nothing missing, nothing outside the system library folders unless shipped (native targets). | newest `GLIBC_` and `GLIBCXX_` versions needed |
| macOS | `otool -L`: only `/usr/lib`, `/System/Library`, or `@rpath` libraries that are shipped. | minimum macOS version |

Toolchain DLLs on Windows (`libstdc++-6.dll`, `libgcc_s_seh-1.dll`,
`libwinpthread-1.dll`, `libc++.dll`, `libunwind.dll`) are **found in** the
compiler's folders. With `bundle` they are copied next to the binaries that
import them; with `forbid` the release fails, used by projects that link with
`-static` and want to ensure it is taking effect.

A Linux binary build on Ubuntu 24.04 needs that release's glibc (2.39), and with
GCC 14 a newer libstdc++ than older distributions ship. Link with
`-static-libstdc++ -static-libgcc` to drop the second requirement. To drop the
first requirement, build on an older runner via the `PK_RELEASE_RUNNERS` setting.

## Repository settings

| kind | name | used for |
| :-- | :-- | :-- |
| variable | `RELEASES_REPO` | release into another repository, e.g., public releases of a private project |
| secret | `RELEASES_TOKEN` | fine-grained token with *Contents: read and write* on `RELEASES_REPO` |
| variable | `SIGNING_ENABLED` | `true` turns on Windows signing (tags only) |
| variables | `SIGNING_ENDPOINT`, `SIGNING_ACCOUNT`, `SIGNING_PROFILE` | Azure Artifact Signing account |
| secrets | `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` | OIDC login of the signing identity |

Without any of these settings set, releases default to go to the same
repository using the workflow's token.

Public repositories also get a build provenance attestation covering every
asset which anyone is able to check:

```bash
gh attestation verify myproject-1.2.0-linux-x86_64.tar.gz -R owner/myproject
```

## Extending / Customizing

| to add | change |
| :-- | :-- |
| a file inside every archive | `PK_RELEASE_FILES`, or created within the hook |
| a release-wide file | `PK_RELEASE_EXTRA` |
| a library to the licenses, or a text it lacks | `PK_RELEASE_LICENSE_FILES` |
| a build step on the installed files | `PK_RELEASE_HOOK` |
| targets/runners | `PK_RELEASE_TARGETS` (and `PK_RELEASE_RUNNERS` for a new runner) |
| an entire new kind of target | a record in `targets.py`, a runner in `release.py`, and its setup in `pk-setup` and `ci.py` |
| a new CI step | `release.yml`, `.gitlab-ci.yml` or `azure-pipelines.yml`; prefer to keep all project logic in the hook so `pk sync` and template updates continue to be mergeable |
