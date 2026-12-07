$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$archiveUrl = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
$checksumUrl = "$archiveUrl.sha256"
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("sports-highlight-ffmpeg-" + [guid]::NewGuid().ToString("N"))
$archivePath = Join-Path $tempRoot "ffmpeg-release-essentials.zip"
$checksumPath = Join-Path $tempRoot "ffmpeg-release-essentials.zip.sha256"
$extractPath = Join-Path $tempRoot "extracted"
$targetPath = Join-Path $PSScriptRoot "ffmpeg\bin"

try {
    New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
    Write-Host "Downloading FFmpeg (about 113 MB)..."
    Invoke-WebRequest -Uri $archiveUrl -OutFile $archivePath
    Invoke-WebRequest -Uri $checksumUrl -OutFile $checksumPath

    $expectedHash = ((Get-Content -LiteralPath $checksumPath -Raw).Trim() -split "\s+")[0].ToUpperInvariant()
    $actualHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash
    if ($expectedHash -notmatch "^[A-F0-9]{64}$" -or $actualHash -ne $expectedHash) {
        throw "FFmpeg archive checksum verification failed."
    }

    Write-Host "Extracting FFmpeg..."
    Expand-Archive -LiteralPath $archivePath -DestinationPath $extractPath -Force
    $ffmpeg = Get-ChildItem -Path $extractPath -Filter "ffmpeg.exe" -File -Recurse |
        Where-Object { Test-Path (Join-Path $_.DirectoryName "ffprobe.exe") } |
        Select-Object -First 1
    if (-not $ffmpeg) {
        throw "The downloaded archive did not contain both ffmpeg.exe and ffprobe.exe."
    }

    New-Item -ItemType Directory -Force -Path $targetPath | Out-Null
    Copy-Item -LiteralPath $ffmpeg.FullName -Destination (Join-Path $targetPath "ffmpeg.exe") -Force
    Copy-Item -LiteralPath (Join-Path $ffmpeg.DirectoryName "ffprobe.exe") -Destination (Join-Path $targetPath "ffprobe.exe") -Force
    Write-Host "FFmpeg is ready."
}
finally {
    if (Test-Path -LiteralPath $tempRoot) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
