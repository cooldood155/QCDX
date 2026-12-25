# CI (`pk ci`)

A project verifies every change and makes its releases on GitHub Actions,
GitLab CI or Azure Pipelines, or on several of them. `pk new` writes GitHub's
files, `pk ci` the others:

```bash
pk new rocket --ci=gitlab          # github, gitlab, azure (or several), none
pk ci                              # which of them this project has
pk ci add azure                    # one more
pk ci remove github                # one less
```

| CI              | Files                                                      |
|-----------------|------------------------------------------------------------|
| GitHub Actions  | `.github/workflows/verify.yml` and `release.yml`, `.github/actions/pk-setup/` |
| GitLab CI       | `.gitlab-ci.yml`                                           |
| Azure Pipelines | `azure-pipelines.yml`                                      |

The files are yours. They only say which machine does what. The work is done by
commands that run anywhere, also on your own computer:

| Command                    | What it does                                      |
|----------------------------|---------------------------------------------------|
| `pk ci run TARGET`         | installs what the target needs on this machine, then `verify.py run TARGET` ([`VERIFY.md`](VERIFY.md)) |
| `pk ci release TARGET`     | the same, then `release.py stage` and `pack` ([`RELEASE.md`](RELEASE.md)) |
| `pk ci setup TARGET`       | only installs it, and hands the environment on to the job's next steps |

They are for a machine that is thrown away after the job: they install
compilers and packages without asking. `TARGET` is a name `pk verify
list-possible` shows, or `native`, the system the job runs on.

`pk ci add` keeps a file that is there and not what it would write, since you may
have added jobs to it; `--force` writes it anyway. `pk ci` shows which files
differ from the kit's, after your changes or after `pk sync` brought newer ones.
A tree that moves (`pk tree apply`) takes the paths in all of them along.

## GitHub Actions

`verify.yml` runs on every push to `main` and every pull request, `release.yml`
on a tag like `v1.2.0`. Their machines are set up by the `pk-setup` action,
which uses GitHub's own caches and actions for it. `RELEASE.md` has the
repository variables, signing, and a separate repository for the releases.

## GitLab CI

`.gitlab-ci.yml` verifies every merge request and every push to the default
branch:

| Job         | Targets                                                       | When |
|-------------|---------------------------------------------------------------|------|
| `linux`     | `linux-x86_64`, `cross-x86_64-mingw-w64`, `cross-aarch64-mingw-llvm-w64` | always |
| `linux-arm` | `linux-armv8`                                                 | on GitLab.com |
| `windows`   | `windows-ucrt64`                                              | with `PK_WINDOWS` |
| `macos`     | `macos-armv8`                                                 | with `PK_MACOS` |

The variables are set in the project, under *Settings > CI/CD > Variables*:

| Variable     | `true` ...                                                       |
|--------------|------------------------------------------------------------------|
| `PK_WINDOWS` | also verifies on GitLab.com's Windows machines, which are in beta |
| `PK_MACOS`   | also verifies on its Macs, which Premium and Ultimate have       |
| `PK_RELEASE` | builds the release without a tag, to test a change of the pipeline (*Build > Pipelines > New pipeline*) |

The four hidden jobs at the top of the file (`.machine`, `.linux`, `.macos`,
`.windows`) are the machines, for verifying and for releases alike:

- Another Linux: change `image`. Images with apt, dnf, apk, zypper and pacman
  work as they are.
- A library your code needs from the system: install it in `before_script`.
- A GitLab of your own: its runners have other tags. `linux` has none, any
  runner with Docker takes it. Give the other jobs yours.

A release is made by a tag:

1. `plan` compares the tag with `project(VERSION)`, and writes a pipeline with a
   job for every target of `release.conf`.
2. Those jobs build, test and pack. Their archives can be downloaded from the
   job's page.
3. `publish` waits. GitLab has no drafts, so nothing is public before you start
   it (with `PK_RELEASE_DRAFT=OFF` it starts by itself). It uploads the archives
   and `SHA256SUMS` to the project's package registry and makes the release that
   links them.

`https://gitlab.com/OWNER/NAME/-/releases/v1.2.0/downloads/FILE` is the address
of a file, and `releases/permalink/latest/downloads/FILE` the newest one's when
`PK_RELEASE_NAME` has no version in it.

## Azure Pipelines

Commit `azure-pipelines.yml`, then in Azure DevOps: *Pipelines > New pipeline*,
the repository, *Existing Azure Pipelines YAML file*. It verifies every push to
`main` or `master` and every pull request, on Linux, macOS and Windows, and with
the two Windows cross compilers. In Azure Repos a pull request needs a branch
policy for that: *Repos > Branches > main > Branch policies > Build validation*.

A tag like `v1.2.0` builds the release instead, and keeps the archives and
`SHA256SUMS` as the run's `release` artifact, with the notes on the run's page.
*Run pipeline* with *Build the release* ticked does the same without a tag. For
a repository on GitHub this step, after `python scripts/release.py finalize`,
makes a draft of a GitHub release from them (`github` is the name of a service
connection):

```yaml
- task: GitHubRelease@1
  inputs:
    gitHubConnection: github
    repositoryName: $(Build.Repository.Name)
    action: create
    tagSource: gitTag
    title: $(Build.SourceBranchName)
    releaseNotesSource: filePath
    releaseNotesFilePath: build/release/notes.md
    assets: build/release/dist/*
    isDraft: true
    addChangeLog: false
```

