# Security

Found a way to use QCDX to harm someone's computer, project or accounts? Tell me **privately**, not in a public issue.

## Reporting one

Email [evanreumann@mncardboard.com](mailto:evanreumann@mncardboard.com) with **QCDX security** at the start of the subject:

- what it is, and what someone could do with it
- how to make it happen (the commands, a small project, a file)
- the version (`pk --version`), your system, and how you installed it

You'll get an answer within **3 days** saying I read it and how I plan to fix it, and an update at least once a week until it's fixed. Please don't tell anyone else about it until the fix is out, or until 90 days have gone by. You'll be credited in the changelog only if you want to be.

## Supported versions

Only the newest release gets fixes ([what each version number means](docs/DISTRIBUTION.md)).

Projects keep their own copy of the kit, and updating `pk` doesn't change it. After a security fix, a project needs both:

```sh
pipx upgrade qcdx
pk sync
```

## What's covered

| Part | Includes |
| :-- | :-- |
| `pk` | Every command, and the files it writes or deletes |
| The kit | The CMake modules, scripts and toolchains that go into a project |
| What `pk new` and `pk ci` make | The template, and the workflows for GitHub, GitLab and Azure |
| Releases | The PyPI package, `pk.pyz`, and QCDX's own workflows |

Good examples:

- a command that writes or deletes something outside the project, the build folders or `~/.pk`
- a project's name, path or settings file running a command it shouldn't
- a generated workflow that lets a pull request from a stranger read secrets
- a download that's used even though its SHA-256 is wrong
- a token or password showing up in a log in `build/pk-logs/`

## What isn't

- **Building a project runs its code.** `CMakeLists.txt`, `conanfile.py`, hooks and tests can do anything you can, with or without QCDX. Only run `pk` in a project you trust.
- **Problems in Conan, CMake, Ninja, a compiler or a library** belong to whoever makes them. If QCDX makes one worse, that's covered.

## How releases are made

- **GitHub Actions builds and uploads them.** PyPI accepts them through trusted publishing, and there's no PyPI token that could leak.
- **Every file on a GitHub release** is listed in `SHA256SUMS` and has a build attestation. To check that one came from this repo:

  ```sh
  gh attestation verify pk.pyz -R cooldood155/QCDX
  ```

- **Actions are pinned** to a full commit SHA, in QCDX's workflows and the ones it makes for your project.
- **The `qcdx` package has no dependencies** of its own. Conan, CMake and Ninja are only added with `qcdx[tools]`.
