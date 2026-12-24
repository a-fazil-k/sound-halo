"""Frameless, click-through 60 FPS vibrant neon aurora & audio spectrum HUD."""

from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
import time
from typing import List, Tuple

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QLinearGradient,
    QRadialGradient,
    QRegion,
)
from PyQt6.QtWidgets import QWidget

logger = logging.getLogger(__name__)


class _XClientMessageData(ctypes.Union):
    _fields_ = [("l", ctypes.c_long * 5)]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", _XClientMessageData),
    ]


class _X11PointerReader:
    """Lightweight persistent X11 pointer reader for smart cursor-dodge on GNOME Wayland/XWayland."""

    def __init__(self) -> None:
        self._libx11 = None
        self._dpy = None
        self._root = 0
        self._failed = False

    def _ensure_open(self) -> bool:
        if self._failed or not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
            return False
        if self._dpy is not None:
            return True
        try:
            lib = ctypes.cdll.LoadLibrary("libX11.so.6")
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            lib.XDefaultRootWindow.restype = ctypes.c_ulong
            lib.XQueryPointer.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_uint),
            ]
            lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            dpy = lib.XOpenDisplay(None)
            if not dpy:
                self._failed = True
                return False
            self._libx11 = lib
            self._dpy = dpy
            self._root = lib.XDefaultRootWindow(dpy)
            return True
        except Exception as exc:
            logger.debug("X11PointerReader unavailable: %s", exc)
            self._failed = True
            return False

    def get_pos(self) -> Tuple[int, int] | None:
        if not self._ensure_open():
            return None
        rr, cr = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        ok = self._libx11.XQueryPointer(
            self._dpy,
            self._root,
            ctypes.byref(rr),
            ctypes.byref(cr),
            ctypes.byref(rx),
            ctypes.byref(ry),
            ctypes.byref(wx),
            ctypes.byref(wy),
            ctypes.byref(mask),
        )
        return (rx.value, ry.value) if ok else None

    def close(self) -> None:
        if self._dpy is not None and self._libx11 is not None:
            try:
                self._libx11.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None


def apply_x11_ghost_overlay(win_id: int, enable_input_shape: bool = True) -> bool:
    """Configure X11/XWayland EWMH always-on-top + sticky (+ optional XFixes empty ShapeInput)."""
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
        return False
    try:
        libx11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        libxfixes = ctypes.cdll.LoadLibrary("libXfixes.so.3")

        libx11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libx11.XOpenDisplay.restype = ctypes.c_void_p
        libx11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        libx11.XDefaultRootWindow.restype = ctypes.c_ulong
        libx11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        libx11.XInternAtom.restype = ctypes.c_ulong
        libx11.XSendEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_long,
            ctypes.c_void_p,
        ]
        libx11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libx11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        libxfixes.XFixesCreateRegion.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        libxfixes.XFixesCreateRegion.restype = ctypes.c_ulong
        libxfixes.XFixesSetWindowShapeRegion.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        libxfixes.XFixesDestroyRegion.argtypes = [ctypes.c_void_p, ctypes.c_ulong]

        dpy = libx11.XOpenDisplay(None)
        if not dpy:
            return False
        try:
            root = libx11.XDefaultRootWindow(dpy)
            wid = ctypes.c_ulong(win_id)

            # 1. Set empty ShapeInput region via XFixes on pure X11
            if enable_input_shape:
                shape_input = 2
                empty_region = libxfixes.XFixesCreateRegion(dpy, None, 0)
                libxfixes.XFixesSetWindowShapeRegion(dpy, wid, shape_input, 0, 0, empty_region)
                libxfixes.XFixesDestroyRegion(dpy, empty_region)

            # 2. Request EWMH ABOVE + STICKY + SKIP_TASKBAR + SKIP_PAGER from Mutter
            wm_state = libx11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
            atom_above = libx11.XInternAtom(dpy, b"_NET_WM_STATE_ABOVE", 0)
            atom_sticky = libx11.XInternAtom(dpy, b"_NET_WM_STATE_STICKY", 0)
            atom_skip_tb = libx11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_TASKBAR", 0)
            atom_skip_pg = libx11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_PAGER", 0)

            event_mask = (1 << 19) | (1 << 20)  # SubstructureNotifyMask | SubstructureRedirectMask
            for a1, a2 in ((atom_above, atom_sticky), (atom_skip_tb, atom_skip_pg)):
                ev = _XClientMessageEvent()
                ev.type = 33  # ClientMessage
                ev.window = win_id
                ev.message_type = wm_state
                ev.format = 32
                ev.data.l[0] = 1  # _NET_WM_STATE_ADD
                ev.data.l[1] = a1
                ev.data.l[2] = a2
                ev.data.l[3] = 2  # source indication: pager/utility
                ev.data.l[4] = 0
                libx11.XSendEvent(dpy, root, 0, event_mask, ctypes.byref(ev))

            libx11.XSync(dpy, 0)
            return True
        finally:
            libx11.XCloseDisplay(dpy)
    except Exception as exc:
        logger.debug("X11 ghost overlay setup skipped: %s", exc)
        return False


