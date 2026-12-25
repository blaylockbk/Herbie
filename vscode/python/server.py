"""
Answer the questions of the VS Code extension about Herbie.

The extension starts this file with ``uvx``. Each request is one line of JSON on
stdin, ``{"id": 1, "method": "models", "params": {}}``, and each answer is one
line on stdout with the same ``id`` and a ``result`` or an ``error``. A line
with an ``event`` reports progress. Everything else is printed to stderr.
"""

from __future__ import annotations

import html
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
import threading
import traceback
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, unquote, urlsplit

PROTOCOL = 1

# Servers with a web page for each folder. Reading one page is much kinder to
# them than asking for every file, and NOMADS blocks clients that ask too often.
LISTED_AS_HTML = {
    "nomads.ncep.noaa.gov",
    "ftpprd.ncep.noaa.gov",
    "www.ncei.noaa.gov",
    "data.ecmwf.int",
    "dd.weather.gc.ca",
}
MAX_PAGES = 10
GIVE_UP_AFTER = 3
"""Failed requests before a server is taken to be down."""


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


def plain(value: Any) -> Any:
    """Return a value that JSON can hold."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def summary(model: type) -> list[str]:
    """Return the paragraphs that say what a model is, from its docstring."""
    text = inspect.cleandoc(model.__doc__ or "")
    # Leave out the parameters, examples and notes for people who write Python.
    text = re.split(r"\n(?=[^\n]+\n-{3,})|\n(?=\.\. )", text)[0]
    text = text.replace("``", "")
    return [" ".join(part.split()) for part in text.split("\n\n") if part.strip()]


def list_models(_: dict) -> dict:
    """Describe every model and its options."""
    import herbie
    from herbie.v2 import Herbie
    from herbie.v2._config import CONFIG

    models = []
    for name in Herbie.available_models():
        model = Herbie[name]
        options = [
            {
                "name": key,
                "default": plain(option.get("default")),
                "values": [plain(v) for v in option["valid"]]
                if "valid" in option
                else None,
                "descriptions": {
                    str(k): v for k, v in option.get("descriptions", {}).items()
                },
                "help": option.get("help", ""),
            }
            for key, option in model.PARAMS.items()
        ]
        models.append(
            {
                "name": name,
                "description": model.MODEL_DESCRIPTION,
                "about": summary(model),
                "options": options,
                "websites": dict(model.MODEL_WEBSITES),
                "lastRun": f"{model.LAST_RUN:%Y-%m-%d}" if model.LAST_RUN else None,
                "firstRun": f"{model.FIRST_RUN:%Y-%m-%d}" if model.FIRST_RUN else None,
                "replacedBy": model.REPLACED_BY,
            }
        )
    return {
        "models": models,
        "saveDir": CONFIG["save_dir"],
        "version": str(herbie.__version__),
    }


def make(p: dict, run: datetime | str, step: int | None, **more: Any) -> Any:
    """Return the Herbie object for a request."""
    from herbie.v2 import Herbie

    if p.get("saveDir"):
        more.setdefault("save_dir", p["saveDir"])
    return Herbie[p["model"]](
        run, step, verbose=False, **(p.get("options") or {}), **more
    )


# ---------------------------------------------------------------------------
# Which files exist
# ---------------------------------------------------------------------------


def parse_steps(text: str) -> list[int]:
    """Read lead times such as ``0-48/3, 60``."""
    steps: set[int] = set()
    for part in re.split(r"[\s,]+", text.strip()):
        match = re.fullmatch(r"(\d+)(?:-(\d+)(?:/(\d+))?)?", part)
        if match is None:
            raise ValueError(
                f"Cannot read lead times {text!r}. Write them like 0-48/3 or 0, 6, 12."
            )
        first, last, every = (int(item) if item else None for item in match.groups())
        steps.update(range(first, (first if last is None else last) + 1, every or 1))
    if len(steps) > 1000:
        raise ValueError("Those are more than 1000 lead times. Choose fewer.")
    return sorted(steps)


class Files:
    """Finds out which addresses exist, with as few requests as possible."""

    def __init__(self) -> None:
        self._pages: dict[str, set[str] | None] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._failures: Counter[str] = Counter()

    def exist(self, urls: Iterable[str]) -> dict[str, bool | None]:
        """Return True, False, or None if the server could not be asked."""
        folders: defaultdict[str, list[str]] = defaultdict(list)
        for url in dict.fromkeys(urls):
            folders[urlsplit(url).netloc].append(url)
        answer: dict[str, bool | None] = {}
        for host, group in folders.items():
            if host in LISTED_AS_HTML:
                answer |= self._from_pages(group)
            elif len(group) > 2 and (found := self._from_bucket(host, group)):
                answer |= found
            else:
                answer |= self._one_by_one(host, group)
        return answer

    def _one_by_one(self, host: str, urls: list[str]) -> dict[str, bool | None]:
        from herbie.v2 import _http

        def ask(url: str) -> bool | None:
            if self._failures[host] >= GIVE_UP_AFTER:
                return None
            exists = _http.check(url).exists
            if exists is None:
                self._failures[host] += 1
            return exists

        with ThreadPoolExecutor(8) as pool:
            return dict(zip(urls, pool.map(ask, urls), strict=True))

    def _from_bucket(self, host: str, urls: list[str]) -> dict[str, bool | None] | None:
        """List a bucket of Amazon or Google; None if it cannot be listed."""
        path = [unquote(urlsplit(url).path.lstrip("/")) for url in urls]
        if host == "storage.googleapis.com":
            bucket = path[0].partition("/")[0]
            root = f"https://{host}/{bucket}"
            path = [item.partition("/")[2] for item in path]
        elif re.search(r"\.s3[.-].*amazonaws\.com$", host):
            root = f"https://{host}/"
        else:
            return None

        from herbie.v2 import _http
        from herbie.v2._errors import HerbieError

        prefix = os.path.commonprefix(path)
        if prefix.count("/") == 0:
            return None  # This could be the whole bucket.
        there: set[str] = set()
        base = f"{root}?list-type=2&prefix={quote(prefix, safe='')}"
        more = ""
        for _ in range(MAX_PAGES):
            try:
                page = _http.get_text(base + more)
            except HerbieError:
                return None
            there.update(
                html.unescape(k) for k in re.findall(r"<Key>(.*?)</Key>", page)
            )
            token = re.search(
                r"<NextContinuationToken>(.*?)</NextContinuationToken>", page
            )
            if token is None:
                return {u: p in there for u, p in zip(urls, path, strict=True)}
            more = f"&continuation-token={quote(html.unescape(token[1]), safe='')}"
        return None

    def _from_pages(self, urls: list[str]) -> dict[str, bool | None]:
        answer: dict[str, bool | None] = {}
        for url in urls:
            folder, _, name = url.rstrip("/").rpartition("/")
            with self._locks[folder]:
                if folder not in self._pages:
                    self._pages[folder] = self._read_page(folder + "/")
            names = self._pages[folder]
            answer[url] = None if names is None else unquote(name) in names
        return answer

    @staticmethod
    def _read_page(folder: str) -> set[str] | None:
        from herbie.v2 import _http
        from herbie.v2._errors import DataNotFoundError, HerbieError

        try:
            page = _http.get_text(folder)
        except DataNotFoundError:
            return set()
        except HerbieError:
            return None
        links = re.findall(r"""href\s*=\s*["']([^"'?#]+)""", page, re.IGNORECASE)
        return {
            unquote(html.unescape(link)).rstrip("/").rpartition("/")[2]
            for link in links
        }


class Grid:
    """Shows which runs and lead times of a model are available."""

    def __init__(self) -> None:
        self._newest = 0

    def begin(self) -> int:
        """Return a number for a new request, and stop the one before it."""
        self._newest += 1
        return self._newest

    def __call__(self, p: dict, tell: Callable[[dict], None]) -> dict:
        """Check a few days of runs, and tell about each run as it is done."""
        end = datetime.strptime(p["date"], "%Y-%m-%d")
        days = [end - timedelta(days=back) for back in range(max(1, int(p["days"])))]
        now = datetime.now(UTC).replace(tzinfo=None)
        chosen = parse_steps(p["steps"]) if p.get("steps") else None

        first = make(p, days[0], chosen[0] if chosen else None)
        providers = list(first.SOURCES)
        provider = p.get("provider") or providers[0]
        order = providers if provider == "any" else [provider]
        runs = [
            run
            for day in days
            for hour in sorted(first.cycles, reverse=True)
            for minute in sorted(first.minutes, reverse=True)
            if (run := day + timedelta(hours=hour, minutes=minute)) <= now
        ]
        steps = {run: chosen or make(p, run, None).steps for run in runs}
        guessed = any(value is None for value in steps.values())
        steps = {run: value or [first.step] for run, value in steps.items()}
        tell(
            {
                "providers": providers,
                "provider": provider,
                "runs": [f"{run:%Y-%m-%d %H:%M}" for run in runs],
                "steps": sorted({s for value in steps.values() for s in value}),
                "stepsUnknown": guessed,
            }
        )

        files = Files()
        with ThreadPoolExecutor(8) as pool:
            jobs = [
                pool.submit(self._one_run, p, run, steps[run], order, files)
                for run in runs
            ]
            for job in as_completed(jobs):
                if (result := job.result()) is not None:
                    tell(result)
        return {"stopped": self._newest != p["token"]}

    def _one_run(
        self, p: dict, run: datetime, steps: list[int], order: list[str], files: Files
    ) -> dict | None:
        if self._newest != p["token"]:
            return None  # The user has asked for something else by now.
        cells: dict[int, str] = {}
        where: dict[int, str] = {}
        models = {}
        for step in steps:
            try:
                models[step] = make(p, run, step)
            except ValueError:
                cells[step] = "missing"
        for provider in order:
            urls = {
                step: model.SOURCES[provider].url
                for step, model in models.items()
                if cells.get(step) != "available" and provider in model.SOURCES
            }
            answers = files.exist(urls.values())
            for step, url in urls.items():
                exists = answers[url]
                if exists:
                    cells[step], where[step] = "available", provider
                elif exists is None:
                    cells[step] = "unknown"
                else:
                    cells.setdefault(step, "missing")
        for step in models:
            cells.setdefault(step, "missing")
        local = [step for step, model in models.items() if model.local_path.is_file()]
        return {
            "run": f"{run:%Y-%m-%d %H:%M}",
            "cells": cells,
            "where": where,
            "local": local,
        }


# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------


def one_file(p: dict, **more: Any) -> Any:
    """Return the Herbie object for the file the user clicked."""
    if p.get("provider") and p["provider"] != "any":
        more["priority"] = [p["provider"]]
    return make(p, p["run"], p["step"], **more)


def describe(p: dict) -> dict:
    """Return the addresses of a file. This does not use the network."""
    model = make(p, p["run"], p["step"])
    return {
        "valid": f"{model.valid_date:%Y-%m-%d %H:%M}",
        "sources": [
            {
                "name": name,
                "url": source.url,
                "index": next(iter(getattr(source, "index_urls", [])), None),
            }
            for name, source in model.SOURCES.items()
        ],
        "localPath": str(model.local_path),
        "isLocal": model.local_path.is_file(),
    }


def check(p: dict) -> dict:
    """Ask one server about one file."""
    from herbie.v2 import _http

    result = _http.check(p["url"])
    return {"exists": result.exists, "size": result.size, "detail": result.detail}


def field_rows(df: Any) -> Iterator[dict]:
    """Yield the fields of an inventory, with readable names."""
    from herbie.v2._contents import _centres, _level, name_of

    df = df.with_columns(_level(df).alias("_level_text"))
    centres = _centres(df)
    by_file = "filename" in df.columns
    names: dict[str, tuple[str, str]] = {}
    # Such as the threshold of a probability, a percentile or a member.
    details = [c for c in df.columns if re.fullmatch(r"field_\d+|threshold", c)]
    details += ["number", "member", "percentile", "probability", "type"]
    for row in df.iter_rows(named=True):
        variable = row.get("variable") or row.get("param") or row.get("filename") or "?"
        if variable not in names:
            names[variable] = name_of(variable, centres)
        name, units = names[variable]
        time = row.get("forecast_time")
        extra = [row.get(c) for c in details]
        yield {
            "column": "filename" if by_file else "grib_message",
            "value": row["filename"] if by_file else row["grib_message"],
            "sub": row.get("submessage") or 1,
            "variable": variable,
            "level": row["_level_text"] or "",
            "time": time if isinstance(time, str) else "",
            "extra": " ".join(str(item) for item in extra if item),
            "name": name,
            "units": units,
        }


# Both parts of the wind, by the names of NCEP, ECMWF and Canada, and the height
# if the name has it.
WINDS = {
    "UGRD": ("VGRD", ""),
    "u": ("v", ""),
    "10u": ("10v", "10 m above ground"),
    "100u": ("100v", "100 m above ground"),
    "200u": ("200v", "200 m above ground"),
    "WindU": ("WindV", ""),
}
SPEEDS = {"WIND", "WindSpeed", "ws", "10si"}
DIRECTIONS = {"WDIR", "WindDir", "wdir"}


def with_wind(fields: list[dict]) -> list[dict]:
    """Add wind speed and direction wherever the file has both parts of the wind."""

    def key(field: dict, variable: str) -> tuple:
        return variable, field["level"], field["time"], field["extra"]

    known = {key(field, field["variable"]): field for field in fields}
    result = []
    for u in fields:
        result.append(u)
        partner, level = WINDS.get(u["variable"], ("", ""))
        v = known.get(key(u, partner))
        if v is None:
            continue
        for name, kind, units, there in (
            ("Wind speed", "speed", "m s-1", SPEEDS),
            ("Wind direction", "direction", "°", DIRECTIONS),
        ):
            if any(key(u, item) in known for item in there):
                continue  # The file has it already.
            values = list(dict.fromkeys([u["value"], v["value"]]))
            result.append(
                {
                    **u,
                    "value": values,
                    "variable": name,
                    "level": level or u["level"],
                    "name": f"derived from {u['variable']} and {v['variable']}",
                    "units": units,
                    "derived": kind,
                    "parts": [u, v],
                }
            )
    return result


def wind_levels(fields: list[dict]) -> list[dict]:
    """List where the file has both parts of the wind, for wind barbs."""

    def key(field: dict, variable: str) -> tuple:
        return variable, field["level"], field["time"], field["extra"]

    known = {key(field, field["variable"]): field for field in fields}
    found = []
    for u in fields:
        partner, level = WINDS.get(u["variable"], ("", ""))
        if (v := known.get(key(u, partner))) is not None:
            found.append({"level": level or u["level"], "u": u, "v": v})
    count = Counter(item["level"] for item in found)
    for item in found:
        if count[item["level"]] > 1:  # Such as an average, or another member.
            more = [item["u"]["time"], item["u"]["extra"]]
            item["level"] = " · ".join([item["level"], *filter(None, more)])
    return list({item["level"]: item for item in found}.values())


def inventory(p: dict) -> dict:
    """List the fields of a file, and those that can be derived from them."""
    import special

    fields = list(field_rows(one_file(p).inventory()))
    return {
        "fields": with_wind(fields),
        "winds": wind_levels(fields),
        "specials": list(special.available(fields)),
    }


# ---------------------------------------------------------------------------
# Map
# ---------------------------------------------------------------------------

_drawing = threading.Lock()  # Neither ecCodes nor Matplotlib likes threads.
_previews = tempfile.TemporaryDirectory(
    prefix="herbie-preview-", ignore_cleanup_errors=True
)


def data_arrays(data: Any) -> list[Any]:
    """Return every field in what Herbie opened."""
    if hasattr(data, "subtree"):
        return [
            node.dataset[name]
            for node in data.subtree
            for name in node.dataset.data_vars
        ]
    return [data[name] for name in data.data_vars]


def read_layer(p: dict, field: dict) -> Any:
    """Get one field of a file, as a layer on a map."""
    import maps
    import polars as pl

    from herbie.v2._xarray import _CFGRIB_READ_KEYS

    model = one_file(p)
    if not model.local_path.is_file():
        model = one_file(p | {"saveDir": _previews.name})
    search = pl.col(field["column"]) == field["value"]
    model.download(search)
    keys = [*_CFGRIB_READ_KEYS, *maps.READ_KEYS]
    with _drawing:
        data = model.xarray(
            search, remove_grib=False, backend_kwargs={"read_keys": keys}
        )
        arrays = data_arrays(data.load())
        if not arrays:
            raise ValueError("The file has no field that can be shown.")
        # A message can hold several fields, such as both parts of the wind.
        da = arrays[min(field.get("sub", 1), len(arrays)) - 1]
        if len(arrays) > 1:
            first = re.sub(r"[\d_]|Wind", "", field["variable"])[:1].lower()
            da = next((a for a in arrays if str(a.name).lower()[:1] == first), da)
        return maps.layer(da)


class Layers:
    """Keeps the fields that were used last, so that only the first look is slow."""

    LIMIT = 16

    def __init__(self) -> None:
        self._layers: OrderedDict[str, Future] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, p: dict, field: dict) -> Any:
        """Return a field, also one that is derived from others."""
        choice = {k: p.get(k) for k in ("model", "options", "provider", "run", "step")}
        wanted = [
            field.get(k) for k in ("column", "value", "sub", "variable", "limits")
        ]
        name = json.dumps([choice, wanted], sort_keys=True)
        with self._lock:
            future = self._layers.get(name)
            mine = future is None
            if future is None:
                future = self._layers[name] = Future()
            self._layers.move_to_end(name)
            while len(self._layers) > self.LIMIT:
                self._layers.popitem(last=False)
        if mine:
            try:
                future.set_result(self._make(p, field))
            # Every request that waits for the same field gets the problem.
            except Exception as error:  # noqa: BLE001
                with self._lock:
                    self._layers.pop(name, None)  # It may work the next time.
                future.set_exception(error)
        return future.result()

    def _make(self, p: dict, field: dict) -> Any:
        import maps

        if "derived" not in field:
            return read_layer(p, field)
        with ThreadPoolExecutor(4) as pool:
            parts = list(pool.map(lambda part: self.get(p, part), field["parts"]))
        if field["derived"] == "special":
            return maps.special_layer(field, parts)
        u, v = parts
        derive = {"speed": maps.wind_speed, "direction": maps.wind_direction}
        return derive[field["derived"]](u, v)


