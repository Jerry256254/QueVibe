"""WebRTC server + WebSocket signaling (aiohttp + aiortc).

The Quest connects to ws://<ip>:<port>/ws, sends `connect`, and the server
sends an SDP offer with one video track per shared monitor.
"""
from __future__ import annotations

import asyncio
import json
import logging

from aiohttp import WSMsgType, web
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.sdp import candidate_from_sdp

log = logging.getLogger("quevibe.server")


class ClientSession:
    def __init__(self, ws: web.WebSocketResponse):
        self.ws = ws
        self.name = "quest"
        self.pc: RTCPeerConnection | None = None


class QueVibeServer:
    def __init__(self, settings, capture, name_provider, loop: asyncio.AbstractEventLoop):
        self.settings = settings
        self.capture = capture
        self.name_provider = name_provider  # callable -> str
        self.loop = loop
        self.clients: set[ClientSession] = set()
        self.runner: web.AppRunner | None = None

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/", self.http_index)
        app.router.add_get("/streams", self.http_streams)
        app.router.add_get("/ws", self.ws_handler)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "0.0.0.0", self.settings.port)
        await site.start()
        log.info("listening on 0.0.0.0:%s", self.settings.port)

    async def stop(self) -> None:
        for client in list(self.clients):
            await self._drop_client(client)
        if self.runner:
            await self.runner.cleanup()

    # ---------- HTTP ----------

    async def http_index(self, request: web.Request) -> web.Response:
        return web.json_response({
            "service": "quevibe",
            "name": self.name_provider(),
            "streams": self.capture.stream_info(),
        })

    async def http_streams(self, request: web.Request) -> web.Response:
        return web.json_response(self.capture.stream_info())

    # ---------- WebSocket ----------

    async def ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        client = ClientSession(ws)
        self.clients.add(client)
        log.info("client connected (%s total)", len(self.clients))
        try:
            await self._send(ws, {
                "type": "welcome",
                "name": self.name_provider(),
                "streams": self.capture.stream_info(),
            })
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    await self._handle(client, data)
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            await self._drop_client(client)
            self.clients.discard(client)
            log.info("client disconnected (%s remaining)", len(self.clients))
        return ws

    async def _handle(self, client: ClientSession, data: dict) -> None:
        t = data.get("type")
        if t == "hello":
            client.name = str(data.get("name", "quest"))[:32]
            await self._send(client.ws, {
                "type": "streams",
                "streams": self.capture.stream_info(),
            })
        elif t == "ping":
            await self._send(client.ws, {"type": "pong"})
        elif t == "connect":
            await self._start_streaming(client)
        elif t == "answer" and client.pc is not None:
            await client.pc.setRemoteDescription(
                RTCSessionDescription(sdp=data["sdp"], type="answer")
            )
        elif t == "ice" and client.pc is not None:
            c = data.get("candidate")
            if c and c.get("candidate"):
                cand = candidate_from_sdp(c["candidate"])
                cand.sdpMid = c.get("sdpMid")
                cand.sdpMLineIndex = c.get("sdpMLineIndex", 0)
                await client.pc.addIceCandidate(cand)
        elif t == "disconnect":
            await self._drop_client(client)

    async def _start_streaming(self, client: ClientSession) -> None:
        await self._close_pc(client)
        pc = RTCPeerConnection()
        client.pc = pc

        for info in self.capture.stream_info():
            track = self.capture.tracks.get(info["id"])
            if track is not None:
                pc.addTrack(track)

        @pc.on("icecandidate")
        def on_ice(candidate):
            if candidate is None:
                payload = None
            else:
                payload = {
                    "candidate": candidate.to_sdp(),
                    "sdpMid": candidate.sdpMid,
                    "sdpMLineIndex": candidate.sdpMLineIndex,
                }
            asyncio.ensure_future(self._send(client.ws, {"type": "ice", "candidate": payload}))

        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)
        await self._send(client.ws, {"type": "offer", "sdp": pc.localDescription.sdp})
        log.info("offer sent to %s (%s streams)", client.name, len(self.capture.stream_info()))

    async def broadcast_streams(self) -> None:
        """Send the current stream list to all clients (e.g. after a settings change)."""
        msg = {"type": "streams", "streams": self.capture.stream_info()}
        for client in list(self.clients):
            await self._send(client.ws, msg)

    async def _drop_client(self, client: ClientSession) -> None:
        await self._close_pc(client)
        try:
            await client.ws.close()
        except Exception:
            pass

    async def _close_pc(self, client: ClientSession) -> None:
        if client.pc is not None:
            try:
                await client.pc.close()
            except Exception:
                pass
            client.pc = None

    async def _send(self, ws: web.WebSocketResponse, obj: dict) -> None:
        try:
            await ws.send_str(json.dumps(obj))
        except Exception:
            pass
