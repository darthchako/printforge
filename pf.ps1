# PrintForge launcher for Windows PowerShell.
#   .\pf.ps1 <command> [options]      e.g.  .\pf.ps1 go --desc "Wall hook" --size "60 mm tall"
# Uses the project's virtual environment (.venv) when it exists.
$ErrorActionPreference = 'Stop'
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py (Join-Path $PSScriptRoot 'pf.py') @args
exit $LASTEXITCODE
