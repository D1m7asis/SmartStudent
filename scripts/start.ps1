param([switch]$Search, [switch]$Lan, [switch]$Chat)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $projectRoot
New-Item -ItemType Directory -Force runtime | Out-Null
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$ports = @(8000)
$serverArgs = @()
if ($Chat) {
    $serverArgs += '--chat'
} else {
    $ports += @(8081, 9090)
    $llama = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'runtime\llama') -Filter llama-server.exe -Recurse | Select-Object -First 1
    $model = Join-Path $projectRoot 'models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
    if (-not $llama -or -not (Test-Path -LiteralPath $model)) { throw 'First run scripts/setup.ps1 -DownloadModels' }
}
$children = @()
foreach ($port in $ports) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $port is already in use. Stop the previous SmartStudent instance first."
    }
}
try {
    if (-not $Chat) {
        $children += Start-Process -FilePath $llama.FullName -ArgumentList @('-m', ('"' + $model + '"'), '--alias', 'qwen3-4b', '-c', '8192', '-ngl', '99', '--parallel', '1', '--host', '127.0.0.1', '--port', '8081') -WindowStyle Hidden -PassThru -RedirectStandardOutput runtime/llama.out.log -RedirectStandardError runtime/llama.err.log
        $children += Start-Process -FilePath $python -ArgumentList 'scripts/run_whisper.py' -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput runtime/whisper.out.log -RedirectStandardError runtime/whisper.err.log
    }
    if ($Search) {
        docker compose --env-file .env -f deploy/compose.yaml up -d
        if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop for SearXNG' }
    }
    if ($Chat) {
        Write-Output 'Chat mode: one Codex thread per lecture.'
        $children += Start-Process -FilePath $python -ArgumentList '-X utf8 -m smartstudent.lecture_reader' -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput runtime/codex-audio.log -RedirectStandardError runtime/codex-audio.err.log
    } else {
        & $python scripts/wait_ready.py
        if ($LASTEXITCODE -ne 0) { throw 'Local inference warmup failed' }
    }
    if ($Lan) {
        Write-Output 'LAN discovery enabled on UDP 8001; API on TCP 8000. Tailscale remains available.'
        Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|100\.)' } | ForEach-Object { Write-Output ("Phone address: http://" + $_.IPAddress + ":8000") }
        $serverArgs += '--lan'
    }
    & $python scripts/run_server.py @serverArgs
} finally {
    foreach ($child in $children) {
        if (-not $child.HasExited) {
            # The Windows venv launcher owns a separate base-Python process.
            Get-CimInstance Win32_Process -Filter "ParentProcessId = $($child.Id)" | ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
            Stop-Process -Id $child.Id -ErrorAction SilentlyContinue
        }
    }
}
