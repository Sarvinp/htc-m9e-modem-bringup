<#
  Records one run of the modem, from the first second of the boot. Written for an HTC One M9e with root (Magisk).

  .\boot-capture.ps1 -Reboot -Label first-try            restarts the phone (no flash), records the boot
  .\boot-capture.ps1 -Minutes 30 -Label after-flash      phone in recovery: start this, then restart it into Android
  .\boot-capture.ps1 -Label calls -AfterReady 1800       keeps recording for 30 minutes after "SIM READY"

  What it does: starts logcat -> watches the SIM state -> after the boot: starts dev-capture.sh on the phone and writes down
  the hashes of the modem image that is really running -> collects everything -> calls analyze_capture.py.

  1. A log without the hash of the running image is worth nothing. This script pins the hash in every recording.
  2. No root command before Android has finished booting. Magisk 25 reports every "su" to its own app and may start an
     activity for that. When this happens before the system is ready, Android 5 crashes and the phone hangs in its boot logo,
     while the modem is fine. An earlier version of this script did exactly that. Until sys.boot_completed is 1 it only
     uses logcat and getprop, which need no root. Nothing is lost: /devlog on the phone keeps the kernel log of the boot.
  3. The radio log can hold phone numbers and card identifiers. The recordings stay on this PC (see .gitignore).

  On the phone it uses only /data/local/tmp/cap and /data/local/tmp/dev-capture.sh, and removes both at the end.
#>
param([int]$Minutes = 6,
      [string]$Label = 'run',
      [switch]$Reboot,
      [string]$Out = '',          # folder for the recordings; default: "captures" next to this script
      [string]$Elf = '',          # ELF of the image under test: turns the address of a failure into a function name
      [switch]$KeepDump,          # keep mdlog-dump.bin (memory of the modem) after it has been read
      [int]$AfterReady = 0,       # keep recording this many seconds after SIM READY
      [int]$BootWaitSec = 180)    # at the end: how long to wait for an unfinished boot before root is used anyway

$ErrorActionPreference = 'Stop'
$adb = (Get-Command adb -ErrorAction SilentlyContinue).Source
if (-not $adb) { $adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" }
if (-not (Test-Path $adb)) { throw 'adb not found' }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Out) { $Out = Join-Path $here 'captures' }

function Test-Online { [bool](@(& $adb devices) -match "`tdevice$") }
# The boot is finished when the property is 1 and the boot animation is over (it runs again after a crash of the system)
function Test-Booted {
  $b = @(& $adb exec-out 'getprop sys.boot_completed; getprop init.svc.bootanim') | ForEach-Object { $_.Trim() }
  ($b.Count -ge 1) -and ($b[0] -eq '1') -and -not ($b -contains 'running')
}

