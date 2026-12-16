# Run once as administrator. Rules are scoped to private IPv4 ranges, never the public Internet.
$ErrorActionPreference = 'Stop'
$privateRanges = @('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10')
if (-not (Get-NetFirewallRule -Name SmartStudent-LAN-API -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name SmartStudent-LAN-API -DisplayName 'SmartStudent private network API' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8000 -RemoteAddress $privateRanges | Out-Null
}
if (-not (Get-NetFirewallRule -Name SmartStudent-LAN-Discovery -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name SmartStudent-LAN-Discovery -DisplayName 'SmartStudent private network discovery' -Direction Inbound -Action Allow -Protocol UDP -LocalPort 8001 -RemoteAddress $privateRanges | Out-Null
}
Write-Output 'Private network firewall rules are ready. Start scripts/start.ps1 -Lan.'
