"""Real-time Ubuntu system audio loopback capture (parec) and logarithmic FFT band analyzer."""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
from typing import List, Optional, Tuple

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


def get_default_monitor_source() -> Optional[str]:
    """Query PulseAudio/PipeWire via pactl for the active default output sink's .monitor source."""
    if not shutil.which("pactl"):
        return None
    try:
        res = subprocess.run(
            ["pactl", "get-default-sink"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        sink = res.stdout.strip()
        if res.returncode == 0 and sink:
            return f"{sink}.monitor"
    except Exception as exc:
        logger.debug("pactl get-default-sink error: %s", exc)
    return None


def build_log_band_edges(
    fft_size: int,
    sample_rate: int,
    num_bands: int,
    f_min: float = 35.0,
    f_max: float = 14000.0,
) -> List[Tuple[int, int]]:
    """Precompute logarithmic FFT bin index ranges for perceptual audio spectrum bars."""
    nyquist = sample_rate / 2.0
    max_bin = fft_size // 2
    freqs = np.geomspace(max(20.0, f_min), min(f_max, nyquist * 0.95), num_bands + 1)
    bin_hz = sample_rate / float(fft_size)

    edges: List[Tuple[int, int]] = []
    for i in range(num_bands):
        lo = max(1, int(np.floor(freqs[i] / bin_hz)))
        hi = max(lo + 1, int(np.ceil(freqs[i + 1] / bin_hz)))
        hi = min(hi, max_bin)
        lo = min(lo, hi - 1)
        edges.append((lo, hi))
    return edges


def compute_spectrum_bands(
    samples: np.ndarray,
    window: np.ndarray,
    band_edges: List[Tuple[int, int]],
    sensitivity: float = 1.0,
    agc_peak: float = 1.0,
) -> Tuple[List[float], float, float, float]:
    """Compute normalized [0..1] spectrum bands, bass energy, RMS level, and updated AGC peak."""
    rms = float(np.sqrt(np.mean(samples * samples)))
    if rms < 1e-4:
        return [0.0] * len(band_edges), 0.0, rms, max(0.08, agc_peak * 0.992)

    windowed = samples * window
    mag = np.abs(np.fft.rfft(windowed)) / (len(samples) * 0.25)

    num_bands = len(band_edges)
    raw = np.empty(num_bands, dtype=np.float32)
    for i, (lo, hi) in enumerate(band_edges):
        # Gentle treble tilt so mids & highs remain lively alongside strong sub-bass
        tilt = 0.72 + 1.45 * (i / max(1, num_bands - 1))
        raw[i] = float(np.mean(mag[lo:hi])) * tilt

    # Log compression for smooth, musical dynamic range
    compressed = np.log1p(raw * 9.0 * sensitivity)

    # Adaptive automatic gain control (fast rise, slow release)
    frame_max = float(np.max(compressed))
    if frame_max > agc_peak:
        new_agc = agc_peak * 0.65 + frame_max * 0.35
    else:
        new_agc = max(0.22, agc_peak * 0.993 + frame_max * 0.007)

    norm = np.clip(compressed / max(new_agc, 0.22), 0.0, 1.0)
    # Slight power curve gives crisp visual contrast between quiet and punchy bands
    shaped = np.power(norm, 1.18)

    bass_count = max(2, num_bands // 6)
    bass_energy = float(np.mean(shaped[:bass_count]))
    return shaped.tolist(), bass_energy, rms, new_agc


class AudioSpectrumThread(QThread):
    """Captures live desktop output audio via parec and emits smoothed FFT bands."""

    spectrum_updated = pyqtSignal(list, float, bool)  # (bands, bass_energy, is_active)
    error_occurred = pyqtSignal(str)

    def __init__(
        self,
        num_bands: int = 48,
        sample_rate: int = 44100,
        chunk_size: int = 1024,
        fft_size: int = 2048,
        sensitivity: float = 1.0,
        device: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.num_bands = num_bands
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self.fft_size = fft_size
        self.sensitivity = sensitivity
        self.configured_device = device

        self._running = False
        self._proc: Optional[subprocess.Popen] = None
        self._window = np.hanning(self.fft_size).astype(np.float32)
        self._band_edges = build_log_band_edges(self.fft_size, self.sample_rate, self.num_bands)

    def _spawn_parec(self, source: Optional[str]) -> subprocess.Popen:
        cmd = [
            "parec",
            "--format=float32le",
            f"--rate={self.sample_rate}",
            "--channels=1",
            "--latency-msec=20",
        ]
        if source:
            cmd.extend(["-d", source])
        logger.info("Starting audio loopback stream: %s", source or "default")
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    @staticmethod
    def _read_exact(stream, num_bytes: int) -> Optional[bytes]:
        """Read exactly `num_bytes` from a pipe stream; return None only on true EOF."""
        buf = bytearray()
        while len(buf) < num_bytes:
            piece = stream.read(num_bytes - len(buf))
            if not piece:
                return None
            buf.extend(piece)
        return bytes(buf)

    def _terminate_proc(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def run(self) -> None:
        if not shutil.which("parec"):
            self.error_occurred.emit(
                "'parec' not found. Install PulseAudio/PipeWire utils: sudo apt install pulseaudio-utils"
            )
            return

        self._running = True
        ring = np.zeros(self.fft_size, dtype=np.float32)
        bytes_per_chunk = self.chunk_size * 4  # float32 = 4 bytes
        agc_peak = 0.6
        last_active_ts = 0.0
        last_sink_check = time.monotonic()

        current_source = self.configured_device or get_default_monitor_source()

        try:
            self._proc = self._spawn_parec(current_source)
            assert self._proc.stdout is not None

            while self._running:
                raw_bytes = self._read_exact(self._proc.stdout, bytes_per_chunk)
                if raw_bytes is None:
                    if not self._running:
                        break
                    # Restart stream cleanly if audio daemon switched devices
                    self._terminate_proc()
                    time.sleep(0.4)
                    if not self._running:
                        break
                    current_source = self.configured_device or get_default_monitor_source()
                    self._proc = self._spawn_parec(current_source)
                    assert self._proc.stdout is not None
                    continue

                chunk = np.frombuffer(raw_bytes, dtype=np.float32)
                ring = np.roll(ring, -self.chunk_size)
                ring[-self.chunk_size :] = chunk

                bands, bass, rms, agc_peak = compute_spectrum_bands(
                    ring, self._window, self._band_edges, self.sensitivity, agc_peak
                )

                now = time.monotonic()
                if rms >= 3e-4:
                    last_active_ts = now
                is_active = (now - last_active_ts) < 1.6
                self.spectrum_updated.emit(bands, bass, is_active)

                # Hot-swap detection (e.g. speakers -> Bluetooth headphones) when silent
                if not self.configured_device and not is_active and (now - last_sink_check) >= 3.0:
                    last_sink_check = now
                    new_source = get_default_monitor_source()
                    if new_source and new_source != current_source:
                        logger.info("Audio output changed: %s -> %s", current_source, new_source)
                        current_source = new_source
                        self._terminate_proc()
                        self._proc = self._spawn_parec(current_source)
                        assert self._proc.stdout is not None
        except Exception as exc:
            if self._running:
                self.error_occurred.emit(f"AudioSpectrumThread error: {exc}")
        finally:
            self._terminate_proc()
            self._running = False

    def stop(self) -> None:
        self._running = False
        self._terminate_proc()
        if self.isRunning():
            self.wait(2000)
