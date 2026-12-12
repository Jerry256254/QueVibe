"""QueVibe desktop settings — stored in ~/.config/quevibe/settings.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("QUEVIBE_CONFIG", Path.home() / ".config" / "quevibe"))
CONFIG_FILE = CONFIG_DIR / "settings.json"

RESOLUTIONS = ["1280x720", "1920x1080", "2560x1440"]


@dataclass
class Settings:
    enabled: bool = False            # sharing on/off
    monitors: int = 1                # how many physical monitors to share (= windows on the Quest)
    resolution: str = "1920x1080"    # target stream resolution
    fps: int = 30
    bitrate_mbps: int = 12
    tailscale: bool = True           # also publish the Tailscale IP
    port: int = 8765
    name: str = ""                   # empty = hostname

    @property
    def width(self) -> int:
        return int(self.resolution.split("x")[0])

    @property
    def height(self) -> int:
        return int(self.resolution.split("x")[1])


def load() -> Settings:
    try:
        data = json.loads(CONFIG_FILE.read_text())
        return Settings(**{k: v for k, v in data.items() if k in Settings.__dataclass_fields__})
    except (OSError, json.JSONDecodeError, TypeError):
        return Settings()


def save(s: Settings) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(asdict(s), indent=2, ensure_ascii=False))
