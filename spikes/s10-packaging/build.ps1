param(
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    & $PythonExe -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m PyInstaller `
    --noconfirm --clean --onedir --name indexa-core `
    --collect-submodules uvicorn `
    app.py

Write-Host "Built dist/indexa-core"
