"""The console that all of Herbie v2 prints to."""

from rich.console import Console

# One object, so that the command line tool can send every message to stderr.
console = Console()
