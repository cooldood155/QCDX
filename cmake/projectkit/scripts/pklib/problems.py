"""Every error pk reports: a code, what went wrong, why, how to fix it and
where to read more, in one shape wherever the error comes from:

  error[PK401]: conan install failed for Debug (native)
     why  Conan's profile plugin rejects compiler.cstd=23 for gcc 13
     fix  set compiler.cstd=17 in profiles/native
          'pk fix' does it for you, then runs 'pk build' again
     log  build/pk-logs/native-debug.deps.log
    docs  https://docs.conan.io/2/reference/extensions/profile_plugin.html
          pk explain PK401

The tool's own error lines (Conan's ERROR block, CMake's 'CMake Error'
block, the compiler's first error) are printed above it, nothing else.

Nothing here knows any tool: the codes are about steps (deps, configure,
build, test), and what a tool printed is read by pklib/readers/, one module
per tool, which a project can add to.

The last error is kept in build/pk-last-error.json: 'pk fix' runs its fix
(after asking), 'pk explain' without a code explains it. Any command that
works afterwards forgets it.
"""

from __future__ import annotations

import datetime
import errno
import json
import os
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import crash, readers
from .common import KIT_DIR, C, confirm, err, flush, link, out, run, shown

LAST_ERROR = "build/pk-last-error.json"
REPO_URL = "https://github.com/cooldood155/QCDX"


class Entry(NamedTuple):
    title: str
    explain: str
    docs: Tuple[str, ...]


# 'kit:FILE#anchor' is a document of this kit (cmake/projectkit/docs/FILE);
# everything else is a URL.
CMAKE = "https://cmake.org/cmake/help/latest"

