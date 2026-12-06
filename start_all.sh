#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$PROJECT_DIR/logs"
PLATFORM="$(uname -s)"
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1

case "$PLATFORM" in
    MINGW*|MSYS*|CYGWIN*)
        PYTHON="${PYTHON:-python}"
        PROCESS_PLATFORM="windows"
        ;;
    *)
        PYTHON="${PYTHON:-python3}"
        PROCESS_PLATFORM="linux"
        ;;
esac

mkdir -p -- "$LOG_DIR"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    printf 'Python executable not found: %s\n' "$PYTHON" >&2
    exit 1
fi

if [[ "$PROCESS_PLATFORM" == "windows" ]]; then
    if ! command -v cygpath >/dev/null 2>&1; then
        printf 'cygpath is required to manage Windows processes from Git Bash.\n' >&2
        exit 1
    fi
    if command -v powershell.exe >/dev/null 2>&1; then
        POWERSHELL="$(command -v powershell.exe)"
    elif command -v pwsh.exe >/dev/null 2>&1; then
        POWERSHELL="$(command -v pwsh.exe)"
    else
        printf 'PowerShell is required to manage Windows Python processes.\n' >&2
        exit 1
    fi
    export START_ALL_PROJECT_DIR
    START_ALL_PROJECT_DIR="$(cygpath -aw "$PROJECT_DIR")"
    "$POWERSHELL" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command - <<'PS'
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath($env:START_ALL_PROJECT_DIR).TrimEnd('\')
$scripts = @(Get-ChildItem -LiteralPath $root -Filter '*.py' -File)
$pythonProcesses = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^(?i:python)(?:w|3(?:\.\d+)?)?\.exe$'
})
$running = @(
    foreach ($process in $pythonProcesses) {
        foreach ($script in $scripts) {
            $pattern = '(?i)(?:^|\s)"?' + [regex]::Escape($script.FullName) + '"?(?=\s|$)'
            if ($process.CommandLine -and [regex]::IsMatch($process.CommandLine, $pattern)) {
                $process
                break
            }
        }
    }
)

foreach ($process in $running) {
    Stop-Process -Id $process.ProcessId -Force
}

$deadline = [DateTime]::UtcNow.AddSeconds(5)
do {
    $remaining = @(
        foreach ($process in $running) {
            if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
                $process.ProcessId
            }
        }
    )
    if ($remaining.Count -eq 0) { break }
    Start-Sleep -Milliseconds 100
} while ([DateTime]::UtcNow -lt $deadline)

if ($remaining.Count -gt 0) {
    Write-Error "Could not stop Python process IDs: $($remaining -join ', ')"
    exit 1
}
Write-Output "Stopped $($running.Count) existing Python process(es) from $root."
PS
else
    if [[ ! -d /proc ]]; then
        printf 'This script requires Linux or WSL with /proc mounted.\n' >&2
        exit 1
    fi

    "$PYTHON" - "$PROJECT_DIR" <<'PY'
import os
from pathlib import Path
import signal
import sys
import time

root = Path(sys.argv[1]).resolve()
targets = {path.resolve() for path in root.glob("*.py")}

def target_script(pid):
    proc = Path("/proc") / str(pid)
    try:
        executable = (proc / "exe").resolve().name.lower()
        if not executable.startswith("python"):
            return None
        cwd = (proc / "cwd").resolve()
        arguments = (proc / "cmdline").read_bytes().split(b"\0")
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        return None

    for raw_argument in arguments:
        if not raw_argument:
            continue
        argument = os.fsdecode(raw_argument)
        candidate = Path(argument)
        if candidate.suffix.lower() != ".py":
            continue
        if not candidate.is_absolute():
            candidate = cwd / candidate
        try:
            candidate = candidate.resolve()
        except (FileNotFoundError, OSError):
            continue
        if candidate in targets:
            return candidate.name
    return None

running = {}
for entry in Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    pid = int(entry.name)
    script = target_script(pid)
    if script is not None:
        running[pid] = script

stopped_count = len(running)
for pid in running:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass

deadline = time.monotonic() + 5
while time.monotonic() < deadline:
    running = {pid: script for pid, script in running.items() if target_script(pid) is not None}
    if not running:
        break
    time.sleep(0.1)

for pid in running:
    if target_script(pid) is not None:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

time.sleep(0.1)
still_running = {pid: script for pid, script in running.items() if target_script(pid) is not None}
if still_running:
    for pid, script in still_running.items():
        print(f"Could not stop PID {pid} ({script}).", file=sys.stderr)
    sys.exit(1)

print(f"Stopped {stopped_count} existing Python process(es) from {root}.")
PY
fi

shopt -s nullglob
old_logs=("$LOG_DIR"/*.log)
if ((${#old_logs[@]} > 0)); then
    archive_dir="$LOG_DIR/archive/$(date +%Y%m%d_%H%M%S)_$$"
    mkdir -p -- "$archive_dir"
    mv -- "${old_logs[@]}" "$archive_dir/"
fi

scripts=()
for script in "$PROJECT_DIR"/*.py; do
    [[ -f "$script" ]] || continue
    [[ "$(basename -- "$script")" == "vars.py" ]] && continue
    scripts+=("$script")
done
if ((${#scripts[@]} == 0)); then
    printf 'No Python files found in %s\n' "$PROJECT_DIR" >&2
    exit 1
fi

cd -- "$PROJECT_DIR"
for script in "${scripts[@]}"; do
    name="$(basename -- "$script" .py)"
    log_file="$LOG_DIR/$name.log"
    nohup "$PYTHON" "$script" >"$log_file" 2>&1 </dev/null &
    printf 'Started %s (PID %s), log: %s\n' "$name" "$!" "$log_file"
done