$run = Join-Path $Out ('{0}-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $Label)
New-Item -ItemType Directory -Force $run | Out-Null
function Log($m) { $l = '{0}  {1}' -f (Get-Date -Format 'HH:mm:ss'), $m; Write-Host $l; Add-Content "$run\capture-log.txt" $l -Encoding utf8 }

# Keep this PC awake: a long test has no keyboard input. Windows drops the request by itself when this script ends.
$awake = 0
try {
  Add-Type -Namespace ModemCapture -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
  $awake = [ModemCapture.Power]::SetThreadExecutionState([uint32]2147483649)     # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
} catch {}
if ($awake) { Log 'this PC stays awake while recording' } else { Log 'WARNING: could not keep this PC awake; set Sleep to Never by hand' }

if ($Reboot) {
  & $adb wait-for-device
  Log 'restarting the phone (adb reboot, no flash)'
  & $adb reboot
  $t = (Get-Date).AddSeconds(90)
  do { Start-Sleep -Milliseconds 500 } while ((Test-Online) -and (Get-Date) -lt $t)
  if (Test-Online) { throw 'the phone did not go offline after adb reboot' }
  Log 'phone offline; waiting for it to come back'
}

Log 'waiting for the phone'
& $adb wait-for-device
$devs = @(& $adb devices | Select-String "`tdevice$")
if ($devs.Count -ne 1) { throw "need exactly one device; found $($devs.Count)" }
Log 'phone connected; no root command is sent before Android has finished booting'

# 1) logcat with the radio buffer: needs no root, so it starts first
function Start-Logcat([string]$name) {
  Start-Process $adb -ArgumentList 'logcat', '-b', 'main', '-b', 'radio', '-b', 'system', '-v', 'time' `
    -RedirectStandardOutput "$run\$name.txt" -RedirectStandardError "$run\$name.err" -NoNewWindow -PassThru
}
$lc = Start-Logcat 'logcat'; $lcn = 1
Log "logcat is recording (process $($lc.Id))"

# 2) The root part: runs once, after the boot. Nothing in it may stop the recording.
$id = [ordered]@{}
function Start-RootPart {
  Start-Sleep 5                                        # let the boot-completed broadcasts settle
  $t = (Get-Date).AddSeconds(60); $root = $false
  while ((Get-Date) -lt $t -and -not $root) {
    try { $root = (@(& $adb shell 'su -c id') -join ' ') -match 'uid=0' } catch {}
    if (-not $root) { Start-Sleep 2 }
  }
  if (-not $root) { Log 'WARNING: su not available; only logcat and the state lines are recorded'; return }
  Log 'root ok; starting dev-capture.sh on the phone'
  & $adb push "$here\dev-capture.sh" /data/local/tmp/dev-capture.sh | Out-Null
  $armed = ''
  for ($try = 1; $try -le 3 -and -not $armed; $try++) {
    # "sleep 1" keeps the root shell open until nohup protects the background job. exec-out and not "adb shell": the
    # phone's sh keeps the terminal open in every worker, and then "adb shell" never returns. At most 15 s in any case.
    $ac = "`"su -c 'rm -rf /data/local/tmp/cap; nohup sh /data/local/tmp/dev-capture.sh </dev/null >/dev/null 2>&1 & sleep 1'`""
    $ap = Start-Process $adb -ArgumentList 'exec-out', $ac -NoNewWindow -PassThru -RedirectStandardOutput "$run\arm.out" -RedirectStandardError "$run\arm.err"
    if (-not $ap.WaitForExit(15000)) { Stop-Process -Id $ap.Id -Force -ErrorAction SilentlyContinue; Log 'the start command did not return in 15 s; closed it' }
    $armed = (@(& $adb shell "su -c 'cat /data/local/tmp/cap/armed.txt 2>/dev/null'") -join ' ').Trim()
    if (-not $armed) { Log "dev-capture.sh has not started yet (try $try)"; Start-Sleep 2 }
  }
  if ($armed) { Log "dev-capture.sh: $armed" } else { Log 'WARNING: dev-capture.sh did not start; /devlog still holds the kernel log of this boot' }

  # Which image made this log? Keep the hashes, not the files.
  & $adb pull /system/etc/firmware/modem_1_lwg_n.img "$run\live-modem.img" | Out-Null
  $db = @(& $adb shell 'ls /system/etc/mddb/BPLGU* 2>/dev/null') | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -First 1
  if ($db) { & $adb pull $db "$run\live-db" | Out-Null }
  foreach ($f in 'live-modem.img', 'live-db') {
    $p = "$run\$f"
    if (Test-Path $p) {
      $id[$f] = '{0} bytes md5={1} sha256={2}' -f (Get-Item $p).Length,
        (Get-FileHash $p -Algorithm MD5).Hash.ToLower(), (Get-FileHash $p -Algorithm SHA256).Hash.ToLower()
      Log ('  {0}: {1}' -f $f, $id[$f])
    }
  }
  Remove-Item "$run\live-modem.img", "$run\live-db", "$run\arm.out", "$run\arm.err" -ErrorAction SilentlyContinue
}

