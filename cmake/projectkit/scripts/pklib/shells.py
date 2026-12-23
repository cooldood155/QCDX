"""pk shell-init: a 'pk' function and completion for a shell.

    pk shell-init [SHELL]            prints them (without SHELL: for the shell that asks)
    pk shell-init [SHELL] --install  saves them in ~/.pk/shell and loads them in
                                     every new shell (its rc file gets one line)

The function runs the pk on PATH (pipx's, say) when there is one, which finds
the project by itself; else the pk.py of the nearest project, so a clone works
without installing anything. PK_PYTHON names the Python for that.

Every shell asks pk itself for the words to complete ('pk __words :COMMAND
:WORD'), so they are always this pk's own.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Callable, Dict, List, NamedTuple, Tuple

from .common import C, native_path, out
from .problems import Problem, fix_hint
from .problems import report as report_problem

# The scripts folder is scripts/, or wherever .pk/tree.conf puts it.
_FIND = r"""__pk_script() (
  dir=$PWD
  while :; do
    scripts=scripts
    if [ -f "$dir/.pk/tree.conf" ]; then
      scripts=$(awk -F= 'tolower($1) ~ /^[ \t]*(pk_tree_)?scripts[ \t]*$/ { v = $2 }
        END { gsub(/["\r]/, "", v); gsub(/^[ \t]+|[ \t]+$/, "", v); print v }' "$dir/.pk/tree.conf")
      scripts=${scripts:-scripts}
    fi
    script=$dir/$scripts/pk.py
    if [ -f "$script" ]; then
      # for Windows' Python: MSYS leaves a path with a ' in it as it is
      if command -v cygpath >/dev/null 2>&1; then script=$(cygpath -m "$script"); fi
      printf '%s\n' "$script"
      exit 0
    fi
    [ "$dir" != / ] || exit 1
    dir=$(dirname "$dir")
  done
)
"""

SH = r"""# projectkit 'pk' for sh: the pk on PATH, or the nearest project's pk.py.
unalias pk 2>/dev/null || :
""" + _FIND + r"""
pk() {
  __pk_found=$(unset -f pk; command -v pk 2>/dev/null)
  case $__pk_found in
    '' | */*) ;;
    *) __pk_found=$(whence -p pk 2>/dev/null) ;;  # macOS' ksh unsets nothing in there
  esac
  if [ -n "$__pk_found" ]; then
    command "pk" "$@"  # quoted: that ksh takes an alias here too
  elif __pk_found=$(__pk_script); then
    PK_SELF_NAME=pk "${PK_PYTHON:-@PYTHON@}" "$__pk_found" "$@"
  else
    echo "pk: no project (scripts/pk.py) in $PWD or above" >&2
    return 2
  fi
}
"""

BASH = SH.replace("'pk' for sh", "'pk' for bash") + r"""
_pk_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]}" command="" IFS=$'\n'
  [ "$COMP_CWORD" -gt 1 ] && command="${COMP_WORDS[1]}"
  COMPREPLY=($(compgen -W "$(pk __words ":$command" ":$cur" 2>/dev/null | tr -d '\r')" -- "$cur"))
}
complete -o default -F _pk_complete pk
"""

ZSH = SH.replace("'pk' for sh", "'pk' for zsh").replace("pk() {\n", "function pk {\n") + r"""
_pk() {
  local command=""
  local -a found
  (( CURRENT > 2 )) && command="${words[2]}"
  found=("${(@f)$(pk __words ":$command" ":${words[CURRENT]}" 2>/dev/null)}")
  compadd -a found || _files
}
(( ${+functions[compdef]} )) || { autoload -Uz compinit && compinit -i }
compdef _pk pk
"""

FISH = r"""# projectkit 'pk' for fish: the pk on PATH, or the nearest project's pk.py.
function __pk_script
    set -l dir $PWD
    while true
        set -l scripts scripts
        if test -f "$dir/.pk/tree.conf"
            set -l given (string replace -rfi '^\s*(?:pk_tree_)?scripts\s*=\s*"?([^"#\s]+).*$' '$1' \
                <"$dir/.pk/tree.conf")
            test -n "$given[-1]"; and set scripts $given[-1]
        end
        set -l script "$dir/$scripts/pk.py"
        if test -f "$script"
            # for Windows' Python: MSYS leaves a path with a ' in it as it is
            command -sq cygpath; and set script (cygpath -m "$script")
            echo "$script"
            return 0
        end
        test "$dir" = /; and return 1
        set dir (dirname "$dir")
    end
end

function pk --description 'QCDX: build, run, test and ship this C or C++ project'
    if command -sq pk
        command pk $argv
        return $status
    end
    set -l script (__pk_script)
    if test -z "$script"
        echo "pk: no project (scripts/pk.py) in $PWD or above" >&2
        return 2
    end
    set -l python '@PYTHON@'
    set -q PK_PYTHON; and set python $PK_PYTHON
    env PK_SELF_NAME=pk $python $script $argv
end

function __pk_words
    set -l words (commandline -opc)
    set -l command ''
    set -q words[2]; and set command $words[2]
    pk __words ":$command" ":"(commandline -ct) 2>/dev/null
end

complete -c pk -f -a '(__pk_words)'
"""

NU = r"""# projectkit 'pk' for nushell: the pk on PATH, or the nearest project's pk.py.
def __pk_script [] {
  mut dir = $env.PWD
  loop {
    let conf = ($dir | path join ".pk" "tree.conf")
    let given = if ($conf | path exists) {
      open --raw $conf | lines | parse --regex '(?i)^\s*(?:pk_tree_)?scripts\s*=\s*"?(?<at>[^"#\s]+)' | get at
    } else { [] }
    let script = ($dir | path join ($given | append "scripts" | first) "pk.py")
    if ($script | path exists) { return $script }
    let parent = ($dir | path dirname)
    if $parent == $dir { return "" }
    $dir = $parent
  }
}

def --wrapped __pk_run [...args: string] {
  if (which --all pk | where type == "external" | is-not-empty) {
    ^pk ...$args
  } else {
    let script = (__pk_script)
    if ($script | is-empty) {
      error make --unspanned { msg: $"pk: no project \(scripts/pk.py) in ($env.PWD) or above" }
    }
    with-env { PK_SELF_NAME: "pk" } { ^($env.PK_PYTHON? | default '@PYTHON@') $script ...$args }
  }
}

def "nu-complete pk" [context: string] {
  let words = ($context | split row --regex '\s+' | skip 1)
  let command = if ($words | length) > 1 { $words | first } else { "" }
  __pk_run __words $":($command)" $":($words | last | default '')" | lines
}

def --wrapped pk [...args: string@"nu-complete pk"] { __pk_run ...$args }
"""

POWERSHELL = r"""# projectkit 'pk' for PowerShell: the pk on PATH, or the nearest project's pk.py.
if (Test-Path Alias:pk) { Remove-Item Alias:pk -Force }

function __pk_script {
  $dir = (Get-Location).ProviderPath
  while ($dir) {
    $scripts = 'scripts'
    $conf = Join-Path (Join-Path $dir '.pk') 'tree.conf'
    if (Test-Path -LiteralPath $conf -PathType Leaf) {
      foreach ($line in Get-Content -LiteralPath $conf) {
        if ($line -match '^\s*(PK_TREE_)?scripts\s*=\s*([^#]*?)\s*(#.*)?$') { $scripts = $Matches[2].Trim('"') }
      }
    }
    $script = Join-Path (Join-Path $dir $scripts) 'pk.py'
    if ($scripts -and (Test-Path -LiteralPath $script -PathType Leaf)) { return $script }
    $above = $null  # and stays it where a constrained PowerShell calls no .NET
    $above = [System.IO.Path]::GetDirectoryName($dir)  # $null above the root, where Split-Path fails on Unix
    $dir = $above
  }
  return $null
}

# A function gets '--' never, 1.10 as a number, 'a,b' as a list and -DX:STRING=1 as two words:
# the arguments as they were typed.
function __pk_args($call, $given) {
  $tree = [System.Management.Automation.Language.Parser]::ParseInput($call.Line, [ref]$null, [ref]$null)
  $typed = $tree.FindAll({ param($node) $node -is [System.Management.Automation.Language.CommandAst] -and
      $node.Extent.StartColumnNumber -eq $call.OffsetInLine }, $true) | Select-Object -First 1
  if (-not $typed) { return , $given }
  $words = New-Object System.Collections.ArrayList
  $next = 0  # of $given
  $end = -1
  foreach ($part in @($typed.CommandElements | Select-Object -Skip 1)) {
    $text = $part.Extent.Text
    $kind = $part.GetType().Name
    $count = 1
    if ($text -eq '--') { $count = 0 }
    elseif ($kind -eq 'CommandParameterAst' -and $part.Argument) { $count = 2 }
    elseif ($kind -eq 'VariableExpressionAst' -and $part.Splatted) {
      $value = $null
      for ($scope = 2; $scope -lt 20; $scope++) {  # 0 is this function, 1 pk
        try { $value = Get-Variable $part.VariablePath.UserPath -ValueOnly -Scope $scope -ErrorAction Stop; break }
        catch { continue }
      }
      $count = @($value).Count
      if ($next + $count -gt $given.Count) { return , $given }
      for ($index = $next; $index -lt $next + $count; $index++) { [void]$words.Add($given[$index]) }
      $next += $count
      $end = -1
      continue
    }
    if ($next + $count -gt $given.Count) { return , $given }
    if ($text -notmatch '[\s''"`$(){}@;|&<>]') { $word = $text }
    else {
      $word = ''
      for ($index = $next; $index -lt $next + $count; $index++) { $word += @($given[$index]) -join ',' }
    }
    if ($part.Extent.StartOffset -eq $end) { $words[$words.Count - 1] = "$($words[$words.Count - 1])$word" }
    else { [void]$words.Add($word) }
    $next += $count
    $end = $part.Extent.EndOffset
  }
  if ($next -ne $given.Count) { return , $given }
  return , $words.ToArray()
}

# An installed pk needs no function: PowerShell gives a program its arguments as they are
if (Test-Path Function:pk) { Remove-Item Function:pk -Force }
if (-not (Get-Command pk -CommandType Application -ErrorAction SilentlyContinue)) {
  function pk {
    $words = __pk_args $MyInvocation $args
    $program = Get-Command pk -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $script = $null
    if (-not $program) {
      $script = __pk_script
      if (-not $script) {
        Write-Error "pk: no project (scripts\pk.py) in $PWD or above"
        return
      }
      $program = $env:PK_PYTHON
      if (-not $program) { $program = '@PYTHON@' }
      $words = @($script) + $words
      $env:PK_SELF_NAME = 'pk'
    }
    try {
      if ($MyInvocation.ExpectingInput) { $input | & $program @words } else { & $program @words }
    } finally {
      if ($script) { Remove-Item Env:\PK_SELF_NAME -ErrorAction SilentlyContinue }
    }
  }
}

Register-ArgumentCompleter -Native -CommandName pk -ScriptBlock {
  param($wordToComplete, $commandAst, $cursorPosition)
  $words = @($commandAst.CommandElements | ForEach-Object { $_.ToString() })
  $index = $words.Count
  if ($wordToComplete) { $index = $words.Count - 1 }
  $command = ''
  if ($index -gt 1) { $command = $words[1] }
  pk __words ":$command" ":$wordToComplete" 2>$null |
    Where-Object { $_ -like "$wordToComplete*" } |
    ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }
}
"""


class Shell(NamedTuple):
    names: Tuple[str, ...]  # what it is called: as an argument, and as a process
    script: str
    file: str  # the script's name in ~/.pk/shell
    load: str  # the line of the rc file that loads it
    quote: Callable[[str], str]


def _sh_quote(path: str) -> str:
    return path.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")


def _single(double: str) -> Callable[[str], str]:
    return lambda path: path.replace("'", double)


SHELLS: Dict[str, Shell] = {
    "bash": Shell(("bash",), BASH, "pk.bash", '. "{path}"', _sh_quote),
    "zsh": Shell(("zsh",), ZSH, "pk.zsh", '. "{path}"', _sh_quote),
    "fish": Shell(("fish",), FISH, "pk.fish", "source '{path}'", _single("\\'")),
    "nu": Shell(("nu", "nushell"), NU, "pk.nu", "source '{path}'", _single("'")),
    "powershell": Shell(("powershell", "pwsh", "ps", "pwsh-preview"), POWERSHELL, "pk.ps1", ". '{path}'",
                        _single("''")),
    "sh": Shell(("sh", "dash", "ash", "ksh", "ksh93", "mksh", "busybox"), SH, "pk.sh", '. "{path}"', _sh_quote),
}
NAMES = tuple(SHELLS)


def resolve(name: str) -> str:
    """The shell of SHELLS a name or a program's path means, or ''."""
    word = re.sub(r"\.exe$", "", re.split(r"[\\/]", name.strip().lower())[-1]).lstrip("-")
    return next((key for key, shell in SHELLS.items() if word in shell.names), "")


def _parent() -> str:
    """The name of the program that started pk ('' where that can't be asked)."""
    try:
        with open(f"/proc/{os.getppid()}/comm", encoding="utf-8", errors="replace") as file:
            return file.read().strip()
    except OSError:
        pass
    try:
        asked = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getppid())], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return ""
    return asked.stdout.decode("utf-8", "replace").strip()


def current() -> str:
    """The shell that asks: the program that started pk, else $SHELL, else
    what is usual on this system. One pk can't write for is given as it is."""
    parent = "" if os.name == "nt" else os.path.basename(_parent()).lstrip("-")
    if resolve(parent) or parent in ("csh", "tcsh", "elvish", "xonsh", "rc", "es", "ion"):
        return resolve(parent) or parent
    if os.environ.get("NU_VERSION"):  # what nu starts inherits it
        return "nu"
    usual = "bash" if os.name != "nt" or os.environ.get("MSYSTEM") else "powershell"
    return resolve(os.environ.get("SHELL", "")) or usual  # on Windows only MSYS2's and Git's shells set it


def script(name: str) -> str:
    """The shell's function and completion, for this Python."""
    shell = SHELLS[name]
    python = sys.executable if name == "powershell" else native_path(sys.executable)
    return shell.script.replace("@PYTHON@", shell.quote(python))


def _powershells() -> List[Tuple[str, str, str]]:
    """(program, $PROFILE, execution policy) of each PowerShell here: 7 and
    Windows' own 5.1 have a profile each, in a Documents that can be anywhere
    (OneDrive), so they say it themselves."""
    found = []
    env = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}  # each its own
    for program in ("pwsh", "powershell"):
        try:
            asked = subprocess.run([program, "-NoProfile", "-NonInteractive", "-Command",
                                    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $PROFILE; "
                                    "Get-ExecutionPolicy"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=env)
        except OSError:
            continue
        said = asked.stdout.decode("utf-8", "replace").lstrip("\ufeff").splitlines()
        if asked.returncode == 0 and said and said[0].strip():
            found.append((program, said[0].strip(), said[1].strip() if len(said) > 1 else ""))
    return found


def rc_file(name: str) -> str:
    """The file a new interactive shell (not PowerShell) reads."""
    home = os.path.expanduser("~")
    if os.name == "nt" and name != "nu" and os.environ.get("HOME"):
        home = os.environ["HOME"]  # MSYS2's own home folder, which its shells read
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    if name == "fish":
        return os.path.join(config, "fish", "config.fish")
    if name == "nu":
        folder = os.path.join(os.environ.get("APPDATA", home), "nushell") if os.name == "nt" else \
            os.path.join(home, "Library", "Application Support", "nushell") if sys.platform == "darwin" and \
            not os.environ.get("XDG_CONFIG_HOME") else os.path.join(config, "nushell")
        return os.path.join(folder, "config.nu")
    if name == "zsh":
        return os.path.join(os.environ.get("ZDOTDIR") or home, ".zshrc")
    if name == "bash":
        rc, profile, login, plain = (os.path.join(home, each) for each in (".bashrc", ".bash_profile", ".bash_login",
                                                                           ".profile"))
        if sys.platform != "darwin" and os.name != "nt":
            return rc
        # macOS' Terminal, Git Bash and MSYS2 start login shells: they read the first one of these, and .bashrc
        # only from there (the last two write one that does when there is none)
        first = next(filter(os.path.isfile, (profile, login, plain)), "")
        if "bashrc" in _read(first) if first else os.name == "nt":
            return rc
        return login if first == login else profile
    return os.path.join(home, ".profile")


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            return file.read()
    except OSError:
        return ""


def _add_line(rc: str, line: str) -> bool:
    """Adds the line to the end of a shell's file, in the file's encoding;
    False when it is there already."""
    try:
        with open(rc, "rb") as file:
            data = file.read()
    except OSError:
        data = b""
    utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")
    said = data.decode("utf-16", "replace") if utf16 else data.decode("utf-8", "surrogateescape")
    if line in said:
        return False
    os.makedirs(os.path.dirname(rc), exist_ok=True)
    added = ("" if not said or said.endswith("\n") else "\n") + f"{line}  # pk shell-init\n"
    if utf16:
        with open(rc, "wb") as file:
            file.write((said + added).encode("utf-16"))
    else:
        with open(rc, "ab") as file:
            file.write(added.encode("utf-8"))
    return True


def install(name: str) -> int:
    """Saves the script in ~/.pk/shell and has the shell's rc file load it."""
    shell = SHELLS[name]
    folder = os.path.join(os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk"), "shell")
    path = os.path.join(folder, shell.file)
    os.makedirs(folder, exist_ok=True)
    # Windows PowerShell 5.1 reads a script without a mark in the system's code page
    encoding = "utf-8-sig" if name == "powershell" and os.name == "nt" else "utf-8"
    with open(path, "w", encoding=encoding, newline="\n") as file:
        file.write(script(name))
    line = shell.load.format(path=shell.quote(path if name == "powershell" else native_path(path)))
    user = os.environ.get("USERPROFILE", "")
    if name == "powershell" and os.name == "nt" and user and path.lower().startswith(user.lower() + os.sep):
        # 5.1 reads its profile in the system's code page: a name with an accent comes from the environment
        line = f'. "$env:USERPROFILE{path[len(user):]}"'
    powershells = _powershells() if name == "powershell" else []
    files = [profile for _program, profile, _policy in powershells] if name == "powershell" else [rc_file(name)]
    if not files:
        out(f"wrote {path}\nadd this line to your {name} profile:\n  {line}")
        return 0
    if name == "bash" and files[0].endswith(".bash_profile") and not os.path.exists(files[0]):
        plain = os.path.join(os.path.dirname(files[0]), ".profile")
        if os.path.isfile(plain):  # bash reads it no more once there is a .bash_profile
            _add_line(files[0], f". {shell.quote(plain)}")
    added = [rc for rc in dict.fromkeys(files) if _add_line(rc, line)]
    for rc in added:
        out(f"{C.green}ready{C.reset}: {rc} loads {path} in every new {name}")
    if not added:
        out(f"{C.green}ready{C.reset}: {files[0]} loads {path} already (written again)")
    if any(policy in ("Restricted", "AllSigned") for _program, _profile, policy in powershells):
        out(f"{C.yellow}note{C.reset}: this PowerShell runs no scripts yet, your profile neither; allow your own with\n"
            "  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned")
    out(f"here and now: {line}")
    return 0


def main(args: List[str], self_name: str = "pk") -> int:
    given = [arg for arg in args if not arg.startswith("-")]
    flags = [arg for arg in args if arg.startswith("-") and arg != "--install"]
    if flags or len(given) > 1:
        report_problem(Problem("PK102" if flags else "PK106", f"shell-init: cannot read '{(flags or given[1:])[0]}'",
                               fixes=[fix_hint(f"{self_name} shell-init [{'|'.join(NAMES)}] [--install]")], status=2))
        return 2
    asked = given[0] if given else current()
    name = resolve(asked)
    if not name:
        report_problem(Problem("PK105", f"shell-init has nothing for '{asked}': {', '.join(NAMES)}",
                               "in every other shell (cmd, elvish, xonsh, tcsh) pk itself works as it is, once "
                               "installed: only the completion is missing",
                               [fix_hint("pipx install qcdx    (pk as a program, in every shell)")], status=2))
        return 2
    if "--install" in args:
        return install(name)
    out(script(name))
    return 0


NOTES = [f"Shells: {', '.join(NAMES)}. Without one: the shell that runs it.",
         "The function runs the pk on PATH when there is one, else the nearest project's",
         "pk.py. --install saves it in ~/.pk/shell and adds the line that loads it to the",
         "shell's own file (.bashrc, .zshrc, config.fish, config.nu, $PROFILE)."]
