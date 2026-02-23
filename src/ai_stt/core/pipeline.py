"""Pipeline: state machine orchestrating hotkey -> record -> recognize -> insert."""

from __future__ import annotations

import asyncio
import logging
import platform as platform_mod
import signal
import sys
from enum import Enum
from pathlib import Path

from rich.console import Console

from ai_stt.config.schema import AppConfig
from ai_stt.core.audio import AudioRecorder
from ai_stt.core.display import Platform, check_dependencies, detect_platform, get_install_command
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


class Pipeline:
    """Orchestrates the full speech-to-text pipeline."""

    def __init__(self, cfg: AppConfig, model_path: Path):
        self.cfg = cfg
        self.state = PipelineState.IDLE
        self._stop_event = asyncio.Event()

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

        self.recognizer = SpeechRecognizer(
            model_path=model_path,
            device=cfg.recognition.device,
            compute_type=cfg.recognition.compute_type,
            beam_size=cfg.recognition.beam_size,
            vad_filter=cfg.recognition.vad_filter,
            vad_min_silence_ms=cfg.recognition.vad_min_silence_ms,
        )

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

    def _on_hotkey_start(self) -> None:
        """Called when hotkey signals start of recording."""
        if self.state != PipelineState.IDLE:
            logger.warning("Hotkey start pressed but state is %s, ignoring", self.state)
            return

        self.state = PipelineState.RECORDING
        self.recorder.start()
        console.print("[bold green]Recording...[/bold green]", highlight=False)

    def _on_hotkey_stop(self) -> None:
        """Called when hotkey signals end of recording."""
        if self.state != PipelineState.RECORDING:
            logger.warning("Hotkey stop pressed but state is %s, ignoring", self.state)
            return

        self.state = PipelineState.RECOGNIZING
        audio = self.recorder.stop()

        if len(audio) == 0:
            console.print("[yellow]No audio captured.[/yellow]")
            self.state = PipelineState.IDLE
            return

        duration = len(audio) / self.cfg.audio.sample_rate
        console.print(f"[dim]Recorded {duration:.1f}s, recognizing...[/dim]")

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
                console.print("[yellow]No speech detected.[/yellow]")
                self.state = PipelineState.IDLE
                return

            if self.cfg.feedback.print_text:
                console.print(f"[cyan]> {text}[/cyan]")

            self.state = PipelineState.INSERTING
            await loop.run_in_executor(None, self.inserter.insert_text, text)

        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
            logger.exception("Pipeline error")
        finally:
            self.state = PipelineState.IDLE

    async def run(self) -> None:
        """Run the pipeline. Blocks until stopped."""
        console.print(
            f"[bold]AI-STT ready[/bold] "
            f"| platform={self.plat.value} "
            f"| hotkey={self.cfg.general.hotkey} "
            f"| mode={self.cfg.general.hotkey_mode}"
        )
        console.print("[dim]Press the hotkey to start/stop recording. Ctrl+C to quit.[/dim]")

        # Signal handlers: full support on Unix, limited on Windows
        loop = asyncio.get_event_loop()
        if platform_mod.system() != "Windows":
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, self.stop)
        else:
            signal.signal(signal.SIGINT, lambda *_: self.stop())

        await self.hotkey.listen()

    def stop(self) -> None:
        """Stop the pipeline gracefully."""
        console.print("\n[dim]Shutting down...[/dim]")
        if self.recorder.is_recording:
            self.recorder.stop()
        self.hotkey.stop()
        self._stop_event.set()
