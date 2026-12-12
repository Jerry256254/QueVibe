"""QueVibe desktop — GTK4/libadwaita app (settings + server lifecycle)."""
from __future__ import annotations

import asyncio
import logging
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import __version__  # noqa: E402
from .capture import CaptureManager  # noqa: E402
from .discovery import Announcer, hostname, lan_ip, tailscale_ip  # noqa: E402
from .server import QueVibeServer  # noqa: E402
from .settings import RESOLUTIONS, Settings, load, save  # noqa: E402

log = logging.getLogger("quevibe")


class Backend:
    """Server thread runs asyncio; the *sharing* state machine runs on the
    main GTK thread (portal D-Bus needs the default main context)."""

    def __init__(self, settings: Settings, on_status=None):
        self.settings = settings
        self.on_status = on_status  # GLib-thread callback(str)
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self.announcer = Announcer(settings.port)
        self.capture: CaptureManager | None = None
        self.server: QueVibeServer | None = None
        # main-thread-only sharing state
        self._desired = False
        self._current = False
        self._busy = False
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.capture = CaptureManager(self.settings, on_change=self._on_capture_change)
        self.server = QueVibeServer(
            self.settings, self.capture, self._name, loop=self.loop
        )
        self.loop.run_until_complete(self.server.start())
        self.loop.run_forever()

    def _name(self) -> str:
        return self.settings.name.strip() or hostname()

    def request(self, on: bool) -> None:
        """Main thread only: set the desired sharing state and schedule apply."""
        self._desired = on
        if not self._busy:
            self._busy = True
            GLib.idle_add(self._apply)

    def _apply(self) -> bool:
        """Runs on the main thread; a nested iteration keeps the UI alive
        while the portal dialog (or token restore) is being confirmed."""
        try:
            while self._desired != self._current:
                if self._desired:
                    self.capture.start()
                    ips = self.announcer.start(
                        self._name(), self.settings.monitors, self.settings.tailscale
                    )
                    self._current = True
                    self._status(
                        f"Sharing on: {ips['lan_ip']}"
                        + (f" / tailscale {ips['ts_ip']}" if ips["ts_ip"] else "")
                    )
                else:
                    self.capture.stop()
                    self.announcer.stop()
                    self._current = False
                    self._status("Sharing off")
        except Exception as e:
            log.exception("sharing state change failed")
            self._status(f"Error: {e}")
        finally:
            self._busy = False
        return GLib.SOURCE_REMOVE

    def _on_capture_change(self) -> None:
        if self.server is not None:
            asyncio.run_coroutine_threadsafe(self.server.broadcast_streams(), self.loop)

    def _status(self, text: str) -> None:
        if self.on_status:
            GLib.idle_add(self.on_status, text)


class QueVibeWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, settings: Settings, backend: Backend):
        super().__init__(application=app, title="QueVibe")
        self.settings = settings
        self.backend = backend
        self.set_default_size(560, 680)
        self._syncing = False

        self.backend.on_status = self._on_status

        header = Adw.HeaderBar()
        self.share_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.share_switch.set_active(settings.enabled)
        self.share_switch.connect("notify::active", self._on_share_toggled)
        header.pack_start(self.share_switch)
        self.title = Adw.WindowTitle(title="QueVibe", subtitle="not sharing")
        header.set_title_widget(self.title)

        toolbar_view = Adw.ToolbarView()
        toolbar_view.add_top_bar(header)

        page = Adw.PreferencesPage()

        # --- Sharing group ---
        g_share = Adw.PreferencesGroup(title="Sharing")
        self.status_row = Adw.ActionRow(title="Status", subtitle="not sharing")
        g_share.add(self.status_row)
        self.clients_row = Adw.ActionRow(title="Connected clients", subtitle="0")
        g_share.add(self.clients_row)
        page.add(g_share)

        # --- Monitors / quality group ---
        g_video = Adw.PreferencesGroup(title="Monitors and quality")
        self.spin_monitors = Adw.SpinRow.new_with_range(1, 8, 1)
        self.spin_monitors.set_title("Number of monitors (windows on Quest)")
        self.spin_monitors.set_value(settings.monitors)
        self.spin_monitors.connect("notify::value", self._on_video_changed)
        g_video.add(self.spin_monitors)

        self.combo_res = Adw.ComboRow(title="Stream resolution")
        res_model = Gtk.StringList.new(RESOLUTIONS)
        self.combo_res.set_model(res_model)
        if settings.resolution in RESOLUTIONS:
            self.combo_res.set_selected(RESOLUTIONS.index(settings.resolution))
        self.combo_res.connect("notify::selected", self._on_video_changed)
        g_video.add(self.combo_res)

        self.spin_fps = Adw.SpinRow.new_with_range(10, 60, 5)
        self.spin_fps.set_title("FPS")
        self.spin_fps.set_value(settings.fps)
        self.spin_fps.connect("notify::value", self._on_video_changed)
        g_video.add(self.spin_fps)

        self.spin_bitrate = Adw.SpinRow.new_with_range(2, 60, 1)
        self.spin_bitrate.set_title("Bitrate (Mb/s)")
        self.spin_bitrate.set_value(settings.bitrate_mbps)
        g_video.add(self.spin_bitrate)
        page.add(g_video)

        # --- Network group ---
        g_net = Adw.PreferencesGroup(title="Network")
        self.switch_ts = Adw.SwitchRow(title="Publish via Tailscale", active=settings.tailscale)
        self.switch_ts.connect("notify::active", self._on_net_changed)
        g_net.add(self.switch_ts)

        self.spin_port = Adw.SpinRow.new_with_range(1024, 65535, 1)
        self.spin_port.set_title("Port (signaling WebSocket)")
        self.spin_port.set_value(settings.port)
        g_net.add(self.spin_port)

        ip = lan_ip()
        ts = tailscale_ip()
        row_ip = Adw.ActionRow(
            title="This computer",
            subtitle=f"LAN {ip}" + (f"  •  Tailscale {ts}" if ts else "  •  Tailscale unavailable"),
        )
        g_net.add(row_ip)
        page.add(g_net)

        # --- About group ---
        g_about = Adw.PreferencesGroup()
        row_about = Adw.ActionRow(
            title="QueVibe", subtitle=f"version {__version__} — stream GNOME to Meta Quest"
        )
        g_about.add(row_about)
        page.add(g_about)

        scrolled = Gtk.ScrolledWindow(child=page, vexpand=True)
        toolbar_view.set_content(scrolled)
        self.set_content(toolbar_view)

        self._refresh_clients()

    # ---------- handlers ----------

    def _on_share_toggled(self, switch, _param) -> None:
        if self._syncing:
            return
        active = switch.get_active()
        self.settings.enabled = active
        save(self.settings)
        self.title.set_subtitle("starting…" if active else "stopping…")
        self.backend.request(active)

    def _on_video_changed(self, *_args) -> None:
        self.settings.monitors = int(self.spin_monitors.get_value())
        sel = self.combo_res.get_selected()
        if 0 <= sel < len(RESOLUTIONS):
            self.settings.resolution = RESOLUTIONS[sel]
        self.settings.fps = int(self.spin_fps.get_value())
        save(self.settings)
        # live change: restart capture, clients get the new stream list
        if self.settings.enabled:
            self.backend.request(True)

    def _on_net_changed(self, *_args) -> None:
        self.settings.tailscale = self.switch_ts.get_active()
        save(self.settings)
        if self.settings.enabled:
            self.backend.request(True)

    def _on_status(self, text: str) -> bool:
        if text.startswith("Error:"):
            # surface the error and revert the switch without re-triggering
            self.status_row.set_subtitle(text)
            self.title.set_subtitle("not sharing")
            self._syncing = True
            self.share_switch.set_active(False)
            self._syncing = False
            self.settings.enabled = False
            save(self.settings)
            return GLib.SOURCE_REMOVE
        self.status_row.set_subtitle(text)
        self.title.set_subtitle("sharing" if text.startswith("Sharing on") else "not sharing")
        return GLib.SOURCE_REMOVE

    def _refresh_clients(self) -> None:
        if self.backend.server is not None:
            n = len(self.backend.server.clients)
            self.clients_row.set_subtitle(str(n))


class QueVibeApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="com.quevibe.Desktop",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.settings = load()
        self.backend = Backend(self.settings)

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            win = QueVibeWindow(self, self.settings, self.backend)
        win.present()
        # auto-start after the window is up — the portal needs a fully
        # activated app for the share dialog / token restore to work
        if self.settings.enabled:
            GLib.idle_add(self.backend.request, True)

    def do_shutdown(self) -> None:
        if self.backend.capture is not None:
            try:
                self.backend.capture.stop()
            except Exception:
                pass
        self.backend.announcer.stop()
        Adw.Application.do_shutdown(self)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    app = QueVibeApp()
    return app.run(None)