## Any other CI

One job, one command. In a container that has nothing but the system:

```bash
apt-get update && apt-get install -y ca-certificates git python3 python3-venv
python3 scripts/pk.py ci run native
```

`.cache/pk-ci/cache` is worth keeping between runs: Conan's packages and
ccache's objects.

CircleCI, `.circleci/config.yml`:

```yaml
version: 2.1
jobs:
  linux:
    docker:
      - image: ubuntu:24.04
    steps:
      - run: apt-get update -qq && apt-get install -y -qq ca-certificates git python3 python3-venv
      - checkout
      - restore_cache:
          keys: [pk-]
      - run: python3 scripts/pk.py ci run native
      - save_cache:
          key: pk-{{ epoch }}
          paths: [.cache/pk-ci/cache]
workflows:
  verify:
    jobs: [linux]
```

Bitbucket Pipelines, `bitbucket-pipelines.yml`:

```yaml
image: ubuntu:24.04
definitions:
  caches:
    pk: .cache/pk-ci/cache
pipelines:
  default:
    - step:
        name: linux
        caches: [pk]
        script:
          - apt-get update -qq && apt-get install -y -qq ca-certificates git python3 python3-venv
          - python3 scripts/pk.py ci run native
```

Woodpecker, `.woodpecker.yaml`:

```yaml
steps:
  - name: linux
    image: ubuntu:24.04
    commands:
      - apt-get update -qq && apt-get install -y -qq ca-certificates git python3 python3-venv
      - python3 scripts/pk.py ci run native
```

Jenkins, `Jenkinsfile`:

```groovy
pipeline {
  agent { docker { image 'ubuntu:24.04'; args '-u root' } }
  stages {
    stage('linux') {
      steps {
        sh 'apt-get update -qq && apt-get install -y -qq ca-certificates git python3 python3-venv'
        sh 'python3 scripts/pk.py ci run native'
      }
    }
  }
}
```

Forgejo and Gitea read GitHub's syntax and have other machines: a workflow with
the two commands above in `container: ubuntu:24.04`.

## What setup installs

Only what is missing. A `CXX` the job sets is the compiler, whatever setup would
have taken.

| System  | What                                                               |
|---------|--------------------------------------------------------------------|
| Linux   | from the system: `make`, `git`, `pkg-config`, `ccache`, a C++ compiler (the newest `g++-N` of Debian and Ubuntu), the target's cross compiler |
| macOS   | `ccache` from Homebrew on Apple silicon; the compiler is Xcode's   |
| Windows | MSYS2 (downloaded where there is none) with the target's toolchain, CMake, Ninja, Python and ccache |
| all     | Conan 2.33.0, and CMake and Ninja where they are missing or older than 3.25, in a virtual environment |

The cross targets bring their own toolchain:

| Target                          | Toolchain                                     |
|---------------------------------|-----------------------------------------------|
| `cross-x86_64-mingw-w64`        | the system's MinGW-w64: Debian, Ubuntu, Fedora, Arch, Alpine, openSUSE, Homebrew |
| `cross-aarch64-mingw-llvm-w64`  | llvm-mingw from its GitHub release            |
| `cross-aarch64-linux-gnu`, `cross-x86_64-linux-gnu` | the system's: Debian, Ubuntu (Arch the first) |
| `cross-wasm32-emscripten`       | the Emscripten SDK                            |
| `cross-x86_64-linux-musl`, `cross-aarch64-linux-musl` | Alpine's own compiler: `image: alpine:3.22` |
| `cross-aarch64-linux-android`   | the NDK `ANDROID_NDK_HOME` names, or the machine's |
| `cross-arm64-apple-ios`         | Xcode's                                       |

`pk ci setup TARGET` alone tells the CI: later steps on GitHub and Azure have
`CC`, `CXX`, `CONAN_HOME` and `PATH`. Elsewhere it writes `.cache/pk-ci/env.sh`
and `env.ps1`, and says which line reads them.

## Settings of one CI

Every setting of `release.conf` can have the CI's name at its end, for that one
only:

```ini
PK_RELEASE_TARGETS="linux-x86_64 macos-armv8 windows-ucrt64"
PK_RELEASE_TARGETS_GITLAB="linux-x86_64 linux-armv8"
PK_RELEASE_RUNNERS_GITLAB="linux-x86_64=big@debian:12"
PK_RELEASE_RUNNERS_AZURE="linux-x86_64=ubuntu-22.04"
```

A runner is GitHub's label, Azure's image name, or GitLab's `TAG@IMAGE`, either
part of which can be missing. Without `PK_RELEASE_TARGETS` a CI releases what
its free machines build:

| CI     | Targets                                                                 |
|--------|-------------------------------------------------------------------------|
| GitHub | `linux-x86_64 linux-armv8 macos-armv8 windows-ucrt64 windows-clangarm64` |
| GitLab | `linux-x86_64 linux-armv8 windows-ucrt64`                               |
| Azure  | `linux-x86_64 macos-x86_64 windows-ucrt64`                              |

`pk release list --ci=gitlab` shows them with their machines.

## A project on a shared kit

The three files install the kit first when there is a `.pk/kit.conf`
([`KIT.md`](KIT.md)). On another CI:

```bash
python3 -m venv /tmp/qcdx && /tmp/qcdx/bin/pip install qcdx
/tmp/qcdx/bin/python -m qcdx kit install      # the kit the project names
```
