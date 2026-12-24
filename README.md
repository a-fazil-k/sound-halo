# SoundHalo HUD

> Ultra-lightweight, click-through 60 FPS neon desktop-edge audio spectrum visualizer & Now Playing card for Ubuntu Linux.

![Version](https://img.shields.io/badge/version-0.1.0-B975FF?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Ubuntu%20Linux%20(Wayland%20%26%20X11)-E95420?style=flat-square)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)

**SoundHalo HUD** listens directly to your Ubuntu system audio loopback (`parec` via PulseAudio / PipeWire-Pulse) and paints a silky-smooth, click-through neon visualizer along your screen edge — complete with automatic silence fade, headphone/Bluetooth hot-swap detection, and a live MPRIS2 Now Playing pill.

## Features

- **Zero Audio Setup:** Automatically captures the active default output sink's `.monitor` loopback stream (Spotify, YouTube, Firefox, Chrome, VLC, games) and reconnects automatically when switching between speakers and Bluetooth headphones.
- **3 Visual Styles:** Switch seamlessly between `bars` (mirrored neon equalizer with gravity peak caps), `wave` (smooth glowing spline), and `halo` (minimalist pulsing ambient aura) via `config.json` or `--style`.
- **Click-Through & Non-Intrusive:** Always-on-top translucent PyQt6 overlay with `WindowTransparentForInput` and automatic fade-out on silence.
- **Live Now Playing Pill:** Displays the current artist & track title from any MPRIS2-compatible player in the corner.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Try different styles right from the CLI:

```bash
python main.py --style wave
python main.py --style halo
python main.py --style bars --edge top
```

Press `Ctrl+C` in the terminal for a clean exit.

## Configuration (`config.json`)

```json
{
  "style": "bars",
  "edge": "bottom",
  "height": 112,
  "num_bands": 48,
  "sensitivity": 1.0,
  "mirror": true,
  "show_now_playing": true,
  "colors": ["#00FF88", "#00D4FF", "#B975FF"],
  "audio_device": null
}
```

## License

Released under the [MIT License](LICENSE).
