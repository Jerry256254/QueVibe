"""mDNS advertisement via Avahi + IP detection (LAN / Tailscale)."""
from __future__ import annotations

import socket
import subprocess

SERVICE_TYPE = "_quevibe._tcp"


def hostname() -> str:
    return socket.gethostname()


def lan_ip() -> str:
    """IPv4 address used for regular LAN communication."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))  # never actually connects, just resolves the local IP
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def tailscale_ip() -> str:
    """Tailscale IPv4 (100.x.y.z), or empty string when not running/logged in."""
    try:
        out = subprocess.run(
            ["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip().split()[0]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


class Announcer:
    """Publishes `_quevibe._tcp` via avahi-publish while running."""

    def __init__(self, port: int):
        self.port = port
        self._proc: subprocess.Popen | None = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, name: str, monitors: int, tailscale: bool = True) -> dict:
        self.stop()
        txt = [f"name={name}", f"monitors={monitors}", f"lan_ip={lan_ip()}"]
        ts = tailscale_ip() if tailscale else ""
        if ts:
            txt.append(f"ts_ip={ts}")
        cmd = ["avahi-publish", "-s", name, SERVICE_TYPE, str(self.port), *txt]
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        return {"lan_ip": txt[2].split("=", 1)[1], "ts_ip": ts}

    def stop(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