CATALOG: Dict[str, Entry] = {
    # usage: what was typed
    "PK100": Entry("unknown command", """\
pk has no command by that name. Every unambiguous prefix of a command works
('pk san' is sanitize), and so do the short names in 'pk help'. When the word
is close to a command, 'pk fix' runs the command it most likely meant.""",
                   ("kit:PK.md#commands",)),
    "PK101": Entry("ambiguous command", """\
The word is the start of more than one command, so pk will not guess. Type a
few more letters; 'pk help' lists every command with its short name.""",
                   ("kit:PK.md#commands",)),
    "PK102": Entry("unknown flag", """\
The command has no flag by that name. 'pk help COMMAND' lists every flag the
command takes. When the flag is close to one of them (a typo), 'pk fix' runs
the command again with the right one. Arguments for Conan, CMake, the build
tool, ctest or your app go after '--', where pk does not read them.""",
                   ("kit:PK.md#flags",)),
    "PK103": Entry("flag not taken by this command", """\
The flag exists, but this command does not use it ('clean' has no --jobs, for
example). 'pk help COMMAND' lists the flags each command takes.""",
                   ("kit:PK.md#flags",)),
    "PK104": Entry("flag needs a value", """\
The flag takes a value, written '--flag=VALUE' or '--flag VALUE', and none
followed it.""",
                   ("kit:PK.md#flags",)),
    "PK105": Entry("flag value not understood", """\
The value given to a flag is not one pk accepts: a build type it does not
know, a --lib kind, a --jobs count that is not a number, -O/-D without
NAME=VALUE, or a variant name with '/' or spaces. When the value is close to
a valid one, 'pk fix' runs the command again with it.""",
                   ("kit:PK.md#flags",)),
    "PK106": Entry("unexpected argument", """\
The command takes no word in that position. Arguments meant for another tool
go after '--': 'pk build -- -k 0', 'pk test -- --repeat until-fail:5',
'pk run -- --help'.""",
                   ("kit:PK.md#flags",)),
    "PK107": Entry("pick one", """\
More than one thing matches and the command works on one: name it, as the
message lists them.""",
                   ("kit:PK.md#commands",)),

    # the project and its tree
    "PK200": Entry("no project here", """\
pk works on the project it is run in: the nearest directory, from here
upwards, with a CMakeLists.txt and a CMakePresets.json. Run it inside the
project, set PK_REPO_ROOT, or create one with 'pk new NAME'.""",
                   ("kit:PK.md",)),
    "PK201": Entry("project tree broken", """\
.pk/tree.conf says where each part of the project lives, and it no longer
matches the files (a part was moved or deleted by hand, or the file was
edited into something pk cannot read). 'pk tree check' says exactly what is
wrong; 'pk tree reset' goes back to the last tree that matched, which is what
'pk fix' runs.""",
                   ("kit:TREE.md",)),
    "PK202": Entry("bad setting", """\
A setting in the project's pk.conf (scripts/helpers/pk/pk.conf in the classic
tree) or the environment has a value pk cannot use. Fix the value or delete
the line to get the default.""",
                   ("kit:PK.md#configuration",)),
    "PK203": Entry("no such cross target", """\
A cross target is a profile under profiles/ plus its CMake presets.
'pk list' shows the targets this project has; a new one needs both the
profile and its presets.""",
                   ("kit:PK.md#flags",)),
    "PK204": Entry("preset missing or incomplete", """\
pk builds through the configure presets in CMakePresets.json (native-debug,
native-release, ..., one per cross target and build type), and each must name
the toolchain the deps step writes as its toolchainFile. The preset pk needs is missing or has
no toolchainFile; compare CMakePresets.json with the template's.""",
                   (f"{CMAKE}/manual/cmake-presets.7.html",)),
    "PK205": Entry("part left out of the tree", """\
This project's tree leaves out the part the command needs (the tests, for
example). 'pk tree' shows the tree. TREE.md says how to bring a part back.""",
                   ("kit:TREE.md",)),
    "PK206": Entry("shared kit not installed", """\
The project is on a shared kit (.pk/kit.conf names it) and this machine does
not have it in ~/.pk/kits (PK_KITS, PK_HOME move it). A stock kit, named by its
version, installs anywhere: 'pk kit install VERSION', or on CI 'pip install
qcdx==VERSION' then 'python -m qcdx kit install VERSION' (pk-setup does that).
CMake run by itself downloads a stock kit from GitHub; from CMake this error
means that it could not, and it says why (PK_KIT_URL names a mirror).
A saved kit is only where it was saved: 'pk kit export' it there and 'pk kit
import' it here, or 'pk kit pull --changes' there, which puts its changes in
the project and moves it onto the stock kit they were made on.""",
                   ("kit:KIT.md#where-a-shared-kit-comes-from",)),
    "PK207": Entry("kit changes not saved", """\
The command would drop changes made to the kit in this project (pulled files,
or the kit in the tree), so it asks what to do with them: --save=NAME keeps
them as a saved kit of your own (and the project uses it), --keep (pk kit
share) keeps them in the project as pulled files over the shared kit, and
--discard drops them. 'pk kit diff' shows what they are.""",
                   ("kit:KIT.md#changing-a-shared-kit",)),
    "PK208": Entry("not a kit pk can use", """\
The name is not an installed kit, not a valid kit name, or the kit cannot be
shared. A kit is named by its version (0.5.0, a stock kit) or by the name it
was saved as (a letter first; letters, digits and _ . -). Kits from QCDX 0.4.0
and older only work as a copy in each project ('pk sync' updates such a
project's kit first). 'pk kit list' shows what is installed.""",
                   ("kit:KIT.md",)),
    "PK209": Entry("not for a shared kit", """\
The command works on a kit in the project's tree, and this project is on a
shared kit (or the other way round). 'pk sync' updates a kit in the tree; a
project on a shared kit moves to another one with 'pk kit use', or puts the
kit back in its tree with 'pk kit vendor'.""",
                   ("kit:KIT.md",)),
    "PK210": Entry("pk kit failed", """\
The message says what 'pk kit' could not do. 'pk kit --help' lists the
commands; 'pk kit' inside a project shows where its kit comes from.""",
                   ("kit:KIT.md",)),
    "PK211": Entry("kit already there", """\
A kit by that name is installed (or saved) already. --force replaces it;
'pk kit remove NAME' deletes it first. Projects on it use the new one from
their next command.""",
                   ("kit:KIT.md#the-kits-on-this-machine",)),
    "PK212": Entry("kit in the store changed", """\
A kit in ~/.pk/kits no longer has the files it was installed with (an edit,
a disk problem). Kits in the store are shared, so they are never edited:
'pk kit pull' brings files into one project to change them. 'pk kit install
--force VERSION' writes a stock kit again.""",
                   ("kit:KIT.md#the-kits-on-this-machine",)),
    "PK213": Entry("the current folder is gone", """\
The folder this shell is in was deleted, or replaced by a new one of the same
name (a git checkout, 'rm -rf' in another window), so there is no folder to
look for a project in. 'cd' to a folder that exists; 'cd "$PWD"' enters the new
one of the same name.""",
                   ("kit:PK.md#limits",)),
    "PK214": Entry("CMake can't build in this folder", """\
A folder on the way to the project has a character in its name that CMake or
Ninja reads as something else: ';' separates CMake's lists, '<' and '>' are its
generator expressions, '"' and '\\' its quoting, '|' is Ninja's. Rename that
folder or move the project. Spaces, accents, other alphabets, brackets and
every other sign are fine. (Other alphabets need a Ninja that works in UTF-8 on
Windows: pip's, MSYS2's and Ninja's own do, the one that comes with WinLibs'
GCC doesn't.)
On Windows a network folder (\\\\server\\share, and WSL's disks: \\\\wsl.localhost)
needs a drive letter: cmd, which every build tool starts, can't work in one
without.""",
                   ("kit:PK.md#limits",)),
    "PK215": Entry("the system refused a file", """\
The operating system would not let pk read or write a file: it belongs to
another user, the disk is full or read-only, the path is too long, or (Windows)
another program has it open. The message names the file and the system's own
reason.""",
                   ("kit:PK.md#limits",)),

    "PK216": Entry("Windows does not let the program run", """\
Something on this computer decides which programs may run, and a program you
have just built is one it has never seen. On Windows 11 that is Smart App
Control, which blocks unknown, unsigned programs, the compiler's own too at
times. It is in Settings > Privacy & security > Windows Security > App & browser
control > Smart App Control settings; it has no exceptions, only on and off, so
weigh what it protects you from. A virus scanner can take a new program for a
virus: exclude the project's build folder (Windows Security > Virus & threat
protection > Manage settings > Exclusions). On a computer of your work or
school, ask IT.""",
                   ("https://learn.microsoft.com/windows/apps/develop/smart-app-control/overview",
                    "kit:PK.md#limits")),

    # tools and the machine
    "PK217": Entry("no workspace here", """\
'pk workspace' works on the projects below a folder with a .pk/workspace.conf,
and there is none here or above. 'pk workspace init' in the folder that has your
projects makes it one.""", ("kit:PK.md#workspaces",)),
    "PK218": Entry("workspace can't be used", """\
What .pk/workspace.conf lists doesn't work out: a folder that isn't there or has
no project in it, two projects of one name (a package has to be one of them),
projects that need each other in a ring, or a line pk doesn't know. The message
names it, 'pk workspace list' shows them all.""", ("kit:PK.md#workspaces",)),

    "PK300": Entry("tool missing", """\
A program the command runs is not on PATH, not named by PK_<TOOL> (PK_CMAKE,
PK_NINJA, ...) and not where its installers put it. The fix line is the usual
way to install it on this system; 'pk doctor' checks every tool pk uses at
once, and says where each one was found. The runtime library a compiler links
for --sanitize and --coverage counts too: most systems have it in a package of
its own, Visual Studio in its installer.
When QCDX was installed with pipx, 'pipx install "qcdx[tools]"' brings Conan,
CMake and Ninja along (a compiler is still needed).""",
                   ("kit:PK.md#commands",)),
    "PK301": Entry("not available on this system", """\
The command needs something this operating system does not have (Valgrind
only runs on Linux, a cross-compiled binary does not run here).""",
                   ("kit:PK.md#limits",)),
    "PK302": Entry("needs an answer", """\
The command changes or deletes files and asks first, but there is no terminal
to ask on (CI, a pipe). Pass --yes when that is really wanted.""",
                   ("kit:PK.md#flags",)),
    "PK303": Entry("tool override names nothing", """\
An environment variable PK_<TOOL> (PK_CMAKE, PK_CTEST, PK_NINJA, PK_CONAN,
PK_GIT, PK_CLANG_FORMAT, ...) names the program pk should run for that tool,
and what it names is not a program. Point it at the program (a path or a
name on PATH), or unset it to let pk find the tool itself.""",
                   ("kit:PK.md#tools",)),

    # dependencies: the package manager
    "PK400": Entry("installing the dependencies failed", """\
The package manager could not install the dependencies. Its own error lines
are printed above the error; the whole output is in the log. Common causes:
no network for a package not in its cache, a version range nothing matches,
a profile the compiler does not fit, or a package that failed to build from
source.""",
                   ("kit:PK_DEP.md",)),
    "PK401": Entry("C or C++ standard not supported by the compiler", """\
The compiler is older than a standard the project asks for, or than the C++
library it uses. 'pk std CXX C' lowers the project's standards, which 'pk fix'
does; or take a newer compiler ('pk build --toolchain=NAME'). The project's
standards are in <profiles>/standards, set for the project only. A plain
compiler.cppstd or compiler.cstd line in a profile is what the dependencies
build with, and Conan checks that one itself (gcc 13 has no compiler.cstd=23,
gcc 14 does): lower it in that profile.""",
                   ("kit:PK_DEP.md",)),
    "PK402": Entry("package remote not reachable", """\
The package manager, git or CMake could not reach a server they download from,
or don't trust its certificate. Check the network and the proxy
(HTTPS_PROXY), and Conan's list of remotes. When every package is already in
Conan's cache, it can install without asking any remote. PK_DEP.md has what
each tool reads behind a proxy.""",
                   ("kit:PK_DEP.md",)),
    "PK403": Entry("package or version not found", """\
No remote has a package matching the name and version (range) in deps.json,
or the lockfile pins a version the remotes do not have any more. Check the
name and versions there are, and change the requirement with 'pk dep set'.""",
                   ("kit:PK_DEP.md",)),
    "PK404": Entry("lockfile out of date", """\
The lockfile (conan.lock) pins the exact version of every dependency, and a
requirement is not in it (deps.json changed without 'pk dep lock'). 'pk dep
lock' writes it again, which is what 'pk fix' runs.""",
                   ("kit:PK_DEP.md",)),
    "PK405": Entry("no default package profile", """\
The package manager needs a profile describing this machine, made once (for
Conan: 'conan profile detect'). 'pk fix' (and 'pk doctor --fix') creates it.""",
                   ("kit:PK.md#commands",)),
    "PK406": Entry("package manager does not know this compiler", """\
The package manager lists the compiler versions it knows, and this compiler
is newer. Upgrading the package manager brings a newer list.""",
                   ("kit:PK_DEP.md",)),
    "PK407": Entry("a dependency failed to build", """\
No prebuilt binary matched this configuration, so the package was built from
source, and that build failed. Its output is in the log. Often another
version of the package, or a compiler setting closer to the prebuilt
binaries, avoids building it at all.""",
                   ("kit:PK_DEP.md",)),
    "PK408": Entry("a package's libraries are not where its recipe says", """\
The package was built and installed, but its library files are not named
what the package's recipe tells the build to link, so finding the package
fails. It is a bug in the package or its recipe, usually for one platform or
compiler. A known one has a fix line (often an option for the package, which
rebuilds it once); otherwise report it to the package's recipe, with the log.""",
                   ("kit:PK_DEP.md",)),
    "PK409": Entry("a package does not link a system library it needs", """\
Linking stops on functions of a system library (GDI+, Winsock, ...) that a
package uses: the package's recipe does not list that library, so nothing
links it. Link it to the package's CMake target yourself, which puts it
after the package's own libraries (MinGW's linker needs that order).""",
                   ("kit:PK_DEP.md", "https://cmake.org/cmake/help/latest/command/target_link_libraries.html")),
    "PK410": Entry("pk dep failed", """\
'pk dep' manages deps.json and conan.lock; the message says what it refused
or what failed. 'pk dep help' lists its commands.""",
                   ("kit:PK_DEP.md",)),
    "PK411": Entry("pk package failed", """\
'pk package' runs the package manager's packaging commands; the message says
what is missing.""",
                   ("kit:PACKAGE.md",)),
    "PK412": Entry("Conan and vcpkg both used", """\
Conan and vcpkg each install packages through a CMake toolchain file of their
own, and a build has one toolchain file. deps.json takes packages from both
(a package's own "manager", or deps.json's default). Move one side's packages
to the other ('pk dep set NAME --manager vcpkg'), or to a manager that needs
no toolchain: fetch, cpm, xrepo, conda, spack or system. 'pk dep ls' shows
where every package comes from.""",
                   ("kit:PK_DEP.md#mixing-managers",)),
    "PK413": Entry("a package manager can't use a deps.json entry", """\
Each manager gets deps.json's packages in its own words: a conda MatchSpec, a
Spack spec, vcpkg.json. Some Conan version ranges have no such words (two
sets of conditions with '||', an upper bound Spack can't say). The message
says which package; give the manager's own spelling in the package's entry
for it ("conda": {"spec": ...}, "spack": {"spec": ...}).

It is also what a vcpkg.json with something of yours in it gets: pk writes
that file from deps.json, and stops instead of writing over a port you added
or took out there ('vcpkg add port zlib'). 'pk dep add zlib/VERSION --manager
vcpkg --cmake-package ZLIB --target ZLIB::ZLIB' puts it into deps.json;
'pk dep switch' writes the file again without it.""",
                   ("kit:PK_DEP.md#package-managers", "kit:PK_DEP.md#vcpkg")),
    "PK414": Entry("deps.json can't be read", """\
deps.json lists the project's packages and the managers they come from, and it
is not a JSON object pk can read: a comma or quote too many or too few, a merge
conflict left in it, or the wrong file. The message says where reading it
stopped. git has the last one that worked: 'git diff deps.json'.""",
                   ("kit:PK_DEP.md",)),

    # configure (CMake)
    "PK500": Entry("configure failed", """\
CMake stopped while configuring. Its 'CMake Error' block above says where
(file and line) and why; the whole output is in the log. 'pk configure
--verbose' shows everything CMake prints.""",
                   (f"{CMAKE}/manual/cmake.1.html",)),
    "PK501": Entry("no compiler found", """\
CMake found no C or C++ compiler, or one that can't build an empty program: a
part of it is missing, or a flag in CFLAGS, CXXFLAGS or LDFLAGS breaks it.
Install one (the fix line has the usual way here) and make sure it is on PATH
in this shell; 'pk doctor' checks it. After installing, the old tree must
forget its failed search: 'pk fix' reconfigures from scratch.""",
                   (f"{CMAKE}/variable/CMAKE_LANG_COMPILER.html",)),
    "PK502": Entry("CMake too old", """\
The project needs a newer CMake than the one on PATH. pip and pipx install
current releases on every system.""",
                   ("https://cmake.org/download/",)),
    "PK503": Entry("package not found by find_package", """\
CMake was asked for a package (find_package) that nothing provides. Packages
come from the package manager: 'pk dep add' puts one in deps.json, and 'pk
dep why NAME' shows what a dependency provides. When the package is meant to
come from the system, install its development files.""",
                   ("kit:PK_DEP.md", f"{CMAKE}/command/find_package.html")),
    "PK504": Entry("build tree made by something else", """\
The build tree's CMakeCache.txt was written for another source directory or
another generator (the project moved, or the tree was configured by hand). A
fresh configure fixes it, which 'pk fix' runs ('pk configure --reset').""",
                   (f"{CMAKE}/manual/cmake.1.html#cmdoption-cmake-fresh",)),
    "PK505": Entry("toolchain file missing", """\
The preset's toolchain file is written by the deps step, and it is gone
(build/ was cleaned by hand). 'pk fix' installs the dependencies again.""",
                   ("kit:PK.md#what-pk-decides-for-you",)),
    "PK506": Entry("a target has none of its files", """\
pk_create_library (or another pk_create_*) was told the target needs source
files or public headers (REQUIRE_SOURCES, REQUIRE_PUBLIC_HEADERS) and found
none: the files were deleted or moved, or the directory it looks in is empty.
Put a file back, or drop the REQUIRE_ option when the target really has none
(a header-only library has no sources).""",
                   ("kit:PK.md#output-and-errors",)),
    "PK507": Entry("fetched archive does not match its pin", """\
With the fetch package manager, each package's archive is pinned by the
sha256 in its "fetch" entry in deps.json. The archive downloaded from its
"url" has another hash: the url points somewhere else now, or the file there
was replaced. Check the url; when the new archive is the one you want, put
its hash (the 'actual' one in the message) in deps.json.""",
                   ("kit:PK_DEP.md#package-managers",)),

    # build
    "PK508": Entry("C++ modules need newer tools", """\
A file that ends in .cppm (or .ixx, .mpp, .ccm, .cxxm) is a C++ module. CMake
builds them from 3.28 on, with Ninja 1.11 or Visual Studio 2022, in C++20 or
newer, with GCC 14, Clang 16 (and its clang-scan-deps) or Visual Studio 2022
17.4. Xcode's Clang can't say what a file imports, so there it takes
Homebrew's llvm. The message says which of these is missing here.""",
                   ("kit:CMAKE.md#modules", f"{CMAKE}/manual/cmake-cxxmodules.7.html")),
    "PK600": Entry("compile error", """\
The compiler stopped on an error in the source. The first error is shown
with its file and line; fix that one first, later errors often follow from
it. 'pk build --verbose' shows the full compiler command lines.""",
                   ("kit:PK.md#output-and-errors",)),
    "PK601": Entry("link error", """\
Everything compiled but the linker found no definition for a function or
variable that is used, or not even the library it was told to link. Usually
the definition is missing, its source file is not in the target, or the
library that has it is not linked (target_link_libraries, or a deps.json
package with its CMake target). Two definitions of one name end here as well:
keep one, and put 'inline' in front of a function that is defined in a header.""",
                   ("kit:PK_DEP.md", f"{CMAKE}/command/target_link_libraries.html")),
    "PK602": Entry("header not found", """\
A #include names a header the compiler cannot find: a typo, a header of a
dependency that is not in deps.json, or an include directory not given to
the target.""",
                   ("kit:PK_DEP.md", f"{CMAKE}/command/target_include_directories.html")),
    "PK603": Entry("build files broken", """\
The build tool could not load or regenerate its build files. A fresh
configure fixes it, which 'pk fix' runs.""",
                   (f"{CMAKE}/manual/cmake.1.html#cmdoption-cmake-fresh",)),
    "PK604": Entry("build failed", """\
The build stopped. The failing step's output is printed above; the whole
output is in the log.""",
                   ("kit:PK.md#output-and-errors", f"{CMAKE}/manual/cmake.1.html#build-a-project")),
    "PK605": Entry("install failed", """\
'cmake --install' stopped: the destination is not writable, or the tree was
not built. The log has the whole output.""",
                   (f"{CMAKE}/manual/cmake.1.html#install-a-project",)),
    "PK606": Entry("no main function", """\
An executable was linked without a main(). Usually the file that has it is
not in the target, main is inside a namespace, or it is misspelled. When it
is in a static library (or wxWidgets' wxIMPLEMENT_APP is), the linker never
takes it out of the library: it only takes a library's files that something
already linked uses, and nothing calls main. Keep it in the app's sources. MinGW
then reports a missing WinMain, MSVC a missing main or WinMain referenced in
invoke_main, Linux an undefined main in _start: all the same cause.""",
                   ("kit:PK.md#output-and-errors", "https://en.cppreference.com/w/cpp/language/main_function")),
    "PK607": Entry("not enough memory", """\
The system stopped a compiler or linker, or did not start one, because memory
(or the number of processes allowed) ran out. A C++ compiler takes up to a few
hundred MB, some headers and LTO much more, and the build tool starts as many
as there are processors, so a small machine, a Raspberry Pi, a virtual machine
or a container with a limit runs out first. Fewer at once ('pk build -j2')
builds the same, only slower: 'pk fix' runs it with half the jobs.""",
                   ("kit:PK.md#limits",)),
    "PK608": Entry("a program is still running", """\
Windows does not let anyone replace a program or DLL while it runs, so the
linker can't write the new one: the app from an earlier 'pk run' is still open
(also without a window: see the Task Manager), a debugger holds it, or a virus
scanner is reading it. Close it and build again.""",
                   ("kit:PK.md#limits",)),
    "PK609": Entry("a tool of the build crashed", """\
The compiler, the linker or another program the build runs stopped with a crash
of its own (a segmentation fault, an "internal compiler error") and not with an
error in your code. At the same file every time it is a bug in that program,
which another version of it or another compiler doesn't have. Somewhere else
each time it is the machine: memory that runs out or is faulty.""",
                   ("kit:PK.md#output-and-errors",)),

    # run and test
    "PK700": Entry("tests failed", """\
One or more tests failed; their output is printed above. 'pk fix' runs only
the failed ones again. 'pk test -R NAME' runs the tests matching NAME.""",
                   (f"{CMAKE}/manual/ctest.1.html",)),
    "PK701": Entry("nothing to run", """\
pk did not find the executable to run: no app directories, or the build made
no executable by that name. The message lists what the build did make. For
'pk test', 'pk fuzz' and 'pk bench': none matches the name, or there is none.""",
                   ("kit:PK.md#commands",)),
    "PK702": Entry("the installed package failed a check", """\
'pk stage' installs the project into stage/ and uses it the way another project
would: its files, its pkg-config file, and a small program that finds it with
find_package and links it. One of those checks failed; what the tool said is
printed above, next to its FAIL line.""",
                   ("kit:VERIFY.md",)),
    "PK703": Entry("the program crashed", """\
Your program was started and the system stopped it: a signal on Linux and
macOS, an exception code on Windows. The message says which and what it usually
means. AddressSanitizer (GCC and Clang, not MinGW's GCC) names the line and the
memory: 'pk run --variant=asan --sanitize=address,undefined' builds with it in a
tree of its own. A debugger stops where it happens: 'bt' in gdb and lldb.""",
                   ("kit:PK.md#commands", "https://github.com/google/sanitizers/wiki/AddressSanitizer")),

    # sync and git
    "PK704": Entry("too few lines are tested", """\
'pk coverage' runs the tests and counts which lines of the project they ran.
Fewer than '--min' asks for, or none at all: tests that link nothing of the
project count nothing. The NOT RUN column names the lines.""",
                   ("kit:PK.md#commands",)),
    "PK705": Entry("a benchmark got slower, or failed", """\
'pk bench --compare=FILE --limit=PERCENT': one of the benchmarks takes longer
than in the saved run, by more than that. The table has every change; one that
says 'within the spread' is no bigger than what differs from run to run, and a
file from another computer or compiler compares those too. When it has to take
longer now, save the results again. Or a benchmark's program ended with an
error (a REQUIRE() in it that fails): then its output says why.""",
                   ("kit:PK.md#benchmarks",)),
    "PK706": Entry("programs of an older version can't use this one", """\
'pk abi' compared this version's shared libraries with an older one's. A
function that is gone is missing when a program built with the older version
starts; a type whose size or members changed is read in the wrong places, and
nobody says so. Either keep both (add functions instead of changing them,
keep a class's members out of its header), or let the version say it: another
major version, below 1.0 another minor one, is what programs are built again
for. The report has every change.""",
                   ("kit:PK.md#shared-libraries", "https://semver.org")),
    "PK707": Entry("no older version to compare with", """\
'pk abi' takes the older version from git: the newest tag vX.Y.Z unless you
name one. There is no git here, no such tag (a CI that clones only the last
commit has none: 'git fetch --tags', or fetch-depth: 0), or that version can't
be built on this machine.""",
                   ("kit:PK.md#shared-libraries",)),
    "PK800": Entry("repository not ready for sync", """\
'pk sync' makes one commit that holds only the kit update, so the repository
must be in a state where that is possible: at least one commit, no merge in
progress, nothing staged, and no uncommitted changes in the kit paths.""",
                   ("kit:PK.md#sync-kit-updates-from-the-template", "https://git-scm.com/docs/git-stash")),
    "PK801": Entry("template not reachable", """\
pk could not fetch the template (QCDX) to sync from. Check the network, or
sync from a local clone: 'pk sync --from /path/to/QCDX'.""",
                   ("kit:PK.md#sync-kit-updates-from-the-template",)),
    "PK802": Entry("template history does not match", """\
pk could not find the template commit this kit was synced from. Give it
with --base COMMIT (the QCDX commit the kit currently matches).""",
                   ("kit:PK.md#sync-kit-updates-from-the-template",)),
    "PK803": Entry("commit failed", """\
git refused the commit (a hook, signing, no user.name). The change is staged:
commit it yourself once git is happy.""",
                   ("https://git-scm.com/docs/git-commit",)),

    # the other pk tools
    "PK900": Entry("pk tree failed", "'pk tree help' lists what it does; the message says what went wrong.",
                   ("kit:TREE.md",)),
    "PK901": Entry("pk rename failed", "The message says what 'pk rename' refused.", ("kit:PK.md#commands",)),
    "PK902": Entry("pk release failed", "The message says which release step failed.", ("kit:RELEASE.md",)),
    "PK903": Entry("pk verify failed", "The message says what 'pk verify' could not do.", ("kit:VERIFY.md",)),
    "PK904": Entry("pk new failed", "The message says what 'pk new' refused.", (f"{REPO_URL}#readme",)),
    "PK905": Entry("project registry unreadable", """\
The list of known projects (in ~/.pk) could not be read. Delete the file the
message names; running pk inside a project adds it again.""",
                   (f"{REPO_URL}#readme",)),
    "PK906": Entry("pk config refused", """\
The per-user defaults (~/.pk/config, or $PK_HOME/config) could not be read,
or the key or value given is not one pk takes. 'pk config --help' lists
every key and the values it takes; 'pk config path' says where the file is.""",
                   (f"{REPO_URL}#readme",)),
    "PK907": Entry("project standards", """\
The project's C and C++ standards are in <profiles>/standards (a Conan profile
every other profile includes) and in pk_project_setup() in CMakeLists.txt.
'pk std' shows them; 'pk std CXX C' sets both, so they always agree. Conan's
toolchain passes the profile's to CMake, so the profile wins when they differ.""",
                   ("kit:PK.md#standards",)),
    "PK908": Entry("pk adopt failed", """\
'pk adopt' makes an existing CMake project a QCDX project, and the message
says what stopped it: no CMakeLists.txt, a CMakePresets.json or a folder of
the project's own where pk needs to put its files, a name pk cannot use
(--name=NAME), or a conanfile of its own with --deps=conan. Nothing changed.""",
                   ("kit:KIT.md#adopting-and-ejecting",)),
    "PK909": Entry("pk eject failed", """\
'pk eject' makes the project a plain CMake project. It stops before changing
anything when the repository has uncommitted changes (git is how to undo it;
--force goes on anyway), when the folder the CMake modules move to is not
empty (--into=DIR), or when a shared kit it needs is not installed.""",
                   ("kit:KIT.md#adopting-and-ejecting",)),
    "PK910": Entry("pk add failed", """\
'pk add' puts one more library, application, test or class in the project, and
the message says why it can't: a name that is taken or that CMake or Windows
keep for themselves, a file that is there already, or a tree where the code has
no folder per library, which has room for one. Nothing changed.""",
                   ("kit:PK.md#adding-code", "kit:TREE.md")),
    "PK911": Entry("pk ci failed", """\
'pk ci run' and 'pk ci release' install what a target needs on a CI's machine
and then verify or pack it. The message says which step failed, and the step's
own output is above it: a mirror that is down for the moment, a package this
system calls something else, or a target that needs another system. 'pk ci add'
keeps a CI file that is there and not the one it would write.""",
                   ("kit:CI.md",)),
    "PK912": Entry("pk workspace failed", """\
Either a command failed in one of the projects, and its own error is above; or
the message says what 'pk workspace' refused: a folder with no project in it, a
name no project has, a workspace that is there already.""", ("kit:PK.md#workspaces",)),
    "PK999": Entry("a bug in pk", """\
pk stopped on something it does not handle. It is pk's fault, not your
project's: please report it, with the log the message names (it says where in
pk it happened). PK_DEBUG=1 prints the same on the terminal.""",
                   (f"{REPO_URL}/issues",)),

}


