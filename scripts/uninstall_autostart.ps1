$ErrorActionPreference = 'Stop'
$Task = Get-ScheduledTask -TaskName 'JARVIS' -ErrorAction SilentlyContinue
if ($null -eq $Task) {
    Write-Output 'The JARVIS autostart task is not installed.'
    exit 0
}

Unregister-ScheduledTask -TaskName 'JARVIS' -Confirm:$false
Write-Output 'Removed the JARVIS logon task. A running JARVIS process was left alone.'
