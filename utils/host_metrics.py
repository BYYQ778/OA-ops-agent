"""Local-only counters. No remote shells, environment reads, or external services."""
from __future__ import annotations

import ctypes
import os
import shutil
import time
from pathlib import Path


def cpu_times() -> tuple[int, int]:
    if os.name == "nt":
        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise OSError("CPU 计数器不可用")
        return idle.value, kernel.value + user.value
    values = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return values[3] + values[4], sum(values)


def cpu_percent():
    idle, total = cpu_times()
    time.sleep(0.25)
    idle2, total2 = cpu_times()
    if total2 <= total or not 0 <= idle2 - idle <= total2 - total:
        raise ValueError("CPU 采样窗口内无有效增量")
    return round(100 * (1 - (idle2 - idle) / (total2 - total)), 1)


def memory_bytes() -> tuple[int, int]:
    if os.name == "nt":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("other", ctypes.c_uint64 * 5)]

        status = MemoryStatus()
        status.size = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("内存计数器不可用")
        return status.total, status.available
    labels = {p[0]: int(p[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()
              if (p := line.split()) and p[0] in {"MemTotal:", "MemAvailable:"}}
    return labels["MemTotal:"], labels["MemAvailable:"]


def disk_percentages():
    roots = ["/"]
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        roots = [drive + ":\\" for drive in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                 if kernel.GetDriveTypeW(drive + ":\\") == 3]
    for root in roots:
        total, _, free = shutil.disk_usage(root)
        if total:
            yield root.rstrip("\\") if os.name == "nt" else root, round(100 * (1 - free / total), 1)


def linux_listeners():
    """Read only kernel TCP listener state. Do not probe a network."""
    ports = set()
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if table.name == "tcp6" and not table.exists():
            continue
        for row in table.read_text().splitlines()[1:]:
            data = row.split()
            if data[3] == "0A":
                ports.add(int(data[1].split(":")[-1], 16))
    return ports


def linux_process_count(name):
    count = 0
    for entry in Path("/proc").glob("[0-9]*/comm"):
        try:
            count += entry.read_text(errors="replace").strip() == name
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return count