def fix_run(argv: Sequence[str], say: str = "", rerun: bool = True) -> Dict[str, object]:
    """A fix 'pk fix' runs: a command line ("pk" first means this project's
    pk); `rerun` runs the failed command again afterwards."""
    return {"run": list(argv), "say": say, "rerun": rerun}


def fix_edit(path: str, old: str, new: str, say: str, rerun: bool = True) -> Dict[str, object]:
    """A fix 'pk fix' applies: replace the regex `old` with `new` in `path`
    (relative to the project)."""
    return {"edit": [path, old, new], "say": say, "rerun": rerun}


def fix_steps(steps: Sequence[Dict[str, object]], say: str, rerun: bool = True) -> Dict[str, object]:
    """Several fix_run/fix_edit steps 'pk fix' applies in order, as one fix
    (when doing them one at a time would rebuild something twice)."""
    return {"steps": list(steps), "say": say, "rerun": rerun}


def fix_hint(say: str) -> Dict[str, object]:
    """A fix only you can do: shown, never run."""
    return {"say": say}


class Problem:
    """One error: `code` from CATALOG, `message` what happened, `why` the
    cause when known, `fixes` from fix_run/fix_edit/fix_hint, `details` the
    tool's own lines to show, `log` the full output, `status` the exit code."""

    def __init__(self, code: str, message: str, why: str = "", fixes: Sequence[Dict[str, object]] = (),
                 details: Sequence[str] = (), log: str = "", docs: Sequence[str] = (), status: int = 1) -> None:
        self.code = code
        self.message = message
        self.why = why
        self.fixes = list(fixes)
        self.details = list(details)
        self.log = log
        self.docs = list(docs)
        self.status = status

    def to_json(self) -> Dict[str, object]:
        return {"code": self.code, "message": self.message, "why": self.why, "fixes": self.fixes,
                "log": self.log, "docs": self.docs}

    @classmethod
    def from_json(cls, data: Dict[str, object]) -> "Problem":
        return cls(str(data.get("code", "")), str(data.get("message", "")), str(data.get("why", "")),
                   list(data.get("fixes") or []), (), str(data.get("log", "")), list(data.get("docs") or []))


