# QueVibe

Stream your PC screens (Fedora + GNOME) to a **Meta Quest** — as **floating windows** (panels), not fullscreen. Works locally over LAN or remotely over **Tailscale**.

## Architecture

```
┌──────────────────────── Fedora (GNOME) ────────────────────────┐
│  QueVibe desktop app (GTK4/libadwaita)                          │
│  ├─ xdg-desktop-portal ScreenCast → PipeWire (monitor capture)   │
│  ├─ GStreamer → H.264                                           │
│  ├─ aiortc WebRTC server + WebSocket signaling (:8765/ws)        │
│  └─ Avahi mDNS `_quevibe._tcp` (LAN IP + Tailscale IP in TXT)   │
└───────────────┬───────────────────────────┬────────────────────┘
                │ LAN                       │ Tailscale (WAN)
┌───────────────▼───────────────┐ ┌─────────▼────────────────────┐
│  Quest: QueVibe app (Unity)     │ │  Quest: QueVibe app          │
│  ├─ NsdManager → list of PCs    │ │  ├─ mDNS over Tailscale DNS │
│  ├─ WebSocket signaling         │ │  ├─ WebRTC receive          │
│  ├─ Unity WebRTC (1 track=1 win)│ │  └─ panels as windows       │
│  └─ OpenXR panels (drag)         │ └──────────────────────────────┘
└─────────────────────────────────┘
```

Protocol details: [docs/protocol.md](docs/protocol.md)

## Layout

- `desktop/` — Python app for Fedora (GTK4/libadwaita), packaged as RPM
- `quest/` — Unity project for Quest (OpenXR + Unity WebRTC), built as APK via CI
- `rpm/` — RPM spec for the desktop app
- `docs/` — protocol + APK build workflow (`quest-apk.workflow.yml`)
- `dist/` — built artifacts (RPM; APK once CI runs)

## Quick start — desktop (Fedora)

```bash
sudo dnf install quevibe-desktop   # from the RPM in dist/ or a release
# or from source:
sudo dnf install python3-gobject gtk4 libadwaita \
    gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad \
    gstreamer1-plugins-ugly pipewire avahi avahi-tools tailscale
pip install -r desktop/requirements.txt
cd desktop && python3 -m quevibe
```

In the app set the number of monitors (that many windows appear on the Quest),
resolution, FPS, bitrate, enable Tailscale, then flip **Share screen**.
The first start shows the GNOME portal dialog — approve it.

## Quest

Open `quest/` in Unity 6 (see [quest/README.md](quest/README.md)), or download the
APK built by GitHub Actions ([.github/workflows/quest-apk.yml](.github/workflows/quest-apk.yml))
from the repository's Actions artifacts / releases. The workflow needs the
repository secrets `UNITY_LICENSE`, `UNITY_EMAIL`, `UNITY_PASSWORD`
(free Unity Personal license, see [quest/README.md](quest/README.md)).

## Rebuilding the RPM

```bash
mkdir -p ~/rpmbuild/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
tar --transform 's,^desktop,quevibe-desktop-0.1.0,' \
    -czf ~/rpmbuild/SOURCES/quevibe-desktop-0.1.0.tar.gz desktop
cp rpm/quevibe-desktop.spec ~/rpmbuild/SPECS/
rpmbuild -ba ~/rpmbuild/SPECS/quevibe-desktop.spec
```

## Notes

- Discovery requires Avahi (`avahi-daemon`) and the Quest seeing the same network
  (or Tailscale with `--accept-dns`).
- WebRTC runs without STUN (host candidates) — fine for LAN/Tailscale.
