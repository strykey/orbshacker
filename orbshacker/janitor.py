"""
janitor.py – Safe, bounded self-deletion of faked artifacts.

Stdlib-only on purpose: its source is inlined into generated timer scripts,
so it must never import anything from the orbshacker package.
"""

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_DELETE_ATTEMPTS = 30
RETRY_DELAY_SECONDS = 1


def cmd_quote(path) -> str:
    """Quote a filesystem path for use inside a cmd.exe batch script."""
    return '"' + str(path).replace("%", "%%") + '"'


def sh_quote(path) -> str:
    """Quote a filesystem path for use inside a POSIX shell script."""
    return shlex.quote(str(path))


def build_self_destruct_script(files, dirs, max_attempts: int = MAX_DELETE_ATTEMPTS) -> str:
    """Build a batch script that deletes *files* and empty *dirs* with bounded retries.

    Every command stands on its own line so a single failure never aborts the
    rest of the cleanup, and the retry loop always terminates.
    """
    quoted_files = [cmd_quote(p) for p in files]
    quoted_dirs = [cmd_quote(p) for p in sorted(dirs, key=lambda d: len(Path(d).parts), reverse=True)]
    lines = ["@echo off", "setlocal", "set /a _n=0", ":loop", "set /a _n+=1"]
    for quoted in quoted_files:
        lines.append(f"if exist {quoted} del /f /q {quoted}")
    lines.append(f"if %_n% geq {max_attempts} goto done")
    for quoted in quoted_files:
        lines.append(f"if exist {quoted} goto wait")
    lines.append("goto done")
    lines.append(":wait")
    lines.append(f"ping -n {RETRY_DELAY_SECONDS + 1} 127.0.0.1 >nul")
    lines.append("goto loop")
    lines.append(":done")
    for quoted in quoted_dirs:
        lines.append(f"if exist {quoted} rd {quoted}")
    lines.append('del /f /q "%~f0" >nul 2>&1')
    return "\r\n".join(lines) + "\r\n"


def build_self_destruct_script_posix(files, dirs, max_attempts: int = MAX_DELETE_ATTEMPTS) -> str:
    """Build a POSIX shell script that deletes *files* and empty *dirs* with bounded retries."""
    quoted_files = [sh_quote(p) for p in files]
    quoted_dirs = [sh_quote(p) for p in sorted(dirs, key=lambda d: len(Path(d).parts), reverse=True)]
    lines = ["#!/bin/sh", "n=0"]
    lines.append(f"max={max_attempts}")
    lines.append("while [ $n -lt $max ]; do")
    lines.append("  n=$((n+1))")
    for quoted in quoted_files:
        lines.append(f"  rm -f -- {quoted}")
    lines.append("  pending=0")
    for quoted in quoted_files:
        lines.append(f"  if [ -e {quoted} ]; then pending=1; fi")
    lines.append("  if [ $pending -eq 0 ]; then break; fi")
    lines.append(f"  sleep {RETRY_DELAY_SECONDS}")
    lines.append("done")
    for quoted in quoted_dirs:
        lines.append(f"rmdir -- {quoted} 2>/dev/null || true")
    lines.append('rm -f -- "$0" >/dev/null 2>&1')
    return "\n".join(lines) + "\n"


def spawn_self_destruct(files, dirs, max_attempts: int = MAX_DELETE_ATTEMPTS) -> Path | None:
    """Write and launch a detached self-destruction script."""
    files = [Path(p) for p in files if p]
    dirs = [Path(p) for p in dirs if p]
    if not files and not dirs:
        return None

    if sys.platform == "win32":
        script = build_self_destruct_script(files, dirs, max_attempts)
        suffix = ".cmd"
        args = ["cmd", "/c"]
        kwargs = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        mode = "w"
        encoding = "utf-8"
        newline = ""
    else:
        script = build_self_destruct_script_posix(files, dirs, max_attempts)
        suffix = ".sh"
        args = ["sh"]
        kwargs = {"start_new_session": True}
        mode = "w"
        encoding = "utf-8"
        newline = "\n"

    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, mode=mode, encoding=encoding, newline=newline
        ) as fh:
            script_path = Path(fh.name)
            fh.write(script)
    except Exception:
        return None

    if sys.platform != "win32":
        try:
            os.chmod(script_path, 0o700)
        except Exception:
            pass

    try:
        subprocess.Popen(
            args + [str(script_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            **kwargs,
        )
    except Exception:
        try:
            script_path.unlink()
        except Exception:
            pass
        return None
    return script_path