def kit_version() -> str:
    try:
        with open(os.path.join(KIT_DIR, "VERSION"), encoding="utf-8") as file:
            return file.read().strip()
    except OSError:
        return ""


# What to do, for an error that came with no fix line of its own: every code
# has one ({pk} is the command that ran, 'pk' or './scripts/pk.py').
DEFAULT_FIX: Dict[str, str] = {
    "PK100": "{pk} help    (every command)",
    "PK101": "type more of the command's name ({pk} help lists them)",
    "PK102": "{pk} help COMMAND    (the flags it takes)",
    "PK103": "{pk} help COMMAND    (the flags it takes)",
    "PK104": "--flag=VALUE    ({pk} help COMMAND says what it takes)",
    "PK105": "{pk} help COMMAND    (the values it takes)",
    "PK106": "{pk} help COMMAND    (what it takes)",
    "PK107": "keep only one of them",
    "PK200": "cd into a project, or {pk} new NAME",
    "PK201": "{pk} tree check    (what is missing, and where)",
    "PK202": "fix the value or delete the line (pk.conf, or the environment variable)",
    "PK203": "{pk} list    (the cross targets this project has)",
    "PK204": "compare CMakePresets.json with the template's (git show, or {pk} sync)",
    "PK205": "copy the part from a new project that has it    (TREE.md says how)",
    "PK206": "pk kit install VERSION",
    "PK207": "--save=NAME, --keep or --discard    (pk kit diff: what changed)",
    "PK208": "pk kit list    (the kits installed here)",
    "PK209": "pk kit    (where this project's kit comes from)",
    "PK210": "pk kit --help",
    "PK211": "--force replaces it",
    "PK212": "pk kit install --force VERSION",
    "PK213": "cd to a folder that exists",
    "PK214": "rename the folder, or move the project out of it",
    "PK215": "look at the file the message names, then run it again",
    "PK216": "allow the program in Windows Security    (pk explain PK216 says where)",
    "PK217": "pk workspace init    (in the folder above your projects)",
    "PK218": "pk workspace list    (the projects, and what each one uses)",
    "PK300": "{pk} doctor    (every tool, and how to install the missing ones)",
    "PK301": "run it on a system that has it",
    "PK302": "--yes answers yes",
    "PK303": "point PK_<TOOL> at the program, or unset it",
    "PK400": "{pk} build -v    (the package manager's whole output)",
    "PK401": "{pk} std CXX C    (standards the compiler has)",
    "PK402": "check the network or proxy, and the remotes (conan remote list)",
    "PK403": "{pk} dep set NAME RANGE    (a version that exists)",
    "PK404": "{pk} dep lock",
    "PK405": "conan profile detect",
    "PK406": "pip install -U conan",
    "PK407": "{pk} build -v    (the package's build output); another version may have a prebuilt binary",
    "PK408": "another version of the package, or an option that fixes its recipe",
    "PK409": "target_link_libraries() the system library to the package's target",
    "PK410": "{pk} dep help",
    "PK411": "{pk} help package",
    "PK412": "{pk} dep set NAME --manager MANAGER    (one side's packages elsewhere)",
    "PK413": "{pk} dep check    (every entry a manager can't use)",
    "PK414": "correct deps.json where the message says    (git diff deps.json: what changed)",
    "PK500": "{pk} configure -v    (everything CMake prints)",
    "PK501": "{pk} doctor    (installs a compiler: the fix line there)",
    "PK502": "pip install -U cmake",
    "PK503": "{pk} dep add NAME/RANGE    (or install the system's development files)",
    "PK504": "{pk} configure --reset",
    "PK505": "{pk} build    (installs the dependencies again)",
    "PK506": "put the files back, or drop the REQUIRE_ option",
    "PK507": "check the url; a new archive you trust: its sha256 into deps.json",
    "PK508": "{pk} build --toolchain=NAME    (another compiler; {pk} help build)",
    "PK600": "fix the first error; {pk} build -v shows the compiler's command",
    "PK601": "define it, add its source to the target, or link the library that has it",
    "PK602": "check the #include, deps.json, and the target's include directories",
    "PK603": "{pk} configure --reset",
    "PK604": "{pk} build -v    (the failing step's whole output)",
    "PK605": "{pk} build first; check the destination is writable",
    "PK606": "add the file with main() to the executable's sources",
    "PK607": "{pk} build -j1    (one compiler at a time)",
    "PK608": "close the program, then build again",
    "PK609": "{pk} build -j1    (a crash that is gone then was the machine's memory)",
    "PK700": "{pk} test -- --rerun-failed",
    "PK701": "{pk} run NAME    (an executable the build made)",
    "PK702": "look at the first FAIL line above, and what is printed over it",
    "PK703": "{pk} run --variant=asan --sanitize=address,undefined    (names the line)",
    "PK704": "test the lines NOT RUN names    ({pk} add test NAME starts a file)",
    "PK705": "{pk} bench --save=FILE    (when it has to take longer now)",
    "PK706": "{pk} bump major    (below 1.0: minor)",
    "PK707": "{pk} abi COMMIT    (a tag, a branch or a commit to compare with)",
    "PK800": "commit or stash, then {pk} sync",
    "PK801": "{pk} sync --from /path/to/QCDX",
    "PK802": "{pk} sync --base COMMIT",
    "PK803": "git commit    (the change is staged)",
    "PK900": "{pk} tree help",
    "PK901": "{pk} help rename",
    "PK902": "{pk} help release",
    "PK903": "{pk} help verify",
    "PK904": "pk new --help",
    "PK905": "delete the file the message names",
    "PK906": "pk config --help",
    "PK907": "{pk} std    (the standards; '{pk} std CXX C' sets both)",
    "PK908": "pk adopt --help",
    "PK909": "pk eject --help",
    "PK910": "{pk} add help",
    "PK911": "{pk} ci help",
    "PK912": "pk workspace --help",
    "PK999": f"report it, with the log: {REPO_URL}/issues",
}


