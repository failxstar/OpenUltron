<#
.SYNOPSIS
  Installs or uninstalls OpenUltron for the current Windows user.

.DESCRIPTION
  Sets up the native desktop app without admin rights:
    - Start Menu shortcut (OpenUltron)
    - Desktop shortcut (unless -NoDesktop)
    - "Add or remove programs" entry (HKCU uninstall key)
    - Optional "start with Windows" shortcut (-AutoStart / -NoAutoStart)
    - Uninstaller (-Uninstall), optionally deleting user data (-Purge)

  The app itself stays in this folder (D:\OpenUltron by default); the shortcuts
  run .venv\Scripts\pythonw.exe -m ultron.ultron_desktop --open from here.

.EXAMPLES
  powershell -ExecutionPolicy Bypass -File install.ps1
  powershell -ExecutionPolicy Bypass -File install.ps1 -AutoStart -Start
  powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
  powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall -Purge
#>
[CmdletBinding()]
param(
  [switch]$Uninstall,
  [switch]$Purge,
  [switch]$AutoStart,
  [switch]$NoAutoStart,
  [switch]$NoDesktop,
  [switch]$Start,
  [switch]$Quiet
)

$ErrorActionPreference = 'Stop'

$Root        = Split-Path -Parent $MyInvocation.MyCommand.Path
$Pythonw     = Join-Path $Root '.venv\Scripts\pythonw.exe'
$Icon        = Join-Path $Root 'src\ultron\server\static\favicon.ico'
if (-not (Test-Path $Icon)) { $Icon = Join-Path $Root 'frontend\public\favicon.ico' }
$AppName     = 'OpenUltron'
$AppVersion  = '1.1.0-omni'
$AppArgs     = '-m ultron.ultron_desktop --open'

$StartMenu   = [Environment]::GetFolderPath('Programs')
$Desktop     = [Environment]::GetFolderPath('Desktop')
$Startup     = [Environment]::GetFolderPath('Startup')
$DataDir     = Join-Path $HOME '.openjarvis'

$StartMenuLnk = Join-Path $StartMenu "$AppName.lnk"
$DesktopLnk   = Join-Path $Desktop   "$AppName.lnk"
$StartupLnk   = Join-Path $Startup   "$AppName.lnk"
$UninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppName"

function Say([string]$Text) {
  if (-not $Quiet) { Write-Host $Text }
}

function New-Shortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$WorkDir) {
  $shell = New-Object -ComObject WScript.Shell
  try {
    $lnk = $shell.CreateShortcut($Path)
    $lnk.TargetPath       = $Target
    $lnk.Arguments        = $Arguments
    $lnk.WorkingDirectory = $WorkDir
    $lnk.Description      = 'Ultron - your personal AI assistant on this PC'
    if (Test-Path $Icon) { $lnk.IconLocation = "$Icon,0" }
    $lnk.Save()
  } finally {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
  }
}

function Stop-Ultron {
  $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
      $_.Name -match '^pythonw?\.exe$' -and
      $_.CommandLine -match 'ultron\.ultron_desktop|ultron\.cli serve'
    }
  foreach ($p in $procs) {
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } catch {}
  }
  if ($procs) { Start-Sleep -Milliseconds 800 }
  return [bool]$procs
}

# ---------------------------------------------------------------- uninstall
if ($Uninstall) {
  $stopped = Stop-Ultron
  foreach ($lnk in @($StartMenuLnk, $DesktopLnk, $StartupLnk)) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force; Say "Removed $lnk" }
  }
  if (Test-Path $UninstallKey) {
    Remove-Item $UninstallKey -Recurse -Force
    Say 'Removed the "Add or remove programs" entry.'
  }
  if ($Purge) {
    if (Test-Path $DataDir) {
      Remove-Item $DataDir -Recurse -Force
      Say "Deleted your Ultron data ($DataDir)."
    }
  } elseif (Test-Path $DataDir) {
    Say 'Kept your settings, memory and logs in ~\.openjarvis (use -Purge to delete them).'
  }
  if ($stopped) { Say 'Stopped the running Ultron.' }
  Say 'OpenUltron uninstalled.'
  return
}

# ------------------------------------------------------------------ install
if (-not (Test-Path $Pythonw)) {
  throw "The app environment is missing: $Pythonw. Run setup first (uv sync --python 3.13 --extra desktop ...)."
}

Say "Installing $AppName from $Root"
New-Shortcut $StartMenuLnk $Pythonw $AppArgs $Root
Say "  Start Menu shortcut: $StartMenuLnk"
if ($NoDesktop) {
  if (Test-Path $DesktopLnk) { Remove-Item $DesktopLnk -Force; Say '  Removed the desktop shortcut.' }
} else {
  New-Shortcut $DesktopLnk $Pythonw $AppArgs $Root
  Say "  Desktop shortcut:    $DesktopLnk"
}
if ($AutoStart) {
  New-Shortcut $StartupLnk $Pythonw $AppArgs $Root
  Say "  Starts with Windows: $StartupLnk"
} elseif ($NoAutoStart -and (Test-Path $StartupLnk)) {
  Remove-Item $StartupLnk -Force
  Say '  Removed the start-with-Windows shortcut.'
}

$UninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$($MyInvocation.MyCommand.Path)`" -Uninstall"
$QuietUninstallCmd = "$UninstallCmd -Quiet"
New-Item -Path $UninstallKey -Force | Out-Null
$entry = [ordered]@{
  DisplayName     = $AppName
  DisplayVersion  = $AppVersion
  Publisher       = 'Open Ultron'
  DisplayIcon     = if (Test-Path $Icon) { $Icon } else { $Pythonw }
  InstallLocation = $Root
  UninstallString = $UninstallCmd
  QuietUninstallString = $QuietUninstallCmd
  NoModify        = 1
  NoRepair        = 1
}
foreach ($k in $entry.Keys) {
  $type = if ($entry[$k] -is [int]) { 'DWord' } else { 'String' }
  New-ItemProperty -Path $UninstallKey -Name $k -Value $entry[$k] -PropertyType $type -Force | Out-Null
}
Say '  Added the "Add or remove programs" entry.'

if ($Start) {
  Say 'Starting Ultron...'
  Start-Process -FilePath $Pythonw -ArgumentList $AppArgs -WorkingDirectory $Root
}
Say "$AppName installed."

if (-not $Quiet) {
  Write-Host ''
  Write-Host 'Tip: to start Ultron with your PC, run:'
  Write-Host '  powershell -ExecutionPolicy Bypass -File install.ps1 -AutoStart'
}
