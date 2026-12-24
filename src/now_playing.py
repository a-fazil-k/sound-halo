"""Lightweight MPRIS2 D-Bus reader for live Now Playing metadata (Spotify, Chrome, Firefox, VLC)."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time
from typing import Optional, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)

MPRIS_NAME_RE = re.compile(r"org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.\-]+")
TITLE_RE = re.compile(r"'xesam:title':\s*<'([^']*)'>")
ARTIST_RE = re.compile(r"'xesam:artist':\s*<\[([^\]]*)\]>")
QUOTED_RE = re.compile(r"'([^']+)'")


def _gdbus_call(dest: str, obj_path: str, method: str, *args: str) -> Optional[str]:
    if not shutil.which("gdbus"):
        return None
    try:
        res = subprocess.run(
            ["gdbus", "call", "--session", "--dest", dest, "--object-path", obj_path, "--method", method, *args],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
    except Exception:
        pass
    return None


def parse_mpris_metadata(raw_metadata: str) -> Tuple[str, str]:
    """Extract (title, artist) strings from gdbus Properties.Get Metadata output."""
    title = ""
    artist = ""

    t_match = TITLE_RE.search(raw_metadata)
    if t_match:
        title = t_match.group(1).strip()

    a_match = ARTIST_RE.search(raw_metadata)
    if a_match:
        artists = QUOTED_RE.findall(a_match.group(1))
        artist = ", ".join(a.strip() for a in artists if a.strip())

    return title, artist


def query_now_playing() -> Tuple[str, str, bool]:
    """Query active MPRIS2 players on session D-Bus. Returns `(title, artist, is_playing)`."""
    names_out = _gdbus_call(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus.ListNames",
    )
    if not names_out:
        return "", "", False

    players = sorted(set(MPRIS_NAME_RE.findall(names_out)))
    if not players:
        return "", "", False

    chosen_player: Optional[str] = None
    chosen_playing = False

    for bus_name in players:
        status_out = _gdbus_call(
            bus_name,
            "/org/mpris/MediaPlayer2",
            "org.freedesktop.DBus.Properties.Get",
            "org.mpris.MediaPlayer2.Player",
            "PlaybackStatus",
        )
        if not status_out:
            continue
        if "Playing" in status_out:
            chosen_player = bus_name
            chosen_playing = True
            break
        if "Paused" in status_out and chosen_player is None:
            chosen_player = bus_name
            chosen_playing = False

    if chosen_player is None:
        return "", "", False

    meta_out = _gdbus_call(
        chosen_player,
        "/org/mpris/MediaPlayer2",
        "org.freedesktop.DBus.Properties.Get",
        "org.mpris.MediaPlayer2.Player",
        "Metadata",
    )
    if not meta_out:
        return "", "", chosen_playing

    title, artist = parse_mpris_metadata(meta_out)
    return title, artist, chosen_playing


class NowPlayingThread(QThread):
    """Periodically polls MPRIS2 metadata without blocking the UI thread."""

    track_changed = pyqtSignal(str, str, bool)  # (title, artist, is_playing)

    def __init__(self, poll_interval: float = 2.0, parent=None) -> None:
        super().__init__(parent)
        self.poll_interval = max(0.8, poll_interval)
        self._running = False
        self._last_state: Tuple[str, str, bool] = ("", "", False)

    def run(self) -> None:
        self._running = True
        while self._running:
            state = query_now_playing()
            if state != self._last_state:
                self._last_state = state
                self.track_changed.emit(*state)

            # Interruptible sleep so Ctrl+C exits immediately
            slept = 0.0
            while self._running and slept < self.poll_interval:
                time.sleep(0.15)
                slept += 0.15

    def stop(self) -> None:
        self._running = False
        if self.isRunning():
            self.wait(1500)
