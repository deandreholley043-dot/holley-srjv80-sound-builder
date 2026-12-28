# Builds and tests the single-file Windows app. Needs 64-bit Python 3.12 from python.org.
# In PowerShell, from the project folder:  powershell -ExecutionPolicy Bypass -File build\build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
function Check { if ($LASTEXITCODE -ne 0) { throw "The last step failed (exit code $LASTEXITCODE)" } }
if (-not (Test-Path .venv)) { if (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -m venv .venv } else { python -m venv .venv }; Check }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --disable-pip-version-check -q -r requirements-build.txt; Check
& $py -m pytest -q; Check
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath work build\app.spec; Check
$exe = "dist\Holley_SRJV80_Sound_Builder_Windows_x64.exe"
$report = Join-Path (Get-Location) "dist\self-test-windows-x64.json"
if (Test-Path $report) { Remove-Item $report }
$p = Start-Process -FilePath $exe -ArgumentList "--self-test", "`"$report`"" -PassThru
if (-not $p.WaitForExit(180000)) { $p.Kill(); throw "The packaged self-test timed out" }
if (Test-Path $report) { Get-Content $report }
if ($p.ExitCode -ne 0) { throw "The packaged self-test failed" }
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $exe -Leaf)" | Set-Content -Encoding ascii "$exe.sha256"
Write-Host "Built $exe"
