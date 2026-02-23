"""Audio recording with sounddevice."""

from __future__ import annotations

import logging
from queue import Queue

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)


class AudioRecorder:
    """Records audio from microphone into a NumPy float32 array."""

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        device: str | int | None = None,
        blocksize: int = 1024,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.device = device if device != "default" else None
        self.blocksize = blocksize
        self._queue: Queue[np.ndarray] = Queue()
        self._stream: sd.InputStream | None = None

    def _callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        if status:
            logger.warning("Audio callback status: %s", status)
        self._queue.put(indata.copy())

    def start(self) -> None:
        """Start recording audio."""
        self._queue = Queue()
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=self._callback,
            device=self.device,
            blocksize=self.blocksize,
            latency="low",
        )
        self._stream.start()
        logger.info("Recording started (device=%s, rate=%d)", self.device, self.sample_rate)

    def stop(self) -> np.ndarray:
        """Stop recording and return the captured audio as a flat float32 array."""
        if self._stream is None:
            return np.array([], dtype=np.float32)

        self._stream.stop()
        self._stream.close()
        self._stream = None

        chunks: list[np.ndarray] = []
        while not self._queue.empty():
            chunks.append(self._queue.get())

        if not chunks:
            logger.warning("No audio chunks captured.")
            return np.array([], dtype=np.float32)

        audio = np.concatenate(chunks, axis=0).flatten()
        duration = len(audio) / self.sample_rate
        logger.info("Recording stopped: %.1f seconds, %d samples", duration, len(audio))
        return audio

    @property
    def is_recording(self) -> bool:
        return self._stream is not None and self._stream.active


def list_audio_devices() -> list[dict]:
    """List available audio input devices."""
    devices = sd.query_devices()
    inputs = []
    for i, dev in enumerate(devices):
        if dev["max_input_channels"] > 0:
            inputs.append({
                "index": i,
                "name": dev["name"],
                "channels": dev["max_input_channels"],
                "sample_rate": dev["default_samplerate"],
                "is_default": i == sd.default.device[0],
            })
    return inputs
