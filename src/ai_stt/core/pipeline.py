"""Pipeline: state machine orchestrating hotkey -> record -> recognize -> insert."""

from __future__ import annotations

import asyncio
import logging
import platform as platform_mod
import signal
import sys
import time
from enum import Enum
from pathlib import Path

from rich.console import Console
from rich.live import Live
from rich.text import Text

from ai_stt.config.schema import AppConfig
from ai_stt.core.audio import AudioRecorder
from ai_stt.core.display import Platform, check_dependencies, detect_platform, get_install_command
from ai_stt.core.feedback import beep_error, beep_start, beep_stop
from ai_stt.core.hotkey import create_hotkey_listener
from ai_stt.core.inserter import create_inserter
from ai_stt.core.recognizer import SpeechRecognizer

logger = logging.getLogger(__name__)
console = Console(stderr=True)


class PipelineState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    RECOGNIZING = "recognizing"
    INSERTING = "inserting"


# ── Status display ────────────────────────────────────────────────────────────

_STATE_DISPLAY = {
    PipelineState.IDLE: ("⏸  Ready — press hotkey to record", "dim"),
    PipelineState.RECORDING: ("🔴 Recording... (press hotkey / release to stop)", "bold red"),
    PipelineState.RECOGNIZING: ("⏳ Recognizing speech...", "bold yellow"),
    PipelineState.INSERTING: ("📋 Inserting text...", "bold blue"),
}


def _render_status(state: PipelineState, extra: str = "") -> Text:
    msg, style = _STATE_DISPLAY[state]
    t = Text(msg, style=style)
    if extra:
        t.append(f"  {extra}", style="dim")
    return t


