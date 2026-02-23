"""Test command: record a short clip and transcribe it."""

from __future__ import annotations

import time
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from ai_stt.config.manager import load_config, models_dir
from ai_stt.models.downloader import is_model_downloaded

console = Console()


def test(
    duration: int = typer.Option(5, help="Recording duration in seconds"),
    model: Optional[str] = typer.Option(None, help="Model to use (default from config)"),
) -> None:
    """Record a test clip and transcribe it."""
    cfg = load_config()
    mdir = models_dir(cfg)
    model_name = model or cfg.general.model

    if not is_model_downloaded(model_name, mdir):
        from ai_stt.models.downloader import get_downloaded_models
        available = get_downloaded_models(mdir)
        console.print(
            f"[red]Model '{model_name}' is not downloaded.[/red]"
        )
        if available:
            console.print(
                f"[yellow]Downloaded models: {', '.join(available)}[/yellow]\n"
                f"Switch model:   [bold]stt model use {available[0]}[/bold]\n"
                f"Or use flag:    [bold]stt test --model {available[0]}[/bold]\n"
                f"Or download:    [bold]stt model download {model_name}[/bold]"
            )
        else:
            console.print(
                f"Download it first: [bold]stt model download {model_name}[/bold]"
            )
        raise typer.Exit(code=1)

    from ai_stt.core.audio import AudioRecorder
    from ai_stt.core.recognizer import SpeechRecognizer

    # Load model
    with Progress(
        SpinnerColumn(),
        TextColumn("[bold]Loading model..."),
        transient=True,
    ) as progress:
        progress.add_task("loading", total=None)
        recognizer = SpeechRecognizer(
            model_path=mdir / model_name,
            device=cfg.recognition.device,
            compute_type=cfg.recognition.compute_type,
            beam_size=cfg.recognition.beam_size,
            vad_filter=cfg.recognition.vad_filter,
            vad_min_silence_ms=cfg.recognition.vad_min_silence_ms,
        )

    # Record
    recorder = AudioRecorder(
        sample_rate=cfg.audio.sample_rate,
        channels=cfg.audio.channels,
    )

    console.print(f"[bold green]Recording for {duration} seconds... Speak now![/bold green]")
    recorder.start()

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold]Recording... {task.completed}/{task.total}s"),
    ) as progress:
        task = progress.add_task("recording", total=duration)
        for i in range(duration):
            time.sleep(1)
            progress.update(task, completed=i + 1)

    audio = recorder.stop()

    if len(audio) == 0:
        console.print("[red]No audio captured. Check your microphone.[/red]")
        raise typer.Exit(code=1)

    audio_duration = len(audio) / cfg.audio.sample_rate
    console.print(f"[dim]Captured {audio_duration:.1f}s of audio.[/dim]")

    # Transcribe
    with Progress(
        SpinnerColumn(),
        TextColumn("[bold]Transcribing..."),
        transient=True,
    ) as progress:
        progress.add_task("transcribing", total=None)
        text = recognizer.transcribe(audio, language=cfg.general.language)

    if text:
        console.print(f"\n[bold cyan]Result:[/bold cyan] {text}")
    else:
        console.print("[yellow]No speech detected in the recording.[/yellow]")
