"""Frameless, click-through 60 FPS neon screen-edge audio visualizer & Now Playing card."""

from __future__ import annotations

from typing import List

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QWidget


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class SoundHaloOverlay(QWidget):
    """Click-through translucent neon audio visualizer along the screen edge."""

    def __init__(
        self,
        num_bands: int = 48,
        style: str = "bars",
        edge: str = "bottom",
        height: int = 112,
        colors: List[str] | None = None,
        show_now_playing: bool = True,
        mirror: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.num_bands = num_bands
        self.style_mode = style.strip().lower()
        self.edge = edge.strip().lower()
        self.hud_height = max(64, height)
        self.show_now_playing = show_now_playing
        self.mirror = mirror

        palette_hex = colors if colors and len(colors) >= 2 else ["#00FF88", "#00D4FF", "#B975FF"]
        self.palette = [QColor(c) for c in palette_hex]

        self._target_bands: List[float] = [0.0] * num_bands
        self._display_bands: List[float] = [0.0] * num_bands
        self._peak_caps: List[float] = [0.0] * num_bands
        self._bass: float = 0.0
        self._smooth_bass: float = 0.0
        self._audio_active: bool = False
        self._visibility_alpha: float = 0.0

        self._track_title: str = ""
        self._track_artist: str = ""
        self._track_playing: bool = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._sync_geometry()

        # 60 FPS smooth physics animation loop
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick)
        self._anim_timer.start()

    def _sync_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.setGeometry(0, 968, 1920, self.hud_height)
            return
        geo = screen.geometry()
        if self.edge == "top":
            self.setGeometry(geo.x(), geo.y(), geo.width(), self.hud_height)
        else:
            self.setGeometry(
                geo.x(),
                geo.y() + geo.height() - self.hud_height,
                geo.width(),
                self.hud_height,
            )

    def _sample_palette(self, t: float) -> QColor:
        if len(self.palette) == 1:
            return QColor(self.palette[0])
        scaled = max(0.0, min(1.0, t)) * (len(self.palette) - 1)
        idx = min(int(scaled), len(self.palette) - 2)
        frac = scaled - idx
        return _lerp_color(self.palette[idx], self.palette[idx + 1], frac)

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

    def _tick(self) -> None:
        # Smooth visibility fade-in / fade-out on silence
        target_alpha = 1.0 if (self._audio_active or self._track_playing) else 0.0
        alpha_step = 0.08 if target_alpha > self._visibility_alpha else 0.035
        self._visibility_alpha += (target_alpha - self._visibility_alpha) * alpha_step
        if self._visibility_alpha < 0.005 and target_alpha == 0.0:
            self._visibility_alpha = 0.0

        # Bass smoothing
        self._smooth_bass += (self._bass - self._smooth_bass) * 0.25

        # Fast attack, velvety decay + gravity peak caps
        for i in range(self.num_bands):
            tgt = self._target_bands[i] if self._audio_active else 0.0
            cur = self._display_bands[i]
            rate = 0.55 if tgt > cur else 0.16
            nxt = cur + (tgt - cur) * rate
            self._display_bands[i] = nxt if nxt > 0.002 else 0.0

            if nxt >= self._peak_caps[i]:
                self._peak_caps[i] = nxt
            else:
                self._peak_caps[i] = max(0.0, self._peak_caps[i] - 0.012)

        if self._visibility_alpha > 0.0:
            if not self.isVisible():
                self._sync_geometry()
                self.show()
                self.raise_()
            self.update()
        elif self.isVisible():
            self.hide()

    def _build_visual_values(self) -> tuple[List[float], List[float]]:
        """Optionally mirror bass into the center and treble toward both screen edges."""
        if not self.mirror:
            return self._display_bands, self._peak_caps
        half = self.num_bands // 2
        vals = self._display_bands[:half]
        peaks = self._peak_caps[:half]
        return list(reversed(vals)) + vals, list(reversed(peaks)) + peaks

    def _draw_ambient_halo(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        glow_h = h * (0.35 + 0.45 * self._smooth_bass)
        if self.edge == "top":
            grad = QLinearGradient(0.0, 0.0, 0.0, glow_h)
        else:
            grad = QLinearGradient(0.0, h, 0.0, h - glow_h)

        c_mid = self._sample_palette(0.35)
        peak_a = int((48 + 75 * self._smooth_bass) * alpha_mul)
        grad.setColorAt(0.0, QColor(c_mid.red(), c_mid.green(), c_mid.blue(), peak_a))
        grad.setColorAt(1.0, QColor(c_mid.red(), c_mid.green(), c_mid.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        if self.edge == "top":
            painter.drawRect(QRectF(0.0, 0.0, w, glow_h))
        else:
            painter.drawRect(QRectF(0.0, h - glow_h, w, glow_h))

    def _draw_bars(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        vals, peaks = self._build_visual_values()
        n = len(vals)
        if n == 0:
            return

        side_pad = 36.0
        usable_w = max(100.0, w - side_pad * 2.0)
        slot_w = usable_w / n
        bar_w = max(4.0, slot_w * 0.56)
        max_bar_h = h * 0.72
        base_pad = 6.0

        painter.setPen(Qt.PenStyle.NoPen)
        for i, (val, pk) in enumerate(zip(vals, peaks)):
            t = i / max(1, n - 1)
            col = self._sample_palette(t)
            bar_h = max(2.0, val * max_bar_h)
            x = side_pad + i * slot_w + (slot_w - bar_w) * 0.5

            if self.edge == "top":
                y_bar = base_pad
                grad = QLinearGradient(x, y_bar, x, y_bar + bar_h)
                grad.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), int(230 * alpha_mul)))
                grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), int(95 * alpha_mul)))
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(x, y_bar, bar_w, bar_h), bar_w * 0.45, bar_w * 0.45)

                if pk > 0.03:
                    py = base_pad + pk * max_bar_h + 2.0
                    painter.setBrush(QColor(255, 255, 255, int(195 * alpha_mul)))
                    painter.drawRoundedRect(QRectF(x, py, bar_w, 3.0), 1.5, 1.5)
            else:
                y_bar = h - base_pad - bar_h
                grad = QLinearGradient(x, h - base_pad, x, y_bar)
                grad.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), int(110 * alpha_mul)))
                grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), int(235 * alpha_mul)))
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(x, y_bar, bar_w, bar_h), bar_w * 0.45, bar_w * 0.45)

                if pk > 0.03:
                    py = h - base_pad - pk * max_bar_h - 5.0
                    painter.setBrush(QColor(255, 255, 255, int(205 * alpha_mul)))
                    painter.drawRoundedRect(QRectF(x, py, bar_w, 3.0), 1.5, 1.5)

    def _draw_wave(self, painter: QPainter, w: float, h: float, alpha_mul: float) -> None:
        vals, _ = self._build_visual_values()
        n = len(vals)
        if n < 2:
            return

        max_h = h * 0.70
        base_y = 6.0 if self.edge == "top" else (h - 6.0)
        sign = 1.0 if self.edge == "top" else -1.0

        pts = [
            QPointF((i / (n - 1)) * w, base_y + sign * (vals[i] * max_h))
            for i in range(n)
        ]

        curve = QPainterPath()
        curve.moveTo(pts[0])
        for i in range(1, n):
            mid = QPointF((pts[i - 1].x() + pts[i].x()) * 0.5, (pts[i - 1].y() + pts[i].y()) * 0.5)
            curve.quadTo(pts[i - 1], mid)
        curve.lineTo(pts[-1])

        fill_path = QPainterPath(curve)
        fill_path.lineTo(w, base_y)
        fill_path.lineTo(0.0, base_y)
        fill_path.closeSubpath()

        horiz = QLinearGradient(0.0, 0.0, w, 0.0)
        for idx, col in enumerate(self.palette):
            pos = idx / max(1, len(self.palette) - 1)
            horiz.setColorAt(pos, QColor(col.red(), col.green(), col.blue(), int(85 * alpha_mul)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(horiz))
        painter.drawPath(fill_path)

        stroke_grad = QLinearGradient(0.0, 0.0, w, 0.0)
        for idx, col in enumerate(self.palette):
            pos = idx / max(1, len(self.palette) - 1)
            stroke_grad.setColorAt(pos, QColor(col.red(), col.green(), col.blue(), int(240 * alpha_mul)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(stroke_grad), 3.0))
        painter.drawPath(curve)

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
        pill_y = (h - pill_h - 10.0) if self.edge == "top" else 8.0

        accent = self._sample_palette(0.2)
        painter.setBrush(QBrush(QColor(18, 18, 24, int(218 * alpha_mul))))
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), int(210 * alpha_mul)), 1.5))
        painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 10.0, 10.0)

        # Pulsing music dot
        dot_r = 4.0 + 2.5 * self._smooth_bass
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), int(240 * alpha_mul)))
        painter.drawEllipse(QPointF(pill_x + 16.0, pill_y + pill_h * 0.5), dot_r, dot_r)

        painter.setPen(QColor(238, 242, 248, int(240 * alpha_mul)))
        painter.drawText(
            QRectF(pill_x + 28.0, pill_y, pill_w - 38.0, pill_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            label,
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        if self._visibility_alpha <= 0.005:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        alpha_mul = self._visibility_alpha

        self._draw_ambient_halo(painter, w, h, alpha_mul)

        if self.style_mode == "wave":
            self._draw_wave(painter, w, h, alpha_mul)
        elif self.style_mode == "halo":
            pass  # Ambient halo already drawn
        else:
            self._draw_bars(painter, w, h, alpha_mul)

        self._draw_now_playing_pill(painter, w, h, alpha_mul)
        painter.end()
