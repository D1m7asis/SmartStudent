param([switch]$DownloadModels, [switch]$DownloadWhisper)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $projectRoot
$env:UV_CACHE_DIR = Join-Path $projectRoot '.uv-cache'
uv sync --locked --extra dev --extra inference --extra ocr --extra telemost
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed' }
if (-not (Test-Path -LiteralPath '.env')) {
    $tokenBytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($tokenBytes)
    $appToken = ([BitConverter]::ToString($tokenBytes)).Replace('-', '').ToLowerInvariant()
    $template = Get-Content -Raw -LiteralPath '.env.example'
    $template.Replace('replace-with-at-least-32-random-characters', $appToken) | Set-Content -Encoding utf8 -LiteralPath '.env'
}
if (-not (Select-String -LiteralPath '.env' -Pattern '^SS_SEARCH_SECRET=' -Quiet)) {
    $searchBytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($searchBytes)
    $searchSecret = ([BitConverter]::ToString($searchBytes)).Replace('-', '').ToLowerInvariant()
    Add-Content -LiteralPath '.env' -Value ("SS_SEARCH_SECRET=" + $searchSecret) -Encoding utf8
}
if ($DownloadModels) {
    & '.\.venv\Scripts\python.exe' scripts/bootstrap_runtime.py
    if ($LASTEXITCODE -ne 0) { throw 'Runtime download failed' }
} elseif ($DownloadWhisper) {
    & '.\.venv\Scripts\python.exe' -c "from faster_whisper.utils import download_model; download_model('large-v3-turbo')"
    if ($LASTEXITCODE -ne 0) { throw 'Whisper download failed' }
}
try { & (Join-Path $PSScriptRoot 'create_shortcut.ps1') } catch { Write-Warning 'Shortcut creation failed; use the launcher CMD in the project folder.' }
Write-Output 'Setup complete. Open the SmartStudent desktop shortcut. The private application token is in .env.'
