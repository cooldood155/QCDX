#!/usr/bin/env python3
"""Launcher used as CXX_CLANG_TIDY: a source that passed before, with the same
code (preprocessed, comments kept), the same .clang-tidy files and the same
command, isn't checked again.

  tidy_cache.py <cache-dir> <analyser> [analyser args...]

CMake appends the source file and the compile command (the arguments are not
known here); everything after <cache-dir> is executed unchanged. Only a pass is
kept, so a source with a finding is always checked again and shows it.
"""

import hashlib
import os
import shutil
import subprocess
import sys

VERSION = b"tidy_cache 1"
DROPPED = ("-c", "-MD", "-MMD")
DROPPED_WITH_VALUE = ("-o", "-MF", "-MT", "-MQ")
SMALL_FILE = 1 << 20


def split(command):
    if "--" not in command:
        return command, "", []
    index = command.index("--")
    return command[:index], command[index - 1] if index else "", command[index + 1:]


def preprocessed(compile_command):
    if compile_command and os.path.basename(compile_command[0]).startswith("ccache"):
        compile_command = compile_command[1:]
    if not compile_command:
        return None

    command = []
    skip = False
    for argument in compile_command:
        if skip:
            skip = False
        elif argument in DROPPED_WITH_VALUE:
            skip = True
        elif argument not in DROPPED:
            command.append(argument)
    command += ["-E", "-C"]

    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def add_file(digest, path):
    info = os.stat(path)
    if info.st_size > SMALL_FILE:
        digest.update(f"{info.st_size} {info.st_mtime_ns}".encode("utf-8"))
        return
    with open(path, "rb") as file:
        digest.update(file.read())


def key(command, source, compile_command):
    code = preprocessed(compile_command)
    if code is None:
        return ""

    digest = hashlib.sha256(VERSION + b"\0")
    for argument in command + ["--"] + compile_command:
        digest.update(argument.encode("utf-8") + b"\0")
        if argument != source and os.path.isfile(argument):
            add_file(digest, argument)

    folder = os.path.dirname(os.path.abspath(source))
    while True:
        config = os.path.join(folder, ".clang-tidy")
        if os.path.isfile(config):
            digest.update(config.encode("utf-8") + b"\0")
            add_file(digest, config)
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent

    digest.update(code)
    return digest.hexdigest()


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("tidy_cache.py: usage: tidy_cache.py <cache-dir> <analyser> [args...]\n")
        return 2
    cache_dir, command = argv[0], argv[1:]

    entry = ""
    before, source, compile_command = split(command)
    if source:
        name = key(before, source, compile_command)
        if name:
            entry = os.path.join(cache_dir, name[:2], name[2:])

    if entry and os.path.isfile(entry):
        try:
            os.utime(entry)
        except OSError:
            pass
        return 0

    try:
        result = subprocess.run([shutil.which(command[0]) or command[0], *command[1:]])
    except OSError as error:
        sys.stderr.write(f"tidy_cache.py: {command[0]}: {error.strerror}\n")
        return 127

    if result.returncode == 0 and entry:
        try:
            os.makedirs(os.path.dirname(entry), exist_ok=True)
            temporary = f"{entry}.{os.getpid()}"
            with open(temporary, "wb"):
                pass
            os.replace(temporary, entry)
        except OSError:
            pass
    return result.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
