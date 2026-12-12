# QueVibe — Quest client (Unity)

VR app for Meta Quest: automatically finds PCs on the network (mDNS
`_quevibe._tcp`), connects via WebRTC, and shows each PC monitor as a
**floating window** (panel) that can be grabbed and dragged — not fullscreen.

## How it works

1. `DiscoveryService` — browses `_quevibe._tcp` via Android `NsdManager` and
   reads `name`, `lan_ip`, `ts_ip` (Tailscale), `monitors`, `port` from TXT records.
   Remotely the Tailscale IP is used, locally the LAN IP.
2. `SignalingClient` — WebSocket `ws://<ip>:<port>/ws`, JSON protocol see
   [../docs/protocol.md](../docs/protocol.md).
3. `QueVibeSession` — Unity WebRTC (`com.unity.webrtc`), a recvonly transceiver per
   stream, receiving H.264 video.
4. `PanelWindow` — each window is a quad with a `RenderTexture` fed from
   `VideoStreamTrack.Texture`, a title with the monitor name, drag via XR
   Interaction Toolkit.
5. `PcListController` — UI list of discovered PCs, tap to connect.

## Build locally

1. Install **Unity 6000.0.x** (Unity 6) with the **Android Build Support** module.
2. Open this directory (`quest/`) as a project.
3. Let it install the packages from `Packages/manifest.json`
   (Meta XR SDK, OpenXR, Unity WebRTC, NativeWebSocket via OpenUPM).
4. **Project Settings → XR Plug-in Management → OpenXR** — check Meta Quest,
   enable "Meta Quest Support" feature group.
5. **Player Settings → Android**: Minimum API 29, Target 32+, IL2CPP, ARM64,
   custom (debug) keystore.
6. Create a scene: GameObject `QueVibe` with `DiscoveryService` +
   `PcListController`, a world-space UI Canvas with a Scroll View for the PC
   list, a button prefab, and an empty prefab with `PanelWindow`.
7. **File → Build Settings → Build and Run** onto the Quest (developer mode).

## Build via CI (APK)

`docs/quest-apk.workflow.yml` builds the APK with game-ci/unity-builder on
GitHub runners — copy it to `.github/workflows/quest-apk.yml` (web UI, or
`gh auth refresh -s workflow` then push). It needs three repository secrets (a free Unity Personal
license works): `UNITY_LICENSE`, `UNITY_EMAIL`, `UNITY_PASSWORD`
(see https://game.ci/docs/github/builder). Then run the workflow manually
(Actions → "Build Quest APK") or push a `v*` tag; the APK lands in the
workflow artifacts and, on tags, in the GitHub release.

## Notes

- No STUN server — the connection runs directly over LAN/Tailscale (host ICE candidates).
- If video doesn't flow, check on the desktop `curl http://<ip>:8765/streams`
  and on the Quest `adb logcat | grep QueVibe`.
