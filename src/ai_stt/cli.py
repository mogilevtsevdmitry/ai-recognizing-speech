"""Main CLI entry point for the stt command."""

import typer

from ai_stt.commands import config as config_cmd
from ai_stt.commands import devices as devices_cmd
from ai_stt.commands import info as info_cmd
from ai_stt.commands import listen as listen_cmd
from ai_stt.commands import model as model_cmd
from ai_stt.commands import setup as setup_cmd
from ai_stt.commands import test as test_cmd

app = typer.Typer(
    name="stt",
    help="Local speech-to-text utility. Record voice and insert text at cursor.",
    no_args_is_help=True,
)

app.add_typer(model_cmd.app, name="model", help="Manage speech recognition models.")
app.add_typer(config_cmd.app, name="config", help="View and edit configuration.")
app.command("listen")(listen_cmd.listen)
app.command("stop")(listen_cmd.stop)
app.command("status")(listen_cmd.status)
app.command("devices")(devices_cmd.devices)
app.command("test")(test_cmd.test)
app.command("setup")(setup_cmd.setup)
app.command("info")(info_cmd.info)


if __name__ == "__main__":
    app()
