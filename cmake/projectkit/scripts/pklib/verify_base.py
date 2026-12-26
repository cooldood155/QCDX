"""Platform-neutral base for the ProjectKit verification.

Nothing here knows the project's name: it comes from PK_PROJECT, from the
top-level project() call, or from scripts/helpers/verify/verify.conf.

A caller sets only what its target needs, then calls run_stages(). The stage
lists are data, so a cross target that cannot execute what it builds names
fewer stages rather than setting skip flags everywhere.

  setup_stages   once, before anything is built
  type_stages    once per entry in build_types, as a pipeline
  final_stages   once, after every build type

Nothing is ever built in a build type that was not asked for.
"""

from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import tempfile
import zlib
from typing import Callable, List, Optional, Tuple, Union

from . import crosses, emulators, generators, presets, systems, targets, tools
from . import tree as pktree
from .common import (C, Config, capture, detect_project, err, exe_suffix, have, load_conf, native_path, out,
                     remove, run, tee, child_env, walk_files)
from .names import identifier

CRITICAL_STAGES = ("environment", "workflow", "host_tools_for_cross", "cross_build")
# The settings verify.conf (or the environment) changes for every target, and those only for native ones:
# a cross target can't run what it builds, and its presets and profile are the triple's
SETTINGS = {"library_types": "PK_LIBRARY_TYPES", "required_tools": "PK_REQUIRED_TOOLS",
            "build_profile": "PK_BUILD_PROFILE", "setup_stages": "PK_SETUP_STAGES", "final_stages": "PK_FINAL_STAGES"}
NATIVE_SETTINGS = {"type_stages": "PK_TYPE_STAGES", "preset_prefix": "PK_PRESET_PREFIX"}
Action = Union[List[str], Callable[[], bool]]


def linkable(path: str) -> bool:
    """Whether another project can link what is in this folder, whatever its tools are."""
    if "[" in path:  # CMake's own Targets.cmake globs in its folder, and finds nothing
        return False
    if os.name != "nt":
        return True
    try:  # MinGW's ld opens files through the code page
        path.encode("mbcs")
    except UnicodeEncodeError:
        return False
    return "%" not in path  # cmd, which Ninja links with, puts a variable's value in the place of %NAME%