def doc_target(doc: str, online: bool = False) -> Tuple[str, str]:
    """(text to show, link target) of a CATALOG doc: a URL as it is, a kit
    doc as its path here (relative when below the current directory), or
    online on GitHub at this kit's tag."""
    if not doc.startswith("kit:"):
        return doc, doc
    name, _, anchor = doc[len("kit:"):].partition("#")
    path = os.path.join(KIT_DIR, "docs", name)
    if online or not os.path.isfile(path):
        version = kit_version()
        url = f"{REPO_URL}/blob/{'v' + version if version else 'main'}/cmake/projectkit/docs/{name}"
        url += f"#{anchor}" if anchor else ""
        return url, url

    shown_path = path
    try:
        relative = os.path.relpath(path)
        if not relative.startswith(".."):
            shown_path = relative
    except (OSError, ValueError):
        pass
    shown_path = shown_path.replace(os.sep, "/")
    return shown_path + (f"#{anchor}" if anchor else ""), path


def runnable(fix: Dict[str, object]) -> bool:
    return "run" in fix or "edit" in fix or "steps" in fix


def fix_text(fix: Dict[str, object], self_name: str) -> str:
    if "steps" in fix:
        return " then ".join(fix_text(step, self_name) for step in fix["steps"])  # type: ignore[union-attr]
    if "run" in fix:
        argv = [str(word) for word in fix["run"]]  # type: ignore[union-attr]
        if argv and argv[0] == "pk":
            argv[0] = self_name
        return shown(argv)
    return str(fix.get("say", ""))


