"""Screen capture via xdg-desktop-portal (ScreenCast) + PipeWire/GStreamer.

Each selected monitor runs as its own GStreamer pipeline (pipewiresrc -> I420
appsink) and as its own aiortc VideoStreamTrack — on the Quest that becomes
one window.
"""
from __future__ import annotations

import asyncio
import threading
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

import av  # noqa: E402
from aiortc import VideoStreamTrack  # noqa: E402

PORTAL_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENSHOT_IFACE = "org.freedesktop.portal.ScreenCast"

RESTORE_TOKEN_FILE = Path.home() / ".config" / "quevibe" / "restore_token"


def _load_restore_token() -> str:
    try:
        return RESTORE_TOKEN_FILE.read_text().strip()
    except OSError:
        return ""


def _save_restore_token(token: str) -> None:
    try:
        RESTORE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        RESTORE_TOKEN_FILE.write_text(token)
    except OSError:
        pass


class PortalSession:
    """One ScreenCast session: source selection + PipeWire remote fd.

    Uses the *shared* session-bus connection and the default main context —
    so it must be driven from the main GTK thread: the waiting loop iterates
    the default context (a nested loop), which keeps the UI alive and
    dispatches the portal responses deterministically.
    """

    def __init__(self) -> None:
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.ctx = GLib.MainContext.default()
        self._pending: dict[str, dict] = {}
        self.bus.signal_subscribe(
            PORTAL_NAME,
            "org.freedesktop.portal.Request",
            "Response",
            None,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_response,
        )
        self.proxy = Gio.DBusProxy.new_sync(
            self.bus,
            Gio.DBusProxyFlags.NONE,
            None,
            PORTAL_NAME,
            PORTAL_PATH,
            SCREENSHOT_IFACE,
            None,
        )
        self.session_handle: str | None = None
        self.pipewire_fd: int | None = None

    def close(self) -> None:
        """Close the portal session (Session.Close) — frees the restore state."""
        if not self.session_handle:
            return
        try:
            self.bus.call_sync(
                PORTAL_NAME,
                self.session_handle,
                "org.freedesktop.portal.Session",
                "Close",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
        except Exception:
            pass

    def _on_response(self, conn, sender, path, iface, sig, params) -> None:
        code, results = params.unpack()
        waiter = self._pending.get(path)
        if waiter is not None:
            waiter["code"] = code
            waiter["results"] = results
            waiter["event"].set()

    def _call(self, method: str, params, timeout: float = 20.0) -> dict:
        req = self.proxy.call_sync(
            method, params, Gio.DBusCallFlags.NONE, -1, None
        ).unpack()[0]
        ev = threading.Event()
        self._pending[req] = {"event": ev}
        deadline = time.monotonic() + timeout
        while not ev.wait(0.05):
            if time.monotonic() > deadline:
                self._pending.pop(req, None)
                raise RuntimeError(
                    f"portal {method} timed out after {timeout:.0f}s"
                )
            self.ctx.iteration(True)
        return self._pending.pop(req)

    def create(self) -> None:
        tok = f"quevibe_{GLib.random_int()}"
        r = self._call(
            "CreateSession",
            GLib.Variant(
                "(a{sv})",
                ({"handle_token": GLib.Variant("s", tok),
                  "session_handle_token": GLib.Variant("s", tok)},),
            ),
        )
        if r["code"] != 0:
            raise RuntimeError(f"CreateSession failed: code {r['code']}")
        self.session_handle = r["results"]["session_handle"]

    def select_and_start(self, cursor_mode: int = 2) -> list:
        """Select all monitors and start streaming. Returns [(node_id, props)]."""
        opts = {
            "types": GLib.Variant("u", 1),           # 1 = monitor
            "multiple": GLib.Variant("b", True),
            "cursor_mode": GLib.Variant("u", cursor_mode),  # 2 = embedded
            "persist_mode": GLib.Variant("u", 2),
        }
        token = _load_restore_token()
        if token:
            opts["restore_token"] = GLib.Variant("s", token)
        self._call(
            "SelectSources",
            GLib.Variant("(oa{sv})", (self.session_handle, opts)),
        )
        # Start(session_handle, parent_window, options); "" = no parent window.
        # Long timeout: the user needs time to confirm the GNOME dialog.
        r = self._call(
            "Start",
            GLib.Variant("(osa{sv})", (self.session_handle, "", {})),
            timeout=180,
        )
        code = r["code"]
        if code != 0:
            reasons = {1: "cancelled by user", 2: "session closed"}
            raise RuntimeError(
                f"ScreenCast Start failed: {reasons.get(code, f'code {code}')}"
            )
        streams = r["results"]["streams"]
        if not streams:
            raise RuntimeError("no monitors selected")
        new_token = r["results"].get("restore_token")
        if new_token:
            _save_restore_token(new_token)
        return streams

    def open_pipewire_remote(self) -> int:
        res, fd_list = self.bus.call_with_unix_fd_list_sync(
            PORTAL_NAME,
            PORTAL_PATH,
            SCREENSHOT_IFACE,
            "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (self.session_handle, {})),
            GLib.VariantType("(h)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )
        self.pipewire_fd = fd_list.get(res.unpack()[0])
        return self.pipewire_fd


class MonitorCapture:
    """GStreamer pipeline for one monitor -> I420 frames from appsink."""

    def __init__(self, node_id: str, label: str, fd: int | None,
                 width: int, height: int, fps: int):
        self.node_id = str(node_id)
        self.label = label
        self.width = width
        self.height = height
        self.fps = fps

        pipe = Gst.Pipeline.new(f"quevibe-{label}")
        src = Gst.ElementFactory.make("pipewiresrc", "src")
        if src is None:
            raise RuntimeError("pipewiresrc not available (gstreamer1-plugins-good?)")
        # The portal returns its own fd; if pipewiresrc supports it, use it.
        # The target node id (path) must be set either way.
        if fd is not None:
            try:
                src.set_property("fd", fd)
            except Exception:
                pass
        src.set_property("path", self.node_id)

        conv = Gst.ElementFactory.make("videoconvert", "conv")
        scale = Gst.ElementFactory.make("videoscale", "scale")
        caps = Gst.ElementFactory.make("capsfilter", "caps")
        caps.set_property(
            "caps",
            Gst.Caps.from_string(
                f"video/x-raw,format=I420,width={width},height={height}"
            ),
        )
        sink = Gst.ElementFactory.make("appsink", "sink")
        sink.set_property("max-buffers", 2)
        sink.set_property("drop", True)
        sink.set_property("sync", False)

        for el in (src, conv, scale, caps, sink):
            pipe.add(el)
        chain = (src, conv, scale, caps, sink)
        for a, b in zip(chain, chain[1:]):
            if not a.link(b):
                raise RuntimeError(f"failed to link {a.name} -> {b.name}")

        self.pipeline = pipe
        self.sink = sink
        pipe.set_state(Gst.State.PLAYING)

    def pull_frame(self) -> np.ndarray | None:
        """Return one I420 frame as ndarray (h*3/2, w), or None (non-blocking)."""
        sample = self.sink.emit("try-pull-sample", 50 * Gst.MSECOND)
        if sample is None:
            return None
        buf = sample.get_buffer()
        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if not ok:
            return None
        try:
            arr = np.frombuffer(mapinfo.data, dtype=np.uint8)
            expected = self.width * self.height * 3 // 2
            if arr.size < expected:
                return None
            return arr[:expected].reshape(self.height * 3 // 2, self.width).copy()
        finally:
            buf.unmap(mapinfo)

    def stop(self) -> None:
        self.pipeline.set_state(Gst.State.NULL)

    def pop_error(self) -> str | None:
        """Return the last GStreamer error/warning from the bus, if any."""
        bus = self.pipeline.get_bus()
        msg = bus.pop_filtered(
            Gst.MessageType.ERROR | Gst.MessageType.WARNING
        )
        if msg is None:
            return None
        try:
            if msg.type == Gst.MessageType.WARNING:
                e, dbg = msg.parse_warning()
                return f"WARNING: {e.message} | {dbg}"
            e, dbg = msg.parse_error()
            return f"ERROR: {e.message} | {dbg}"
        except Exception:
            return str(msg.type)


class CaptureTrack(VideoStreamTrack):
    """aiortc video track fed with frames from MonitorCapture."""

    def __init__(self, capture: MonitorCapture):
        super().__init__()
        self.capture = capture
        self._pts = 0

    async def recv(self) -> av.VideoFrame:
        arr = None
        while arr is None:
            arr = self.capture.pull_frame()
            if arr is None:
                await asyncio.sleep(1.0 / max(1, self.capture.fps))
        frame = av.VideoFrame.from_ndarray(arr, format="yuv420p")
        frame.pts = self._pts
        frame.time_base = Fraction(1, max(1, self.capture.fps))
        self._pts += 1
        return frame


class CaptureManager:
    """Manages the portal session and all running monitor captures.

    start()/stop() must be called from the main GTK thread (portal D-Bus);
    stream_info() is safe from any thread.
    """

    def __init__(self, settings, on_change=None):
        Gst.init(None)
        self.settings = settings
        self.on_change = on_change
        self.session: PortalSession | None = None
        self.captures: list[MonitorCapture] = []
        self.tracks: dict[str, CaptureTrack] = {}
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            self._stop_locked()
            session = PortalSession()
            session.create()
            streams = session.select_and_start()
            fd = session.open_pipewire_remote()
            streams = streams[: max(1, self.settings.monitors)]
            for node_id, props in streams:
                label = f"monitor-{node_id}"
                cap = MonitorCapture(
                    node_id, label, fd,
                    self.settings.width, self.settings.height, self.settings.fps,
                )
                self.captures.append(cap)
                self.tracks[label] = CaptureTrack(cap)
            self.session = session
        if self.on_change:
            self.on_change()

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()
        if self.on_change:
            self.on_change()

    def _stop_locked(self) -> None:
        for cap in self.captures:
            try:
                cap.stop()
            except Exception:
                pass
        self.captures = []
        self.tracks = {}
        if self.session is not None:
            self.session.close()
        self.session = None

    def stream_info(self) -> list[dict]:
        with self._lock:
            return [
                {"id": c.label, "label": c.label, "width": c.width, "height": c.height}
                for c in self.captures
            ]
