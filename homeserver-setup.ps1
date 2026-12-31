# One-time setup for the home server. Run as Administrator, after installing
# Tailscale and signing in. Safe to run again. Undo steps are in HOME_SERVER.md.
#
# It: 1) stops this PC sleeping or hibernating while plugged in
#     2) keeps Tailscale connected when nobody is signed in to Windows
#     3) starts the journal server whenever the PC starts
#     4) gives it a private HTTPS address that only your devices can open
$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$python = Join-Path $base '.venv\Scripts\python.exe'
$envFile = Join-Path $base '.env.home'
$taskName = 'Bible Journal Home Server'

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this as Administrator.' }
$tailscale = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $tailscale)) { throw 'Install Tailscale and sign in first: https://tailscale.com/download' }
if (-not (Test-Path $envFile)) { throw '.env.home is missing. Run homeserver.py once first.' }

$status = (& $tailscale status --json | Out-String) | ConvertFrom-Json
if ($status.BackendState -ne 'Running') { throw 'Tailscale is not connected. Open it from the system tray and sign in.' }
$hostName = $status.Self.DNSName.TrimEnd('.')

Write-Output '1/4 Keeping the PC awake while plugged in (the screen can still turn off)'
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

Write-Output '2/4 Keeping Tailscale connected when signed out'
& $tailscale set --unattended=true
if ($LASTEXITCODE -ne 0) { throw 'Could not turn on Tailscale unattended mode.' }

Write-Output "3/4 Starting the journal with Windows, as $hostName"
$lines = Get-Content $envFile -Encoding UTF8 | ForEach-Object { if ($_ -match '^PUBLIC_HOST=') { "PUBLIC_HOST=$hostName" } else { $_ } }
[IO.File]::WriteAllLines($envFile, [string[]]$lines)   # UTF-8 without BOM
$action = New-ScheduledTaskAction -Execute $python -Argument 'homeserver.py --log' -WorkingDirectory $base
$trigger = New-ScheduledTaskTrigger -AtStartup
# S4U: runs without anyone signed in, with normal (not admin) rights and no stored password.
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $taskName }
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $taskName

Write-Output '4/4 Turning on the private HTTPS address (if a link appears, open it and approve HTTPS)'
& $tailscale serve --bg 8010
if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serve did not start. See the message above.' }

Write-Output ''
Write-Output "Done. On your phone, with Tailscale on, open:  https://$hostName"