_layers = Layers()


def is_overlay(kind: str, field: dict) -> bool:
    """Return True if a field can be drawn as these contours."""
    name = field["name"].lower()
    if kind == "z500":
        return name == "geopotential height" and field["level"] in ("500 mb", "500 hPa")
    return field["variable"] in ("PRMSL", "MSLET", "MSLMA", "msl") or (
        name.startswith("pressure") and "sea level" in field["level"]
    )


def find_overlay(p: dict, kind: str, near: dict) -> tuple[dict, dict]:
    """
    Return the file and the field for contours.

    Some models have them in another file of the same run, so the other products
    are searched if the file itself does not have them.
    """
    from herbie.v2 import Herbie
    from herbie.v2._errors import HerbieError

    choices = [p]
    params = Herbie[p["model"]].PARAMS
    chosen = p.get("options") or {}
    for option in ("level_type", "product"):
        current = chosen.get(option, params.get(option, {}).get("default"))
        for value in params.get(option, {}).get("valid", ()):
            if value != current and len(choices) < 8:
                choices.append(p | {"options": chosen | {option: value}})
    for choice in choices:
        try:
            fields = inventory(choice)["fields"]
        except (HerbieError, ValueError):
            continue  # This product does not exist for this run or lead time.
        found = [field for field in fields if is_overlay(kind, field)]
        # In a file with many members, take the one that is shown.
        found.sort(
            key=lambda f: (f["extra"] != near["extra"], f["time"] != near["time"])
        )
        if found:
            return choice, found[0]
    label = "500 mb height" if kind == "z500" else "sea level pressure"
    raise ValueError(f"{p['model']} has no {label} for this run and lead time.")


