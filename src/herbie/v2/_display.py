"""
How Herbie objects are shown.

:func:`view` and :func:`collection_view` gather the facts about an object.
Terminals (this module) and notebooks (:mod:`herbie.v2._html`) show those same
facts, so the two cannot disagree.

Nothing here uses the network: only what is already known is shown.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import polars as pl
from rich import box
from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from herbie.v2 import _http
from herbie.v2._base import clock, spans
from herbie.v2._console import console
from herbie.v2._contents import Contents, format_size, plural
from herbie.v2._inventory import read_index
from herbie.v2._sources import BucketSource, DirectorySource, GribSource

if TYPE_CHECKING:
    from herbie.v2._base import HerbieModel
    from herbie.v2._collection import HerbieCollection


State = Literal["saved", "found", "missing", "unsure", "unchecked"]

SYMBOLS: dict[State, str] = {
    "saved": "■",
    "found": "✓",
    "missing": "✗",
    "unsure": "?",
    "unchecked": "·",
}
WORDS: dict[State, str] = {
    "saved": "saved here",
    "found": "found",
    "missing": "not found",
    "unsure": "could not check",
    "unchecked": "not checked",
}
_COLOURS: dict[State, str] = {
    "saved": "green",
    "found": "green",
    "missing": "red",
    "unsure": "yellow",
    "unchecked": "dim",
}

LOOKED_UP = "looked up when it is needed"

# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceView:
    """What is known about one source."""

    name: str
    kind: str
    url: str
    """Empty if the name of the file is not known yet."""
    state: State
    size: int | None
    indexes: tuple[tuple[str, str, State], ...]
    """Ending, URL and state of each index file."""
    active: bool
    """True if this source is the one in use."""


@dataclass(frozen=True)
class OptionView:
    """One option of the model with its value here."""

    name: str
    value: str | None
    """None if it is not set."""
    description: str
    """What the value means."""
    help: str
    """What the option is for."""
    automatic: bool
    """True if the model chose the value."""
    choices: tuple[tuple[str, str], ...]
    """Every possible value with its description."""
    is_open: bool = False
    """True if other values than these are possible too."""

    @property
    def shown(self) -> str:
        """The value as text."""
        return "not set" if self.value is None else self.value


@dataclass(frozen=True)
class ModelView:
    """Everything there is to show about a model object."""

    name: str
    description: str
    run: datetime
    step: int
    valid: datetime
    state: State
    status: str
    """The state in words, such as ``Available from aws, 142.3 MB``."""
    notes: tuple[str, ...]
    """Reasons why the file may not exist."""
    options: tuple[OptionView, ...]
    """The options of this model."""
    common: tuple[OptionView, ...]
    """The options that every model has."""
    schedule: tuple[tuple[str, str], ...]
    sources: tuple[SourceView, ...]
    folder: Path
    files: tuple[tuple[str, str, int], ...]
    """Name, kind and size of each file on this computer."""
    contents: Contents | None
    """None if the index has not been read."""
    has_index: bool
    """False if the file must be downloaded to know what is in it."""
    code: tuple[tuple[str, str], ...]
    """What to type next, with an explanation."""
    links: tuple[tuple[str, str], ...]


def _state(model: HerbieModel, url: str) -> State:
    known = model._known(url)
    if known.exists is None:
        return "unsure" if url in model._checks else "unchecked"
    return "found" if known.exists else "missing"


def _source_view(model: HerbieModel, name: str) -> SourceView:
    source = model.SOURCES[name]
    kind, indexes = "Zarr", []
    if isinstance(source, DirectorySource):
        kind = "folder"
    elif isinstance(source, BucketSource):
        kind = "NetCDF"
    elif isinstance(source, GribSource):
        kind = "GRIB"
        for url in source.index_urls:
            ending = url.removeprefix(source.url)
            if ending == url:
                ending = "." + url.rpartition(".")[2]
            indexes.append((ending, url, _state(model, url)))
    state = _state(model, source.url)
    if state == "unchecked" and any(s == "found" for *_, s in indexes):
        state = "found"  # An index is only published next to its file.
    active = name in (model.grib_source, model.idx_source)
    return SourceView(
        name=name,
        kind=kind,
        url=source.url if model._is_located else "",
        state=state,
        size=model._known(source.url).size,
        indexes=tuple(indexes),
        active=active,
    )


def file_state(model: HerbieModel) -> tuple[State, SourceView | None]:
    """Return what is known about the file, and the source that has it."""
    sources = [_source_view(model, name) for name in model.SOURCES]
    if model._has_local_file():
        return "saved", None
    sources.sort(key=lambda source: not source.active)
    for source in sources:
        if source.state == "found":
            return "found", source

    states: set[State] = set()
    for source in sources:
        if source.state == "unchecked" and source.indexes:
            index_states = {state for *_, state in source.indexes}
            states.add(index_states.pop() if len(index_states) == 1 else "unchecked")
        else:
            states.add(source.state)
    if states == {"missing"}:
        return "missing", None
    return ("unsure" if "unsure" in states else "unchecked"), None


def _choices(model: HerbieModel, name: str) -> tuple[tuple[str, str], ...]:
    """Return the possible values, long lists of numbers as ``1–30``."""
    option = model.PARAMS[name]
    descriptions = option.get("descriptions", {})
    valid = list(option.get("valid") or descriptions)
    others: dict[Any, list[str]] = {}
    for alias, value in option.get("aliases", {}).items():
        others.setdefault(value, []).append(str(alias))

    numbers = [v for v in valid if type(v) is int and v not in descriptions]
    if len(numbers) <= 5:
        numbers = []
    choices = [(spans(numbers), "")] if numbers else []
    for value in valid:
        if value in numbers:
            continue
        text = descriptions.get(value, "")
        if value in others:
            also = f"also: {', '.join(others[value])}"
            text = f"{text} ({also})" if text else also
        choices.append((str(value), text))
    return tuple(choices)


def _options(model: HerbieModel) -> tuple[OptionView, ...]:
    views = []
    for name, option in model.PARAMS.items():
        value = model.params.get(name)
        views.append(
            OptionView(
                name=name,
                value=None if value is None else str(value),
                description=option.get("descriptions", {}).get(value, ""),
                help=option.get("help", ""),
                automatic=value is not None and name in model._automatic,
                choices=_choices(model, name),
                is_open="valid" not in option,
            )
        )
    return tuple(views)


def _common_options(model: HerbieModel) -> tuple[OptionView, ...]:
    """Return the options that every model has."""

    def option(name: str, value: object, text: str, *choices: str) -> OptionView:
        return OptionView(
            name=name,
            value=str(value),
            description="",
            help=text,
            automatic=False,
            choices=tuple((choice, "") for choice in choices),
            is_open=not choices,
        )

    return (
        option(
            "priority",
            ", ".join(model.priority),
            "Source, or list of sources, to use, in order",
            *model._all_sources,
        ),
        option("save_dir", model.save_dir, "Folder where files are saved"),
        option(
            "overwrite",
            model.overwrite,
            "Download again even if the file is already here",
            "True",
            "False",
        ),
        option("verbose", model.verbose, "Print progress and notices", "True", "False"),
    )


def _schedule(model: HerbieModel) -> tuple[tuple[str, str], ...]:
    rows = [("Runs", model.run_times.removeprefix("at "))]
    if model.file_time is not None:
        rows.insert(0, ("This file", f"{clock(model.file_time)} UTC"))
    if model.steps == [0]:
        rows.append(("Lead times", "none, this is an analysis"))
    elif model.steps:
        rows.append(("Lead times", f"{spans(model.steps)} hours"))
    if model.FIRST_RUN:
        rows.append(("Archive starts", f"{model.FIRST_RUN:%Y-%m-%d}"))
    if model.LAST_RUN:
        rows.append(("Last run", f"{model.LAST_RUN:%Y-%m-%d}"))
    return tuple(rows)


def _files(model: HerbieModel) -> tuple[tuple[str, str, int], ...]:
    return tuple(
        (path.name, kind, path.stat().st_size) for path, kind in model._saved_files()
    )


def _known_inventory(model: HerbieModel) -> pl.DataFrame | None:
    """Return the inventory if it was read before or is on this computer."""
    if "_index_df" in model.__dict__:
        return model._index_df
    index = model._local_index()
    if index is None:
        return None
    try:
        return read_index(index, str(model.local_path))
    except (OSError, ValueError, pl.exceptions.PolarsError):
        return None


def _constructor(model: HerbieModel) -> str:
    """Return the code that makes this object."""
    parts = [f'"{clock(model.date)}"']
    if model.steps != [0]:
        parts.append(f"step={model.step}")
    parts += [
        f'{name}="{value}"' if isinstance(value, str) else f"{name}={value!r}"
        for name, value in model.params.items()
        if name not in model._automatic
        and value != model.PARAMS.get(name, {}).get("default")
    ]
    return f"{type(model).__name__}({', '.join(parts)})"


def _quoted(search: str) -> str:
    return f'r"{search}"' if "\\" in search else f'"{search}"'


def _code(
    model: HerbieModel, state: State, contents: Contents | None
) -> tuple[tuple[str, str], ...]:
    first = (f"H = {_constructor(model)}", "this object")
    if contents is not None and contents.example:
        search = _quoted(contents.example)
        return (
            first,
            (f"H.inventory({search})", "look up fields"),
            (f"H.download({search})", "download only those"),
            (f"ds = H.xarray({search})", "open them with xarray"),
        )
    if state == "missing":
        look = ('H.resolve("all")', "look again at every source")
        if model.LAST_RUN or model.REPLACED_BY:
            return (first, look)
        return (
            first,
            look,
            (f"H = {type(model).__name__}.latest()", "the newest run there is"),
        )
    if any(isinstance(source, BucketSource) for source in model.SOURCES.values()):
        return (
            first,
            ("H.contents()", "list the variables, with one file for each"),
            ('H.resolve("all").status()', "see which sources have them"),
        )
    if not model._has_index and state != "saved":
        return (
            first,
            ('H.resolve("all").status()', "see which sources have it"),
            ("H.contents()", "list what is in it; takes a little longer here"),
            ("H.download()", "download the whole file"),
        )
    return (
        first,
        ("H.contents()", "list what is in the file"),
        ('H.resolve("all").status()', "see which sources have it"),
        ("H.download()", "download the whole file"),
    )


def _status(state: State, source: SourceView | None, size: int | None) -> str:
    """Return the state in words, such as ``Available from aws, 142.3 MB``."""
    amount = f", {format_size(size)}" if size else ""
    return {
        "saved": f"Downloaded{amount}",
        "found": f"Available from {source.name if source else ''}{amount}",
        "missing": "Not found",
        "unsure": "Could not check every source",
        "unchecked": "Not checked yet",
    }[state]


def view(model: HerbieModel) -> ModelView:
    """Gather what is known about a model object, without using the network."""
    state, source = file_state(model)
    size = source.size if source else None
    inventory = _known_inventory(model)
    files = _files(model)
    if state == "saved":
        size = model.local_path.stat().st_size
    contents = None
    if inventory is not None:
        contents = Contents(inventory, repr(model), file_size=size)

    return ModelView(
        name=model.MODEL_NAME,
        description=model.MODEL_DESCRIPTION,
        run=model.date,
        step=model.step,
        valid=model.valid_date,
        state=state,
        status=_status(state, source, size),
        notes=() if state in ("saved", "found") else tuple(model._reasons()),
        options=_options(model),
        common=_common_options(model),
        schedule=_schedule(model),
        sources=tuple(_source_view(model, name) for name in model.SOURCES),
        folder=model.local_path.parent,
        files=files,
        contents=contents,
        has_index=model._has_index or state == "saved",
        code=_code(model, state, contents),
        links=tuple(model.MODEL_WEBSITES.items()),
    )


# ---------------------------------------------------------------------------
# Many files
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FileView:
    """One of several files."""

    position: int
    """Its place in the collection, as in ``H[position]``."""
    run: datetime
    step: int
    options: tuple[tuple[str, str], ...]
    """The options that are not the same for every file."""
    state: State
    status: str
    sources: tuple[SourceView, ...]
    folder: Path
    files: tuple[tuple[str, str, int], ...]
    """Name, kind and size of each file on this computer."""


def file_views(collection: HerbieCollection, limit: int) -> list[FileView]:
    """Gather what is known about each of the first files, without the network."""
    varying = collection._varying()
    views = []
    for position, model in enumerate(collection.objects[:limit]):
        state, source = file_state(model)
        size = source.size if source else None
        if state == "saved":
            size = model.local_path.stat().st_size
        views.append(
            FileView(
                position=position,
                run=model.date,
                step=model.step,
                options=tuple((n, str(model.params.get(n))) for n in varying),
                state=state,
                status=_status(state, source, size),
                sources=tuple(_source_view(model, name) for name in model.SOURCES),
                folder=model.local_path.parent,
                files=_files(model),
            )
        )
    return views


@dataclass(frozen=True)
class CollectionView:
    """Everything there is to show about several files."""

    name: str
    description: str
    runs: tuple[datetime, ...]
    steps: tuple[int, ...]
    options: tuple[OptionView, ...]
    common: tuple[OptionView, ...]
    files: tuple[State, ...]
    states: dict[tuple[datetime, int], State]
    """For each run and lead time; "unsure" if its files, such as members, differ."""
    selection: str
    """What the last search found, or nothing."""
    code: tuple[tuple[str, str], ...]
    links: tuple[tuple[str, str], ...]

    @property
    def counts(self) -> list[tuple[State, int]]:
        """How many files are in each state."""
        counts = Counter(self.files)
        return [(state, counts[state]) for state in SYMBOLS if counts[state]]

    @property
    def status(self) -> str:
        """The counts in words."""
        parts = [f"{count:,} {WORDS[state]}" for state, count in self.counts]
        return f"{plural(len(self.files), 'file')}: {', '.join(parts)}"

    @property
    def run_text(self) -> str:
        """The first and last run."""
        first, last = min(self.runs), max(self.runs)
        if first == last:
            return f"{first:%Y-%m-%d %H:%M} UTC"
        return (
            f"{len(self.runs):,} from {first:%Y-%m-%d %H:%M} "
            f"to {last:%Y-%m-%d %H:%M} UTC"
        )

    @property
    def step_text(self) -> str:
        """The lead times in few words."""
        return f"{spans(self.steps)} hours"

    @property
    def checked(self) -> bool:
        """False if nothing is known about any file."""
        return set(self.files) != {"unchecked"}


def collection_view(collection: HerbieCollection) -> CollectionView:
    """Gather what is known about the files, without using the network."""
    objects = collection.objects
    first = objects[0]
    files = [file_state(model)[0] for model in objects]
    states: dict[tuple[datetime, int], State] = {}
    for model, state in zip(objects, files, strict=True):
        key = (model.date, model.step)
        states[key] = state if states.get(key, state) == state else "unsure"
    varying = {
        name: ", ".join(dict.fromkeys(str(m.params.get(name)) for m in objects))
        for name in collection._varying()
    }
    selection, search = "", None
    if found := collection._selection:
        selection, search = found.text, found.example
    example = _quoted(search) if search else '":TMP:2 m above ground:"'
    code = [
        ("H.contents()", "list what is in the files"),
        (f"H.inventory({example})", "look up fields in every file"),
        (f"H.download({example})", "download them, one file for each"),
        (
            f'H.write_grib("my.grib2", {example})',
            "or join them into one GRIB file",
        ),
        (f"ds = H.xarray({example})", "open them with xarray"),
    ]
    if isinstance(next(iter(first.SOURCES.values())), BucketSource):
        example = _quoted(search) if search else '"temperature"'
        code = [
            ("H.contents()", "list the variables"),
            (f"H.download({example})", "download them, one file for each"),
            (f"ds = H.xarray({example})", "open them with xarray"),
        ]
    return CollectionView(
        name=first.MODEL_NAME,
        description=first.MODEL_DESCRIPTION,
        runs=tuple(dict.fromkeys(model.date for model in objects)),
        steps=tuple(sorted({model.step for model in objects})),
        options=tuple(
            replace(o, value=varying[o.name], description="")
            if o.name in varying
            else o
            for o in _options(first)
        ),
        common=_common_options(first),
        files=tuple(files),
        states=states,
        selection=selection,
        code=tuple(code if search else code[:3]),
        links=tuple(first.MODEL_WEBSITES.items()),
    )


# ---------------------------------------------------------------------------
# Terminal
# ---------------------------------------------------------------------------


def _panel(
    title: str,
    description: str,
    content: Sequence[RenderableType],
    kind: str,
    files: int = 1,
) -> Panel:
    logo = Text()
    logo.append("▌", style="bold red on white")
    logo.append("▌", style="bold blue on #f0ead2")
    logo.append("Herbie", style="bold black on #f0ead2")
    logo.append(f" {title}", style="bold cyan")
    logo.append(f" — {description}" if description else "", style="dim italic")
    return Panel(
        Group(*content),
        title=logo,
        title_align="left",
        subtitle=f"[dim]{kind} · {plural(files, 'file')}[/dim]",
        subtitle_align="right",
        border_style="cyan",
        box=box.ROUNDED,
    )


def _status_line(state: State, text: str) -> Text:
    return Text(f"{SYMBOLS[state]} {text}", style=_COLOURS[state])


def _head(item: ModelView) -> list[RenderableType]:
    when = Text.assemble(
        ("Run ", "bold"),
        (f"{item.run:%Y-%m-%d %H:%M} UTC", "green"),
        ("  Lead time ", "bold"),
        (f"{item.step} h", "green"),
        ("  Valid ", "bold"),
        (f"{item.valid:%Y-%m-%d %H:%M} UTC", "green"),
    )
    return [
        when,
        _status_line(item.state, item.status),
        *(Text(f"  {note}", style="yellow") for note in item.notes),
    ]


def _simple_table(title: str, *headings: str) -> Table:
    table = Table(box=box.SIMPLE_HEAD, title=title, title_justify="left")
    table.title_style = "bold"
    for heading in headings:
        right = heading in ("Size", "Fields")
        table.add_column(
            heading,
            justify="right" if right else "left",
            no_wrap=right,
            overflow="fold",
        )
    return table


def _inline(options: Sequence[OptionView]) -> str:
    """Return the options that are set in one line."""
    return "  ".join(f"{o.name}={o.value}" for o in options if o.value is not None)


def _option_table(options: Sequence[OptionView]) -> Table:
    table = _simple_table("Options", "Option", "Value", "Possible values")
    for option in options:
        value = Text(option.shown, "dim" if option.value is None else "cyan")
        if option.automatic:
            value.append(" (automatic)", "dim")
        if option.description:
            value.append(f"\n{option.description}", "dim")

        names = [name for name, _ in option.choices]
        if len(names) > MAX_VALUES:
            names = [*names[:MAX_VALUES], f"and {len(names) - MAX_VALUES} more"]
        if option.is_open:
            names = [*names, "or any other" if names else "anything"]
        possible = Text(", ".join(names))
        if option.help:
            possible.append(f"\n{option.help}", "dim")
        table.add_row(Text(option.name), value, possible)
    return table


def _link(url: str) -> str:
    """Return the style of a link; a local path is not one, and can have spaces."""
    return f"link {url}" if _http.is_remote(url) else ""


def print_status(model: HerbieModel) -> None:
    """Print the status, options, sources and local files of a model object."""
    item = view(model)
    content = _head(item)
    content += [Text(), _option_table((*item.options, *item.common))]

    table = _simple_table("Sources", "Source", "", "Size", "Address")
    for source in item.sources:
        address = Text(LOOKED_UP, "dim")
        if source.url:
            address = Text(source.url, style=_link(source.url))
        for ending, url, state in source.indexes:
            if state != "missing":
                address.append(f" {ending}", style=f"cyan {_link(url)}".strip())
        table.add_row(
            Text(source.name + (" *" if source.active else ""), "bold cyan"),
            _status_line(source.state, WORDS[source.state]),
            format_size(source.size),
            address,
        )
    content.append(table)

    if item.files:
        table = _simple_table("Files on this computer", "File", "", "Size")
        for name, kind, size in item.files:
            table.add_row(Text(name, "yellow"), kind, format_size(size))
        content.append(table)
    content.append(Text(f"Folder: {item.folder}", style="dim"))
    console.print(_panel(item.name, item.description, content, "HerbieModel"))


def rich_panel(model: HerbieModel) -> Panel:
    """Return the short terminal view of a model object."""
    item = view(model)
    content = _head(item)
    if item.options:
        content.insert(1, Text(_inline(item.options), style="cyan"))
    if item.contents is not None:
        content.append(Text(f"Contents: {item.contents.summary}", style="dim"))
    return _panel(item.name, item.description, content, "HerbieModel")


def contents_table(contents: Contents) -> Table:
    """Return the contents of a file as a table for a terminal."""
    # Terminals are narrow, so the units go behind the name.
    headings = [heading for heading in contents.columns() if heading != "Units"]
    table = _simple_table(f"{contents.title}: {contents.summary}", *headings)
    table.columns[0].style = "bold cyan"
    table.columns[0].max_width = 18
    for row in contents.rows():
        if row["Units"]:
            row["Name"] += f" ({row['Units']})"
        table.add_row(*(Text(row[heading]) for heading in headings))
    return table


MAX_VALUES = 20
MAX_RUNS = 20
MAX_STEPS = 30


def collection_panel(collection: HerbieCollection, *, grid: bool = True) -> Panel:
    """Return the terminal view of several files."""
    item = collection_view(collection)
    options = _inline(item.options)
    content: list[RenderableType] = [
        Text.assemble(("Runs ", "bold"), (item.run_text, "green")),
        Text.assemble(("Lead times ", "bold"), (item.step_text, "green")),
        Text(options, style="cyan"),
        Text(item.status),
    ]
    if item.selection:
        content.append(Text(item.selection, style="dim"))
    if grid and item.checked:
        steps = item.steps[:MAX_STEPS]
        table = Table(box=box.SIMPLE_HEAD, padding=(0, 1, 0, 0))
        table.add_column("Run")
        for step in steps:
            table.add_column(str(step), justify="center", no_wrap=True)
        for run in item.runs[:MAX_RUNS]:
            cells = []
            for step in steps:
                state = item.states[run, step]
                cells.append(Text(SYMBOLS[state], style=_COLOURS[state]))
            table.add_row(f"{run:%Y-%m-%d %H:%M}", *cells)
        content.append(table)
        if len(item.runs) > MAX_RUNS or len(item.steps) > MAX_STEPS:
            content.append(
                Text(
                    f"Showing {min(len(item.runs), MAX_RUNS)} of {len(item.runs)} "
                    f"runs and {len(steps)} of {len(item.steps)} lead times.",
                    style="dim",
                )
            )
        key = "  ".join(f"{SYMBOLS[state]} {WORDS[state]}" for state, _ in item.counts)
        content.append(Text(key, style="dim"))
    return _panel(
        item.name, item.description, content, "HerbieCollection", len(item.files)
    )


def plain_text(item: Any) -> str:
    """Return what a terminal would show, without colours."""
    buffer = StringIO()
    width = max(console.width, 80)
    # In a notebook, Rich would show the item instead of writing it to the buffer.
    Console(
        file=buffer,
        width=width,
        color_system=None,
        highlight=False,
        force_jupyter=False,
    ).print(item)
    lines = [line.rstrip() for line in buffer.getvalue().splitlines()]
    return "\n".join(lines).strip("\n")
