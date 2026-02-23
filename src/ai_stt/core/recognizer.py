"""Speech recognition with faster-whisper."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)


class SpeechRecognizer:
    """Wrapper around faster-whisper for speech-to-text."""

    def __init__(
        self,
        model_path: str | Path,
        device: str = "cpu",
        compute_type: str = "int8",
        beam_size: int = 5,
        vad_filter: bool = True,
        vad_min_silence_ms: int = 500,
    ):
        from faster_whisper import WhisperModel

        self.beam_size = beam_size
        self.vad_filter = vad_filter
        self.vad_min_silence_ms = vad_min_silence_ms

        logger.info(
            "Loading model from %s (device=%s, compute_type=%s)...",
            model_path, device, compute_type,
        )
        self.model = WhisperModel(
            str(model_path),
            device=device,
            compute_type=compute_type,
        )
        logger.info("Model loaded.")

    def transcribe(
        self,
        audio: np.ndarray,
        language: str | None = None,
    ) -> str:
        """Transcribe audio array to text.

        Args:
            audio: float32 numpy array, 16kHz mono.
            language: Language code (e.g. 'en', 'ru') or None for auto-detect.

        Returns:
            Recognized text string.
        """
        if len(audio) == 0:
            return ""

        lang = language if language and language != "auto" else None

        segments, info = self.model.transcribe(
            audio,
            language=lang,
            beam_size=self.beam_size,
            vad_filter=self.vad_filter,
            vad_parameters={"min_silence_duration_ms": self.vad_min_silence_ms},
        )

        text_parts = [segment.text for segment in segments]
        result = " ".join(text_parts).strip()

        detected_lang = info.language if hasattr(info, "language") else "unknown"
        logger.info(
            "Transcription complete: lang=%s, prob=%.2f, text_len=%d",
            detected_lang,
            info.language_probability if hasattr(info, "language_probability") else 0,
            len(result),
        )
        return result
