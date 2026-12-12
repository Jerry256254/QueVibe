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
- `quest/` — Unity project for Quest (OpenXR + Unity WebRTC) — needs Unity license secrets for CI
- `quest-android/` — native Android Quest client (Kotlin/WebRTC) — builds in CI with no license
- `rpm/` — RPM spec for the desktop app
- `docs/` — protocol
- `dist/` — built artifacts (RPM + APK)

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

Two clients, pick one:

- **Native Android app** (`quest-android/`) — installs as a 2D windowed app,
  APK built by CI with **no Unity license**: download `QueVibe-Quest-0.2.1.apk`
  from [releases](https://github.com/Jerry256254/QueVibe/releases) and sideload
  (`adb install` or SideQuest). See [quest-android/README.md](quest-android/README.md).
- **Unity VR app** (`quest/`) — floating multi-window panels in 3D space; built
  by the `Build Quest APK` workflow once the repository secrets
  `UNITY_LICENSE`, `UNITY_EMAIL`, `UNITY_PASSWORD` are set
  (see [quest/README.md](quest/README.md)).

## Rebuilding the RPM

```bash
./rpm/build.sh
```

The build script vendors the Python stack (aiortc, av/PyAV with bundled
ffmpeg+x264, cryptography, …) into the package, so the RPM's runtime
dependencies are only packages from **official Fedora repositories** and
`sudo dnf install ./quevibe-desktop-*.rpm` pulls everything automatically.

## Notes

- Discovery requires Avahi (`avahi-daemon`) and the Quest seeing the same network
  (or Tailscale with `--accept-dns`).
- WebRTC runs without STUN (host candidates) — fine for LAN/Tailscale.
- **Releases:** every tag `v*` ships the RPM *and* the APK automatically
  (see [docs/RELEASE.md](docs/RELEASE.md) and `.github/workflows/release.yml`).