DEFAULT_NEON_PALETTE = [
    "#FF2E93",  # Hot Neon Magenta
    "#FF9F1C",  # Electric Amber
    "#00FF88",  # Neon Mint
    "#00D4FF",  # Cyber Cyan
    "#A855F7",  # Vivid Violet
]


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class _AuroraRightWing(QWidget):
    """Companion right-side XWayland window created when splitting around the mouse cursor."""

    def __init__(self, owner: "SoundHaloOverlay") -> None:
        super().__init__(None)
        self._owner = owner
        self._x_offset: int = 0

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        if not owner.dodge_cursor:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        if owner.dodge_cursor:
            self.setMouseTracking(True)

    def _reapply_state(self) -> None:
        if os.environ.get("QT_QPA_PLATFORM") == "xcb" and self.isVisible():
            apply_x11_ghost_overlay(int(self.winId()), enable_input_shape=not self._owner.dodge_cursor)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if os.environ.get("QT_QPA_PLATFORM") == "xcb":
            apply_x11_ghost_overlay(int(self.winId()), enable_input_shape=not self._owner.dodge_cursor)
            QTimer.singleShot(80, self._reapply_state)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        if self._owner.dodge_cursor and time.monotonic() >= self._owner._ignore_enter_until:
            self._owner._open_physical_split(
                self._x_offset + int(event.position().x()),
                int(event.position().y()),
            )

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        if self._owner.dodge_cursor:
            self._owner._open_physical_split(
                self._x_offset + int(event.position().x()),
                int(event.position().y()),
            )

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        self._owner._paint_wing(self, x_offset=self._x_offset)