def map_of(p: dict) -> tuple[Any, Any, str]:
    """Return the layer, the style and the title for the field in a request."""
    import maps
    import special

    field = p["field"]
    one, look = maps.prepare(_layers.get(p, field), field, p.get("units"))
    label = (
        field["variable"] if "derived" in field else field["name"] or field["variable"]
    )
    if "special" in field:
        label = special.title(field)
    label = ", ".join(filter(None, [label, field["level"]]))
    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    valid = run + timedelta(hours=p["step"])
    title = (
        f"{p['model']}  {label}\n"
        f"Run {run:%Y-%m-%d %H:%M} UTC   F{p['step']:03d}   "
        f"Valid {valid:%Y-%m-%d %H:%M} UTC"
    )
    return one, look, title


def wind_of(p: dict) -> tuple[Any, Any]:
    """Return both parts of the wind for the barbs in a request."""
    with ThreadPoolExecutor(2) as pool:
        u, v = pool.map(lambda k: _layers.get(p, p["barbs"][k]), "uv")
    return u, v


class Figures:
    """Counts figures for the page, so that old ones need not be drawn."""

    newest = 0


_figures = Figures()


def figure(p: dict) -> dict:
    """Draw a finished figure of one field, or of a part of it."""
    import maps

    one, look, title = map_of(p)
    overlays = {
        kind: _layers.get(*find_overlay(p, kind, p["field"]))
        for kind in p.get("overlays", [])
    }
    wind = None
    if chosen := p.get("barbs"):
        wind = maps.Barbs(
            *wind_of(p), chosen["level"], chosen["density"], chosen["opacity"]
        )
    area = p.get("area")
    with _drawing:
        if p.get("token", _figures.newest) != _figures.newest:
            raise ValueError("A newer figure was asked for.")
        return maps.figure(
            one,
            look,
            title,
            # An area chosen on the map of another model means nothing here.
            box=area["box"] if area and area["key"] == one.key else None,
            overlays=overlays,
            wind=wind,
            cmap=p.get("cmap"),
            vmin=p.get("vmin"),
            vmax=p.get("vmax"),
            file_format=p.get("format", "png"),
            dpi=p.get("dpi", 170),
        )