class Pipeline:
    """Orchestrates the full speech-to-text pipeline."""

    def __init__(self, cfg: AppConfig, model_path: Path):
        self.cfg = cfg
        self.state = PipelineState.IDLE
        self._stop_event = asyncio.Event()
        self._recording_start_time: float = 0
        self._live: Live | None = None
        self._extra_status: str = ""

        # Detect platform
        self.plat = detect_platform()
        missing = check_dependencies(self.plat)
        if missing:
            install_cmd = get_install_command(self.plat, missing)
            console.print(
                f"[red]Missing system tools for {self.plat.value}: "
                f"{', '.join(missing)}[/red]"
            )
            if install_cmd:
                console.print(f"Install them with: {install_cmd}")
            sys.exit(1)

        # Initialize components
        self.recorder = AudioRecorder(
            sample_rate=cfg.audio.sample_rate,
            channels=cfg.audio.channels,
            device=cfg.audio.device if cfg.audio.device != "default" else None,
        )

        console.print("[dim]Loading model...[/dim]")
        self.recognizer = SpeechRecognizer(
            model_path=model_path,
            device=cfg.recognition.device,
            compute_type=cfg.recognition.compute_type,
            beam_size=cfg.recognition.beam_size,
            vad_filter=cfg.recognition.vad_filter,
            vad_min_silence_ms=cfg.recognition.vad_min_silence_ms,
        )
        console.print("[dim]Model loaded.[/dim]")

        self.inserter = create_inserter(
            plat=self.plat,
            paste_delay_ms=cfg.insertion.paste_delay_ms,
            restore_clipboard=cfg.insertion.restore_clipboard,
        )

        self.hotkey = create_hotkey_listener(
            key_name=cfg.general.hotkey,
            mode=cfg.general.hotkey_mode,
            on_start=self._on_hotkey_start,
            on_stop=self._on_hotkey_stop,
        )

        self._recognize_task: asyncio.Task | None = None

    def _update_live(self) -> None:
        """Refresh the live status line."""
        if self._live is not None:
            self._live.update(_render_status(self.state, self._extra_status))

    def _on_hotkey_start(self) -> None:
        """Called when hotkey signals start of recording."""
        if self.state != PipelineState.IDLE:
            logger.warning("Hotkey start pressed but state is %s, ignoring", self.state)
            return

        # Save active window BEFORE anything else — so we can paste into it later
        self.inserter.save_active_window()

        self.state = PipelineState.RECORDING
        self._recording_start_time = time.monotonic()
        self._extra_status = ""
        self.recorder.start()
        self._update_live()

        if self.cfg.feedback.beep_on_start:
            beep_start()

        logger.info("Recording started")

    def _on_hotkey_stop(self) -> None:
        """Called when hotkey signals end of recording."""
        if self.state != PipelineState.RECORDING:
            logger.warning("Hotkey stop pressed but state is %s, ignoring", self.state)
            return

        audio = self.recorder.stop()
        duration = time.monotonic() - self._recording_start_time

        if self.cfg.feedback.beep_on_stop:
            beep_stop()

        if len(audio) == 0:
            self._extra_status = "No audio captured"
            self.state = PipelineState.IDLE
            self._update_live()
            logger.warning("No audio captured")
            return

        audio_duration = len(audio) / self.cfg.audio.sample_rate
        self._extra_status = f"({audio_duration:.1f}s of audio)"
        self.state = PipelineState.RECOGNIZING
        self._update_live()

        logger.info("Recorded %.1fs (key held %.1fs), recognizing...", audio_duration, duration)

        loop = asyncio.get_event_loop()
        self._recognize_task = loop.create_task(self._recognize_and_insert(audio))

    async def _recognize_and_insert(self, audio) -> None:
        """Run recognition and insert text."""
        try:
            loop = asyncio.get_event_loop()
            language = self.cfg.general.language
            text = await loop.run_in_executor(
                None, self.recognizer.transcribe, audio, language,
            )

            if not text:
                self._extra_status = "No speech detected"
                self.state = PipelineState.IDLE
                self._update_live()
                return

            if self.cfg.feedback.print_text:
                # Temporarily pause live display to print result cleanly
                if self._live:
                    self._live.console.print(f"  [cyan]> {text}[/cyan]")

            self.state = PipelineState.INSERTING
            self._extra_status = f'"{text[:50]}..."' if len(text) > 50 else f'"{text}"'
            self._update_live()

            await loop.run_in_executor(None, self.inserter.insert_text, text)
            self._extra_status = f"Inserted: {len(text)} chars"

        except Exception as e:
            self._extra_status = f"Error: {e}"
            beep_error()
            logger.exception("Pipeline error")
        finally:
            self.state = PipelineState.IDLE
            self._update_live()

    async def run(self) -> None:
        """Run the pipeline. Blocks until stopped."""
        console.print(
            f"\n[bold green]AI-STT ready[/bold green] "
            f"| platform=[bold]{self.plat.value}[/bold] "
            f"| model=[bold]{self.cfg.general.model}[/bold] "
            f"| hotkey=[bold]{self.cfg.general.hotkey}[/bold] "
            f"| mode=[bold]{self.cfg.general.hotkey_mode}[/bold]"
        )

        mode_hint = (
            "hold the hotkey while speaking, release to recognize"
            if self.cfg.general.hotkey_mode == "hold"
            else "press hotkey to start, press again to stop"
        )
        console.print(f"[dim]{mode_hint}. Ctrl+C to quit.[/dim]\n")

        # Signal handlers: full support on Unix, limited on Windows
        loop = asyncio.get_event_loop()
        if platform_mod.system() != "Windows":
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, self.stop)
        else:
            signal.signal(signal.SIGINT, lambda *_: self.stop())

        # Live status line
        with Live(
            _render_status(PipelineState.IDLE),
            console=console,
            refresh_per_second=4,
            transient=False,
        ) as live:
            self._live = live
            await self.hotkey.listen()

    def stop(self) -> None:
        """Stop the pipeline gracefully."""
        self._live = None
        console.print("\n[dim]Shutting down...[/dim]")
        if self.recorder.is_recording:
            self.recorder.stop()
        self.hotkey.stop()
        self._stop_event.set()
