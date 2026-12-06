param(
    [string]$Project = (Join-Path $PSScriptRoot "..\assets\finance\buffett_investing_lessons_project.json"),
    [string]$Illustrations = (Join-Path $PSScriptRoot "..\output\finance\warren-buffett-investing-lessons\illustrations"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\output\finance\warren-buffett-investing-lessons"),
    [string]$Ffmpeg = (Join-Path $PSScriptRoot "ffmpeg-9.1-essentials_build\bin\ffmpeg.exe")
)
$ErrorActionPreference = "Stop"
$payload = Get-Content -LiteralPath $Project -Raw -Encoding UTF8 | ConvertFrom-Json
$beats = @($payload.timeline | ForEach-Object { $_.beats })
$wordTotal = 0
foreach ($beat in $beats) { $wordTotal += ([string]$beat.narration).Split([char[]]" `t`r`n", [System.StringSplitOptions]::RemoveEmptyEntries).Count }
$fps = 30
$targetSeconds = [Math]::Round(($wordTotal * 60.0 / 160.0) + ($beats.Count * 0.3), 3)
$workDir = Join-Path $OutputDir "work\animatic"
New-Item -ItemType Directory -Force -Path $workDir | Out-Null
$segments = [System.Collections.Generic.List[string]]::new()
for ($i = 0; $i -lt $beats.Count; $i++) {
    $beat = $beats[$i]
    $words = ([string]$beat.narration).Split([char[]]" `t`r`n", [System.StringSplitOptions]::RemoveEmptyEntries).Count
    $duration = ($words * 60.0 / 160.0) + 0.3
    $imagePath = Join-Path $Illustrations ("scene_{0:D3}.png" -f ($i + 1))
    if (-not (Test-Path -LiteralPath $imagePath)) { throw "Illustration missing: $imagePath" }
    $segment = Join-Path $workDir ("scene_{0:D3}.mp4" -f ($i + 1))
    $frames = [Math]::Max(30, [int][Math]::Round($duration * $fps))
    $zoom = "zoompan=z='1+0.028*(0.5-0.5*cos(2*PI*on/$frames))':x='iw/2-(iw/zoom/2)+12*sin(2*PI*on/$frames)':y='ih/2-(ih/zoom/2)+7*cos(2*PI*on/$frames)':d=1:s=1280x720:fps=$fps,format=yuv420p"
    & $Ffmpeg -y -hide_banner -loglevel error -loop 1 -framerate $fps -i $imagePath -vf $zoom -frames:v $frames -an -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p $segment
    if ($LASTEXITCODE -ne 0) { throw "FFmpeg failed rendering scene $($i + 1)" }
    $segments.Add("file '$($segment.Replace('\','/'))'")
    Write-Progress -Activity 'Rendering the silent visual animatic' -Status ("{0}/{1}: {2}" -f ($i + 1), $beats.Count, $beat.headline) -PercentComplete ((($i + 1) * 100) / $beats.Count)
}
Write-Progress -Activity 'Rendering the silent visual animatic' -Completed
$manifest = Join-Path $workDir "segments.txt"
[System.IO.File]::WriteAllLines($manifest, $segments, (New-Object System.Text.UTF8Encoding($false)))
$video = Join-Path $OutputDir "visual_storyboard_silent.mp4"
& $Ffmpeg -y -hide_banner -loglevel error -f concat -safe 0 -i $manifest -an -c copy -movflags +faststart $video
if ($LASTEXITCODE -ne 0) { throw "FFmpeg failed joining the animatic" }
Write-Host "Created $($beats.Count) distinct illustrated scenes ($wordTotal spoken words, approx. $([Math]::Round($targetSeconds/60,2)) minutes): $video"
