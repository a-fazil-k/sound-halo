"""Entry point for SoundHalo HUD."""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any, Dict

# Prefer XWayland (xcb) on Linux desktops when DISPLAY is available so GNOME honors
# always-on-top override-redirect and XShapeInput ghost click-through overlays.
if sys.platform.startswith("linux") and os.environ.get("DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from src import __version__
from src.audio_capture import AudioSpectrumThread
from src.now_playing import NowPlayingThread
from src.overlay import SoundHaloOverlay

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("soundhalo")


def load_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="soundhalo-hud",
        description="Live neon desktop-edge audio spectrum visualizer & Now Playing HUD for Ubuntu Linux.",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=Path(__file__).resolve().parent / "config.json",
        help="Path to config.json (default: ./config.json)",
    )
    parser.add_argument(
        "--style",
        choices=("bars", "wave", "halo"),
        default=None,
        help="Override visual style (bars, wave, or halo)",
    )
    parser.add_argument(
        "--edge",
        choices=("bottom", "top"),
        default=None,
        help="Override screen edge placement (bottom or top)",
    )
    args = parser.parse_args()

    try:
        config = load_config(args.config)
    except Exception as exc:
        logger.error("Failed to load config: %s", exc)
        return 1

    style = args.style or str(config.get("style", "bars"))
    edge = args.edge or str(config.get("edge", "bottom"))
    num_bands = int(config.get("num_bands", 48))

    # Pass only argv[0] so our --style CLI flag isn't intercepted by Qt's widget style parser
    app = QApplication([sys.argv[0]])
    app.setApplicationName("SoundHalo HUD")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)

    overlay = SoundHaloOverlay(
        num_bands=num_bands,
        style=style,
        edge=edge,
        height=int(config.get("height", 136)),
        opacity=float(config.get("opacity", 0.42)),
        colors=config.get("colors"),
        show_now_playing=bool(config.get("show_now_playing", True)),
        mirror=bool(config.get("mirror", True)),
        dodge_cursor=config.get("dodge_cursor", "auto"),
    )
    audio_thread = AudioSpectrumThread(
        num_bands=num_bands,
        sensitivity=float(config.get("sensitivity", 1.0)),
        device=config.get("audio_device"),
    )
    now_playing_thread = (
        NowPlayingThread(poll_interval=2.0)
        if bool(config.get("show_now_playing", True))
        else None
    )

    def handle_error(message: str) -> None:
        logger.error("%s", message)
        overlay.hide()
        app.quit()

    audio_thread.spectrum_updated.connect(overlay.update_spectrum)
    audio_thread.error_occurred.connect(handle_error)
    if now_playing_thread is not None:
        now_playing_thread.track_changed.connect(overlay.update_track)

    def shutdown() -> None:
        logger.info("Shutting down SoundHalo HUD...")
        overlay.close()
        audio_thread.stop()
        if now_playing_thread is not None:
            now_playing_thread.stop()

    app.aboutToQuit.connect(shutdown)

    def handle_sigint(signum, frame) -> None:
        del signum, frame
        logger.info("Received SIGINT (Ctrl+C), exiting cleanly...")
        app.quit()

    signal.signal(signal.SIGINT, handle_sigint)
    sigint_timer = QTimer()
    sigint_timer.start(200)
    sigint_timer.timeout.connect(lambda: None)

    logger.info(
        "SoundHalo HUD v%s started (style=%s, edge=%s, bands=%d). Play music/audio to see it glow! Ctrl+C to quit.",
        __version__,
        style,
        edge,
        num_bands,
    )
    audio_thread.start()
    if now_playing_thread is not None:
        now_playing_thread.start()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
