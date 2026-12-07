# Builds the Windows app: dist\ImageSorter\ImageSorter.exe with ExifTool and FFmpeg included,
# plus dist\ImageSorter-<version>-windows-x64.zip and the installer dist\ImageSorter-<version>-setup.exe.
#
# Needs uv (https://docs.astral.sh/uv/), Inno Setup 6 for the installer
# (winget install JRSoftware.InnoSetup) and an internet connection. From the repository folder:
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 [-NoInstaller]
param([switch]$NoInstaller)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # makes Invoke-WebRequest much faster
Set-Location (Split-Path $PSScriptRoot -Parent)

function Check($what) { if ($LASTEXITCODE) { throw "$what failed (exit code $LASTEXITCODE)" } }

uv sync --locked --group build;                                       Check "uv sync"
uv run --locked pyinstaller packaging\ImageSorter.spec --noconfirm --clean; Check "PyInstaller"
$app = "dist\ImageSorter"
$version = (uv run --locked python -c "import imagesorter; print(imagesorter.__version__)").Trim(); Check "version"

# --- FFmpeg: the build that comes with the imageio-ffmpeg package -----------
$ff = (uv run --locked python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())").Trim(); Check "find ffmpeg"
New-Item -ItemType Directory -Force "$app\ffmpeg" | Out-Null
Copy-Item $ff "$app\ffmpeg\ffmpeg.exe"
& "$app\ffmpeg\ffmpeg.exe" -hide_banner -version | Out-File -Encoding utf8 "$app\ffmpeg\BUILD.txt"; Check "ffmpeg -version"

# --- ExifTool: the official Windows build from exiftool.org -------------------
$ver = (Invoke-WebRequest -UseBasicParsing "https://exiftool.org/ver.txt").Content.Trim()
$zip = Join-Path $env:TEMP "exiftool-$ver.zip"
$urls = @(
    "https://exiftool.org/exiftool-${ver}_64.zip",
    "https://sourceforge.net/projects/exiftool/files/exiftool-${ver}_64.zip/download"
)
$got = $false
foreach ($u in $urls) {
    try { Invoke-WebRequest -UseBasicParsing $u -OutFile $zip -UserAgent "Wget"; $got = $true; break }
    catch { Write-Warning "Download from $u failed: $_" }
}
if (-not $got) { throw "Could not download ExifTool $ver" }
$unz = Join-Path $env:TEMP "exiftool-$ver"
if (Test-Path $unz) { Remove-Item $unz -Recurse -Force }
Expand-Archive $zip $unz -Force
$exe = Get-ChildItem $unz -Recurse -Filter "exiftool(-k).exe" | Select-Object -First 1
if (-not $exe) { throw "exiftool(-k).exe not found in the ExifTool download" }
New-Item -ItemType Directory -Force "$app\exiftool" | Out-Null
Copy-Item $exe.FullName "$app\exiftool\exiftool.exe"   # renamed: no "press a key" prompt
Copy-Item (Join-Path $exe.DirectoryName "exiftool_files") "$app\exiftool\" -Recurse -Force
$exifVer = (& "$app\exiftool\exiftool.exe" -ver).Trim(); Check "exiftool -ver"
"ExifTool $exifVer by Phil Harvey, https://exiftool.org/" | Out-File -Encoding utf8 "$app\exiftool\BUILD.txt"

# --- FFmpeg is GPL-3.0: say where its source code is ------------------------------
$ffLine = (Get-Content "$app\ffmpeg\BUILD.txt" | Select-Object -First 1)
$ffConf = (Get-Content "$app\ffmpeg\BUILD.txt" | Where-Object { $_ -like "configuration:*" } | Select-Object -First 1)
$src = "https://ffmpeg.org/download.html"
if ($ffLine -match "version n?(\d+\.\d+(\.\d+)?)") { $src = "https://ffmpeg.org/releases/ffmpeg-$($Matches[1]).tar.xz" }
@(
    "FFmpeg in this folder: $ffLine",
    "It is free software under the GNU General Public License version 3 (licenses\GPL-3.0.txt).",
    "",
    "Source code of this version: $src",
    "All FFmpeg releases: https://ffmpeg.org/releases/",
    "The program is the unchanged build that the imageio-ffmpeg package ships",
    "(https://github.com/imageio/imageio-ffmpeg, version $((uv run --locked python -c "import imageio_ffmpeg; print(imageio_ffmpeg.__version__)").Trim())).",
    "",
    "It was built with:",
    $ffConf,
    "",
    "If you cannot get the source from these links, ask at",
    "https://github.com/patschgoo/ImageSorter/issues and it will be provided."
) | Out-File -Encoding utf8 "$app\ffmpeg\SOURCE.txt"

# --- read-me and licence files ---------------------------------------------------
Copy-Item packaging\README.txt "$app\README.txt"
Copy-Item LICENSE "$app\LICENSE.txt"
Copy-Item packaging\THIRD-PARTY-NOTICES.txt "$app\THIRD-PARTY-NOTICES.txt"
New-Item -ItemType Directory -Force "$app\licenses" | Out-Null
Copy-Item packaging\licenses\* "$app\licenses\"

$out = "dist\ImageSorter-$version-windows-x64.zip"
if (Test-Path $out) { Remove-Item $out }
Compress-Archive -Path $app -DestinationPath $out
Write-Host "Built $app\ImageSorter.exe (ExifTool $exifVer) and $out"

# --- the installer -----------------------------------------------------------------
if ($NoInstaller) { return }
$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 was not found. Install it (winget install JRSoftware.InnoSetup) or run with -NoInstaller." }
& $iscc /Q "/DAppVersion=$version" packaging\ImageSorter.iss; Check "Inno Setup"
Write-Host "Built dist\ImageSorter-$version-setup.exe"
