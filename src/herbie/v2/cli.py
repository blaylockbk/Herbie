"""
The ``herbie`` command.

Results go to stdout, so they can be piped to other programs. Progress, notices
and errors go to stderr. The exit code is 0 only if everything succeeded.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl
from rich import box
from rich.console import Console
from rich.table import Table

from herbie.v2._collection import HerbieCollection
from herbie.v2._console import console
from herbie.v2._errors import HerbieError
from herbie.v2._inventory import Search
from herbie.v2._namespace import Herbie
from herbie.v2._times import parse_date

if TYPE_CHECKING:
    from herbie.v2._base import HerbieModel

EXAMPLES = """
Examples:
  # Address of the latest HRRR surface file
  herbie data -m hrrr --latest

  # Fields in a RAP file that match a search
  herbie inventory -m rap -d 2026122312 --subset ":TMP:[0-9]+ mb"

  # Download part of several files
  herbie download -m hrrr -d "2026-12-23 00:00" "2026-12-23 06:00" -f 1 3 6 \\
      --subset ":[UV]GRD:10 m"

  # The same, joined into one GRIB file
  herbie download -m hrrr -d 2026-12-23 -f 1 3 6 --subset ":TMP:2 m" \\
      --combine temperature.grib2

  # All models, and the options of one model
  herbie list
  herbie list gefs
  herbie download -m gefs -d 2026-12-23 --member 5 --where variable=TMP
