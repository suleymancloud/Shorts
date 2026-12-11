<#
.SYNOPSIS
  GameClip Engine'i Windows Gorev Zamanlayicisina kalici olarak kaydeder.

.DESCRIPTION
  Uc gorev kurar:
    GameClip-Tarama   gunde bir   kaynak kesfi (gce scan)
    GameClip-Kurgu    gunde bir   klip secimi ve 9:16 render (gce pipeline)
    GameClip-Kuyruk   saatte bir  ONAYLANMIS islerin yayini (gce queue)

  Onemli: "GameClip-Kuyruk" onay kapisini atlamaz. Onay kapisi acikken
  (APPROVAL_GATE_ACTIVE=true) yalniz panelde SIZIN onayladiginiz isler
  yayinlanir. DRY_RUN=true iken hicbir yayin cagrisi yapilmaz.

  Saatler bilgisayarinizin yerel saatidir. Turkiye'deyseniz bu Europe/Istanbul
  demektir; projenin veritabani zamanlari UTC saklar.

  Gorevler yalniz sizin kullaniciniz oturum acmisken calisir ve yonetici
  yetkisi istemez. Boylece hicbir sey gizlice artalanda yayin yapamaz.

.PARAMETER ProjectPath
  gameclip-engine klasorunun tam yolu. Varsayilan: bu betigin ust klasoru.

.PARAMETER ScanAt
  Tarama saati, SS:dd. Varsayilan 09:20.

.PARAMETER PipelineAt
  Kurgu saati, SS:dd. Varsayilan 09:50 (taramadan sonra).

.PARAMETER Remove
  Gorevleri kurmak yerine siler.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\schedule-windows.ps1

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\schedule-windows.ps1 -Remove
#>
[CmdletBinding()]
param(
  [string]$ProjectPath = (Split-Path -Parent $PSScriptRoot),
  [string]$ScanAt      = "09:20",
  [string]$PipelineAt  = "09:50",
  [switch]$Remove
)

$ErrorActionPreference = "Stop"
$TaskNames = @("GameClip-Tarama", "GameClip-Kurgu", "GameClip-Kuyruk")

function Remove-GceTasks {
  foreach ($n in $TaskNames) {
    $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    if ($t) {
      Unregister-ScheduledTask -TaskName $n -Confirm:$false
      Write-Host "silindi : $n"
    } else {
      Write-Host "yoktu   : $n"
    }
  }
}

if ($Remove) {
  Remove-GceTasks
  Write-Host "`nUc gorev de kaldirildi. Otomatik hicbir sey calismayacak."
  exit 0
}

# --- kurulumu dogrula -------------------------------------------------------
$ProjectPath = (Resolve-Path $ProjectPath).Path
$py = Join-Path $ProjectPath ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
  Write-Error @"
Sanal ortam bulunamadi: $py
Once docs\WINDOWS.md bolum 3'u uygulayin:
    cd "$ProjectPath"
    py -3 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
"@
}
if (-not (Test-Path (Join-Path $ProjectPath "gce\cli.py"))) {
  Write-Error "Bu klasor gameclip-engine gibi gorunmuyor: $ProjectPath"
}

$logDir = Join-Path $ProjectPath "var\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# Gorev kaydini onceden temizle; betik tekrar calistirilabilir olsun.
Remove-GceTasks

function New-GceTask {
  param(
    [string]$Name,
    [string]$GceCommand,
    [string]$Description,
    $Trigger
  )
  # cmd /c ... >> log  : her calismanin cikisi dosyaya eklenir, boylece
  # sabah ne oldugunu okuyabilirsiniz.
  $log = Join-Path $logDir "$GceCommand.log"
  $inner = "`"$py`" -m gce.cli $GceCommand >> `"$log`" 2>&1"
  $action = New-ScheduledTaskAction -Execute "cmd.exe" `
              -Argument "/c $inner" -WorkingDirectory $ProjectPath

  $settings = New-ScheduledTaskSettingsSet `
                -StartWhenAvailable `
                -DontStopIfGoingOnBatteries `
                -MultipleInstances IgnoreNew `
                -ExecutionTimeLimit (New-TimeSpan -Hours 3)

  # Interactive: yalniz siz oturum acmisken calisir, sifre istemez,
  # yonetici yetkisi almaz.
  $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
                 -LogonType Interactive -RunLevel Limited

  Register-ScheduledTask -TaskName $Name -Action $action -Trigger $Trigger `
    -Settings $settings -Principal $principal -Description $Description | Out-Null
  Write-Host "kuruldu : $Name"
  Write-Host "          kayit  -> $log"
}

New-GceTask -Name "GameClip-Tarama" -GceCommand "scan" `
  -Description "Ucretsiz kaynaklarda gunluk oyun videosu kesfi. Yayin yapmaz." `
  -Trigger (New-ScheduledTaskTrigger -Daily -At $ScanAt)

New-GceTask -Name "GameClip-Kurgu" -GceCommand "pipeline" `
  -Description "Klip secimi ve 9:16 render. Taslak uretir, yayin yapmaz." `
  -Trigger (New-ScheduledTaskTrigger -Daily -At $PipelineAt)

New-GceTask -Name "GameClip-Kuyruk" -GceCommand "queue" `
  -Description "Yalniz SIZIN onayladiginiz isleri yayinlar. Onay yoksa hicbir sey yapmaz." `
  -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(5) `
              -RepetitionInterval (New-TimeSpan -Hours 1))

Write-Host ""
Write-Host "Hazir. Durumu gormek icin:"
Write-Host "    Get-ScheduledTask GameClip-* | Format-Table TaskName,State"
Write-Host "Elle bir kez calistirmak icin:"
Write-Host "    Start-ScheduledTask -TaskName GameClip-Tarama"
Write-Host "Kaldirmak icin:"
Write-Host "    powershell -ExecutionPolicy Bypass -File .\scripts\schedule-windows.ps1 -Remove"
Write-Host ""
Write-Host "Onaysiz yayin yoktur: kuyruk gorevi yalniz panelde onayladiginiz"
Write-Host "isleri alir ve DRY_RUN=true iken hicbir yayin cagrisi yapmaz."
