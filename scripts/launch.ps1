$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$pythonWindow = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonWindow)) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show('Python environment is missing. Run scripts/setup.ps1 -DownloadModels once.', 'SmartStudent') | Out-Null
    exit 1
}
Start-Process -FilePath $pythonWindow -ArgumentList ('"' + (Join-Path $PSScriptRoot 'desktop_launcher.py') + '"') -WorkingDirectory $projectRoot -WindowStyle Normal