def render(problem: Problem, self_name: str = "pk") -> List[str]:
    entry = CATALOG.get(problem.code)
    lines = [f"{C.red}{C.bold}error{C.reset}{C.dim}[{problem.code}]{C.reset}{C.bold}: {problem.message}{C.reset}"]

    def row(label: str, first: str, *more: str) -> None:
        lines.append(f"{C.cyan}{label:>6}{C.reset}  {first}")
        lines.extend(f"        {line}" for line in more)

    if problem.why:
        import shutil
        import textwrap

        width = max(shutil.get_terminal_size((100, 20)).columns - 9, 40)
        row("why", *[part for line in problem.why.splitlines()
                     for part in (textwrap.wrap(line, width, break_on_hyphens=False) or [""])])
    told = False
    fixes = list(problem.fixes)
    if not fixes and problem.code in DEFAULT_FIX:
        fixes = [fix_hint(DEFAULT_FIX[problem.code].format(pk=self_name))]
    for index, item in enumerate(fixes):
        text = fix_text(item, self_name)
        if index and text.startswith("or "):
            text = text[3:]
        if "run" in item:
            text = f"{C.yellow}{text}{C.reset}" + (f"    {C.dim}{item['say']}{C.reset}" if item.get("say") else "")
        elif "steps" in item:
            text = str(item.get("say", ""))
        row("fix" if index == 0 else "or", text)
        if not told and runnable(item):
            told = True
            what = "runs it" if "run" in item else "does it"
            then = ", then runs the failed command again" if item.get("rerun") else ""
            lines.append(f"        {C.dim}'{self_name} fix' {what} for you{then}{C.reset}")
    if problem.log:
        row("log", link(problem.log.replace(os.sep, "/"), problem.log))
    docs = list(problem.docs) + [doc for doc in (entry.docs if entry else ()) if doc not in problem.docs]
    shown_docs = [link(*doc_target(doc)) for doc in docs[:2]]
    shown_docs.append(f"{C.dim}{self_name} explain {problem.code}{C.reset}")
    row("docs", *shown_docs)
    return lines


