"""Route interactive Codex launches through the fixed status display."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


_COMMANDS = {
    "agents", "exec", "e", "review", "login", "logout", "mcp", "plugin",
    "mcp-server", "app-server", "remote-control", "completion", "update", "doctor",
    "sandbox", "debug", "apply", "a", "resume", "queue", "archive", "delete",
    "migrate-rollouts", "unarchive", "fork", "cloud", "exec-server", "features", "help",
}
_VALUE_OPTIONS = {
    "--config", "--enable", "--disable", "--remote", "--remote-auth-token-env",
    "--image", "--model", "--local-provider", "--profile", "--sandbox", "--cd",
    "--add-dir", "--ask-for-approval",
}
_FLAGS = {
    "--oss", "--strict-config", "--approve-for-me",
    "--dangerously-bypass-approvals-and-sandbox", "--dangerously-bypass-hook-trust",
    "--search", "--no-alt-screen", "--last", "--all", "--include-non-interactive",
    "--yolo", "--full-auto", "--worktree", "--no-daemon",
}
_SHORT_VALUES = {"c", "i", "m", "p", "s", "C", "a"}
# Hide the native footer while the five-row companion is active.
_BASE_OPTIONS = ("-c", "tui.status_line=[]")
# Options added only when the official Codex version accepts them, as (first release, option).
# --no-daemon keeps the conversation in the launched process, where CDSL finds its log.
_VERSIONED_OPTIONS = (
    ((0, 156, 0), "--no-daemon"),
)
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.]+)?")


def parse_codex_version(text: str) -> tuple[int, int, int, int] | None:
    """Return (major, minor, patch, release); a prerelease sorts before its release."""
    match = _VERSION.search(text)
    if match is None:
        return None
    major, minor, patch, prerelease = match.groups()
    return int(major), int(minor), int(patch), 0 if prerelease else 1


def detect_codex_version(executable: str | Path) -> tuple[int, int, int, int] | None:
    try:
        process = subprocess.run(
            [os.fspath(executable), "--version"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return parse_codex_version(process.stdout) if process.returncode == 0 else None


def launch_arguments(forwarded: list[str], version: tuple[int, int, int, int] | None) -> list[str]:
    """Prepend CDSL options; keep explicit user arguments last so that they take precedence."""
    options = list(_BASE_OPTIONS)
    end = forwarded.index("--") if "--" in forwarded else len(forwarded)
    for first_release, option in _VERSIONED_OPTIONS:
        # An unknown version keeps the previous launch arguments.
        if version is not None and version >= (*first_release, 1) and option not in forwarded[:end]:
            options.append(option)
    return [*options, *forwarded]


def _inspect(argv: list[str]) -> tuple[bool, bool]:
    interactive = True
    remote = False
    first_positional_seen = False
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument == "--":
            # Treat subsequent --help or exec tokens as prompt text.
            break
        if argument.startswith("--"):
            key, equals, _value = argument.partition("=")
            if key == "--remote":
                remote = True
                interactive = False
            if key in ("--help", "--version"):
                interactive = False
            elif key in _VALUE_OPTIONS:
                if not equals:
                    index += 1
                    if index >= len(argv):
                        interactive = False
            elif key not in _FLAGS or equals:
                # Let the original CLI validate unknown options.
                interactive = False
        elif argument.startswith("-") and argument != "-":
            short_index = 1
            while short_index < len(argument):
                key = argument[short_index]
                if key in ("h", "V"):
                    interactive = False
                elif key in _SHORT_VALUES:
                    if short_index == len(argument) - 1:
                        index += 1
                        if index >= len(argv):
                            interactive = False
                    break
                else:
                    interactive = False
                short_index += 1
        elif not first_positional_seen:
            if argument in _COMMANDS and argument not in ("resume", "fork"):
                interactive = False
            first_positional_seen = True
        index += 1
    return interactive, remote


def is_interactive_invocation(argv: list[str]) -> bool:
    """Check whether the arguments request a local interactive UI."""
    return _inspect(argv)[0]


def remote_requested(argv: list[str]) -> bool:
    return _inspect(argv)[1]


def dispatch(argv: list[str], real_codex: str | Path) -> int:
    """Launch interactive sessions with status output; otherwise exec the original CLI."""
    executable = os.fspath(real_codex)
    from .startup import is_cdsl_entry
    if is_cdsl_entry(Path(executable)):
        raise ValueError("CDSL cannot be used as the original Codex executable. Check --real-codex.")
    try:
        same_entry = Path(executable).samefile(sys.argv[0])
    except OSError:
        same_entry = False
    if same_entry:
        raise ValueError("The original Codex executable is the CDSL entry itself. Check --real-codex.")
    # Keep the current symlink so the same entry follows Codex updates.
    wrapped = os.environ.get("CDSL_WRAPPED") == "1"
    use_status = (not wrapped and sys.stdin.isatty() and sys.stdout.isatty()
                  and is_interactive_invocation(argv) and shutil.which("tmux"))
    if not use_status:
        os.execv(executable, [executable, *argv])
        return 0
    os.environ["CDSL_REAL_CODEX"] = executable
    os.environ["CDSL_WRAPPED"] = "1"
    from .launcher import run
    codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
    return run(list(argv), Path.cwd(), codex_home)


def main(argv: list[str] | None = None, real_codex: str | Path | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    executable = real_codex or os.environ.get("CDSL_REAL_CODEX")
    if executable is None:
        from .startup import resolve_real_codex
        try:
            executable = resolve_real_codex()
        except ValueError as error:
            print(f"codex: {error}", file=sys.stderr)
            return 127
    try:
        return dispatch(arguments, executable)
    except (OSError, ValueError) as error:
        print(f"codex: Could not start the original Codex CLI: {error}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