class Verify:
    def __init__(self, root: str, conf: Optional[Config] = None) -> None:
        layout = pktree.load_or_exit(root)
        conf = conf or load_conf(root, layout.rel("helpers", "verify/verify.conf"))
        self.root = root
        self.conf = conf
        self.project = conf.get("PK_PROJECT") or detect_project(root)
        if not self.project:
            from .problems import Problem, fix_hint, report

            report(Problem("PK202", "CMakeLists.txt has no project() call to take the project's name from",
                           fixes=[fix_hint("project(NAME LANGUAGES CXX) in the root CMakeLists.txt"),
                                  fix_hint("PK_PROJECT=NAME    (the environment, or verify.conf)")], status=2))
            raise SystemExit(2)

        self.package = conf.get("PK_PACKAGE", self.project)
        self.link_target = conf.get("PK_LINK_TARGET", f"{self.package}::{self.package}")
        self.consumer_source = conf.get("PK_CONSUMER_SOURCE")
        self.scratch_dir = conf.get("PK_SCRATCH_DIR", self.probe_folder(layout))
        # A library others can use: one that CMakeLists.txt installs as a package
        self.has_library = layout.has("headers") and self.installs_package()
        self.compiled = layout.has("sources")
        self.has_tests = layout.has("tests")
        self.recipe = [os.path.dirname(layout.path(root, "recipe"))]  # for conan install
        lock = layout.path(root, "lock")
        if os.path.dirname(lock) != self.recipe[0] and os.path.isfile(lock):  # Conan only looks next to the recipe
            self.recipe.append(f"--lockfile={native_path(lock)}")
        self.prefix = identifier(self.project).upper()
        # One per project folder: two projects of the same name never share it
        place = zlib.crc32(os.fsencode(os.path.normcase(os.path.abspath(root))))
        from .readers.machine import cannot_run_from

        temporary = tempfile.gettempdir()
        if cannot_run_from(temporary):  # the consumer is run too
            temporary = os.path.join(root, "build")
        self.consumer_dir = conf.get(
            "PK_CONSUMER_DIR", os.path.join(temporary, f"{self.project}-consumer-{place:08x}"))
        self.platform_label = conf.get(
            "PK_PLATFORM_LABEL", f"{platform.system() or 'unknown'} {platform.machine() or 'unknown'}")
        self.build_profile = conf.get("PK_BUILD_PROFILE", layout.path(root, "profiles", "native"))
        self.host_profile = conf.get("PK_HOST_PROFILE")
        self.build_types = conf.get("PK_BUILD_TYPES", "Debug Release").split()
        self.preset_prefix = conf.get("PK_PRESET_PREFIX", "native")
        self.host_tools_preset = conf.get("PK_HOST_TOOLS_PRESET", "host-tools")
        self.library_types = conf.get("PK_LIBRARY_TYPES", "STATIC SHARED STATIC+SHARED").split()
        self.in_git = capture(["git", "-C", root, "rev-parse", "--is-inside-work-tree"])[1].strip() == "true"
        self.required_tools = conf.get("PK_REQUIRED_TOOLS", "conan cmake ctest ninja" + (" git" if self.in_git else "")
                                       ).split()
        self.setup_stages = conf.get("PK_SETUP_STAGES", "environment clean_slate").split()
        self.type_stages = conf.get("PK_TYPE_STAGES", " ".join(targets.DEFAULT_TYPE_STAGES)).split()
        self.final_stages = conf.get("PK_FINAL_STAGES", "reset").split()
        self.skip_stages = conf.get("PK_SKIP_STAGES").split()
        self.libdir = "lib"  # CMAKE_INSTALL_LIBDIR: lib64 on Fedora, RHEL and openSUSE without Conan's toolchain
        self.exe_suffix = conf.get("PK_EXE_SUFFIX") if conf.is_set("PK_EXE_SUFFIX") else exe_suffix()

        self.keep = False
        self.emulator: List[str] = []
        # What 'pk stage' gives the consumer of its own tree: the generator, the compiler ...
        self.generator = ""
        self.consumer_args: List[str] = []
        self.target_name = "unknown"
        self.build_type = ""
        self.preset = ""
        self.setup_failed = False
        self.matrix_ran = False
        self.stage_number = 0
        self.pass_count = 0
        self.skip_count = 0
        self.failures: List[str] = []
        self.results: List[Tuple[str, str, str]] = []
        self.on_result: Optional[Callable[[str, str], None]] = None
        self.platform_check: Callable[[], bool] = lambda: True

    def installs_package(self) -> bool:
        try:
            with open(os.path.join(self.root, "CMakeLists.txt"), encoding="utf-8", errors="replace") as file:
                text = file.read()
        except OSError:
            return True
        # a file that includes others can have it there
        return re.search(r"^[ \t]*(?:pk_install_package|include|install)[ \t]*\((?!ProjectKit|ConanBuildDir)", text,
                         re.MULTILINE) is not None or "pk_project_setup" not in text

    def probe_folder(self, layout: pktree.Tree) -> str:
        """Where a new source of the library (or the app, without one) goes;
        '' when nothing here compiles, a header-only library."""
        key = next((key for key in ("sources", "apps") if layout.has(key)), "")
        if not key:
            return ""
        names = layout.names(self.root, key)
        folder = layout.folder(key, self.project if self.project in names or not names else names[0])
        # right in the project's own folder only the files in it count
        return os.path.join(self.root, *folder.split("/"), "scratch") if folder else self.root

    def apply_target(self, name: str) -> bool:
        settings = targets.configure(name, self.root)
        if settings is None:
            err(f"unknown target: {name}")
            return False
        self.target_name = name
        cross = bool(settings["host_profile"])
        given = {key for key, setting in (SETTINGS if cross else {**SETTINGS, **NATIVE_SETTINGS}).items()
                 if self.conf.get(setting)}
        for key, value in settings.items():
            if key not in given:
                setattr(self, key, value)
        if cross:
            self.library_types = [each for each in self.library_types if each != "STATIC+SHARED"]
        if "required_tools" not in given and not self.in_git:
            self.required_tools = [tool for tool in self.required_tools if tool != "git"]

        def check() -> bool:
            result = targets.availability(name, self.root, "strict") or (False, "unknown target")
            if result[0]:
                self.ok(f"target {name} is available here")
                return True
            return self.fail(f"target {name} not available: {result[1]}")

        self.platform_check = check
        known = targets.cross(name[len("cross-"):], self.root) if cross and name.startswith("cross-") else None
        if known and self.has_tests:
            runs = emulators.find(known, os.environ.get("PK_EMULATOR", ""),
                                  os.path.join(self.root, "build", "pk-emulators"))
            self.emulator = runs.cmake if runs.works else []
        return True

    def configure_command(self, *defs: str) -> List[str]:
        """Configures the stage's preset. The tests of a cross target run in what runs its programs here."""
        runs = [f"-DCMAKE_CROSSCOMPILING_EMULATOR={';'.join(self.emulator)}"] if self.emulator else []
        return ["cmake", "--preset", self.preset, *defs, *runs]

    def preset_for(self, build_type: str) -> str:
        if self.conf.get("PK_PRESET_PREFIX"):
            return f"{self.preset_prefix}-{build_type.lower()}"
        naming = presets.names(self.root, self.project, crosses.find)
        if self.host_profile:
            return naming.cross(self.preset_prefix, build_type)
        return naming.native(build_type, targets.machine(self.target_name) if naming.machines else None)

    def clean_paths(self) -> List[str]:
        return [os.path.join(self.root, "build"), os.path.join(self.root, "stage"),
                os.path.join(self.root, "_install"), os.path.join(self.root, "compile_commands.json"),
                *(folder for folder in (self.scratch_dir, self.consumer_dir) if self.made_here(folder))]

    @staticmethod
    def made_here(folder: str) -> bool:
        """Whether PK_SCRATCH_DIR or PK_CONSUMER_DIR has nothing in it but what verify put there."""
        try:
            names = set(os.listdir(folder))
        except OSError:
            return True
        if names <= {"pk_probe.cpp"} or names <= {"probe.cpp"} or names <= {"b", "main.cpp"}:  # probe.cpp: 0.6's
            return True
        if not names <= {"b", "main.cpp", "CMakeLists.txt"}:
            return False
        with open(os.path.join(folder, "CMakeLists.txt"), encoding="utf-8", errors="replace") as file:
            return "project(consumer LANGUAGES CXX)" in file.read(4096)

    def cleanup(self) -> None:
        for path in self.clean_paths():
            remove(path)

    def expected_install_files(self) -> List[str]:
        package = self.package
        if not self.has_library:
            return []
        return [f"{self.libdir}/cmake/{package}/{package}Config.cmake",
                f"{self.libdir}/cmake/{package}/{package}ConfigVersion.cmake",
                f"{self.libdir}/cmake/{package}/{package}Targets.cmake",
                f"{self.libdir}/pkgconfig/{package}.pc"]

    def stage(self, title: str) -> None:
        tag = f"[{self.build_type}] " if self.build_type else ""
        self.stage_number += 1
        out(f"\n{C.bold}---- {self.stage_number}. {tag}{title} ----{C.reset}")

    def _notify(self, status: str, label: str) -> None:
        if self.on_result is not None:
            self.on_result(status, label)

    def ok(self, label: str) -> bool:
        out(f"{C.green}OK{C.reset}    {label}")
        self.pass_count += 1
        self._notify("pass", label)
        return True

    def fail(self, label: str) -> bool:
        out(f"{C.red}FAIL{C.reset}  {label}")
        self.failures.append(f"[{self.build_type}] {label}" if self.build_type else label)
        self._notify("fail", label)
        return False

    def skip(self, label: str) -> None:
        out(f"{C.yellow}SKIP{C.reset}  {label}")
        self.skip_count += 1
        self._notify("skip", label)

    def attempt(self, label: str, action: Action) -> bool:
        passed = action() if callable(action) else run(action) == 0
        return self.ok(label) if passed else self.fail(label)

    # Conan owns build/<BuildType>/ and CMake owns build/<presetName>/. Deleting
    # build/ therefore invalidates every preset's toolchainFile, so any stage
    # that does so must install again before configuring.
    def conan_install(self, build_type: str) -> List[str]:
        if self.host_profile:
            profiles = ["-pr:b", self.build_profile, "-pr:h", self.host_profile]
            if self.emulator:  # the profile leaves the tests out, which can run here
                profiles += ["-c:h", "tools.build:skip_test=False"]
        else:
            profiles = ["-pr:a", self.build_profile]
        return ["conan", "install", *self.recipe, *profiles, "-s", f"build_type={build_type}",
                "--build=missing"]

    def conan_install_native(self, build_type: str) -> List[str]:
        return ["conan", "install", *self.recipe, "-pr:a", pktree.profile(self.root, "native"),
                "-s", f"build_type={build_type}", "--build=missing"]

    def dependency_installs(self, build_type: str) -> List[Tuple[str, List[str]]]:
        installs: List[Tuple[str, List[str]]] = []
        for name in self.type_stages:
            if name in ("workflow", "cross_build"):
                installs.append((f"conan install ({build_type})", self.conan_install(build_type)))
            elif name == "host_tools_for_cross":
                installs.append((f"conan install ({build_type}, native)", self.conan_install_native(build_type)))
        return installs

    def install_dependencies(self) -> bool:
        os.chdir(self.root)
        self.stage("Dependencies")
        for build_type in self.build_types:
            self.build_type = build_type
            for label, command in self.dependency_installs(build_type):
                self.attempt(label, command)
        self.build_type = ""
        return self.summary()

    def consumer_generator(self) -> str:
        """The build tree's generator or else the project's, single-config (the
        consumer is one small build)."""
        return generators.conan_generator(self.generator or self.default_generator())

    def default_generator(self) -> str:
        naming = presets.names(self.root, self.project, crosses.find)
        return generators.preset_generator(self.root, presets.native_base(naming, "Debug")) or "Ninja"

    def toolchain(self, build_type: str) -> str:
        return native_path(os.path.join(self.root, "build", build_type, "generators",
                                        "conan_toolchain.cmake"))

    # The host-tools preset fixes toolchainFile at build/Release/...; presets
    # have no macro for the build type, so both are overridden on the command
    # line, where a -D wins over the preset's value.
    def configure_host_tools(self) -> List[str]:
        return ["cmake", "--preset", self.host_tools_preset, f"-DCMAKE_BUILD_TYPE={self.build_type}",
                *([f"-DCMAKE_CONFIGURATION_TYPES={self.build_type}"] if self.multi_config() else []),
                f"-DCMAKE_TOOLCHAIN_FILE={self.toolchain(self.build_type)}"]

    def multi_config(self) -> bool:
        return generators.is_multi(self.default_generator())

    def build_command(self, preset: str) -> List[str]:
        return ["cmake", "--build", self.tree(preset), "--config", self.build_type]

    def tree(self, preset: str) -> str:
        """Where a preset builds. Every stage runs in the project's folder."""
        return presets.tree(self.root, preset)

    def stage_environment(self) -> bool:
        self.stage("Environment")
        out(f"target:   {self.platform_label}")
        out(f"build:    {os.path.basename(self.build_profile)}")
        if self.host_profile:
            out(f"host:     {os.path.basename(self.host_profile)}")
        out(f"types:    {' '.join(self.build_types)}")
        for tool in self.required_tools:
            if have(tool):
                self.ok(f"found {tool}")
                continue
            self.fail(f"missing {tool}")
            out(f"      get it: {systems.get(tool)}")
            if tool == "conan":
                out("      verify builds inside Conan, also when the packages come from elsewhere or there are none")
            return False
        return self.platform_check()

    def stage_clean_slate(self) -> bool:
        self.stage("Clean slate")
        trees = [name for name in ("build", "stage") if os.path.isdir(os.path.join(self.root, name))]
        if trees:
            out(f"a run starts from nothing: {' and '.join(f'{name}/' for name in trees)} "
                f"{'go' if len(trees) > 1 else 'goes'}, your own build trees too")
        self.cleanup()
        return self.ok("removed generated output")

    def stage_workflow(self) -> bool:
        self.stage("Workflow")
        log: List[str] = []

        def install() -> bool:
            code, text = tee(self.conan_install(self.build_type))
            log.append(text)
            return code == 0

        if not self.attempt(f"conan install ({self.build_type})", install):
            return False
        # tools.build:skip_test=True given to Conan in any way sets
        # <PREFIX>_BUILD_TESTS=OFF, which skips add_subdirectory(tests) and makes
        # ctest answer "No tests were found" instead of an error.
        if f"{self.prefix}_BUILD_TESTS=OFF" in log[0]:
            self.fail(f"{self.prefix}_BUILD_TESTS=OFF -- check tools.build:skip_test in your default profile")
        else:
            self.ok(f"{self.prefix}_BUILD_TESTS is ON")
        with open(os.path.join(self.root, "CMakePresets.json"), encoding="utf-8", errors="surrogateescape") as file:
            text = file.read()
        generator = generators.preset_generator(self.root, self.preset)
        if generators.is_multi(generator) and generators.fit_presets(text, generator) != text:
            return self.fail(f"CMakePresets.json doesn't say which build type a {generator} tree builds; "
                             f"fix: pk generator \"{generator}\"")
        if not self.has_tests:  # the workflow's test step is an error without any
            return self.attempt(f"configure {self.preset}", ["cmake", "--preset", self.preset]) and \
                self.attempt(f"build {self.preset}", self.build_command(self.preset))
        return self.attempt(f"workflow {self.preset}", ["cmake", "--workflow", "--preset", self.preset])

    def stage_host_tools_for_cross(self) -> bool:
        self.stage("Host tools for cross")
        if not self.attempt(f"conan install ({self.build_type}, native)",
                            self.conan_install_native(self.build_type)):
            return False
        remove(self.tree(self.host_tools_preset))
        if not self.attempt(f"configure {self.host_tools_preset} ({self.build_type})",
                            self.configure_host_tools()):
            return False
        return self.attempt(f"build {self.host_tools_preset} ({self.build_type})",
                            self.build_command(self.host_tools_preset))

    # Cross targets have no test preset, and often nothing here runs what they
    # produce: they configure and build, and the library matrix runs the tests
    # where something does.
    def stage_cross_build(self) -> bool:
        self.stage("Cross configure and build")
        if not self.attempt(f"conan install ({self.build_type})", self.conan_install(self.build_type)):
            return False
        if not self.attempt(f"configure {self.preset}", self.configure_command()):
            return False
        return self.attempt(f"build {self.preset}", self.build_command(self.preset))

    # Relies on workflow (native) or cross_build (cross) having already run
    # conan install for this build type.
    def stage_library_matrix(self) -> bool:
        self.stage("Library type matrix")
        if not self.compiled:
            self.skip("library types (nothing here is compiled into a library)")
            return True
        self.matrix_ran = True
        for library_type in self.library_types:
            out(f"  -- {library_type} --")
            remove(self.tree(self.preset))
            if not self.attempt(f"configure {library_type}",
                                self.configure_command(f"-D{self.prefix}_LIBRARY_TYPE={library_type}")):
                continue
            if not self.attempt(f"build {library_type}", self.build_command(self.preset)):
                continue
            if self.host_profile and not self.emulator:
                self.skip(f"ctest {library_type} (cross target, binaries not runnable here)")
                continue
            self.attempt(f"ctest {library_type}", ["ctest", "--test-dir", self.tree(self.preset), "-C", self.build_type,
                                                   "--output-on-failure"])
        return True

    def stage_auto_discovery(self) -> bool:
        self.stage("Auto-discovery")
        if not self.scratch_dir:
            self.skip("a header-only library compiles nothing")
            return True
        os.makedirs(self.scratch_dir, exist_ok=True)
        probe = os.path.join(self.scratch_dir, "pk_probe.cpp")
        with open(probe, "w", newline="\n") as file:
            file.write("int pk_scratch_probe() { return 1; }\n")

        _code, log = capture(self.build_command(self.preset), merge=True)
        out(log.rstrip("\n"))
        if "pk_probe.cpp" in log:
            self.ok("new source compiled without editing CMake")
        else:
            self.fail("pk_probe.cpp was not picked up -- CONFIGURE_DEPENDS is not working")

        remove(probe)
        if not os.listdir(self.scratch_dir):  # PK_SCRATCH_DIR can be a folder with sources in it
            remove(self.scratch_dir)
        return self.attempt("rebuild after removing the probe", self.build_command(self.preset))

    # Reconfigured from scratch when library_matrix left this tree set to its
    # last library type; without it the tree is already built and reused.
    def stage_install(self) -> bool:
        self.stage("Install and package metadata")
        stage = os.path.join(self.root, "stage")
        if self.matrix_ran:
            remove(self.tree(self.preset))
            self.matrix_ran = False
        remove(stage)

        if not self.attempt(f"configure {self.preset}", ["cmake", "--preset", self.preset]):
            return False
        if not self.attempt(f"build {self.preset}", self.build_command(self.preset)):
            return False
        if not self.attempt(f"install {self.preset}", [
                "cmake", "--install", self.tree(self.preset), "--config", self.build_type, "--prefix",
                native_path(stage)]):
            return False

        for path in sorted(walk_files(stage)):
            out(path)
        for expected in self.expected_install_files():
            if os.path.isfile(os.path.join(stage, *expected.split("/"))):
                self.ok(f"installed {expected}")
            else:
                self.fail(f"missing {expected}")

        pc_dir = os.path.join(stage, self.libdir, "pkgconfig")
        pc = os.path.join(pc_dir, f"{self.package}.pc")
        if os.path.isfile(pc):
            with open(pc, encoding="utf-8", errors="replace") as file:
                out(file.read().rstrip("\n"))
            self.check_pkg_config(pc_dir)
        return True

    def check_pkg_config(self, folder: str) -> None:
        if not have("pkg-config"):
            self.skip("pkg-config not installed")
        # Strawberry Perl's in Git Bash, whose own perl can't find it: 0, and no version
        elif not re.match(r"\s*\d", capture(["pkg-config", "--version"])[1]):
            self.skip(f"pkg-config doesn't run here ({tools.find('pkg-config')})")
        else:
            self.attempt(f"pkg-config reads {self.package}.pc", lambda: self.pkg_config_reads(folder))

    def pkg_config_reads(self, folder: str) -> bool:
        # By its name (Strawberry Perl's, first on many a Windows PATH, takes no file) and from the folder it is in:
        # a ':' in the path can't be in PKG_CONFIG_PATH. In a copy, because Perl on Windows opens nothing in a folder
        # with letters that aren't in its code page.
        env = child_env()
        env["PKG_CONFIG_PATH"] = os.pathsep.join(filter(None, (".", env.get("PKG_CONFIG_PATH"))))
        with tempfile.TemporaryDirectory(prefix=f"{self.package}-pc-") as copy:
            for file in glob.glob(os.path.join(glob.escape(folder), "*.pc")):
                shutil.copy(file, copy)
            return run(["pkg-config", "--cflags", "--libs", self.package], cwd=copy, env=env) == 0

    # The consumer project only ever sees installed files.
    def stage_consumer(self) -> bool:
        self.stage("Consumer project")
        stage = os.path.join(self.root, "stage")
        config = os.path.join(stage, self.libdir, "cmake", self.package, f"{self.package}Config.cmake")
        if not os.path.isfile(config):
            self.skip(f"no {self.package}Config.cmake was installed")
            return True

        consumer = self.consumer_dir
        if not self.made_here(consumer):
            return self.fail(f"PK_CONSUMER_DIR has files that aren't verify's, which deletes the folder: {consumer}")
        remove(consumer)
        os.makedirs(consumer, exist_ok=True)
        build = os.path.join(consumer, "b")
        if not linkable(config):  # from the build folder, CMake names the library without the folders above it
            shutil.copytree(stage, os.path.join(build, "stage"), symlinks=True)
            config = os.path.join(build, os.path.relpath(config, self.root))
        # Clang only takes a module that was compiled for the same dialect of C++
        modules = "set(CMAKE_CXX_EXTENSIONS OFF)\nset(CMAKE_CXX_SCAN_FOR_MODULES ON)\n" \
            if os.path.isdir(os.path.join(os.path.dirname(config), "cxx-modules")) else ""
        with open(os.path.join(consumer, "CMakeLists.txt"), "w", newline="\n") as file:
            file.write(f"cmake_minimum_required(VERSION {'3.28' if modules else '3.25'})\n"
                       f"project(consumer LANGUAGES CXX)\n{modules}"
                       # CONFIG: 'threads' is CMake's own FindThreads where a disk ignores case
                       f"find_package({self.package} CONFIG REQUIRED)\n"
                       "add_executable(consumer main.cpp)\n"
                       f"target_link_libraries(consumer PRIVATE {self.link_target})\n")

        main_cpp = os.path.join(consumer, "main.cpp")
        if self.consumer_source:
            if not os.path.isfile(self.consumer_source):
                return self.fail(f"PK_CONSUMER_SOURCE does not exist: {self.consumer_source}")
            with open(self.consumer_source, "rb") as file:
                code = file.read()
            if code[:2] not in (b"\xff\xfe", b"\xfe\xff"):  # its errors name the file to correct, not this copy
                mark = b"\xef\xbb\xbf" if code.startswith(b"\xef\xbb\xbf") else b""
                line = f'#line 1 "{native_path(self.consumer_source)}"\n'.encode("utf-8", "surrogateescape")
                code = mark + line + code[len(mark):]
            with open(main_cpp, "wb") as file:
                file.write(code)
        else:
            with open(main_cpp, "w", newline="\n") as file:
                file.write("int main() { return 0; }\n")

        # Conan's toolchain when the project has one; a project on the fetch
        # or system manager has none, and its consumer needs none either.
        toolchain = self.toolchain(self.build_type)
        uses_toolchain = [f"-DCMAKE_TOOLCHAIN_FILE={toolchain}"] if os.path.isfile(toolchain) else []
        if not self.attempt(f"configure consumer ({self.build_type})", [
                "cmake", "-S", native_path(consumer), "-B", native_path(build), "-G", self.consumer_generator(),
                f"-DCMAKE_BUILD_TYPE={self.build_type}", *uses_toolchain, *self.consumer_args,
                # not CMAKE_PREFIX_PATH: CMake would take ninja or ar from stage/bin, when an app is called that
                f"-D{self.package}_DIR={native_path(os.path.dirname(config))}"]):
            return False
        if not self.attempt(f"build consumer ({self.build_type})", ["cmake", "--build", native_path(build)]):
            return False
        env = child_env()
        if os.name == "nt":  # no rpath there: a shared library's DLL is found through PATH
            env["PATH"] = os.path.join(stage, "bin") + os.pathsep + env.get("PATH", "")
        return self.attempt(f"run consumer ({self.build_type})",
                            lambda: run([os.path.join(build, f"consumer{self.exe_suffix}")], env=env) == 0)

    def stage_cpack(self) -> bool:
        self.stage("CPack")
        build_dir = os.path.join(self.root, *self.tree(self.preset).split("/"))
        if not os.path.isdir(build_dir):
            self.skip(f"no build tree for {self.preset}")
            return True
        if (run(["cpack", "-C", self.build_type], cwd=build_dir) == 0
                and run(["cpack", "--config", "CPackSourceConfig.cmake"], cwd=build_dir) == 0):
            self.ok(f"cpack binary and source packages ({self.preset})")
            for package in sorted(glob.glob(os.path.join(build_dir, "*.tar.gz"))
                                  + glob.glob(os.path.join(build_dir, "*.zip"))):
                out(package)
            return True
        return self.fail(f"cpack ({self.preset})")

    # Makes sure <PREFIX>_LIBRARY_TYPE=NONE is properly guarded in the project.
    def stage_host_tools(self) -> bool:
        self.stage("Host tools only")
        remove(self.tree(self.host_tools_preset))
        if not self.attempt(f"configure {self.host_tools_preset} ({self.build_type})",
                            self.configure_host_tools()):
            return False
        return self.attempt(f"build {self.host_tools_preset} ({self.build_type})",
                            self.build_command(self.host_tools_preset))

    def stage_reset(self) -> bool:
        self.stage("Reset")
        if self.keep:
            out("--keep given: leaving generated output in place.")
            return True
        self.cleanup()
        return self.ok("removed generated output")

    def summary(self) -> bool:
        out(f"\n{C.bold}---- {self.platform_label} ----{C.reset}")
        out(f"passed: {self.pass_count}  skipped: {self.skip_count}")
        for build_type in self.build_types:
            if self.setup_failed:
                result = "not run"
            else:
                count = sum(1 for f in self.failures if f.startswith(f"[{build_type}] "))
                result = "passed" if count == 0 else f"failed ({count})"
            out(f"  {build_type:<16} {result}")
            self.results.append((self.target_name, build_type, result))

        if self.failures:
            out(f"{C.red}failures:{C.reset}")
            for failure in self.failures:
                out(f"  - {failure}")
            return False
        out(f"{C.green}all stages passed{C.reset}")
        return True

    # Returns False when a stage that later stages depend on fails, skipping
    # the rest of the list.
    def run_stage_list(self, stages: List[str]) -> bool:
        for name in stages:
            if name in self.skip_stages:
                self.skip(f"{name} (PK_SKIP_STAGES)")
                continue
            method = getattr(self, f"stage_{name}", None)
            if method is None:
                self.fail(f"unknown stage '{name}'")
                continue
            if not method() and name in CRITICAL_STAGES:
                self.skip(f"remaining {self.build_type or 'setup'} stages: {name} failed")
                return False
        return True

    def run_stages(self) -> bool:
        os.chdir(self.root)
        if self.run_stage_list(self.setup_stages):
            for build_type in self.build_types:
                self.build_type = build_type
                self.preset = self.preset_for(build_type)
                self.run_stage_list(self.type_stages)
            self.build_type = ""
            self.preset = ""
            self.run_stage_list(self.final_stages)
        else:
            self.setup_failed = True
        return self.summary()
