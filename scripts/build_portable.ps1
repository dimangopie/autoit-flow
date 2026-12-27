param(
    [string]$Version = "0.8.1",
    [string]$PythonVersion = "3.10.11",
    [string]$Python = "python",
    [string]$AutoItPath = "C:\Program Files (x86)\AutoIt3\AutoIt3.exe",
    [string]$ModelPath = "artifacts\tmp\yolo11n.onnx"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

function Remove-Tree([string]$Path) {
    if ([System.IO.Directory]::Exists($Path)) {
        # The staged site-packages tree contains paths longer than 260 chars.
        $full = "\\?\" + [System.IO.Path]::GetFullPath($Path)
        & cmd /c "rmdir /s /q `"$full`""
        if ($LASTEXITCODE -ne 0) { throw "Failed to remove $Path" }
    }
}

$work = Join-Path $root "artifacts\tmp\portable-build"
$stageName = "autoit-flow-portable-$Version"
$stage = Join-Path $work $stageName
$releaseDir = Join-Path $root "release"
$zipPath = Join-Path $releaseDir "$stageName-win64.zip"
$wheel = Join-Path $root "dist\autoit_flow-$Version-py3-none-win_amd64.whl"
$offlineWheel = Join-Path $root "dist\autoit_flow-$Version+offline-cp310-cp310-win_amd64.whl"
$pythonZip = Join-Path $work "python-$PythonVersion-embed-amd64.zip"

if (-not (Test-Path $AutoItPath)) { throw "AutoIt3.exe not found: $AutoItPath" }
$modelFull = Join-Path $root $ModelPath
if (-not (Test-Path $modelFull)) {
    throw "YOLO model not found: $modelFull. Run a detect call first to download yolo11n.onnx."
}

New-Item -ItemType Directory -Force $work | Out-Null
New-Item -ItemType Directory -Force $releaseDir | Out-Null

if (-not (Test-Path $wheel)) {
    Push-Location $root
    try {
        & $Python -m pip wheel . --no-deps -w dist
        if ($LASTEXITCODE -ne 0) { throw "wheel build failed" }
    } finally { Pop-Location }
}
if (-not (Test-Path $wheel)) { throw "wheel not found: $wheel" }

if (-not (Test-Path $pythonZip)) {
    $url = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $pythonZip
}

Remove-Tree $stage
$pyDir = Join-Path $stage "python"
New-Item -ItemType Directory -Force $pyDir | Out-Null
Expand-Archive -Force $pythonZip $pyDir

# Install the project wheel and its runtime dependencies into the embedded Python.
$site = Join-Path $pyDir "Lib\site-packages"
New-Item -ItemType Directory -Force $site | Out-Null
if ((Test-Path $offlineWheel) -and ($PythonVersion -like "3.10.*")) {
    # The offline wheel already vendors every runtime dependency (including remotefunc).
    & $Python -m pip install --target $site --no-index --no-deps --no-cache-dir --disable-pip-version-check $offlineWheel
} else {
    & $Python -m pip install --target $site --only-binary=:all: --disable-pip-version-check $wheel
}
if ($LASTEXITCODE -ne 0) { throw "dependency install into portable Python failed" }

# Enable site-packages and automatic sitecustomize loading in the embeddable Python.
$pth = Get-ChildItem $pyDir -Filter "python*._pth" | Select-Object -First 1
if (-not $pth) { throw "python*._pth not found" }
$pthText = "$($pth.BaseName).zip`n.`nLib\site-packages`nimport site`n"
[System.IO.File]::WriteAllText($pth.FullName, $pthText, [System.Text.UTF8Encoding]::new($false))

$siteCustomize = @'
"""Portable AutoIt Flow defaults: use bundled AutoIt and a local data directory."""
import os
import sys
from pathlib import Path

_root = Path(sys.prefix).resolve().parent
os.environ.setdefault("AF_AUTOIT", str(_root / "autoit" / "AutoIt3.exe"))
os.environ.setdefault("AF_HOME", str(_root / "data"))
'@
[System.IO.File]::WriteAllText((Join-Path $site "sitecustomize.py"), $siteCustomize, [System.Text.UTF8Encoding]::new($false))

# AutoIt interpreter.
$autoitDir = Join-Path $stage "autoit"
New-Item -ItemType Directory -Force $autoitDir | Out-Null
Copy-Item $AutoItPath (Join-Path $autoitDir "AutoIt3.exe")
$autoitInclude = Join-Path (Split-Path -Parent $AutoItPath) "Include"
if (-not (Test-Path $autoitInclude)) { throw "AutoIt Include folder not found: $autoitInclude" }
Copy-Item -Recurse $autoitInclude (Join-Path $autoitDir "Include")
$autoitNotice = @'
AutoIt3.exe is part of AutoIt v3 (freeware) by Jonathan Bennett and the AutoIt Team.
Project: https://www.autoitscript.com/autoit3/
License: https://www.autoitscript.com/autoit3/docs/license.htm
'@
[System.IO.File]::WriteAllText((Join-Path $autoitDir "NOTICE.txt"), $autoitNotice, [System.Text.UTF8Encoding]::new($false))

# Bundled YOLO model for offline use.
$modelsDir = Join-Path $stage "data\models"
New-Item -ItemType Directory -Force $modelsDir | Out-Null
Copy-Item $modelFull (Join-Path $modelsDir "yolo11n.onnx")

New-Item -ItemType Directory -Force (Join-Path $stage "skill") | Out-Null
Copy-Item -Recurse (Join-Path $root "docs\skills\autoit-flow") (Join-Path $stage "skill\autoit-flow")
Copy-Item -Recurse (Join-Path $root "docs") (Join-Path $stage "docs")
Copy-Item (Join-Path $root "README.md") (Join-Path $stage "README.md")
Copy-Item (Join-Path $root "README.zh.md") (Join-Path $stage "README.zh.md")
New-Item -ItemType Directory -Force (Join-Path $stage "examples") | Out-Null
Get-ChildItem (Join-Path $root "examples") -File | Copy-Item -Destination (Join-Path $stage "examples")
New-Item -ItemType Directory -Force (Join-Path $stage "wheel") | Out-Null
Copy-Item $wheel (Join-Path $stage "wheel")

$runCmd = @'
@echo off
setlocal
cd /d "%~dp0"
"%~dp0python\python.exe" %*
'@
[System.IO.File]::WriteAllText((Join-Path $stage "run.cmd"), $runCmd, [System.Text.UTF8Encoding]::new($false))

$example = @'
"""Portable self-check: AutoIt doctor, screenshot, OCR and YOLO detection."""
from autoit_flow import Runtime

with Runtime() as af:
    report = af.doctor()
    print("healthy:", report["healthy"], "version:", report["summary"]["version"])
    shot = af.screen.shot()
    print("screenshot:", shot["path"], shot["width"], shot["height"])
    text = af.ocr.read(image=shot["path"])
    print("OCR backend:", text["backend"], "lines:", len(text["lines"]))
    detected = af.detect.find(image=shot["path"], model="yolo11n")
    print("YOLO detections:", detected["count"])
'@
[System.IO.File]::WriteAllText((Join-Path $stage "example.py"), $example, [System.Text.UTF8Encoding]::new($false))

$portableReadme = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "portable-readme.md")
$portableReadme = $portableReadme.Replace('__VERSION__', $Version).Replace('__PYVERSION__', $PythonVersion)
[System.IO.File]::WriteAllText((Join-Path $stage "PORTABLE-README.md"), $portableReadme, [System.Text.UTF8Encoding]::new($false))

if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
& $Python -c "import shutil; shutil.make_archive(r'$($zipPath -replace '\.zip$','')', 'zip', r'$work', r'$stageName')"
if ($LASTEXITCODE -ne 0) { throw "zip archive failed" }
$zip = Get-Item $zipPath
Write-Host ("Portable package: {0} ({1:N1} MB)" -f $zip.FullName, ($zip.Length / 1MB))