# The project and the command line of this run, for the errors reported without them
_RUN: Dict[str, object] = {}


def begin(root: str, argv: Sequence[str]) -> None:
    """From here on every error of this run is the project's last one: 'pk fix'
    never works on an older command's."""
    _RUN.update(root=root, argv=list(argv), older=_recorded_at(root))


def _recorded_at(root: str) -> int:
    try:
        return os.stat(os.path.join(root, *LAST_ERROR.split("/"))).st_mtime_ns
    except OSError:
        return 0


def end(status: int) -> None:
    """After a command that failed and recorded nothing, an older error isn't the last one any more."""
    if _RUN and status not in (0, 130, 141) and _recorded_at(str(_RUN["root"])) == _RUN["older"]:
        forget(str(_RUN["root"]))


def report(problem: Problem, root: Optional[str] = None, argv: Sequence[str] = (), self_name: str = "pk") -> None:
    """Prints the problem (the tool's own lines first) and, inside a project,
    records it for 'pk fix' and 'pk explain'."""
    if not root and _RUN:
        root, argv = str(_RUN["root"]), _RUN["argv"]  # type: ignore[assignment]
    flush()
    for line in problem.details:
        err(line)
    if problem.details:
        err("")
    for line in render(problem, self_name):
        err(line)
    if root:
        record(root, problem, argv)


