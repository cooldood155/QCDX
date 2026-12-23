"""Visual Studio's build environment, for the compilers and tools that need
it outside a Developer Command Prompt: cl (msvc), clang-cl, icx on Windows,
nmake (NMake Makefiles), and Ninja building with any of them.

pk finds Visual Studio with vswhere (the one with the C++ tools, newest
first; PK_VS_PATH names another), runs its vcvarsall.bat for this machine's
architecture and takes the environment it sets (INCLUDE, LIB, PATH, ...).
That takes a second or two, so the result is kept in build/pk-msvc-env.json
until vcvarsall.bat or the architecture changes. Nothing is loaded when the
environment is there already (VSCMD_VER set, as in a Developer Prompt).

The Visual Studio generators need none of this: MSBuild finds its tools
itself.

Standard library only; imports nothing from pklib.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
from typing import Dict, List, Optional, Tuple

ENV_CACHE = os.path.join("build", "pk-msvc-env.json")
# What vcvarsall sets that pk takes over (PATH is merged, not replaced).
KEEP = ("INCLUDE", "LIB", "LIBPATH", "EXTERNAL_INCLUDE", "VCINSTALLDIR", "VCToolsInstallDir", "VCToolsVersion",
        "VCToolsRedistDir", "VSINSTALLDIR", "VisualStudioVersion", "WindowsSdkDir", "WindowsSdkBinPath",
        "WindowsSDKLibVersion", "WindowsSDKVersion", "WindowsSdkVerBinPath", "WindowsLibPath", "UCRTVersion",
        "UniversalCRTSdkDir", "VSCMD_ARG_HOST_ARCH", "VSCMD_ARG_TGT_ARCH", "VSCMD_ARG_app_plat", "VSCMD_VER",
        "DevEnvDir", "Platform", "PATH")


class MsvcError(Exception):
    pass


def active() -> bool:
    """A Developer Prompt's environment is there already."""
    return bool(os.environ.get("VSCMD_VER")) and bool(os.environ.get("INCLUDE"))


def arch() -> str:
    """vcvarsall's name for this machine: x64, arm64 or x86."""
    machine = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE")
               or platform.machine()).upper()
    return {"AMD64": "x64", "X86_64": "x64", "ARM64": "arm64", "AARCH64": "arm64", "X86": "x86"}.get(machine, "x64")


def vswhere() -> str:
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        if base:
            path = os.path.join(base, "Microsoft Visual Studio", "Installer", "vswhere.exe")
            if os.path.isfile(path):
                return path
    return ""


def installations() -> List[str]:
    """Visual Studio installations with the C++ tools for this machine, newest
    first (Build Tools count)."""
    forced = os.environ.get("PK_VS_PATH", "").strip()
    if forced:
        return [forced]
    program = vswhere()
    if not program:
        return []
    component = "Microsoft.VisualStudio.Component.VC.Tools.ARM64" if arch() == "arm64" else \
        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
    try:
        result = subprocess.run([program, "-products", "*", "-prerelease", "-sort", "-requires", component,
                                 "-property", "installationPath", "-format", "value", "-utf8"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def vcvarsall(installation: str) -> str:
    return os.path.join(installation, "VC", "Auxiliary", "Build", "vcvarsall.bat")


def parse_set(text: str) -> Dict[str, str]:
    """NAME=VALUE lines, as cmd's 'set' prints them."""
    found: Dict[str, str] = {}
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep and name and not name.startswith((" ", "=")):
            found[name] = value
    return found


def capture(batch: str, target: str) -> Dict[str, str]:
    """The environment vcvarsall.bat sets for `target`."""
    command = f'cmd.exe /d /s /c ""{batch}" {target} >nul && set"'
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise MsvcError(f"could not run {batch}: {error}") from error
    found = parse_set(result.stdout)
    if result.returncode != 0 or "INCLUDE" not in {name.upper() for name in found}:
        tail = (result.stdout + result.stderr).strip().splitlines()[-3:]
        raise MsvcError(f"{batch} {target} did not set up the C++ tools" + (f": {' '.join(tail)}" if tail else ""))
    return found


def _upper_keys(env: Dict[str, str]) -> Dict[str, str]:
    return {name.upper(): value for name, value in env.items()}


def environment(root: str) -> Tuple[Dict[str, str], str]:
    """(the variables to set, the vcvarsall.bat they came from); ({}, '') when
    a Developer Prompt's environment is active. Raises MsvcError when there
    is no Visual Studio with the C++ tools."""
    if active():
        return {}, ""
    found = installations()
    if not found:
        raise MsvcError("no Visual Studio (or Build Tools) with the C++ tools: vswhere found none"
                        if vswhere() else "no Visual Studio Installer (vswhere.exe) here")
    batch = vcvarsall(found[0])
    if not os.path.isfile(batch):
        raise MsvcError(f"{batch} is not there")
    target = arch()
    key = f"{batch}|{target}|{os.path.getmtime(batch)}|2"
    cache = os.path.join(root, ENV_CACHE)
    try:
        with open(cache, encoding="utf-8") as file:
            kept = json.load(file)
        if kept.get("key") == key:
            return dict(kept["env"]), batch
    except (OSError, ValueError, KeyError, TypeError):
        pass
    env = _upper_keys(capture(batch, target))
    wanted = {name: env[name.upper()] for name in KEEP if name.upper() in env}
    if "PATH" in wanted:  # what it added, not the PATH of today: apply() puts it before the one there is then
        now = {os.path.normcase(part) for part in os.environ.get("PATH", "").split(os.pathsep)}
        wanted["PATH"] = os.pathsep.join(part for part in wanted["PATH"].split(os.pathsep)
                                         if part and os.path.normcase(part) not in now)
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8", newline="\n") as file:
            json.dump({"key": key, "env": wanted}, file, indent=1)
    except OSError:
        pass
    return wanted, batch


def apply(env: Dict[str, str], into: Optional[Dict[str, str]] = None) -> None:
    """Sets the variables; vcvarsall's PATH goes first, the rest of PATH stays."""
    target = os.environ if into is None else into
    for name, value in env.items():
        if name.upper() == "PATH":
            ours = [part for part in value.split(os.pathsep) if part]
            have = target.get("PATH", "").split(os.pathsep)
            keys = {os.path.normcase(part) for part in ours}
            rest = [part for part in have if part and os.path.normcase(part) not in keys]
            target["PATH"] = os.pathsep.join(ours + rest)
        else:
            target[name] = value


def toolset_version(env: Optional[Dict[str, str]] = None) -> str:
    """'v144' for VCToolsVersion 14.44.x: Conan's compiler.runtime_version for
    clang-cl and icx, '' when unknown."""
    value = (env or os.environ).get("VCToolsVersion", "")
    parts = value.split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1][:1].isdigit():
        return f"v{parts[0]}{parts[1][0]}"
    return ""
