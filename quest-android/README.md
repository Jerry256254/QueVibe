# QueVibe — Quest client (native Android, no Unity license)

Kotlin app that installs on Meta Quest as a **2D windowed app** (Horizon OS
shows 2D apps in a resizable window — not fullscreen). It discovers PCs via
mDNS, connects over WebSocket and renders the shared monitors as WebRTC
video, with buttons to switch between monitors.

- mDNS discovery: `NsdManager`, `_quevibe._tcp` (LAN IP or Tailscale IP from TXT)
- Signaling: OkHttp WebSocket, JSON protocol — [../docs/protocol.md](../docs/protocol.md)
- Media: WebRTC (prebuilt `io.github.webrtc-sdk:android`), recvonly, no STUN
  (works over LAN / Tailscale)

## Install on Quest

Download `QueVibe-Quest-0.2.0.apk` from
[releases](https://github.com/Jerry256254/QueVibe/releases) (built by the
`Build Quest APK (Gradle)` workflow), then sideload it:

```bash
adb install QueVibe-Quest-0.2.0.apk   # Quest in developer mode, USB/WiFi adb
```

Or via [SideQuest](https://sidequestvr.com). The app appears as "QueVibe".

## Build

```bash
gradle :app:assembleDebug   # or let GitHub Actions build it (workflow file:
                            # .github/workflows/quest-apk-gradle.yml)
```

Needs JDK 17 + Android SDK (platform 34). The GitHub Actions runner has both
preinstalled, so CI needs no secrets.

## Notes

- The richer VR client (Unity, floating multi-window panels in 3D space) lives
  in [../quest/](../quest/) and builds via the `Build Quest APK` workflow once
  Unity license secrets are configured.