def record(root: str, problem: Problem, argv: Sequence[str]) -> None:
    path = os.path.join(root, *LAST_ERROR.split("/"))
    data = problem.to_json()
    try:
        data.update(argv=list(argv), cwd=os.getcwd(), time=datetime.datetime.now().isoformat(timespec="seconds"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            json.dump(data, file, indent=2)
            file.write("\n")
    except OSError:
        pass


# What the system's reasons mean, and what to do about them.
REFUSED = {
    errno.EACCES: ("you may not {do} it", "check who owns it and its permissions, or use a folder of your own"),
    errno.EPERM: ("you may not {do} it", "check who owns it and its permissions, or use a folder of your own"),
    errno.EROFS: ("it is on a read-only disk", "use a folder on a disk that can be written"),
    errno.ENOSPC: ("the disk is full", "free some space ('pk full-clean' deletes what this project built), then run "
                                       "it again"),
    errno.ENAMETOOLONG: ("the path is too long for this system", "move the project to a shorter path"),
    errno.EMFILE: ("this shell may open too few files", "ulimit -n 4096    (then run it again)"),
}
if hasattr(errno, "EDQUOT"):
    REFUSED[errno.EDQUOT] = ("your disk quota is used up", "free some space, then run it again")
if os.name == "nt":
    REFUSED[errno.EACCES] = REFUSED[errno.EPERM] = (
        "another program has it open, or you may not {do} it",
        "close what uses it (a running build, an editor, a virus scanner), then run it again")


def owner_of(path: str) -> Tuple[str, str]:
    """(the owner, you) by name when `path`, or the folder it would be in,
    belongs to another user; ("", "") when it is yours."""
    try:
        import pwd
    except ImportError:
        return "", ""

    def named(user: int) -> str:
        try:
            return pwd.getpwuid(user).pw_name
        except KeyError:
            return str(user)

    while path:
        try:
            owner = os.lstat(path).st_uid
            return (named(owner), named(os.getuid())) if owner != os.getuid() else ("", "")
        except OSError:
            parent = os.path.dirname(path)
            path = parent if parent != path else ""
    return "", ""


def refused(error: OSError, root: Optional[str] = None, message: str = "") -> Problem:
    """PK215: a file the system did not let pk have, why, and what to do."""
    name = error.filename2 or error.filename
    path = os.fsdecode(name) if isinstance(name, (str, bytes)) else ""
    do = "read" if path and os.path.exists(path) and not os.access(path, os.R_OK) else "write"
    why, hint = REFUSED.get(error.errno or 0, ("", ""))
    owner, me = owner_of(path) if error.errno in (errno.EACCES, errno.EPERM) else ("", "")
    if owner:
        why = f"it belongs to {owner}, and you are {me}" + (" (pk ran with sudo, or in a container?)"
                                                            if owner in ("root", "0") else "")
        build = os.path.join(root, "build") if root else ""
        hint = f"sudo chown -R {me} {shown([build if build and path.startswith(build) else path])}" \
            "    (makes it yours; pk never needs sudo)"
    if os.name == "nt" and len(path) > 247 and error.errno in (errno.ENOENT, errno.EINVAL, errno.ENAMETOOLONG):
        why = f"the path is {len(path)} characters long, and Windows stops at 260 (a folder at 248)"
        hint = "a shorter folder for the project    (or Windows' long paths: LongPathsEnabled=1 in " \
            "HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem)"
    said = f"{error.strerror or error}" + (f": {path}" if path else "")
    return Problem("PK215", f"{message}: {said}" if message else said, why.format(do=do),
                   [fix_hint(hint)] if hint else [], status=1)


def crashed(error: BaseException, argv: Sequence[str], root: Optional[str], self_name: str = "pk") -> int:
    """An exception no command handled: the system refusing a file (PK215), or
    a bug in pk (PK999), whose traceback goes to a log instead of the terminal."""
    import tempfile
    import traceback

    trace = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    if os.environ.get("PK_DEBUG", "0") not in ("", "0"):
        err(trace)
    if isinstance(error, OSError) and error.errno is not None:
        report(refused(error, root), None, argv, self_name)
        return 1
    if isinstance(error, MemoryError):
        report(Problem("PK607", "pk itself got no more memory"), None, argv, self_name)
        return 1
    log = ""
    for folder in ([os.path.join(root, "build", "pk-logs")] if root else []) + [tempfile.gettempdir()]:
        try:
            os.makedirs(folder, exist_ok=True)
            log = os.path.join(folder, "pk-crash.log")
            with open(log, "w", encoding="utf-8", newline="\n") as file:
                file.write(f"pk {kit_version()}, Python {sys.version.split()[0]}, {sys.platform}\n"
                           f"$ {shown([self_name, *argv])}\n\n{trace}")
            break
        except OSError:
            log = ""
    report(Problem("PK999", f"pk itself failed: {type(error).__name__}: {error}",
                   "this is a bug in pk, not in your project", log=log), None, argv, self_name)
    return 1


def last(root: str) -> Optional[Dict[str, object]]:
    try:
        with open(os.path.join(root, *LAST_ERROR.split("/")), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def forget(root: str) -> None:
    try:
        os.remove(os.path.join(root, *LAST_ERROR.split("/")))
    except OSError:
        pass


def normalize_code(word: str) -> str:
    digits = re.sub(r"(?i)^pk", "", word.strip())
    return f"PK{digits}" if digits.isdigit() else word.upper()


def explain(words: Sequence[str], root: Optional[str], self_name: str = "pk") -> int:
    """'pk explain [CODE]': one code in full, the last error's code, or every
    code there is."""
    recorded = last(root) if root else None
    if words and words[0] in ("-h", "--help", "help"):
        out(f"usage: {self_name} explain [CODE]\n\nExplains an error code (PK401, 401). Without CODE: the last "
            f"error here, or the list of every code.\n'{self_name} explain --list' lists them all.")
        return 0
    if (not words and recorded is None) or (words and words[0] in ("--list", "list", "all")):
        out(f"{C.bold}error codes{C.reset} ('{self_name} explain CODE' for one)")
        group = ""
        for code, entry in CATALOG.items():
            if code[2] != group:
                group = code[2]
                out("")
            out(f"  {C.dim}{code}{C.reset}  {entry.title}")
        return 0
    code = normalize_code(words[0]) if words else str(recorded.get("code", ""))  # type: ignore[union-attr]
    entry = CATALOG.get(code)
    if entry is None:
        report(Problem("PK100", f"no error code '{words[0] if words else code}'",
                       fixes=[fix_hint(f"'{self_name} explain --list' lists every code")], status=2))
        return 2
    out(f"{C.bold}{code}{C.reset}: {entry.title}\n")
    out(entry.explain)
    if code in DEFAULT_FIX:
        out(f"\n{C.bold}usual fix{C.reset}\n  {DEFAULT_FIX[code].format(pk=self_name)}")
    if recorded and recorded.get("code") == code:
        problem = Problem.from_json(recorded)
        command = shown([self_name, *[str(word) for word in recorded.get("argv", [])]])  # type: ignore[union-attr]
        out(f"\n{C.bold}last time{C.reset} ({recorded.get('time', '?')}, '{command}')")
        for line in render(problem, self_name):
            out(f"  {line}")
    out(f"\n{C.bold}read more{C.reset}")
    readers.load()
    for doc in [*entry.docs, *[url for url in readers.DOCS.get(code, []) if url not in entry.docs]]:
        text, target = doc_target(doc)
        out(f"  {link(text, target)}")
        if doc.startswith("kit:"):
            text, target = doc_target(doc, online=True)
            out(f"  {link(text, target)}")
    return 0


def apply_fix(root: str, pk_argv: Sequence[str], assume_yes: bool, dry_run: bool, self_name: str = "pk") -> int:
    """'pk fix': applies the last error's first fix that pk can apply, after
    asking, then runs the failed command again when the fix says so.
    `pk_argv` is how to run this project's pk (python + scripts/pk.py)."""
    recorded = last(root)
    if recorded is None:
        out(f"{C.green}nothing to fix{C.reset}: the last command left no error pk can work on")
        return 0
    problem = Problem.from_json(recorded)
    failed = [str(word) for word in recorded.get("argv", [])]  # type: ignore[union-attr]
    chosen = next((item for item in problem.fixes if runnable(item)), None)
    out(f"{C.dim}[{problem.code}]{C.reset} {problem.message}")
    if chosen is None:
        out("pk cannot fix this one by itself; what to do:")
        for item in problem.fixes:
            out(f"  {fix_text(item, self_name)}")
        if not problem.fixes:
            out(f"  '{self_name} explain {problem.code}' says what it means")
        return 1

    steps = list(chosen["steps"]) if "steps" in chosen else [chosen]  # type: ignore[call-overload]
    plan = [f"{C.yellow}{fix_text(step, self_name)}{C.reset}" if "run" in step else fix_text(step, self_name)
            for step in steps]
    if chosen.get("rerun") and failed:
        plan.append(f"{C.yellow}{shown([self_name, *failed])}{C.reset}  {C.dim}(the command that failed){C.reset}")
    out("will:")
    for step in plan:
        out(f"  {step}")
    if dry_run:
        return 0
    if not assume_yes:
        if not sys.stdin.isatty():
            report(Problem("PK302", "not asking on a non-interactive input",
                           fixes=[fix_hint(f"'{self_name} fix --yes' applies it without asking")], status=2))
            return 2
        if not confirm("go ahead?"):
            out("nothing changed")
            return 1

    for step in steps:
        status = apply_step(root, step, pk_argv, str(recorded.get("cwd") or root), self_name)
        if status != 0:
            return status
    forget(root)
    if chosen.get("rerun") and failed:
        out(f"{C.yellow}+{C.reset} {shown([self_name, *failed])}")
        return run([*pk_argv, *failed], cwd=str(recorded.get("cwd") or root))
    return 0


def apply_step(root: str, step: Dict[str, object], pk_argv: Sequence[str], cwd: str, self_name: str) -> int:
    if "edit" in step:
        path, old, new = (str(part) for part in step["edit"])  # type: ignore[union-attr]
        full = os.path.join(root, *path.split("/"))
        try:
            with open(full, encoding="utf-8", newline="") as file:
                text = file.read()
            changed, count = re.subn(old, new, text, flags=re.MULTILINE)
            if not count:
                err(f"{C.red}error{C.reset}: {path} no longer has what the fix changes; nothing changed")
                return 1
            with open(full, "w", encoding="utf-8", newline="") as file:
                file.write(changed)
        except OSError as error:
            err(f"{C.red}error{C.reset}: cannot edit {path}: {error.strerror or error}")
            return 1
        out(f"{C.green}changed{C.reset} {path}")
        return 0
    argv = [str(word) for word in step["run"]]  # type: ignore[union-attr]
    out(f"{C.yellow}+{C.reset} {fix_text(step, self_name)}")
    argv = [*pk_argv, *argv[1:]] if argv and argv[0] == "pk" else argv
    return run(argv, cwd=cwd)


def closest(word: str, choices: Sequence[str]) -> str:
    """The choice `word` most likely meant (a typo), or ""."""
    import difflib

    names = {choice.lstrip("-"): choice for choice in reversed(choices)}
    word = word.lstrip("-")
    # rnu is run, and remove isn't rename
    found = difflib.get_close_matches(word, list(names), n=1, cutoff=0.6 if len(word) < 5 else 0.7)
    return names[found[0]] if found else ""


def short_path(path: str) -> str:
    """`path` relative to the current directory when it is below it."""
    if not os.path.isabs(path):
        return path
    try:
        relative = os.path.relpath(path)
    except (OSError, ValueError):
        return path

    return path if relative.startswith("..") else relative.replace(os.sep, "/")


# What a step's code is when no reader recognizes its output.
STEP_CODES = {"deps": "PK400", "configure": "PK500", "build": "PK604", "test": "PK700", "install": "PK605"}


def diagnose(step: str, tool: str, text: str, context: Optional[Dict[str, object]] = None) \
        -> Tuple[str, str, List[Dict[str, object]], List[str], List[str]]:
    """(code, why, fixes, details, docs) of a failed step's output. Only the
    readers (pklib/readers/) know what `tool` prints; without one that
    recognizes it, the step's own code and the tool's last lines."""
    found, lines = readers.read(step, tool, text, dict(context or {}))
    if found is None:
        status = (context or {}).get("status")
        how = crash.explain(crash.of_a_tool(status))[0] if isinstance(status, int) else ""
        said = [line.strip() for line in lines if line.strip()]
        # a line that says what went wrong, not only which step did
        words = [line for line in said if re.search(r"\b(?:error|fatal|cannot|can't)\b", line, re.IGNORECASE)
                 and not line.startswith("FAILED: ")] or said
        why = f"{tool} itself crashed: {how}" if how else words[0] if words else ""
        return STEP_CODES.get(step, "PK604"), why, [], lines, []
    details = list(lines if found.details is None else found.details)
    return found.code, found.why, list(found.fixes), details, list(found.docs)
