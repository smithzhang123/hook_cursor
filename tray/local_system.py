# -*- coding: utf-8 -*-
"""Local machine probes executed by the tray when the cloud asks."""
import os
import subprocess

# Cloud-controlled kinds. Keep this allowlist tight: no arbitrary shell.
KINDS = (
    "system",
    "display",
    "gpu",
    "memory",
    "disks",
    "processes",
    "network",
)

_PS_HEAD = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [Console]::OutputEncoding
$ErrorActionPreference = 'SilentlyContinue'
"""

_PS_SYSTEM = r"""
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$memTotal = [math]::Round($os.TotalVisibleMemorySize/1MB, 2)
$memFree = [math]::Round($os.FreePhysicalMemory/1MB, 2)
$memUsed = [math]::Round($memTotal - $memFree, 2)
$memPct = if ($memTotal -gt 0) { [math]::Round(100*$memUsed/$memTotal, 1) } else { 0 }
Write-Output ("OS: {0} ({1})" -f $os.Caption, $os.Version)
Write-Output ("Computer: {0}" -f $cs.Name)
Write-Output ("CPU: {0}" -f $cpu.Name)
Write-Output ("CPU cores: {0} logical / {1} sockets" -f $cpu.NumberOfLogicalProcessors, $cs.NumberOfProcessors)
try {
  $load = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
  Write-Output ("CPU load now: {0}%" -f [math]::Round($load, 1))
} catch {}
Write-Output ("Memory: {0} GB used / {1} GB total ({2}%); free {3} GB" -f $memUsed, $memTotal, $memPct, $memFree)
"""

_PS_DISPLAY = r"""
Add-Type -AssemblyName System.Windows.Forms
$screens = [System.Windows.Forms.Screen]::AllScreens
Write-Output ("Primary screen: {0}x{1}" -f [System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Width, [System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Height)
$i = 0
foreach ($s in $screens) {
  $i++
  $b = $s.Bounds
  Write-Output ("Monitor {0}: {1}x{2} at ({3},{4}); primary={5}; working={6}x{7}" -f $i, $b.Width, $b.Height, $b.X, $b.Y, $s.Primary, $s.WorkingArea.Width, $s.WorkingArea.Height)
}
try {
  $dpi = Get-ItemProperty -Path 'HKCU:\Control Panel\Desktop\WindowMetrics' -ErrorAction SilentlyContinue
  $scale = (Get-ItemProperty -Path 'HKCU:\Control Panel\Desktop' -Name LogPixels -ErrorAction SilentlyContinue).LogPixels
  if ($scale) { Write-Output ("LogPixels: {0}" -f $scale) }
} catch {}
try {
  Add-Type -AssemblyName System.Drawing
  $g = [System.Drawing.Graphics]::FromHwnd([IntPtr]::Zero)
  Write-Output ("DpiX={0} DpiY={1}" -f $g.DpiX, $g.DpiY)
  $g.Dispose()
} catch {}
Get-CimInstance Win32_DesktopMonitor -ErrorAction SilentlyContinue | ForEach-Object {
  if ($_.ScreenWidth) {
    Write-Output ("DesktopMonitor: {0}x{1} name={2}" -f $_.ScreenWidth, $_.ScreenHeight, $_.Name)
  }
}
Get-CimInstance Win32_VideoController | ForEach-Object {
  $cw = $_.CurrentHorizontalResolution
  $ch = $_.CurrentVerticalResolution
  if ($cw -and $ch) {
    Write-Output ("Video mode: {0}x{1} @ {2}Hz; adapter={3}" -f $cw, $ch, $_.CurrentRefreshRate, $_.Name)
  }
}
"""

_PS_GPU = r"""
Get-CimInstance Win32_VideoController | ForEach-Object {
  $vram = if ($_.AdapterRAM -and $_.AdapterRAM -gt 0) { [math]::Round($_.AdapterRAM/1MB, 0) } else { 'n/a' }
  Write-Output ("GPU: {0}" -f $_.Name)
  Write-Output ("  Driver: {1}; VRAM_MB={0}; Status={2}" -f $vram, $_.DriverVersion, $_.Status)
  if ($_.CurrentHorizontalResolution) {
    Write-Output ("  Mode: {0}x{1} @ {2}Hz" -f $_.CurrentHorizontalResolution, $_.CurrentVerticalResolution, $_.CurrentRefreshRate)
  }
}
"""

_PS_MEMORY = r"""
$os = Get-CimInstance Win32_OperatingSystem
$memTotal = [math]::Round($os.TotalVisibleMemorySize/1MB, 2)
$memFree = [math]::Round($os.FreePhysicalMemory/1MB, 2)
$memUsed = [math]::Round($memTotal - $memFree, 2)
$memPct = if ($memTotal -gt 0) { [math]::Round(100*$memUsed/$memTotal, 1) } else { 0 }
Write-Output ("Memory: {0} GB used / {1} GB total ({2}%); free {3} GB" -f $memUsed, $memTotal, $memPct, $memFree)
Get-CimInstance Win32_PhysicalMemory | ForEach-Object {
  $gb = [math]::Round($_.Capacity/1GB, 2)
  Write-Output ("DIMM: {0} GB; speed={1} MHz; manufacturer={2}" -f $gb, $_.Speed, $_.Manufacturer)
}
"""

_PS_DISKS = r"""
Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
  $size = if ($_.Size) { [math]::Round($_.Size/1GB, 2) } else { 0 }
  $free = if ($_.FreeSpace) { [math]::Round($_.FreeSpace/1GB, 2) } else { 0 }
  $used = [math]::Round($size - $free, 2)
  $pct = if ($size -gt 0) { [math]::Round(100*$used/$size, 1) } else { 0 }
  Write-Output ("Disk {0}: {1} GB used / {2} GB total ({3}%); free {4} GB; fs={5}" -f $_.DeviceID, $used, $size, $pct, $free, $_.FileSystem)
}
Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
  Write-Output ("Physical: {0}; type={1}; health={2}; size_GB={3}" -f $_.FriendlyName, $_.MediaType, $_.HealthStatus, [math]::Round($_.Size/1GB, 1))
}
"""

_PS_PROCESSES = r"""
Write-Output "Top CPU processes (cumulative CPU time):"
Get-Process | Sort-Object CPU -Descending | Select-Object -First 15 | ForEach-Object {
  $mb = [math]::Round($_.WorkingSet64/1MB, 1)
  $cpuSec = if ($_.CPU) { [math]::Round($_.CPU, 1) } else { 0 }
  Write-Output ("- {0} pid={1} cpu_time={2}s mem={3}MB" -f $_.ProcessName, $_.Id, $cpuSec, $mb)
}
Write-Output "Top memory processes:"
Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 15 | ForEach-Object {
  $mb = [math]::Round($_.WorkingSet64/1MB, 1)
  Write-Output ("- {0} pid={1} mem={2}MB" -f $_.ProcessName, $_.Id, $mb)
}
"""

_PS_NETWORK = r"""
Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' } |
  ForEach-Object { Write-Output ("IPv4: {0} on {1}" -f $_.IPAddress, $_.InterfaceAlias) }