# 3) Watch without root. Stop at SIM READY or when the time is over, but never in the middle of a boot.
$end = (Get-Date).AddMinutes($Minutes); $ready = $null; $booted = $null
Log "watching for up to $Minutes min (Ctrl+C is safe: the files are collected then, too)"
try {
  while ((Get-Date) -lt $end) {
    # A loose USB cable ends logcat (in a call test the phone is in someone's hand): record again into a new file.
    # The new file starts with the phone's ring buffers, so it overlaps the end of the earlier one.
    if ($lc.HasExited -and (Test-Online)) {
      $lcn++; $lc = Start-Logcat "logcat-$lcn"
      Log "logcat had stopped (USB cable?); recording again into logcat-$lcn.txt (process $($lc.Id))"
    }
    # One call per round. No double quotes inside: PowerShell 5.1 loses them. Every value follows its own @marker line.
    $v = @(& $adb exec-out 'echo @u; cat /proc/uptime; echo @b; getprop sys.boot_completed; echo @a; getprop init.svc.bootanim; echo @s; getprop gsm.sim.state; echo @n; getprop gsm.network.type; echo @e; getprop ril.mux.ee.md1; echo @d; cat /sys/class/net/ccmni0/operstate 2>/dev/null')
    $get = { param($k) $i = [array]::IndexOf($v, "@$k"); if ($i -ge 0 -and $i + 1 -lt $v.Count -and $v[$i + 1] -notlike '@*') { $v[$i + 1].Trim() } else { '' } }
    $up = ((& $get 'u') -split '\s+')[0]
    $sim = & $get 's'; $net = & $get 'n'; $ee = & $get 'e'; $dat = & $get 'd'
    $bt = ((& $get 'b') -eq '1') -and ((& $get 'a') -ne 'running')
    Log ('uptime {0,8} s  boot={1}  sim={2,-10} net={3,-8} exception={4}  data={5}' -f $up, $(if ($bt) { 1 } else { 0 }), $sim, $net, $(if ($ee) { $ee } else { '-' }), $(if ($dat) { $dat } else { '-' }))
    if ($sim -match '^READY' -and -not $ready) {
      $ready = $up; Log "SIM READY at uptime $up s"
      if ($AfterReady -gt 0) { $end = (Get-Date).AddSeconds($AfterReady); Log "recording $AfterReady s more" }
    }
    if ($bt -and -not $booted) {
      $booted = $up; Log "Android finished booting at uptime $up s"
      try { Start-RootPart } catch { Log "WARNING: root part failed: $_" }
    }
    if ($ready -and $booted -and $AfterReady -le 0) { break }
    Start-Sleep 3
  }
}
finally {
  # 4) Collect. This needs root, so an unfinished boot gets more time first.
  if (-not $booted -and (Test-Online)) {
    Log "Android has not finished booting; waiting up to $BootWaitSec s before any root command"
    $t = (Get-Date).AddSeconds($BootWaitSec)
    while ((Get-Date) -lt $t -and -not (Test-Booted)) { Start-Sleep 3 }
    if (Test-Booted) { $booted = 'late'; Log 'Android finished booting'; Start-Sleep 5 }
    else { Log 'WARNING: ANDROID IS STUCK IN ITS BOOT; collecting the logs with root now' }
  }
  Log 'stopping and collecting'
  & $adb shell "su -c 'cd /data/local/tmp/cap && for p in kmsg cccilog exinfo poll timer; do kill `$(cat `$p.pid 2>/dev/null) 2>/dev/null; done; dmesg > dmesg-final.txt; chmod 644 *'" | Out-Null
  $have = @(& $adb shell "su -c 'ls /data/local/tmp/cap/'") | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  foreach ($f in 'armed.txt', 'dmesg-arm.txt', 'kmsg.txt', 'ccci_log.txt', 'ex_info.txt', 'poll.tsv', 'dmesg-final.txt') {
    if ($have -contains $f) { try { & $adb pull "/data/local/tmp/cap/$f" "$run\$f" | Out-Null } catch { Log "pull failed: $f" } }
  }
  if ($lc -and -not $lc.HasExited) { Stop-Process -Id $lc.Id -Force -ErrorAction SilentlyContinue }

  # HTC's own log service reads /proc/kmsg first, so these files are the complete kernel log of the boot.
  & $adb shell "su -c 'mkdir -p /data/local/tmp/cap/devlog; cp /devlog/kernel_log* /devlog/system_log* /data/local/tmp/cap/devlog/ 2>/dev/null; chmod 644 /data/local/tmp/cap/devlog/*'" | Out-Null
  try { & $adb pull /data/local/tmp/cap/devlog "$run" | Out-Null; Log 'collected the kernel and system logs from /devlog' } catch { Log 'devlog: pull failed' }

  # After an exception the modem logger saves the memory of the modem. It holds the exception record: file and line, or code and
  # task. The EARLIEST complete dump since this boot is the right one: later ones repeat the first failure.
  try {
    $pnow = ((@(& $adb exec-out 'date +%Y-%m-%dT%H:%M:%S') -join '').Trim())
    $pup = [double](((@(& $adb exec-out 'cat /proc/uptime') -join ' ').Trim() -split '\s+')[0])
    $bootStamp = ([datetime]::ParseExact($pnow, 'yyyy-MM-ddTHH:mm:ss', $null)).AddSeconds(-$pup - 60).ToString('yyyy_MMdd_HHmmss')
    $mdDirs = @(& $adb shell "su -c 'ls /sdcard/mtklog/mdlog1/'") | ForEach-Object { $_.Trim() } |
              Where-Object { $_ -match '^MDLog1_(\d{4}_\d{4}_\d{6})' -and $Matches[1] -ge $bootStamp } | Sort-Object
    if ($mdDirs) {
      $md = $null; $bin = $null
      foreach ($cand in ($mdDirs | Select-Object -First 12)) {
        # ls -l on the phone: rights owner group SIZE date time name
        $big = @(& $adb shell "su -c 'ls -l /sdcard/mtklog/mdlog1/$cand/'") | ForEach-Object { $_.Trim() } |
               Where-Object { $_ -match '\s(\d+)\s+\S+\s+\S+\s+\S+\.bin$' -and [int64]$Matches[1] -ge 20MB } | Select-Object -First 1
        if ($big -and $big -match '\s(\S+\.bin)$') { $md = $cand; $bin = $Matches[1]; break }
      }
      Log "folders of the modem logger since the boot: $(@($mdDirs).Count); first complete dump: $(if ($md) { $md } else { 'none' })"
      if ($bin) { & $adb pull "/sdcard/mtklog/mdlog1/$md/$bin" "$run\mdlog-dump.bin" | Out-Null }
    } else { Log 'no memory dump of the modem since the boot' }
  } catch { Log "memory dump: $_" }

  & $adb shell "su -c 'rm -rf /data/local/tmp/cap /data/local/tmp/dev-capture.sh'" | Out-Null

  @(
    "label: $Label"
    "captured: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    "window_min: $Minutes"
    "sim_ready_uptime_s: $(if ($ready) { $ready } else { 'not reached' })"
    "android_booted_uptime_s: $(if ($booted) { $booted } else { 'not reached' })"
  ) + ($id.GetEnumerator() | ForEach-Object { '{0}: {1}' -f $_.Key, $_.Value }) |
    Set-Content "$run\summary.txt" -Encoding utf8
  Log "saved in $run"

  $py = (Get-Command python -ErrorAction SilentlyContinue).Source
  if ($py) {
    $pyArgs = @("$here\analyze_capture.py", $run)
    if ($Elf) { $pyArgs += @('--elf', $Elf) }
    & $py -I @pyArgs | Tee-Object "$run\first-failure.txt"
  }
  # The dump is memory of the modem and can hold card identifiers: only the result stays, unless asked otherwise
  if (-not $KeepDump -and (Test-Path "$run\mdlog-dump.bin")) { Remove-Item "$run\mdlog-dump.bin"; Log 'mdlog-dump.bin removed (use -KeepDump to keep it)' }
}
