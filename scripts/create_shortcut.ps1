$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$desktopPath = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $desktopPath 'Умный студент.lnk'))
$shortcut.TargetPath = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$shortcut.Arguments = '"' + (Join-Path $PSScriptRoot 'desktop_launcher.py') + '"'
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = 'SmartStudent: start the lecture assistant on this PC'
$shortcut.IconLocation = (Join-Path $projectRoot '.venv\Scripts\pythonw.exe') + ',0'
$shortcut.Save()
Write-Output ('Shortcut created: ' + (Join-Path $desktopPath 'Умный студент.lnk'))