Get-NetAdapter -ErrorAction SilentlyContinue |
  Where-Object Status -eq 'Up' |
  ForEach-Object { Write-Output ("Adapter up: {0}; link={1} Mbps; mac={2}" -f $_.Name, $_.LinkSpeed, $_.MacAddress) }
"""

_KIND_SCRIPTS = {
    "system": _PS_SYSTEM + _PS_DISPLAY + _PS_GPU + _PS_DISKS + _PS_PROCESSES,
    "display": _PS_DISPLAY,
    "gpu": _PS_GPU,
    "memory": _PS_MEMORY,
    "disks": _PS_DISKS,
    "processes": _PS_PROCESSES,
    "network": _PS_NETWORK,
}


def _decode_bytes(raw):
    data = raw or b""
    for encoding in ("utf-8", "gbk", "cp936"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _run_powershell(script, timeout=30):
    creationflags = 0x08000000 if os.name == "nt" else 0
    full = _PS_HEAD + "\n" + script
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                full,
            ],
            capture_output=True,
            timeout=timeout,
            creationflags=creationflags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", str(exc)
    out = _decode_bytes(completed.stdout).strip()
    err = _decode_bytes(completed.stderr).strip()
    if completed.returncode != 0 and not out:
        return "", err or ("exit %s" % completed.returncode)
    return out, err


def _clip(text, limit=8000):
    lines = [line.rstrip() for line in str(text or "").splitlines() if line.strip()]
    if len(lines) > 120:
        lines = lines[:120] + ["…(已截断)"]
    text = "\n".join(lines)
    if len(text) > limit:
        text = text[: limit - 10] + "\n…(已截断)"
    return text


def collect_report(kind="system"):
    """Run one allowlisted probe on this machine."""
    if os.name != "nt":
        return {"ok": False, "error": "非 Windows 本机，托盘暂未采集。", "kind": kind}
    key = str(kind or "system").strip().lower() or "system"
    if key not in _KIND_SCRIPTS:
        return {
            "ok": False,
            "error": "不支持的采集类型。可用：%s" % ", ".join(KINDS),
            "kind": key,
        }
    out, err = _run_powershell(_KIND_SCRIPTS[key])
    if not out:
        return {"ok": False, "error": "采集失败：%s" % (err or "没有输出"), "kind": key}
    return {"ok": True, "kind": key, "report": _clip(out)}


def run_probe(job):
    """Execute a cloud-issued local probe job."""
    kind = "system"
    if isinstance(job, dict):
        kind = job.get("kind") or kind
    return collect_report(kind)