class SoundHaloOverlay(QWidget):
    """Click-through translucent 60 FPS neon aurora/wave/bars visualizer along the screen edge."""

    def __init__(
        self,
        num_bands: int = 48,
        style: str = "halo",
        edge: str = "top",
        height: int = 136,
        opacity: float = 0.42,
        colors: List[str] | None = None,
        show_now_playing: bool = True,
        mirror: bool = True,
        dodge_cursor: str | bool = "auto",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.num_bands = num_bands
        self.style_mode = style.strip().lower()
        self.edge = edge.strip().lower()
        self.hud_height = max(84, height)
        self.master_opacity = max(0.12, min(1.0, float(opacity)))
        self.show_now_playing = show_now_playing
        self.mirror = mirror

        if isinstance(dodge_cursor, str) and dodge_cursor.strip().lower() == "auto":
            # Ubuntu 22.04 GNOME Wayland + XWayland ignores ShapeInput click-through,
            # so auto-enable proximity cursor dodge on Wayland while keeping pure X11 solid.
            self.dodge_cursor = os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"
        else:
            self.dodge_cursor = bool(dodge_cursor)

        self._pointer_reader = _X11PointerReader()
        self._portal_x: int | None = None
        self._portal_y: int | None = None
        self._portal_half_width: int = 28
        self._portal_feather_radius: float = 48.0
        self._last_pointer_pos: Tuple[int, int] | None = self._pointer_reader.get_pos()
        self._last_pointer_move_ts: float = 0.0
        self._ignore_enter_until: float = 0.0
        self._screen_x: int = 0
        self._screen_y: int = 0
        self._full_width: int = 1920
        self._left_x_offset: int = 0
        self._right_wing = _AuroraRightWing(self)

        palette_hex = colors if colors and len(colors) >= 2 else DEFAULT_NEON_PALETTE
        self.palette = [QColor(c) for c in palette_hex]

        self._target_bands: List[float] = [0.0] * num_bands
        self._display_bands: List[float] = [0.0] * num_bands
        self._peak_caps: List[float] = [0.0] * num_bands
        self._bass: float = 0.0
        self._smooth_bass: float = 0.0
        self._smooth_mid: float = 0.0
        self._smooth_high: float = 0.0
        self._audio_active: bool = False
        self._visibility_alpha: float = 0.0
        self._phase: float = 0.0
        self._color_shift: float = 0.0

        self._track_title: str = ""
        self._track_artist: str = ""
        self._track_playing: bool = False

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        # On pure X11 (where dodge_cursor is False), enable full XShapeInput passthrough.
        # On GNOME Wayland + XWayland (where dodge_cursor is True), keep hover events active
        # so enterEvent triggers an instant 0ms dodge the moment the pointer touches the HUD.
        if not self.dodge_cursor:
            flags |= Qt.WindowType.WindowTransparentForInput

        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        if not self.dodge_cursor:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        else:
            self.setMouseTracking(True)
        self._sync_geometry()

        # 60 FPS animation loop
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick)
        self._anim_timer.start()

    def _open_physical_split(self, local_x: int, local_y: int | None = None) -> None:
        """Open a compact 56px clickable gap + soft circular visual halo around the mouse cursor."""
        w = self._full_width
        h = self.hud_height
        lx = max(0, min(w, int(local_x)))
        ly = max(0, min(h, int(local_y))) if local_y is not None else (self._portal_y if self._portal_y is not None else h // 2)
        self._last_pointer_move_ts = time.monotonic()
        self._portal_y = ly

        if self._portal_x is not None and abs(lx - self._portal_x) < 4:
            return
        self._portal_x = lx

        left_w = max(0, lx - self._portal_half_width)
        right_x = min(w, lx + self._portal_half_width)
        right_w = max(0, w - right_x)

        if left_w >= 16 and right_w >= 16:
            self._left_x_offset = 0
            self.setGeometry(self._screen_x, self._screen_y, left_w, h)
            if self._visibility_alpha > 0.0 and not self.isVisible():
                self.show()
            self._right_wing._x_offset = right_x
            self._right_wing.setGeometry(self._screen_x + right_x, self._screen_y, right_w, h)
            if self._visibility_alpha > 0.0 and not self._right_wing.isVisible():
                self._right_wing.show()
        elif left_w >= 16:
            self._right_wing.hide()
            self._left_x_offset = 0
            self.setGeometry(self._screen_x, self._screen_y, left_w, h)
            if self._visibility_alpha > 0.0 and not self.isVisible():
                self.show()
        elif right_w >= 16:
            self._right_wing.hide()
            self._left_x_offset = right_x
            self.setGeometry(self._screen_x + right_x, self._screen_y, right_w, h)
            if self._visibility_alpha > 0.0 and not self.isVisible():
                self.show()

        self.update()
        if self._right_wing.isVisible():
            self._right_wing.update()

    def _close_physical_split(self) -> None:
        if self._portal_x is not None:
            self._portal_x = None
            self._portal_y = None
            self._left_x_offset = 0
            # Suppress synthetic EnterNotify emitted by XWayland when expanding back over a stale cursor
            self._ignore_enter_until = time.monotonic() + 0.18
            self._right_wing.hide()
            self.setGeometry(self._screen_x, self._screen_y, self._full_width, self.hud_height)
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        if self.dodge_cursor and time.monotonic() >= self._ignore_enter_until:
            self._open_physical_split(
                self._left_x_offset + int(event.position().x()),
                int(event.position().y()),
            )

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        if self.dodge_cursor:
            self._open_physical_split(
                self._left_x_offset + int(event.position().x()),
                int(event.position().y()),
            )

    def mousePressEvent(self, event) -> None:  # noqa: N802
        super().mousePressEvent(event)
        if self.dodge_cursor:
            self._open_physical_split(
                self._left_x_offset + int(event.position().x()),
                int(event.position().y()),
            )

    def _reapply_ghost_state(self) -> None:
        if os.environ.get("QT_QPA_PLATFORM") == "xcb" and self.isVisible():
            apply_x11_ghost_overlay(int(self.winId()), enable_input_shape=not self.dodge_cursor)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if os.environ.get("QT_QPA_PLATFORM") == "xcb":
            apply_x11_ghost_overlay(int(self.winId()), enable_input_shape=not self.dodge_cursor)
            QTimer.singleShot(80, self._reapply_ghost_state)
            QTimer.singleShot(250, self._reapply_ghost_state)

    def _sync_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self._screen_x = 0
            self._screen_y = 0 if self.edge == "top" else 964
            self._full_width = 1920
        else:
            geo = screen.availableGeometry() if self.edge == "top" else screen.geometry()
            self._screen_x = geo.x()
            self._screen_y = geo.y() if self.edge == "top" else (geo.y() + geo.height() - self.hud_height)
            self._full_width = geo.width()

        if self._portal_x is None:
            self._left_x_offset = 0
            self.setGeometry(self._screen_x, self._screen_y, self._full_width, self.hud_height)

    def _sample_palette(self, t: float, alpha: int = 255) -> QColor:
        """Cyclic smooth color sampling so the neon rainbow drifts seamlessly without seams."""
        n = len(self.palette)
        if n == 1:
            c = QColor(self.palette[0])
            c.setAlpha(alpha)
            return c
        pos = (t + self._color_shift) % 1.0
        scaled = pos * n
        i0 = int(scaled) % n
        i1 = (i0 + 1) % n
        frac = scaled - int(scaled)
        c = _lerp_color(self.palette[i0], self.palette[i1], frac)
        c.setAlpha(max(0, min(255, alpha)))
        return c

    def _make_horizontal_gradient(self, w: float, alpha: int, shift_offset: float = 0.0) -> QLinearGradient:
        grad = QLinearGradient(0.0, 0.0, w, 0.0)
        stops = 8
        for i in range(stops + 1):
            frac = i / stops
            grad.setColorAt(frac, self._sample_palette(frac + shift_offset, alpha=alpha))
        return grad

    @pyqtSlot(list, float, bool)
    def update_spectrum(self, bands: list, bass: float, is_active: bool) -> None:
        if len(bands) == self.num_bands:
            self._target_bands = [float(v) for v in bands]
        self._bass = float(bass)
        self._audio_active = bool(is_active)

    @pyqtSlot(str, str, bool)
    def update_track(self, title: str, artist: str, is_playing: bool) -> None:
        self._track_title = title
        self._track_artist = artist
        self._track_playing = is_playing

    def _update_cursor_portal(self) -> None:
        """Open circular portal while pointer moves in strip; close immediately on exit or stale freeze."""
        if not self.dodge_cursor:
            return

        now = time.monotonic()
        pos = self._pointer_reader.get_pos()
        if pos is None:
            if self._portal_x is not None and (now - self._last_pointer_move_ts) >= 0.45:
                self._close_physical_split()
            return

        moved = pos != self._last_pointer_pos
        if moved:
            self._last_pointer_pos = pos
            self._last_pointer_move_ts = now

        cx, cy = pos
        dpr = max(1.0, float(self.devicePixelRatioF()))
        top_y = self._screen_y * dpr
        bot_y = (self._screen_y + self.hud_height) * dpr
        margin = 12.0 * dpr

        near_strip = (cy <= bot_y + margin) if self.edge == "top" else (cy >= top_y - margin)

        if not near_strip:
            # Cursor clearly left the wave strip -> close portal immediately (0ms delay)
            if self._portal_x is not None:
                self._close_physical_split()
            return

        if moved:
            local_x = int(round((cx / dpr) - self._screen_x))
            local_y = int(round((cy / dpr) - self._screen_y))
            self._open_physical_split(local_x, local_y)
        elif self._portal_x is not None and (now - self._last_pointer_move_ts) >= 0.45:
            # Pointer froze (e.g. user moved into a native Wayland window below) -> close cleanly
            self._close_physical_split()

    def _tick(self) -> None:
        self._update_cursor_portal()

        target_alpha = 1.0 if (self._audio_active or self._track_playing) else 0.0
        alpha_step = 0.09 if target_alpha > self._visibility_alpha else 0.035
        self._visibility_alpha += (target_alpha - self._visibility_alpha) * alpha_step
        if self._visibility_alpha < 0.005 and target_alpha == 0.0:
            self._visibility_alpha = 0.0

        # Advance organic wave & neon color drift faster on punchy beats
        beat_drive = 0.045 + 0.085 * self._smooth_bass
        self._phase += beat_drive
        self._color_shift = (self._color_shift + 0.0018 + 0.0025 * self._smooth_bass) % 1.0

        # Smooth attack/decay per band + falling peak caps
        for i in range(self.num_bands):
            tgt = self._target_bands[i] if self._audio_active else 0.0
            cur = self._display_bands[i]
            rate = 0.56 if tgt > cur else 0.15
            nxt = cur + (tgt - cur) * rate
            self._display_bands[i] = nxt if nxt > 0.002 else 0.0

            if nxt >= self._peak_caps[i]:
                self._peak_caps[i] = nxt
            else:
                self._peak_caps[i] = max(0.0, self._peak_caps[i] - 0.011)

        third = max(1, self.num_bands // 3)
        mid_energy = sum(self._display_bands[third : 2 * third]) / third
        high_energy = sum(self._display_bands[2 * third :]) / max(1, self.num_bands - 2 * third)
        self._smooth_bass += (self._bass - self._smooth_bass) * 0.28
        self._smooth_mid += (mid_energy - self._smooth_mid) * 0.22
        self._smooth_high += (high_energy - self._smooth_high) * 0.22

        if self._visibility_alpha > 0.0:
            if not self.isVisible():
                self._sync_geometry()
                self.show()
                self.raise_()
                if self._portal_x is not None:
                    saved_x = self._portal_x
                    self._portal_x = None
                    self._open_physical_split(saved_x)
            self.update()
            if self._right_wing.isVisible():
                self._right_wing.update()
        else:
            if self.isVisible():
                self.hide()
            if self._right_wing.isVisible():
                self._right_wing.hide()

    def _build_visual_values(self) -> Tuple[List[float], List[float]]:
        """Mirror bass in the center and sweep mids/highs symmetrically toward both edges."""
        if not self.mirror:
            return self._display_bands, self._peak_caps
        half = self.num_bands // 2
        vals = self._display_bands[:half]
        peaks = self._peak_caps[:half]
        return list(reversed(vals)) + vals, list(reversed(peaks)) + peaks

    def _smooth_curve_path(self, pts: List[QPointF]) -> QPainterPath:
        path = QPainterPath()
        if not pts:
            return path
        path.moveTo(pts[0])
        for i in range(1, len(pts)):
            mid = QPointF(
                (pts[i - 1].x() + pts[i].x()) * 0.5,
                (pts[i - 1].y() + pts[i].y()) * 0.5,
            )
            path.quadTo(pts[i - 1], mid)
        path.lineTo(pts[-1])
        return path

    def _build_organic_wave_points(
        self,
        w: float,
        h: float,
        vals: List[float],
        amp_scale: float,
        freq_mult: float,
        phase_offset: float,
        ripple_strength: float,
    ) -> List[QPointF]:
        """Combine live FFT spectrum with flowing harmonic ripples for organic wave motion."""
        n = len(vals)
        base_y = 0.0 if self.edge == "top" else h
        sign = 1.0 if self.edge == "top" else -1.0
        max_h = h * amp_scale

        pts: List[QPointF] = []
        for i in range(n):
            u = i / max(1, n - 1)
            # Keep corners gently lifted while letting full-width waves cascade downward
            edge_env = math.sin(u * math.pi) ** 0.35
            spec = vals[i]

            # Layered harmonic ripples modulated by live music energy
            energy = 0.28 + 0.55 * self._smooth_bass + 0.45 * self._smooth_mid
            ripple = (
                0.58 * math.sin(u * math.pi * freq_mult + self._phase + phase_offset)
                + 0.36 * math.cos(u * math.pi * (freq_mult * 1.7) - self._phase * 1.35 + phase_offset)
            )
            ripple_norm = (ripple + 1.0) * 0.5 * ripple_strength * energy

            height_val = min(1.0, (spec * 0.88 + ripple_norm)) * (0.28 + 0.72 * edge_env)
            y = base_y + sign * (6.0 + height_val * max_h)
            pts.append(QPointF(u * w, y))
        return pts

    def _draw_bloom_orbs(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        """Draw vibrant drifting radial color blooms pulsing with bass, mids, and highs."""
        base_y = 0.0 if self.edge == "top" else h
        energies = [
            (0.16, self._smooth_high, 0.05),
            (0.36, self._smooth_mid, 0.28),
            (0.50, self._smooth_bass, 0.52),
            (0.64, self._smooth_mid, 0.72),
            (0.84, self._smooth_high, 0.90),
        ]
        painter.setPen(Qt.PenStyle.NoPen)
        for pos_x, energy, color_pos in energies:
            drift_x = pos_x + 0.045 * math.sin(self._phase * 0.7 + color_pos * 6.28)
            cx = drift_x * w
            radius = h * (0.75 + 0.85 * energy)
            col = self._sample_palette(color_pos, alpha=int((75 + 115 * energy) * alpha_mul))
            grad = QRadialGradient(QPointF(cx, base_y), radius)
            grad.setColorAt(0.0, col)
            grad.setColorAt(0.55, QColor(col.red(), col.green(), col.blue(), int(col.alpha() * 0.42)))
            grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            painter.setBrush(QBrush(grad))
            painter.drawEllipse(QPointF(cx, base_y), radius * 1.45, radius)

    def _draw_aurora_halo(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        """Vibrant multi-layer wavy neon aurora for --style halo."""
        vals, _ = self._build_visual_values()
        if len(vals) < 2:
            return

        base_y = 0.0 if self.edge == "top" else h

        # 1. Pulsing radial color blooms underneath
        self._draw_bloom_orbs(painter, w, h, alpha_mul)

        # 2. Back aurora wave (wider, softer, offset color shift)
        back_pts = self._build_organic_wave_points(
            w, h, vals, amp_scale=0.76, freq_mult=3.2, phase_offset=1.7, ripple_strength=0.42
        )
        back_curve = self._smooth_curve_path(back_pts)
        back_fill = QPainterPath(back_curve)
        back_fill.lineTo(w, base_y)
        back_fill.lineTo(0.0, base_y)
        back_fill.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._make_horizontal_gradient(w, int(88 * alpha_mul), shift_offset=0.35)))
        painter.drawPath(back_fill)

        # Soft outer glow stroke for back wave
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(130 * alpha_mul), shift_offset=0.35)), 9.0))
        painter.drawPath(back_curve)

        # 3. Foreground primary neon aurora wave (crisp, lively, vivid)
        front_pts = self._build_organic_wave_points(
            w, h, vals, amp_scale=0.68, freq_mult=4.4, phase_offset=0.0, ripple_strength=0.34
        )
        front_curve = self._smooth_curve_path(front_pts)
        front_fill = QPainterPath(front_curve)
        front_fill.lineTo(w, base_y)
        front_fill.lineTo(0.0, base_y)
        front_fill.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._make_horizontal_gradient(w, int(115 * alpha_mul), shift_offset=0.0)))
        painter.drawPath(front_fill)

        # Layered neon glow + crisp bright core line (outline stays vibrant while fill stays airy)
        line_mul = min(1.0, alpha_mul * 1.5)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(115 * alpha_mul), shift_offset=0.0)), 10.0))
        painter.drawPath(front_curve)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(245 * line_mul), shift_offset=0.0)), 3.2))
        painter.drawPath(front_curve)

        # Subtle white-hot shimmer highlight on punchy peaks
        shimmer_alpha = int((65 + 140 * self._smooth_bass) * line_mul)
        painter.setPen(QPen(QColor(255, 255, 255, shimmer_alpha), 1.3))
        painter.drawPath(front_curve)

    def _draw_wave(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        """Crisp dual-ribbon neon spectrum wave with crest highlights."""
        vals, _ = self._build_visual_values()
        if len(vals) < 2:
            return

        base_y = 4.0 if self.edge == "top" else (h - 4.0)
        self._draw_bloom_orbs(painter, w, h, alpha_mul * 0.65)

        pts_back = self._build_organic_wave_points(
            w, h, vals, amp_scale=0.72, freq_mult=5.0, phase_offset=2.1, ripple_strength=0.22
        )
        curve_back = self._smooth_curve_path(pts_back)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(145 * alpha_mul), shift_offset=0.4)), 4.5))
        painter.drawPath(curve_back)

        pts = self._build_organic_wave_points(
            w, h, vals, amp_scale=0.78, freq_mult=3.6, phase_offset=0.0, ripple_strength=0.16
        )
        curve = self._smooth_curve_path(pts)

        fill_path = QPainterPath(curve)
        fill_path.lineTo(w, base_y)
        fill_path.lineTo(0.0, base_y)
        fill_path.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._make_horizontal_gradient(w, int(115 * alpha_mul))))
        painter.drawPath(fill_path)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(115 * alpha_mul))), 10.0))
        painter.drawPath(curve)
        painter.setPen(QPen(QBrush(self._make_horizontal_gradient(w, int(250 * alpha_mul))), 3.4))
        painter.drawPath(curve)

        # Glowing dots on strong spectrum crests
        painter.setPen(Qt.PenStyle.NoPen)
        for i, pt in enumerate(pts):
            if vals[i] > 0.45:
                dot_col = self._sample_palette(i / max(1, len(pts) - 1), alpha=int(230 * alpha_mul))
                painter.setBrush(dot_col)
                painter.drawEllipse(pt, 3.6, 3.6)

    def _draw_bars(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        vals, peaks = self._build_visual_values()
        n = len(vals)
        if n == 0:
            return

        self._draw_bloom_orbs(painter, w, h, alpha_mul * 0.55)

        side_pad = 36.0
        usable_w = max(100.0, w - side_pad * 2.0)
        slot_w = usable_w / n
        bar_w = max(4.5, slot_w * 0.58)
        max_bar_h = h * 0.72
        base_pad = 6.0

        painter.setPen(Qt.PenStyle.NoPen)
        for i, (val, pk) in enumerate(zip(vals, peaks)):
            t = i / max(1, n - 1)
            col = self._sample_palette(t, alpha=255)
            bar_h = max(3.0, val * max_bar_h)
            x = side_pad + i * slot_w + (slot_w - bar_w) * 0.5

            if self.edge == "top":
                y_bar = base_pad
                grad = QLinearGradient(x, y_bar, x, y_bar + bar_h)
                grad.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), int(245 * alpha_mul)))
                grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), int(115 * alpha_mul)))
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(x, y_bar, bar_w, bar_h), bar_w * 0.45, bar_w * 0.45)

                if pk > 0.03:
                    py = base_pad + pk * max_bar_h + 2.0
                    painter.setBrush(QColor(255, 255, 255, int(215 * alpha_mul)))
                    painter.drawRoundedRect(QRectF(x, py, bar_w, 3.2), 1.6, 1.6)
            else:
                y_bar = h - base_pad - bar_h
                grad = QLinearGradient(x, h - base_pad, x, y_bar)
                grad.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), int(125 * alpha_mul)))
                grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), int(248 * alpha_mul)))
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(x, y_bar, bar_w, bar_h), bar_w * 0.45, bar_w * 0.45)

                if pk > 0.03:
                    py = h - base_pad - pk * max_bar_h - 5.5
                    painter.setBrush(QColor(255, 255, 255, int(225 * alpha_mul)))
                    painter.drawRoundedRect(QRectF(x, py, bar_w, 3.2), 1.6, 1.6)

    def _draw_now_playing_pill(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        if not self.show_now_playing or not self._track_title or not self._track_playing:
            return

        label = f"{self._track_artist} — {self._track_title}" if self._track_artist else self._track_title
        if len(label) > 46:
            label = label[:45] + "…"

        font = QFont("Sans Serif", 9, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        pill_w = min(380.0, fm.horizontalAdvance(label) + 46.0)
        pill_h = 30.0
        pill_x = w - pill_w - 22.0
        pill_y = (h - pill_h - 10.0) if self.edge == "top" else 10.0

        accent = self._sample_palette(0.15, alpha=int(230 * alpha_mul))
        painter.setBrush(QBrush(QColor(18, 18, 26, int(224 * alpha_mul))))
        painter.setPen(QPen(accent, 1.6))
        painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 10.0, 10.0)

        dot_r = 4.0 + 2.6 * self._smooth_bass
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(pill_x + 16.0, pill_y + pill_h * 0.5), dot_r, dot_r)

        painter.setPen(QColor(240, 244, 250, int(242 * alpha_mul)))
        painter.drawText(
            QRectF(pill_x + 28.0, pill_y, pill_w - 38.0, pill_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            label,
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self._right_wing.close()
        self._pointer_reader.close()
        super().closeEvent(event)

    def _paint_wing(self, target_widget: QWidget, x_offset: int) -> None:
        if self._visibility_alpha <= 0.005:
            return

        painter = QPainter(target_widget)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        if x_offset:
            painter.translate(-float(x_offset), 0.0)

        w = float(self._full_width)
        h = float(self.hud_height)
        alpha_mul = self._visibility_alpha * self.master_opacity

        if self.style_mode == "wave":
            self._draw_wave(painter, w, h, alpha_mul)
        elif self.style_mode == "halo":
            self._draw_aurora_halo(painter, w, h, alpha_mul)
        else:
            self._draw_bars(painter, w, h, alpha_mul)

        pill_alpha = min(0.82, self._visibility_alpha * (self.master_opacity + 0.25))
        self._draw_now_playing_pill(painter, w, h, pill_alpha)

        # Feather the vertical wing edges into a soft small round circle around the pointer
        if self._portal_x is not None:
            px = float(self._portal_x)
            py = float(self._portal_y if self._portal_y is not None else (h * 0.5))
            r = self._portal_feather_radius
            erase = QRadialGradient(QPointF(px, py), r)
            erase.setColorAt(0.0, QColor(0, 0, 0, 255))
            erase.setColorAt(0.58, QColor(0, 0, 0, 220))
            erase.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(erase))
            painter.drawEllipse(QPointF(px, py), r, r)

        painter.end()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        self._paint_wing(self, x_offset=self._left_x_offset)
