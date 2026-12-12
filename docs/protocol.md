# QueVibe protocol (v1)

Communication between the desktop app (Fedora/GNOME) and the Quest client.

## 1. Service discovery — mDNS (Avahi / Bonjour)

When sharing starts, the desktop publishes a service via `avahi-publish`:

- Type: `_quevibe._tcp`
- Port: configurable (default `8765`)
- TXT records:
  - `name=<PC name>` (hostname, overridable in settings)
  - `monitors=<number of shared monitors>`
  - `lan_ip=<LAN IPv4>`
  - `ts_ip=<Tailscale IPv4>` (only when Tailscale is enabled and logged in)

The Quest client browses `_quevibe._tcp` via NsdManager (Android) and reads the
IPs from the TXT records. The LAN IP is used on the same network, `ts_ip`
(100.x.y.z) over Tailscale.

## 2. Signaling — WebSocket

Endpoint: `ws://<ip>:<port>/ws` (JSON messages, UTF-8)

### Client → server

| type | description |
|---|---|
| `hello` | `{type, name}` — client name (e.g. "Quest Pro"); server replies `streams` |
| `connect` | asks for a WebRTC offer with all streams |
| `answer` | `{type, sdp}` — SDP answer from the client |
| `ice` | `{type, candidate: {candidate, sdpMid, sdpMLineIndex}}` — ICE trickle |
| `disconnect` | ends the stream |

### Server → client

| type | description |
|---|---|
| `welcome` | `{type, name, streams: [{id,label,width,height}]}` |
| `streams` | `{type, streams: [...]}` — current stream list (sent on change) |
| `offer` | `{type, sdp}` — SDP offer, one video track per monitor |
| `ice` | `{type, candidate}` — ICE trickle from the server |
| `pong` | reply to `ping` |

### Sequence

```
Quest                          Desktop
  | --- WebSocket connect ---> |
  | <--- welcome -------------- |
  | --- hello -----------------> |
  | <--- streams -------------- |
  | --- connect ---------------> |
  | <--- offer (SDP, N video m-lines) |
  | --- answer ----------------> |
  | <---> ICE trickle <--------> |
  | ===== RTP video (H.264), 1 track = 1 monitor =====> |
```

## 3. Media — WebRTC

- 1 RTCPeerConnection per client; each monitor is its own `MediaStreamTrack`
  (recvonly on the client side).
- No STUN — works over LAN and Tailscale (host candidates; Tailscale has direct paths).
- Desktop encodes H.264 (GStreamer x264enc, bitrate from settings).
- On the Quest each track is rendered into its own floating panel (window), not fullscreen.

## 4. HTTP endpoints (debug)

- `GET /` — `{service, name, streams}`
- `GET /streams` — stream list
