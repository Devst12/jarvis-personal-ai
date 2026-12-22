$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$Launcher = Join-Path $PSScriptRoot 'start_hidden.ps1'

if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Project virtual environment not found. Create it with: py -3.12 -m venv .venv'
}

$User = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$PowerShell = Join-Path $PSHOME 'powershell.exe'
$Action = New-ScheduledTaskAction -Execute $PowerShell `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Launcher`"" `
    -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero)
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName 'JARVIS' -Action $Action -Trigger $Trigger `
    -Settings $Settings -Principal $Principal -Description 'Start the local JARVIS assistant at user logon.' -Force | Out-Null
Write-Output "Installed the JARVIS logon task for $User. It will start hidden and retry failures three times, one minute apart."
