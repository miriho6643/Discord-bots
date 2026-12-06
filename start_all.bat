@echo off
setlocal

set "PROJECT_DIR=%~dp0"
set "LOG_DIR=%~dp0logs"
cd /d "%PROJECT_DIR%" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
if not defined PYTHON set "PYTHON=python"

where.exe "%PYTHON%" >nul 2>&1
if errorlevel 1 (
    echo Python executable not found: %PYTHON%
    echo Set PYTHON to the full path of python.exe and try again.
    exit /b 1
)

if not exist "%PROJECT_DIR%*.py" (
    echo No Python files found in %PROJECT_DIR%
    exit /b 1
)

powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; $root = [IO.Path]::GetFullPath($env:PROJECT_DIR).TrimEnd('\'); $scripts = @(Get-ChildItem -LiteralPath $root -Filter '*.py' -File); $pythonProcesses = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^(?i:python)(?:w|3(?:\.\d+)?)?\.exe$' }); $running = @(foreach ($process in $pythonProcesses) { foreach ($script in $scripts) { if ($process.CommandLine -and $process.CommandLine.IndexOf($script.FullName, [StringComparison]::OrdinalIgnoreCase) -ge 0) { $process; break } } }); foreach ($process in $running) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }; $deadline = [DateTime]::UtcNow.AddSeconds(5); do { $remaining = @(foreach ($process in $running) { if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) { $process.ProcessId } }); if ($remaining.Count -eq 0) { break }; Start-Sleep -Milliseconds 100 } while ([DateTime]::UtcNow -lt $deadline); if ($remaining.Count -gt 0) { Write-Error ('Could not stop Python process IDs: ' + ($remaining -join ', ')); exit 1 }; $logRoot = Join-Path $root 'logs'; $oldLogs = @(Get-ChildItem -LiteralPath $logRoot -Filter '*.log' -File -ErrorAction SilentlyContinue); if ($oldLogs.Count -gt 0) { $archive = Join-Path (Join-Path $logRoot 'archive') (Get-Date -Format 'yyyyMMdd_HHmmss_fff'); New-Item -ItemType Directory -Path $archive -Force | Out-Null; foreach ($log in $oldLogs) { Move-Item -LiteralPath $log.FullName -Destination $archive } }; Write-Output ('Stopped ' + $running.Count + ' existing Python process(es) from ' + $root + '.')"
if errorlevel 1 (
    echo Failed to stop existing Python processes. Not starting new instances.
    exit /b 1
)

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
if errorlevel 1 (
    echo Could not create log directory: %LOG_DIR%
    exit /b 1
)

for %%F in ("%PROJECT_DIR%*.py") do (
    if exist "%%~fF" if /I not "%%~nxF"=="vars.py" (
        start "" /B "%PYTHON%" "%%~fF" >"%LOG_DIR%\%%~nF.log" 2>&1
        echo Started %%~nxF, log: "%LOG_DIR%\%%~nF.log"
    )
)

endlocal
