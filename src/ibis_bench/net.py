"""Interfaces IPv4 de la máquina, sin loopback."""

from __future__ import annotations

import socket
import subprocess


def _from_powershell() -> list[tuple[str, str]]:
    script = (
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false; "
        "Get-NetIPAddress -AddressFamily IPv4 | "
        "Where-Object { $_.IPAddress -notlike '127.*' } | "
        "ForEach-Object { '{0}|{1}' -f $_.InterfaceAlias, $_.IPAddress }"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    text = (completed.stdout or b"").decode("utf-8", errors="replace").lstrip("\ufeff")
    pairs: list[tuple[str, str]] = []
    for line in text.splitlines():
        if "|" not in line:
            continue
        name, ip = line.split("|", 1)
        name = name.strip()
        ip = ip.strip()
        if name and ip and not ip.startswith("127."):
            pairs.append((name, ip))
    return pairs


def list_interfaces() -> list[tuple[str, str]]:
    pairs = _from_powershell()
    if pairs:
        return pairs
    found: list[tuple[str, str]] = []
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except socket.gaierror:
        infos = []
    for info in infos:
        ip = info[4][0]
        if not ip.startswith("127."):
            found.append((ip, ip))
    return found