def values(p: dict) -> dict:
    """Return the values of one field for the interactive map."""
    import maps

    one, look, title = map_of(p)
    return maps.interactive(one, look) | {"title": title}


def base(p: dict) -> dict:
    """Return coastlines and borders for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    with _drawing:
        return maps.base_lines(one.crs, one.box)


def land(p: dict) -> dict:
    """Return land and lakes for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    with _drawing:
        return maps.land_rings(one.crs, one.box)


def contours(p: dict) -> dict:
    """Return contour lines, or highs and lows, for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    source = _layers.get(*find_overlay(p, p["kind"], p["field"]))
    if p["kind"] == "centers":
        return {
            "lines": [],
            "colors": maps.CENTER_COLORS,
            "centers": maps.pressure_centers(source, one.crs, one.box),
        }
    return maps.contour_lines(p["kind"], source, one.crs, one.box)


def barbs(p: dict) -> dict:
    """Return the wind for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    return maps.barbs(*wind_of(p), one.crs, one.box)


def color_maps(_: dict) -> dict:
    """Return all color maps."""
    import maps

    return maps.color_maps()


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def main() -> None:
    """Answer requests until stdin is closed."""
    # Libraries, even those written in C, must not write between the answers.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    # Nor may they look at the input. On Windows, that waits until the next request
    # comes, and loading numpy does it.
    requests = os.fdopen(os.dup(0), encoding="utf-8")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    sys.stdout = sys.stderr
    writing = threading.Lock()

    def send(message: dict) -> None:
        with writing:
            out.write(json.dumps(message, ensure_ascii=False) + "\n")
            out.flush()

    try:
        import herbie.v2  # noqa: F401
        from herbie import __version__
    except ImportError as error:
        send({"event": "failed", "reason": "no-v2", "message": str(error)})
        return

    grid = Grid()
    methods: dict[str, Callable[[dict], dict]] = {
        "models": list_models,
        "describe": describe,
        "check": check,
        "inventory": inventory,
        "figure": figure,
        "values": values,
        "base": base,
        "land": land,
        "contours": contours,
        "barbs": barbs,
        "colorMaps": color_maps,
    }

    def answer(request: dict) -> None:
        number, method, p = request["id"], request["method"], request.get("params", {})
        try:
            if method == "grid":
                result = grid(p, lambda data: send({"id": number, "event": data}))
            else:
                result = methods[method](p)
            send({"id": number, "result": result})
        # The user has to see any problem, whatever it is.
        except Exception as error:  # noqa: BLE001
            traceback.print_exc()
            message = str(error) or type(error).__name__
            send({"id": number, "error": message})

    send({"event": "ready", "protocol": PROTOCOL, "version": str(__version__)})
    pool = ThreadPoolExecutor(12)
    warm = False
    for line in requests:
        if not line.strip():
            continue
        request = json.loads(line)
        if request["method"] == "grid":
            # Numbered here, because the pool may start requests in another order.
            request["params"]["token"] = grid.begin()
        elif request["method"] == "figure" and "format" not in request["params"]:
            _figures.newest += 1
            request["params"]["token"] = _figures.newest
        pool.submit(answer, request)
        if request["method"] == "inventory" and not warm:
            # A map may come next; loading what it needs takes some seconds.
            warm = True
            pool.submit(importlib.import_module, "maps")
    # VS Code has closed; do not wait for requests that nobody needs any more.
    _previews.cleanup()
    os._exit(0)


if __name__ == "__main__":
    main()