"""

# v1 names that are written differently in v2, or are an option there.
OLD_NAMES: dict[str, tuple[str, dict[str, str]]] = {
    "ecmwf": ("IFS", {}),
    "graphcast": ("GraphCastGFS", {}),
    "navgemnomads": ("NAVGEM", {}),
    "rapncei": ("RAPHistorical", {}),
    "rtmagu": ("RTMA", {"domain": "guam"}),
    "rtmahi": ("RTMA", {"domain": "hawaii"}),
    "rtmapr": ("RTMA", {"domain": "puertorico"}),
    "urmaak": ("URMA", {"domain": "alaska"}),
    "urmahi": ("URMA", {"domain": "hawaii"}),
    "urmapr": ("URMA", {"domain": "puertorico"}),
}


class _UsageError(Exception):
    """The command was not written correctly."""


# ---------------------------------------------------------------------------
# Reading the command
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    when = shared.add_mutually_exclusive_group(required=True)
    when.add_argument(
        "-d",
        "--date",
        nargs="+",
        help="model run, or several: 2026122312, 2026-12-23 or '2026-12-23 12:00'",
    )
    when.add_argument(
        "--latest", action="store_true", help="use the newest run that is available"
    )
    shared.add_argument(
        "-m",
        "--model",
        default="hrrr",
        help="model name, in any letter case; see 'herbie list' (default: hrrr)",
    )
    shared.add_argument("--product", help="which file of the model (default: its own)")
    shared.add_argument(
        "-f",
        "--step",
        "--fxx",
        nargs="+",
        dest="step",
        help="lead time in hours, or several (default: the first one)",
    )
    shared.add_argument(
        "-p", "--priority", nargs="+", help="sources to use, in this order"
    )
    shared.add_argument("--verbose", action="store_true", help="say more on stderr")

    select = argparse.ArgumentParser(add_help=False)
    select.add_argument(
        "--subset",
        metavar="SEARCH",
        help="only fields matching this regular expression, such as ':TMP:2 m'",
    )
    select.add_argument(
        "--where",
        nargs="+",
        default=[],
        metavar="COLUMN=VALUE",
        help="only fields with this value in an inventory column, such as "
        "variable=TMP or variable=TMP,RH",
    )

    parser = argparse.ArgumentParser(
        prog="herbie",
        description="Find, inspect and download weather model data.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-v", "--version", action="store_true", help="show the version")
    parser.add_argument(
        "--show-versions",
        "--show_versions",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add(name: str, text: str, run: Callable, *parents: argparse.ArgumentParser):
        command = commands.add_parser(
            name,
            help=text,
            description=text + ".",
            parents=parents,
            epilog="The model's own options, such as --member, can be added too; "
            "'herbie list NAME' shows them."
            if parents
            else None,
        )
        command.set_defaults(run=run)
        return command

    add("data", "Print the address of the GRIB file", _data, shared)
    add("index", "Print the address of the index file", _index, shared)
    add("inventory", "Print the fields in the file", _inventory, shared, select)
    download = add("download", "Download a file or part of it", _save, shared, select)
    download.add_argument(
        "-o",
        "--save_dir",
        "--save-dir",
        type=Path,
        help="folder for the files (default: ~/herbie-data, or the setting in "
        "herbie.toml)",
    )
    download.add_argument(
        "--overwrite", action="store_true", help="download again what is already here"
    )
    download.add_argument(
        "--combine", type=Path, metavar="FILE", help="join everything into one file"
    )
    download.add_argument(
        "--partition-by",
        nargs="+",
        metavar="COLUMN",
        help="make one file for each value of these inventory columns, such as step, "
        "member, variable or date; --combine FILE sets the start of their names",
    )
    add("sources", "Print every possible address as JSON", _sources, shared)
    add("status", "Check every source and show which has the file", _status, shared)
    models = add("list", "List the models, or the options of one model", _list)
    models.add_argument("name", nargs="?", help="model name")
    text = "Show the versions of Herbie and the packages it can use"
    add("show-versions", text, _show_versions)
    commands.add_parser("plot", help="not available yet").set_defaults(run=_plot)
    return parser


def _find_model(name: str) -> tuple[type[HerbieModel], dict[str, str]]:
    """Return the model class for a name, and options that the name implies."""
    plain = name.lower().replace("_", "").replace("-", "")
    options: dict[str, str] = {}
    if plain in OLD_NAMES:
        plain, options = OLD_NAMES[plain]
    for known in Herbie.available_models():
        if known.lower().replace("_", "") == plain.lower():
            return Herbie[known], dict(options)
    raise KeyError(name)


def _model_options(model: type[HerbieModel], extra: Sequence[str]) -> dict[str, Any]:
    """Turn ``--member 5`` into ``{"member": 5}``; the model checks the values."""
    options: dict[str, Any] = {}
    waiting = list(extra)
    while waiting:
        flag, has_value, value = waiting.pop(0).partition("=")
        if not flag.startswith("--"):
            raise _UsageError(f"unexpected {flag!r}")
        if not has_value:
            if not waiting or waiting[0].startswith("--"):
                raise _UsageError(f"{flag} needs a value")
            value = waiting.pop(0)
        name = flag[2:].replace("-", "_")
        options[name] = _convert(model, name, value)
    return options


def _convert(model: type[HerbieModel], name: str, value: str) -> Any:
    option = model.PARAMS.get(name, {})
    if value in option.get("valid", ()) or not value.isdigit():
        return value
    # Without a list of values, only names such as "variable" are text.
    if "valid" not in option and isinstance(option.get("default"), str):
        return value
    return int(value)


def _objects(args: argparse.Namespace) -> list[HerbieModel]:
    """Return one model object for each date and lead time."""
    options = args.options | {"product": args.product, "priority": args.priority}
    options |= {
        "save_dir": getattr(args, "save_dir", None),
        "overwrite": getattr(args, "overwrite", False) or None,
        "verbose": args.verbose or args.command == "download",
    }
    if args.latest:
        return [args.cls.latest(step, **options) for step in args.step or [None]]
    return list(args.cls(args.date, step=args.step, **options))


def _search(args: argparse.Namespace) -> Search | None:
    """Combine ``--subset`` and ``--where``."""
    parts: list[str | pl.Expr] = [args.subset] if args.subset else []
    for item in args.where:
        column, equals, values = item.partition("=")
        if not equals or not column:
            raise _UsageError(f"--where needs COLUMN=VALUE, not {item!r}")
        parts.append(pl.col(column).cast(pl.String).is_in(values.split(",")))
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else parts


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _each(args: argparse.Namespace, action: Callable[[HerbieModel], str]) -> int:
    """Print a result for every file. One failure does not stop the others."""
    failed = 0
    for model in _objects(args):
        try:
            print(action(model), flush=True)
        except HerbieError as error:
            _complain(error)
            failed = 1
    return failed


def _data(args: argparse.Namespace) -> int:
    def address(model: HerbieModel) -> str:
        if model._find_grib() is None:
            raise model._not_found("GRIB file", list(model._checks))
        return str(model.grib)

    return _each(args, address)


def _index(args: argparse.Namespace) -> int:
    def address(model: HerbieModel) -> str:
        if model._find_index() is None:
            raise model._not_found("index", list(model._checks))
        return str(model.idx)

    return _each(args, address)


def _inventory(args: argparse.Namespace) -> int:
    search = _search(args)

    def table(model: HerbieModel) -> str:
        df = model.inventory(search)
        if df.is_empty():
            raise HerbieError(f"no fields matched in {model!r}")
        with pl.Config(
            tbl_rows=-1,
            tbl_cols=-1,
            tbl_width_chars=10_000,
            fmt_str_lengths=1_000,
            tbl_formatting="NOTHING",
            tbl_hide_column_data_types=True,
            tbl_hide_dataframe_shape=True,
        ):
            return str(df.drop("source", strict=False))

    return _each(args, table)


def _save(args: argparse.Namespace) -> int:
    search = _search(args)
    if args.combine is None and args.partition_by is None:
        return _each(args, lambda model: str(model.download(search)))
    if search is None:
        raise _UsageError("--combine and --partition-by need --subset or --where")

    try:
        paths = HerbieCollection(_objects(args)).download(
            search,
            write_to=args.combine,
            partition_by=args.partition_by,
            overwrite=args.overwrite,
            # A file that lacks some of the requested runs must not look complete.
            errors="raise",
        )
    except FileExistsError as error:
        text = str(error).replace("overwrite=True", "--overwrite")
        raise _UsageError(text) from None
    for path in paths if isinstance(paths, list) else [paths]:
        print(path)
    return 0


def _sources(args: argparse.Namespace) -> int:
    for model in _objects(args):
        model._locate()
        if not model._is_located:
            raise model._not_found("GRIB file", [])
        urls = {name: source.url for name, source in model.SOURCES.items()}
        print(json.dumps(urls, indent=2))
    return 0


def _status(args: argparse.Namespace) -> int:
    missing = 0
    for model in _objects(args):
        model.resolve("all")
        console.stderr = False  # Here the table is the result.
        model.status()
        console.stderr = True
        missing |= model.grib is None
    return int(missing)


def _list(args: argparse.Namespace) -> int:
    out = Console()
    if args.name is None:
        table = Table(box=box.SIMPLE_HEAD)
        table.add_column("Model", style="bold cyan")
        table.add_column("Description")
        table.add_column("Options", style="dim")
        for name in Herbie.available_models():
            model = Herbie[name]
            table.add_row(name, model.MODEL_DESCRIPTION, ", ".join(model.PARAMS))
        out.print(table)
        return 0

    try:
        model, _ = _find_model(args.name)
    except KeyError:
        raise _UsageError(_unknown_model(args.name)) from None
    out.print(f"[bold cyan]{model.__name__}[/]  {model.MODEL_DESCRIPTION}")
    for name, option in model.PARAMS.items():
        about = f": {option['help']}" if "help" in option else ""
        table = Table(
            box=box.SIMPLE_HEAD, title=f"--{name}{about}", title_justify="left"
        )
        table.add_column("Value", style="cyan", no_wrap=True)
        table.add_column("Meaning")
        default, notes = option.get("default"), option.get("descriptions", {})
        for value in _shorten(list(option.get("valid", notes))):
            mark = " (default)" if value == default else ""
            table.add_row(f"{value}{mark}", notes.get(value, ""))
        if "valid" not in option:
            other = "any other" if notes else "anything"
            usual = f" (default: {default})" if default and not notes else ""
            table.add_row(other + usual)
        out.print(table)
    for label, url in model.MODEL_WEBSITES.items():
        out.print(f"[dim]{label}:[/] {url}", soft_wrap=True)
    return 0


def _shorten(values: Sequence[Any]) -> list[Any]:
    """Write a long run of numbers as ``1–30``."""
    numbers = [v for v in values if isinstance(v, int)]
    if len(numbers) < 8:
        return list(values)
    rest = [v for v in values if not isinstance(v, int)]
    return [numbers[0], f"{numbers[1]}–{numbers[-1]}", *rest]


def _show_versions(args: argparse.Namespace) -> int:
    from herbie.show_versions import show_versions

    show_versions()
    return 0


def _plot(args: argparse.Namespace) -> int:
    raise _UsageError("plotting is not available yet; contributions are welcome")


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


def _complain(message: object) -> None:
    print(f"herbie: {message}", file=sys.stderr, flush=True)


def _unknown_model(name: str) -> str:
    return f"no model is named {name!r}. Models: {', '.join(Herbie.available_models())}"


def _use_v1(name: str) -> bool:
    """Return True if only Herbie v1 has this model."""
    # It may print a notice about its settings, which is not a result.
    with contextlib.redirect_stdout(sys.stderr):
        import herbie.models

    return name.isidentifier() and hasattr(herbie.models, name.lower())


def _run_v1(args: argparse.Namespace) -> int:
    """Run the same command with the v1 tool."""
    from herbie.cli import main as run

    if args.latest:
        raise _UsageError(f"--latest is not possible for {args.model}")
    # It does not know --step, and cannot read dates such as 2026122312.
    renamed = {day: f"{parse_date(day):%Y-%m-%dT%H:%M}" for day in args.date}
    renamed["--step"] = "--fxx"
    before = sys.argv
    sys.argv = [renamed.get(item, item) for item in before]
    try:
        run()
    finally:
        sys.argv = before
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``herbie`` command and return its exit code."""
    # Characters such as "–" must not stop the command on older Windows consoles.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")

    parser = _parser()
    args, extra = parser.parse_known_args(argv)
    if args.version:
        print(version("herbie-data"))
        return 0
    if args.show_versions:
        return _show_versions(args)
    if args.command is None:
        parser.print_help()
        return 1

    run: Callable[[argparse.Namespace], int] = args.run
    to_stderr = console.stderr
    console.stderr = True
    try:
        if hasattr(args, "model"):
            try:
                args.cls, implied = _find_model(args.model)
            except KeyError:
                if argv is None and _use_v1(args.model):
                    _complain(f"{args.model} is only in Herbie v1; using that.")
                    return _run_v1(args)
                raise _UsageError(_unknown_model(args.model)) from None
            args.options = implied | _model_options(args.cls, extra)
        elif extra:
            raise _UsageError(f"unexpected {' '.join(extra)!r}")
        return run(args)
    except HerbieError as error:
        _complain(error)
        return 1
    except (_UsageError, TypeError, ValueError, pl.exceptions.PolarsError) as error:
        _complain(error)
        return 2
    except BrokenPipeError:
        # The reader, such as "head", has seen enough.
        sys.stderr.close()
        return 0
    except KeyboardInterrupt:
        _complain("stopped")
        return 130
    finally:
        console.stderr = to_stderr
