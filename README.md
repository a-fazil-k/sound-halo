# Sound Halo

> Ultra-lightweight, 60 FPS neon desktop-edge audio aurora visualizer & Now Playing HUD for Ubuntu Linux.

![Version](https://img.shields.io/badge/version-0.1.0-B975FF?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Ubuntu%20Linux%20(Wayland%20%26%20X11)-E95420?style=flat-square)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)

**Sound Halo** captures your Ubuntu desktop's live audio output (`parec` monitor loopback via PulseAudio / PipeWire-Pulse) with zero configuration and paints a vibrant, translucent 5-color neon aurora cascading along the top (or bottom) edge of your screen — complete with automatic silence fade, headphone/Bluetooth hot-swap detection, and a live MPRIS2 Now Playing pill.

## Demo

<!-- Drop your recorded GIF at docs/demo.gif -->
![Sound Halo Demo](docs/demo.gif)

---

## Features

- **Zero Audio Setup:** Automatically captures `<default_sink>.monitor` (Spotify, YouTube, Firefox, Chrome, VLC, games) using logarithmic FFT bands + adaptive automatic gain control (AGC), and reconnects automatically when switching between speakers and Bluetooth headphones.
- **3 Visual Styles:**
  - `halo` *(default)*: Cascading multi-layer neon aurora curtain with drifting 5-color palette, pulsing radial color blooms, and organic harmonic wave ripples.
  - `wave`: Dual-ribbon neon spectrum wave with crest highlights.
  - `bars`: Symmetrical mirrored neon equalizer bars with gravity-falling white peak caps.
- **Always-on-Top & Click-Friendly on Both X11 & GNOME Wayland:**
  - On **X11 (Xorg)**: True 100% ghost click-through via `XFixesSetWindowShapeRegion` (`ShapeInput = empty`) + `_NET_WM_STATE_ABOVE` + `_NET_WM_STATE_STICKY`.
  - On **Ubuntu 22.04 GNOME Wayland (XWayland)**: Automatically opens a compact **56px soft-feathered circular portal** directly around your mouse pointer when hovering the edge (leaving empty air under the cursor so tabs, address bars, and window buttons remain 100% clickable) and closes cleanly the instant your pointer moves away.
- **Live Now Playing Pill:** Displays the current artist & track from any MPRIS2-compatible player in the corner and fades out cleanly on silence.

---

## Installation (Ubuntu Linux)

### 1. System Prerequisites

```bash
sudo apt update
sudo apt install -y python3-venv pulseaudio-utils
```

### 2. Clone & Install

```bash
git clone https://github.com/a-fazil-k/sound-halo.git
cd sound-halo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Run

```bash
python main.py
```

Try alternate styles or screen edges right from the CLI:

```bash
python main.py --style halo            # Flowing neon aurora (default)
python main.py --style wave            # Dual-ribbon spectrum wave
python main.py --style bars            # Mirrored neon equalizer bars
python main.py --style halo --edge bottom
```

Press `Ctrl+C` in the terminal for a clean exit.

---

## Configuration (`config.json`)

```json
{
  "style": "halo",
  "edge": "top",
  "height": 96,
  "opacity": 0.42,
  "dodge_cursor": "auto",
  "num_bands": 48,
  "sensitivity": 1.35,
  "mirror": true,
  "show_now_playing": true,
  "colors": ["#FF2E93", "#FF9F1C", "#00FF88", "#00D4FF", "#A855F7"],
  "audio_device": null
}
```

- `opacity`: Master translucency (`0.25`–`0.75`) so underlying windows remain effortlessly readable.
- `dodge_cursor`: `"auto"` enables the compact circular cursor portal on Wayland and pure `ShapeInput` ghost passthrough on X11.
- `audio_device`: Leave `null` for automatic default sink `.monitor` detection, or pass an explicit PulseAudio/PipeWire monitor source name.

---

## Project Structure

```text
sound-halo/
├── main.py                # Entry point, CLI flags & signal wiring
├── config.json            # Visual style, opacity, colors & audio config
├── requirements.txt
├── LICENSE
├── CONTRIBUTING.md
└── src/
    ├── __init__.py
    ├── audio_capture.py   # parec loopback capture, Hann FFT & log band analyzer
    ├── now_playing.py     # Lightweight MPRIS2 D-Bus metadata poller
    └── overlay.py         # 60 FPS PyQt6 neon aurora/wave/bars overlay & cursor portal
```

---

## Related Projects

Part of a lightweight Ubuntu desktop suite:
- **[air-menu](https://github.com/a-fazil-k/air-menu)** — Webcam hand-gesture radial menu & two-hand screenshot viewfinder
- **[air-cursor](https://github.com/a-fazil-k/air-cursor)** — Two-hand touchless virtual mouse, drag-and-drop, scroll & zoom
- **[sound-halo](https://github.com/a-fazil-k/sound-halo)** — Live 60 FPS neon desktop-edge audio aurora & Now Playing HUD

---

## License

Released under the [MIT License](LICENSE).
