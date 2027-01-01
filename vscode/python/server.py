"""
Answer the questions of the VS Code extension about Herbie.

The extension starts this file with ``uvx``. Each request is one line of JSON on
stdin, ``{"id": 1, "method": "models", "params": {}}``, and each answer is one
line on stdout with the same ``id`` and a ``result`` or an ``error``. A line
with an ``event`` reports progress. Everything else is printed to stderr.
"""

from __future__ import annotations

import base64
import contextlib
import functools
import html
import importlib
import importlib.util
import inspect
import itertools
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import traceback
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from itertools import chain, islice
from pathlib import Path
from time import monotonic
from typing import Any, ClassVar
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
#: This archive has no web pages with its folders, but it can be listed like a bucket.
NCEI_STORE = "www.ncei.noaa.gov/oa/prod-model/"
#: Folders of NAVGEM_GODAE have the 17,000 files of a whole run, and a list of them that is
#: only complete after a month for the run of 18 UTC.
FILE_LIST = "index.asc"
#: Until then, it can look for some of them. Every lead time has at least one of these: the
#: wind at 10 m and the infrared radiation.
IN_EVERY_STEP = ("?P=*_0105_000100-000000wnd_ucmp*", "?P=*ir_flux*")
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


def origin(model: Any) -> dict:
    """Return who makes a model, in short and in full; empty if it does not say."""
    from herbie.v2 import _base

    short = getattr(model, "MODEL_ORIGIN", "")  # Older versions of Herbie have none.
    names = getattr(_base, "ORIGINS", {})
    full = " and ".join(names.get(part, part) for part in short.split(" + "))
    return {"origin": short, "originName": full}


def delay_of(model: Any) -> timedelta:
    """Return how long after a run its files come, if that takes months."""
    # Older versions of Herbie do not say it.
    return getattr(model, "DELAY", None) or timedelta(0)


def is_netcdf(p: dict) -> bool:
    """Return True if the files of a model are NetCDF."""
    import netcdf

    from herbie.v2 import Herbie

    return netcdf.is_netcdf(Herbie[p["model"]])


def list_models(_: dict) -> dict:
    """Describe every model and its options."""
    import ensemble
    import products

    import herbie
    from herbie.v2 import Herbie
    from herbie.v2._config import CONFIG

    now = datetime.now(UTC).replace(tzinfo=None)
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
                **origin(model),
                # Older versions of Herbie, and some plugins, do not say it.
                "types": list(getattr(model, "MODEL_TYPES", ())),
                "about": summary(model),
                "options": [products.option_of(name, option) for option in options],
                "websites": dict(model.MODEL_WEBSITES),
                "lastRun": f"{model.LAST_RUN:%Y-%m-%d}" if model.LAST_RUN else None,
                "firstRun": f"{model.FIRST_RUN:%Y-%m-%d}" if model.FIRST_RUN else None,
                "newestRun": f"{now - delay:%Y-%m-%d}"
                if (delay := delay_of(model))
                else None,
                "replacedBy": model.REPLACED_BY,
                "rowsPerDay": rows_per_day(model),
                "runsPerDay": runs_per_day(model),
                "packed": name in PACKED,
                "hasMinutes": has_minutes(model),
                "ensemble": (one := ensemble.layout(name, model.PARAMS))
                and {
                    "members": one.members,
                    "options": one.options,
                    "products": one.products,
                    "together": one.together,
                },
            }
        )
    return {
        "models": models,
        "saveDir": CONFIG["save_dir"],
        "version": str(herbie.__version__),
    }


#: Models with all lead times of a run in one file. The grid shows them as if each had
#: its own, so that maps, movies and time series work as for the others. These are the
#: usual lead times, or None if they depend on the run; reading a file tells its own.
PACKED: dict[str, Sequence[int] | None] = {
    "AQM": range(1, 73),
    "Dust": range(1, 49),
    "ETSS": range(103),
    "GLWU": range(150),
    "NDFD": None,
    "NWPS": range(145),
    "PETSS": range(2, 104),
    "Smoke": range(52),
}
SPANS = {"AROME", "ARPEGE"}
"""Models with several lead times in a file, such as 0 to 6. The lead time chooses the file."""
_leads: dict[str, list[int]] = {}


def _leads_key(p: dict, run: datetime | str = "") -> str:
    when = run if isinstance(run, str) else f"{run:%Y-%m-%d %H:%M}"
    return json.dumps([p["model"], p.get("options"), when], sort_keys=True)


def rows_per_day(model: Any) -> int:
    """Return how many rows a day has in the grid, in which one lead time has a row a day."""
    if (
        len(model.STEPS or ()) == 1
        and len(model.MINUTES) == 1
        and model.__name__ != "MRMS"
    ):
        return 1
    return len(model.CYCLES) * len(model.MINUTES)


def runs_per_day(model: Any) -> int:
    """Return about how many runs a day has, to tell how few hours are worth showing."""
    if model.__name__ == "MRMS":
        return 24 * 30  # Most products have a scan every two minutes.
    return len(model.CYCLES) * len(model.MINUTES)


def usual_leads(p: dict) -> Sequence[int] | None:
    """Return the usual lead times of a file that has all of them, if they are known."""
    model, options = p["model"], p.get("options") or {}
    product = options.get("product") or ""
    # AQM also has means and highest values of whole days, with one time for each day.
    if model == "AQM" and product not in ("", "ave_1hr_o3", "ave_1hr_pm25"):
        return None
    if model == "ETSS" and product.startswith("max"):
        return None  # The highest of the whole run, once.
    if model == "GLWU" and product not in ("", "grlc_2p5km", "grlc_2p5km_lc"):
        return range(49)
    if model == "PETSS" and str(options.get("period") or "").startswith("6hr"):
        return range(12, 109, 6)
    return PACKED[model]


def steps_of(p: dict, run: datetime) -> list[int] | None:
    """Return the lead times of a run, or None if they are not known."""
    if p["model"] not in PACKED:
        return make(p, run, None).steps
    # Those of another run are the best guess until this file has been read.
    known = _leads.get(_leads_key(p, run)) or _leads.get(_leads_key(p))
    usual = usual_leads(p)
    return known or (list(usual) if usual else None)


def minutes_of(model: Any) -> list[int]:
    """
    Return the minutes of the hour at which a model runs.

    The NDFD can be issued at any minute, but it is about once an hour. For a full hour,
    Herbie finds the newest one until then.
    """
    is_any = model.MODEL_NAME in PACKED and len(model.minutes) == 60
    return [0] if is_any else model.minutes


def make(p: dict, run: datetime | str, step: int | None, **more: Any) -> Any:
    """Return the Herbie object for a request."""
    import products

    from herbie.v2 import Herbie

    p = products.home(p)
    if p.get("saveDir"):
        more.setdefault("save_dir", p["saveDir"])
    if p.get("member") is not None:
        p, _ = member_file(p)
    if p["model"] in PACKED:
        step = None  # It is one file for all of them.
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


#: Seconds for which a server that did not answer is not asked again.
REST = 120


class Files:
    """Finds out which addresses exist, with as few requests as possible."""

    #: When servers did not answer, and when they last did.
    silent: ClassVar[dict[str, float]] = {}
    answered: ClassVar[dict[str, float]] = {}
    #: How often they did not since then.
    strikes: ClassVar[Counter[str]] = Counter()

    def __init__(self) -> None:
        import netcdf

        self._pages: dict[str, set[str] | None] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._failures: Counter[str] = Counter()
        self._heard = False
        self._listings = netcdf.Listings(Kept)

    def _tell(self, host: str, *, answered: bool) -> None:
        """
        Remember a server that is silent, unless none answers: then it is this computer.

        One that has just answered has to fail several times, as any request can fail once.
        """
        if answered:
            self._heard = True
            self.answered[host] = monotonic()
            self.strikes.pop(host, None)
            self.silent.pop(host, None)
            return
        self.strikes[host] += 1
        is_known = monotonic() - self.answered.get(host, -REST * 5) < REST * 5
        if self._heard and self.strikes[host] >= (GIVE_UP_AFTER if is_known else 1):
            self.silent[host] = monotonic()

    def exist(self, urls: Iterable[str]) -> dict[str, bool | None]:
        """Return True, False, or None if the server could not be asked."""
        folders: defaultdict[str, list[str]] = defaultdict(list)
        for url in dict.fromkeys(urls):
            folders[urlsplit(url).netloc].append(url)
        answer: dict[str, bool | None] = {}
        for host, group in folders.items():
            if monotonic() - self.silent.get(host, -REST) < REST:
                answer |= dict.fromkeys(group)
            elif host in LISTED_AS_HTML and NCEI_STORE not in group[0]:
                answer |= self._from_pages(group)
            elif len(group) > 2 and (found := self._from_bucket(host, group)):
                answer |= found
            else:
                answer |= self._one_by_one(host, group)
        return answer

    def in_folder(self, sources: dict[int, Any]) -> dict[int, bool | None]:
        """
        Return which lead times have files, if one folder has those of the whole run.

        The folder is there before its files, so its address alone tells nothing.
        """
        from herbie.v2 import _http
        from herbie.v2._errors import DataNotFoundError, HerbieError

        answer: dict[int, bool | None] = dict.fromkeys(sources, False)
        one = next(iter(sources.values()))
        host = urlsplit(one.url).netloc
        is_new = one.listing.startswith("?")  # Herbie does not trust the list yet.
        for listing in (FILE_LIST, *(IN_EVERY_STEP if is_new else ())):
            missing = [step for step, exists in answer.items() if not exists]
            if not missing:
                break
            if monotonic() - self.silent.get(host, -REST) < REST:
                return answer | dict.fromkeys(missing)
            try:
                names = _http.get_text(one.url + listing)
            except DataNotFoundError:
                names = ""
            except HerbieError:
                self._tell(host, answered=False)
                return answer | dict.fromkeys(missing)
            self._tell(host, answered=True)
            for step in missing:
                answer[step] = bool(re.search(sources[step].file_pattern, names))
        return answer

    def by_variable(self, models: dict[int, Any], provider: str) -> dict:
        """Return which lead times of a run have files, if each variable has its own."""
        from herbie.v2._errors import DataNotFoundError, HerbieError

        host = urlsplit(models[next(iter(models))].SOURCES[provider].url).netloc
        if monotonic() - self.silent.get(host, -REST) < REST:
            return dict.fromkeys(models)
        try:
            answer = self._listings.exist(models, provider)
        except DataNotFoundError:
            answer = dict.fromkeys(models, False)
        except HerbieError:
            self._tell(host, answered=False)
            return dict.fromkeys(models)
        self._tell(host, answered=True)
        return answer

    def _one_by_one(self, host: str, urls: list[str]) -> dict[str, bool | None]:
        from herbie.v2 import _http

        def ask(url: str) -> bool | None:
            if self._failures[host] >= GIVE_UP_AFTER:
                return None
            exists = _http.check(url).exists
            if exists is None:
                self._failures[host] += 1
            if exists is not None or self._failures[host] >= GIVE_UP_AFTER:
                self._tell(host, answered=exists is not None)
            return exists

        with ThreadPoolExecutor(8) as pool:
            answer: dict[str, bool | None] = {}
            if len(urls) > 16:
                # A run that has not begun, or is too old, is not there at all. Its first
                # files and some others tell that, without a request for each of them.
                some = [*urls[:3], *urls[3 :: len(urls) // 5]]
                answer = dict(zip(some, pool.map(ask, some), strict=True))
                if not any(exists is not False for exists in answer.values()):
                    return dict.fromkeys(urls, False)
            others = [url for url in urls if url not in answer]
            answer |= zip(others, pool.map(ask, others), strict=True)
            return {url: answer[url] for url in urls}

    def _from_bucket(self, host: str, urls: list[str]) -> dict[str, bool | None] | None:
        """List a bucket of Amazon or Google; None if it cannot be listed."""
        path = [unquote(urlsplit(url).path.lstrip("/")) for url in urls]
        if host == "storage.googleapis.com":
            bucket = path[0].partition("/")[0]
            root = f"https://{host}/{bucket}"
            path = [item.partition("/")[2] for item in path]
        elif all(NCEI_STORE in url for url in urls):
            root = f"https://{NCEI_STORE}"
            path = [url.partition(NCEI_STORE)[2] for url in urls]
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
                self._heard = True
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
                    host = urlsplit(url).netloc
                    self._tell(host, answered=self._pages[folder] is not None)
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


def lasting(providers: list[str], run: datetime, now: datetime) -> list[str]:
    """Leave out the servers that only keep the last days, for an old run."""
    if len(providers) < 2 or now - run < timedelta(days=60):
        return providers
    return [name for name in providers if name not in ("nomads", "ftpprd")] or providers


def until_time(
    steps: dict[datetime, list[int]], until: datetime
) -> tuple[dict[datetime, list[int]], bool]:
    """Keep the lead times until a time, and every sixth hour if they are many."""
    kept = {
        run: [step for step in value if run + timedelta(hours=step) <= until]
        for run, value in steps.items()
    }
    if max(map(len, kept.values()), default=0) <= 60:
        return kept, False
    return {
        run: [step for step in value if step % 6 == 0] for run, value in kept.items()
    }, True


def scans(
    p: dict, order: list[str], day: datetime, now: datetime
) -> tuple[dict[datetime, str], set[datetime]] | None:
    """
    Return the runs of a day with their provider, and those that were downloaded.

    This is for models that begin at any second, such as the radar scans of MRMS. Only a
    list of the files tells their names. For other models, it returns None.
    """
    from herbie.v2._errors import DataNotFoundError, HerbieError
    from herbie.v2._listing import ListedModel

    model = make(p, day + timedelta(days=1), None)
    if p["model"] in PACKED or not isinstance(model, ListedModel) or model._is_located:
        return None

    def inside(names: Iterable[str]) -> list[datetime]:
        """Return the minutes of the files of this day."""
        times = model._times(names).values()
        chosen = [t for t in times if day <= t < day + timedelta(days=1) and t <= now]
        return [time.replace(second=0) for time in chosen]

    problem = None
    for source in order:
        try:
            found = dict.fromkeys(
                inside(model._list(source, timedelta(days=1))), source
            )
        except DataNotFoundError:
            continue
        except HerbieError as error:
            problem = error
            continue
        if found:
            return found, set(inside(make(p, day, None)._local_names()))
    if problem:
        raise problem
    return {}, set()


def time_frame(p: dict, now: datetime) -> tuple[list[datetime], datetime, datetime]:
    """
    Return the days of the grid, the newest first, and the times it is between.

    It has whole days, or some *hours* until *end*. Without an *end*, that is now, or the
    end of a day in the past. The first time is not in the grid itself, the last one is.
    """
    day = datetime.strptime(p["date"], "%Y-%m-%d")
    last = min(now, day + timedelta(days=1) - timedelta(seconds=1))
    if not (hours := int(p.get("hours") or 0)):
        days = [day - timedelta(days=back) for back in range(max(1, int(p["days"])))]
        return days, days[-1] - timedelta(seconds=1), last
    if p.get("end"):
        last = min(now, datetime.strptime(p["end"], "%Y-%m-%d %H:%M"))
    # A day in the past ends one second early, and its first hour is still a whole one.
    first = last - timedelta(hours=hours)
    midnight = last.replace(hour=0, minute=0, second=0, microsecond=0)
    back = range((midnight.date() - first.date()).days + 1)
    return [midnight - timedelta(days=i) for i in back], first, last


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
        now = datetime.now(UTC).replace(tzinfo=None)
        days, after, until = time_frame(p, now)
        chosen = parse_steps(p["steps"]) if p.get("steps") else None

        first = make(p, days[0], chosen[0] if chosen else None)
        providers = list(first.SOURCES)
        provider = p.get("provider") or providers[0]
        order = providers if provider == "any" else [provider]
        if (listed := scans(p, order, days[0], now)) is not None:
            others = [scans(p, order, day, now) or ({}, set()) for day in days[1:]]
            inside = [
                ({run: at for run, at in found.items() if after < run <= until}, saved)
                for found, saved in [listed, *others]
            ]
            self._tell_scans(
                inside, providers, provider, tell, whole=int(p.get("hours") or 48) > 24
            )
            return {"stopped": self._newest != p["token"]}
        runs = [
            run
            for day in days
            for hour in sorted(first.cycles, reverse=True)
            for minute in sorted(minutes_of(first), reverse=True)
            if after < (run := day + timedelta(hours=hour, minutes=minute)) <= until
        ]
        if p["model"] in PACKED and not chosen:
            find_leads(p | {"provider": provider}, runs)
        # With 0-48/3, a run of 18 hours is not asked for the others, which it never has.
        steps = {
            run: lead_times(p, run, chosen) if chosen else steps_of(p, run)
            for run in runs
        }
        guessed = any(value is None for value in steps.values())
        steps = {run: value or [first.step] for run, value in steps.items()}
        columns = {s for value in steps.values() for s in value}
        if columns and p["model"] in PACKED and usual_leads(p) is None and not chosen:
            # Other runs have other hours, which are known when their file is read.
            columns = set(range(min(columns), max(columns) + 3))
        thinned = False
        if p.get("until") and not chosen:
            # Forecasts for after a storm are of no use, and long ones have many files.
            over = datetime.strptime(p["until"], "%Y-%m-%d") + timedelta(days=1)
            steps, thinned = until_time(steps, over)
        tell(
            {
                "providers": providers,
                "provider": provider,
                "runs": [f"{run:%Y-%m-%d %H:%M}" for run in runs],
                "steps": sorted(columns),
                "stepsUnknown": guessed,
                "thinned": thinned,
            }
        )

        if p.get("again"):
            Files.silent.clear()
        files = Files()
        with ThreadPoolExecutor(8) as pool:
            jobs = [
                pool.submit(
                    self._one_run,
                    *(p, run, steps[run], lasting(order, run, now), files),
                    tell,
                    recent=now - run < timedelta(days=2),
                )
                for run in runs
            ]
            for job in as_completed(jobs):
                if (result := job.result()) is not None:
                    tell(result)
        return {"stopped": self._newest != p["token"]}

    @staticmethod
    def _tell_scans(
        days: list[tuple[dict[datetime, str], set[datetime]]],
        providers: list[str],
        provider: str,
        tell: Callable[[dict], None],
        *,
        whole: bool = True,
    ) -> None:
        """
        Tell about radar scans. Those of several days would be thousands of rows.

        Up to 24 hours, which are not *whole* days, always have every scan.
        """
        where = {run: source for found, _ in days for run, source in found.items()}
        local = set().union(*(saved for _, saved in days))
        thinned = whole and len(days) > 1 and len(where) > 300 * len(days)
        kept: dict[Any, datetime] = {}
        for run in sorted(where):
            kept.setdefault(
                run.replace(minute=run.minute // 10) if thinned else run, run
            )
        runs = sorted(kept.values(), reverse=True)
        head = {"providers": providers, "provider": provider, "steps": [0]}
        head |= {"stepsUnknown": False, "thinned": "scans" if thinned else False}
        tell(head | {"runs": [f"{run:%Y-%m-%d %H:%M}" for run in runs]})
        for run in runs:
            about = {
                "run": f"{run:%Y-%m-%d %H:%M}",
                "local": [0] if run in local else [],
            }
            tell(about | {"cells": {0: "available"}, "where": {0: where[run]}})

    def _one_run(
        self,
        p: dict,
        run: datetime,
        steps: list[int],
        order: list[str],
        files: Files,
        tell: Callable[[dict], None],
        *,
        recent: bool,
    ) -> dict | None:
        """
        Look for the files of a run, at one provider after the other.

        This tells what the first one has at once, because others can take long to answer. A
        *recent* file that the first one does not have yet is missing, also if others do not
        answer.
        """
        if self._newest != p["token"]:
            return None  # The user has asked for something else by now.

        cells: dict[int, str] = {}
        where: dict[int, str] = {}
        models = {}
        by_variable = is_netcdf(p)
        if p["model"] in PACKED:
            one = make(p, run, None, priority=order)
            if len(one.minutes) == 60 and not one:
                order = []  # Its name is only known from the list of files.
            models = dict.fromkeys(steps, one)
        for step in steps if not models else ():
            try:
                models[step] = make(p, run, step)
            except ValueError:
                cells[step] = "missing"
        local = [step for step, model in models.items() if on_disk(model)]

        def found() -> dict:
            every = dict.fromkeys(models, "missing") | cells
            about = {"run": f"{run:%Y-%m-%d %H:%M}", "local": local}
            return about | {"cells": every, "where": dict(where)}

        for i, provider in enumerate(order):
            urls = {
                step: model.SOURCES[provider].url
                for step, model in models.items()
                if cells.get(step) != "available" and provider in model.SOURCES
            }
            if not urls:
                continue
            if self._newest != p["token"]:
                return None
            if i:
                tell(found() | {"more": True})
            sources = {step: models[step].SOURCES[provider] for step in urls}
            if by_variable:
                answers = files.by_variable({s: models[s] for s in urls}, provider)
            elif any(getattr(source, "listing", "") for source in sources.values()):
                answers = files.in_folder(sources)
            else:
                exist = files.exist(urls.values())
                answers = {step: exist[url] for step, url in urls.items()}
            for step, exists in answers.items():
                if exists:
                    cells[step], where[step] = "available", provider
                elif exists is None:
                    if not (recent and cells.get(step) == "missing"):
                        cells[step] = "unknown"
                else:
                    cells.setdefault(step, "missing")
        return found()


# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------


def on_disk(model: Any) -> list[Path]:
    """Return the files of a run and lead time that were downloaded."""
    import netcdf

    if netcdf.is_netcdf(model):
        return netcdf.saved(model)
    return [model.local_path] if model.local_path.is_file() else []


def one_file(p: dict, **more: Any) -> Any:
    """Return the Herbie object for the file the user clicked."""
    import products

    p = products.home(p)
    if p.get("provider") and p["provider"] != "any":
        more["priority"] = [p["provider"]]
    model = make(p, p["run"], p["step"], **more)
    if known := _scanned.get(_file_key(p)):
        model._index, model.__dict__["_index_df"] = known
    return model


#: What is in files without an index. Finding out takes many requests, so it is kept
#: for the map, which needs it again.
_scanned: OrderedDict[str, tuple[Any, Any]] = OrderedDict()


def _file_key(p: dict) -> str:
    names = ["model", "options", "provider", "run"]
    if p["model"] not in PACKED:
        names.append("step")
    # In a bulk download, the run is not a text.
    return json.dumps([p.get(name) for name in names], sort_keys=True, default=str)


def _keep_scan(p: dict, model: Any) -> None:
    """Remember the fields of a file if they were read from the file itself."""
    if getattr(model, "_index", None) and model._index[0] == "headers":
        _scanned[_file_key(p)] = (model._index, model._index_df)
        while len(_scanned) > 30:
            _scanned.popitem(last=False)


def all_rows(p: dict) -> Any:
    """Return the inventory of a file, with all of its lead times."""
    model = one_file(p)
    rows = model.inventory()
    _keep_scan(p, model)
    return rows


def rows_of(p: dict) -> Any:
    """Return the inventory of a file, for one lead time."""
    if p["model"] in SPANS:
        return at_step(all_rows(p), p["step"])
    if p["model"] not in PACKED:
        return all_rows(p)
    # The maps of a movie need it at the same time, and it takes some seconds.
    rows = _tables.get(_file_key(p), lambda: with_hours(all_rows(p)))
    hours = [int(t.total_seconds() // 3600) for t in rows["forecast_time"].unique()]
    _leads[_leads_key(p, p["run"])] = sorted(hours)
    return at_step(rows, p["step"])


def at_step(rows: Any, step: int) -> Any:
    """Return the fields of one lead time."""
    import polars as pl

    from herbie.v2._errors import DataNotFoundError

    own = rows.filter(pl.col("forecast_time") == timedelta(hours=step))
    if own.is_empty():
        raise DataNotFoundError(f"The file of this run has no F{step:03d}.")
    return own


def with_hours(rows: Any) -> Any:
    """Turn lead times that are words, such as "24 hour fcst", into durations."""
    import polars as pl

    if rows["forecast_time"].dtype != pl.String:
        return rows
    hours = pl.col("forecast_time").str.extract(r"(\d+) hour fcst$").cast(pl.Int64)
    return rows.with_columns(
        pl.duration(hours=hours.fill_null(0)).alias("forecast_time")
    )


def find_leads(p: dict, runs: list[datetime]) -> None:
    """Read the newest file to learn the lead times, if they are not known."""
    from herbie.v2._errors import HerbieError

    if not runs or steps_of(p, runs[0]):
        return
    for run in runs[:8]:
        when = f"{run:%Y-%m-%d %H:%M}"
        with contextlib.suppress(HerbieError):
            rows_of(p | {"run": when, "step": 0})
        if known := _leads.get(_leads_key(p, when)):
            _leads[_leads_key(p)] = known
            return


def describe(p: dict) -> dict:
    """Return the addresses of a file. This does not use the network."""
    import products

    if names := products.joined(p):
        # Those of each product, one after the other.
        every = [describe(one) for one in products.each(p)]
        both = list(zip(names, every, strict=True))
        paths = [one["localPath"] for one in every if one["isLocal"]]
        return every[0] | {
            "sources": [s | {"product": n} for n, one in both for s in one["sources"]],
            "localPath": "\n".join(paths),
            "isLocal": bool(paths),
        }
    model = make(p, p["run"], p["step"])
    if is_netcdf(p):
        # One file for each variable, so there is only the address of their list.
        import netcdf

        files = netcdf.saved(model)
        return {
            "valid": f"{model.valid_date:%Y-%m-%d %H:%M}",
            "sources": [
                {"name": name, "url": netcdf.address(source), "indexes": []}
                for name, source in model.SOURCES.items()
            ],
            "localPath": "\n".join(map(str, files)),
            "isLocal": bool(files),
            "partial": netcdf.partial(model),
        }
    return {
        "valid": f"{model.date + timedelta(hours=p['step']):%Y-%m-%d %H:%M}",
        "sources": [
            {
                "name": name,
                "url": source.url,
                # Where the index may be; many files have none.
                "indexes": list(getattr(source, "index_urls", [])),
            }
            for name, source in model.SOURCES.items()
        ],
        "localPath": str(model.local_path),
        "isLocal": model.local_path.is_file(),
    }


def index_text(p: dict) -> dict:
    """Return the index of a file as it is, or a list of what is in a file without one."""
    from herbie.v2 import _http

    if p.get("member") is not None:
        p, _ = member_file(p)
    model = one_file(p)
    rows = model.inventory()
    _keep_scan(p, model)
    source, place = model._index or ("", "")
    name = re.split(r"[/\\]", place.rstrip("/\\"))[-1]
    if source not in ("", "headers") and "filename" not in rows.columns:
        if _http.is_remote(place):
            return {"name": name, "text": _http.get_text(place)}
        return {"name": name, "text": Path(place).read_text(encoding="utf-8")}
    about = (
        f"# This file has no index. Herbie read this list from {place or 'the server'}"
    )
    if "filename" in rows.columns:
        lines = rows["filename"].to_list()
    else:
        starts = rows["start_byte"].to_list()
        lines = [
            f"{field['value']}:{start}:d={p['run'][:13].translate(str.maketrans('', '', '- '))}"
            f":{field['variable']}:{field['level']}:{field['time']}:{field['extra']}"
            for field, start in zip(field_rows(rows), starts, strict=True)
        ]
    return {"name": f"{name or p['model']}.txt", "text": "\n".join([about, *lines, ""])}


def index_table(p: dict) -> dict:
    """Return what the index of a file says, with the names of the variables."""
    if p.get("member") is not None:
        p, _ = member_file(p)
    model = one_file(p)
    rows = model.inventory()
    _keep_scan(p, model)
    source, place = model._index or ("", "")
    size = len(rows)
    starts = rows["start_byte"].to_list() if "start_byte" in rows.columns else []
    if is_netcdf(p):
        import netcdf

        about = netcdf.whole_rows(model, rows.to_dicts())
        address = netcdf.address(next(iter(model.SOURCES.values())))
        return {
            "name": f"{p['model']} files",
            "place": address,
            "made": True,
            "rows": [field | {"start": None} for field in about],
        }
    return {
        "name": re.split(r"[/\\]", place.rstrip("/\\"))[-1],
        "place": place,
        "made": source in ("", "headers"),
        "rows": [
            {**field, "start": start}
            for field, start in zip(
                field_rows(rows), starts or [None] * size, strict=True
            )
        ],
    }


def lead_of(p: dict) -> float:
    """Return the lead time of a map. A file with all of them has it in the field."""
    return (p.get("field") or {}).get("lead", p["step"])


def has_minutes(model: Any) -> bool:
    """Return True for a model with an option for minutes after the lead time."""
    from herbie.v2._base import HerbieModel

    return "minute" in model.PARAMS and model.valid_date is not HerbieModel.valid_date


def minutes_late(p: dict) -> timedelta:
    """Return the minutes after the lead time, such as 15 for a quarter hour of the UKV."""
    from herbie.v2 import Herbie

    minutes = (p.get("options") or {}).get("minute")
    if not minutes or not has_minutes(Herbie[p["model"]]):
        return timedelta(0)
    return timedelta(minutes=int(minutes))


def check(p: dict) -> dict:
    """Ask one server about one file."""
    from herbie.v2 import _http

    if "list-type=2" in p["url"]:  # The list of files in a bucket; it can be empty.
        text = _http.get_text(p["url"])
        sizes = [int(size) for size in re.findall(r"<Size>(\d+)</Size>", text)]
        # A whole folder has many other times too, so its size says nothing.
        is_folder = p["url"].endswith("%2F") or "<IsTruncated>true" in text
        whole = None if is_folder else sum(sizes)
        return {"exists": bool(sizes), "size": whole or None, "detail": ""}
    result = _http.check(p["url"])
    return {"exists": result.exists, "size": result.size, "detail": result.detail}


def fields_of(p: dict) -> list[dict]:
    """Return the fields of a file, without those that can be derived."""
    if is_netcdf(p):
        import netcdf

        return netcdf.fields(one_file(p))
    return list(field_rows(rows_of(p)))


def field_rows(df: Any) -> Iterator[dict]:
    """Yield the fields of an inventory, with readable names."""
    import polars as pl

    from herbie.v2._contents import _centres, _level, name_of

    df = df.with_columns(_level(df).alias("_level_text"))
    centres = _centres(df)
    by_file = "filename" in df.columns
    names: dict[str, tuple[str, str]] = {}
    # Such as the threshold of a probability, a percentile or a member.
    details = [c for c in df.columns if re.fullmatch(r"field_\d+|threshold", c)]
    details += ["number", "member", "percentile", "probability", "type"]
    # Some files have all lead times. Without them, their fields would look the same.
    times = df["forecast_time"] if "forecast_time" in df.columns else None
    has_leads = (
        times is not None and times.dtype == pl.Duration and times.n_unique() > 1
    )
    for row in df.iter_rows(named=True):
        variable = row.get("variable") or row.get("param") or row.get("filename") or "?"
        if variable not in names:
            names[variable] = name_of(variable, centres)
        name, units = names[variable]
        time = row.get("forecast_time")
        extra = [row.get(c) for c in details]
        lead = {}
        if has_leads and time is not None:
            hours = time.total_seconds() / 3600
            lead = {"lead": int(hours) if hours.is_integer() else hours}
            time = f"{hours:g} hour fcst"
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
            "size": size_of(row),
            **lead,
        }


def size_of(row: dict) -> int | None:
    """Return the size of a message in bytes, if the index tells it."""
    start, end = row.get("start_byte"), row.get("end_byte")
    return None if start is None or end is None or end <= start else end - start + 1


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
SPEEDS = {
    *("WIND", "WindSpeed", "ws", "10si", "wind_speed_at_10m"),
    *("wind_speed_on_pressure_levels", "wind_speed_on_height_levels"),
}
DIRECTIONS = {
    *("WDIR", "WindDir", "wdir", "wind_direction_at_10m"),
    *("wind_direction_on_pressure_levels", "wind_direction_on_height_levels"),
}
GUSTS = {
    *("GUST", "WindGust", "10fg", "i10fg"),
    *("wind_gust_at_10m", "wind_gust_at_10m_max_1h", "wind_gust_at_10m_max_3h"),
}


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


def wind_with(fields: list[dict], field: dict) -> dict | None:
    """Return the parts of the wind at the height of a field that shows wind."""
    winds = {*WINDS, *(v for v, _ in WINDS.values()), *SPEEDS, *DIRECTIONS, *GUSTS}
    if field["variable"] not in winds and "derived" not in field:
        return None
    level = field["level"]
    if field["variable"] in GUSTS or level == "surface":
        level = "10 m above ground"  # Gusts are given for the surface.
    for names, there in WINDS.items():
        if there[1] and field["variable"] in (names, there[0]):
            level = there[1]
    found = [
        {"level": level, "u": one["u"], "v": one["v"]}
        for one in wind_levels(fields)
        if level in (one["u"]["level"], WINDS[one["u"]["variable"]][1])
    ]
    # The same time and member are best, then the wind at one moment.
    return min(
        found,
        key=lambda one: (
            one["u"]["extra"] != field["extra"],
            one["u"]["time"] != field["time"],
            period(one["u"]["time"]) is not None,
        ),
        default=None,
    )


def wind_level(p: dict) -> dict:
    """Return which level of the wind is at the height of a field, for the menu of layers."""
    known = inventory(p)
    wind = wind_with(known["fields"], p["field"])
    same = [one["level"] for one in known["winds"] if wind and one["u"] == wind["u"]]
    return {"level": same[0] if same else ""}


def inventory(p: dict) -> dict:
    """List the fields of a file, and those that can be derived from them."""
    if p.get("member") is not None:
        return member_inventory(p)
    import products

    if products.joined(p):
        return joined_inventory(p)
    known = with_derived(fields_of(p), p.get("options"))
    if p["model"] in PACKED:
        known["steps"] = _leads[_leads_key(p, p["run"])]
    return known


def joined_inventory(p: dict) -> dict:
    """List the fields of several products of a model together."""
    import products

    from herbie.v2._errors import DataNotFoundError

    def read(one: dict) -> list[dict] | DataNotFoundError:
        try:
            return fields_of(one)
        except DataNotFoundError as error:
            return error

    names = products.joined(p)
    with ThreadPoolExecutor(len(names)) as pool:
        lists = list(pool.map(read, products.each(p)))
    # One of them can come later, or be missing in old runs.
    there = [(n, x) for n, x in zip(names, lists, strict=True) if isinstance(x, list)]
    if not there:
        raise next(x for x in lists if not isinstance(x, list))
    known = with_derived(products.merge(there), p.get("options"))
    return known | {"specials": products.name_homes(known["specials"])}


#: Products and members whose numbers are no temperatures or winds, but how unusual or how
#: uncertain they are. Nothing can be derived from them.
NOT_PHYSICAL = {"an", "anv", "efi", "spr", "spread", "sprd"}


def with_derived(fields: list[dict], options: dict | None = None) -> dict:
    """Add what can be derived from the fields of a file."""
    import special

    chosen = options or {}
    if NOT_PHYSICAL & {chosen.get("product"), chosen.get("member")}:
        return {"fields": fields, "winds": [], "specials": []}

    return {
        "fields": with_wind(fields),
        "winds": wind_levels(fields),
        "specials": list(special.available(fields)),
    }


# ---------------------------------------------------------------------------
# Members of an ensemble
# ---------------------------------------------------------------------------


class Kept:
    """Keeps the answers that were used last. Whoever asks for the same one waits."""

    def __init__(self, limit: int) -> None:
        """Keep at most *limit* answers."""
        self._limit = limit
        self._answers: OrderedDict[str, Future] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, name: str, make: Callable[[], Any]) -> Any:
        """Return an answer, and make it if it is not there."""
        with self._lock:
            future = self._answers.get(name)
            mine = future is None
            if future is None:
                future = self._answers[name] = Future()
            self._answers.move_to_end(name)
            while len(self._answers) > self._limit:
                self._answers.popitem(last=False)
        if mine:
            try:
                future.set_result(make())
            # Every request that waits for the same one gets the problem.
            except Exception as error:  # noqa: BLE001
                with self._lock:
                    self._answers.pop(name, None)  # It may work the next time.
                future.set_exception(error)
        return future.result()


_tables = Kept(4)  # All members of the IFS have more than 10,000 fields.
_members = Kept(160)
_statistics = Kept(8)


def ensemble_of(p: dict) -> Any:
    """Return how the model of a request has its members."""
    import ensemble

    from herbie.v2 import Herbie

    one = ensemble.layout(p["model"], Herbie[p["model"]].PARAMS)
    if one is None:
        raise ValueError(f"{p['model']} has no members.")
    return one


def member_file(p: dict, member: int | None = None) -> tuple[dict, int]:
    """
    Return the request for the file of a member, and the number of the member.

    The mean and the spread have the fields of the first member.
    """
    import ensemble

    one = ensemble_of(p)
    if member is None:
        asked = p["member"]
        member = one.members[0] if asked in ensemble.STATISTICS else asked
    options = ensemble.options_of(one, p.get("options") or {}, member)
    file = {key: value for key, value in p.items() if key != "member"}
    return file | {"options": options}, member


def member_inventory(p: dict) -> dict:
    """List the fields of one member, by names that are the same for all members."""
    import ensemble
    import polars as pl

    file, member = member_file(p)
    together = ensemble_of(p).together

    def table() -> Any:
        model = one_file(file)
        rows = model.inventory()
        _keep_scan(file, model)
        return rows

    def make() -> dict:
        rows = _tables.get(_file_key(file), table) if together else table()
        if together and member:
            if "number" not in rows.columns:
                raise ValueError("The members are not in this file.")
            rows = rows.filter(pl.col("number").cast(pl.String) == str(member))
            if rows.is_empty():
                raise ValueError(f"The file has no member {member}.")
        kind = (p.get("options") or {}) | {"member": str(member)}
        return with_derived(ensemble.without_member(field_rows(rows)), kind)

    # The page and the other answers must not change it.
    return dict(_members.get(f"{_file_key(file)} {member}", make))


def member_field(p: dict, field: dict) -> tuple[dict, dict]:
    """Return the file of a member, and the field there."""
    known = member_inventory(p)
    found = same_field(known["specials" if "special" in field else "fields"], field)
    if found is None:
        raise ValueError(f"{field['variable']} is not in the file of this member.")
    return member_file(p)[0], found


def read_field(p: dict, field: dict) -> Any:
    """Return a field that is not kept, also one that is derived from others."""
    if "derived" not in field:
        return read_layer(p, field)
    return derive(field, [read_layer(p, part) for part in field["parts"]])


def official(p: dict, field: dict) -> tuple[dict, dict] | None:
    """Return the file with the mean or the spread and its field there, if there is one.

    It is one small file instead of one for each member.
    """
    import ensemble

    from herbie.v2._errors import HerbieError

    name = ensemble_of(p).official.get(p["member"])
    if not name or "derived" in field:
        return None
    file = member_file(p)[0]
    file["options"] = file["options"] | {"member": name}
    try:
        fields = ensemble.without_member(field_rows(one_file(file).inventory()))
    except (HerbieError, ValueError):
        return None  # This product or run does not have it.
    found = same_field(fields, field)
    return (file, found) if found else None


def statistic(p: dict, field: dict) -> Any:
    """Return the mean or the spread of an ensemble."""
    import ensemble
    import maps

    from herbie.v2._errors import HerbieError

    which = p["member"]
    if field.get("categories"):
        raise ValueError(
            f"These are categories, so there is no {which}. Look at the members."
        )
    if field.get("derived") == "direction":
        if which == ensemble.SPREAD:
            raise ValueError("The direction of the wind has no spread on a map.")
        # From 350° and 10°, the mean is 0° and not 180°.
        return maps.wind_direction(*(statistic(p, part) for part in field["parts"]))
    if field["variable"] in DIRECTIONS:
        raise ValueError(f"The {which} of a direction is not shown. Look at the wind.")
    one = ensemble_of(p)
    if found := official(p, field):
        with contextlib.suppress(HerbieError, ValueError):
            return read_layer(*found)

    def add_up() -> dict:
        sums = ensemble.Sums()
        problems = []

        def read(member: int) -> Any:
            return read_field(*member_field(p | {"member": member}, field))

        with ThreadPoolExecutor(10) as pool:
            jobs = [pool.submit(read, member) for member in one.members]
            while jobs:
                try:
                    sums.add(jobs.pop(0).result())
                except (HerbieError, ValueError) as error:
                    problems.append(error)
        if not sums.members:
            raise problems[0]
        found = sums.result()
        about = {"members": sums.members, "of": len(one.members)}
        return {
            key: maps.replace(layer, attrs=layer.attrs | about)
            for key, layer in found.items()
        }

    return _statistics.get(_layer_key(p | {"member": ""}, field), add_up)[which]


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


def for_reading(p: dict) -> Any:
    """Return the Herbie object for a file, which keeps its parts out of the way."""
    model = one_file(p)
    if model.local_path.is_file() or is_netcdf(p):
        return model  # The reader of NetCDF files looks for each file itself.
    return one_file(p | {"saveDir": _previews.name})


_downloads = tuple(threading.Lock() for _ in range(64))


def download_field(model: Any, p: dict, field: dict) -> Path:
    """
    Download one field of a file, unless it is there.

    The mean of an ensemble and the map of a member need the same field at the same
    time, and Windows does not let one replace a file that the other one reads.
    """
    import polars as pl

    name = f"{_file_key(p)} {field['column']} {field['value']}"
    with download_lock(name):
        return model.download(pl.col(field["column"]) == field["value"])


def picked(
    p: dict,
    fields: Sequence[dict],
    places: list[tuple[float, float]],
    between: bool = False,
) -> list[list[Any]]:
    """
    Return for each of some fields of a file what is in its messages at some places.

    A field is one of these, by its number in ``sub``.
    """
    model = for_reading(p)
    if is_netcdf(p):
        found = _netcdf.at(model, [f["value"] for f in fields], places, between)
        return [found[f["value"]] for f in fields]
    return [
        _picker(download_field(model, p, field), places, between) for field in fields
    ]


def pick(
    p: dict, field: dict, places: list[tuple[float, float]], between: bool = False
) -> Any:
    """Return one field of a file at some places."""
    (messages,) = picked(p, [field], places, between)
    return messages[min(field.get("sub", 1), len(messages)) - 1]


def download_lock(name: str) -> threading.Lock:
    """Return the lock for a download, so that the same one never runs twice at once."""
    return _downloads[hash(name) % len(_downloads)]


def read_layer(p: dict, field: dict) -> Any:
    """Get one field of a file, as a layer on a map."""
    import maps
    import polars as pl
    import products

    from herbie.v2._xarray import _CFGRIB_READ_KEYS

    p = products.home(p, field)
    model = for_reading(p)
    if is_netcdf(p):
        import netcdf

        return netcdf.layer(_netcdf.map(model, field))
    search = pl.col(field["column"]) == field["value"]
    download_field(model, p, field)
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
        if p["model"] == "MRMS":
            da = da.where(~da.isin(maps.NO_RADAR))
        one = maps.layer(da)
        # The code for an image needs its name.
        return maps.replace(one, attrs=one.attrs | {"name": str(da.name)})


def derive(field: dict, parts: list) -> Any:
    """Make a field from others."""
    import maps

    if field["derived"] == "special":
        return maps.special_layer(field, parts)
    make = {"speed": maps.wind_speed, "direction": maps.wind_direction}
    return make[field["derived"]](*parts)


def _layer_key(p: dict, field: dict) -> str:
    """Return a text that is the same for the same field of the same file."""
    names = ("model", "options", "provider", "run", "step", "member")
    wanted = [
        field.get(k)
        for k in (
            *("column", "value", "sub", "variable", "limits", "special"),
            "product",
        )
    ]
    return json.dumps([{k: p.get(k) for k in names}, wanted], sort_keys=True)


class Layers:
    """Keeps the fields that were used last, so that only the first look is slow."""

    LIMIT = 40  # The transport of vapor needs about 20 for one map.

    def __init__(self) -> None:
        self._kept = Kept(self.LIMIT)

    def get(self, p: dict, field: dict) -> Any:
        """Return a field, also one that is derived from others."""
        import ensemble

        member = p.get("member")
        if member in ensemble.STATISTICS:
            return self._kept.get(_layer_key(p, field), lambda: statistic(p, field))
        if member is not None:
            p, field = member_field(p, field)
        return self._kept.get(_layer_key(p, field), lambda: self._make(p, field))

    def _make(self, p: dict, field: dict) -> Any:
        if "derived" not in field:
            return read_layer(p, field)
        with ThreadPoolExecutor(4) as pool:
            parts = list(pool.map(lambda part: self.get(p, part), field["parts"]))
        return derive(field, parts)


_layers = Layers()


class Fields:
    """Loads the reader of NetCDF files when it is needed."""

    @functools.cached_property
    def _reader(self) -> Any:
        import netcdf

        return netcdf.Reader(Kept, download_lock, Path(_previews.name))

    def __getattr__(self, name: str) -> Any:
        """Return a method of the reader."""
        return getattr(self._reader, name)


_netcdf = Fields()


class Picker:
    """Loads the reader of points when it is needed, because that takes a while."""

    def __init__(self) -> None:
        self._read: Any = None
        self._lock = threading.Lock()

    def __call__(
        self, path: Any, places: list[tuple[float, float]], between: bool = False
    ) -> list[Any]:
        """Return all messages of a file at some places."""
        import points

        with self._lock:
            self._read = self._read or points.Picker(_drawing)
        return self._read(path, places, between)


_picker = Picker()


def is_overlay(kind: str, field: dict) -> bool:
    """Return True if a field can be drawn as these contours."""
    name = field["name"].lower()
    if kind == "terrain":
        # The height of the ground in the model; ECMWF multiplies it by gravity.
        heights = ("geopotential height", "geopotential")
        return name in heights and field["level"] == "surface"
    if kind == "z500":
        return name == "geopotential height" and field["level"] in ("500 mb", "500 hPa")
    return field["variable"] in ("PRMSL", "MSLET", "MSLMA", "msl") or (
        name.startswith("pressure") and "sea level" in field["level"]
    )


def inventories(p: dict) -> Iterator[tuple[dict, list[dict]]]:
    """
    Yield a file with its fields, and then the other files of the same time.

    Some models have the levels, the surface or the pressure in another product.
    """
    import products

    from herbie.v2 import Herbie
    from herbie.v2._errors import HerbieError

    choices = products.each(p)
    own = products.joined(p)
    params = Herbie[p["model"]].PARAMS
    chosen = p.get("options") or {}
    for option in ("level_type", "product"):
        current = chosen.get(option, params.get(option, {}).get("default"))
        for value in params.get(option, {}).get("valid", ()):
            if value != current and value not in own and len(choices) < 8:
                choices.append(p | {"options": chosen | {option: value}})
    for choice in choices:
        try:
            yield choice, inventory(choice)["fields"]
        except (HerbieError, ValueError):
            continue  # This product does not exist for this run or lead time.


def find_overlay(p: dict, kind: str, near: dict) -> tuple[dict, dict]:
    """Return the file and the field for contours."""
    known = inventories(p)
    if kind == "terrain":
        # It never changes, so one file is enough for a whole movie. Many models also
        # have it in the first file only.
        first = p | {"step": 0}
        known = chain(islice(inventories(first), 1), known)
        if p.get("member") is not None:
            # The members of some models do not have it, but the ordinary forecast does.
            plain = {key: value for key, value in first.items() if key != "member"}
            known = chain(known, inventories(plain | {"options": {}}))
    for choice, fields in known:
        found = [field for field in fields if is_overlay(kind, field)]
        # In a file with many members, take the one that is shown.
        found.sort(
            key=lambda f: (f["extra"] != near["extra"], f["time"] != near["time"])
        )
        if found:
            return choice, found[0]
    label = {"terrain": "terrain height", "z500": "500 mb height"}.get(
        kind, "sea level pressure"
    )
    raise ValueError(f"{p['model']} has no {label} for this run and lead time.")


def covers(field: dict, run: datetime) -> tuple[datetime, datetime] | None:
    """Return the hours that a total, an average or an extreme is for."""
    found = period(field["time"])
    if found is None:
        return None
    first = run + timedelta(hours=found[0])
    return first, first + timedelta(hours=found[1])


def runs_back(p: dict, last: datetime, days: int) -> Iterator[datetime]:
    """Yield the runs of a model until *last*, the newest first."""
    model = make(p, p["run"], p["step"])
    for back in range(days):
        day = (last - timedelta(days=back)).replace(hour=0, minute=0)
        runs = [
            day + timedelta(hours=hour, minutes=minute)
            for hour in model.cycles
            for minute in minutes_of(model)
        ]
        yield from (run for run in sorted(runs, reverse=True) if run <= last)


def analysis_of(p: dict, field: dict) -> tuple[dict, dict]:
    """
    Return the file and the field of the analysis for the time of a forecast.

    Without a run at that hour, or if a field is not in the first file of a run, as a
    total, it is that of the shortest forecast. That can be the forecast itself.
    """
    from herbie.v2._errors import DataNotFoundError

    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    valid = run + timedelta(hours=lead_of(p)) + minutes_late(p)
    now = datetime.now(UTC).replace(tzinfo=None)
    when = f"{valid:%Y-%m-%d %H:%M} UTC"
    if valid > now:
        raise ValueError(
            f"There is no analysis for {when} yet, because that time is still to come."
        )
    minutes = re.match(r"(\d+) min", field["time"])
    if minutes and int(minutes[1]) % 60:
        raise ValueError("There is an analysis for full hours only.")
    wanted = covers(field, run)
    # A total must begin after the start of the run.
    last = wanted[0] if wanted else valid
    tries = 0
    for newer in runs_back(p, last, (last - run).days + 2):
        hours = (valid - newer).total_seconds() / 3600
        if newer < run or tries == MOST_TRIES:
            break
        steps = steps_of(p, newer)
        if hours != int(hours) or (steps and int(hours) not in steps):
            continue
        tries += 1
        choice = p | {"run": f"{newer:%Y-%m-%d %H:%M}", "step": int(hours)}
        try:
            try:
                known = inventory(choice)
            except DataNotFoundError:
                if p.get("provider") in (None, "", "any"):
                    raise
                # The provider of the forecast may get the files later than others.
                choice["provider"] = "any"
                known = inventory(choice)
        except DataNotFoundError:
            if now - valid < timedelta(hours=12):
                # An older run would be shown until the page is opened again.
                raise ValueError(f"The analysis for {when} is not there yet.") from None
            continue
        fields = known["fields"] + known["specials"]
        if wanted:
            fields = [f for f in fields if covers(f, newer) == wanted]
        if "lead" in field:
            fields = [f for f in fields if f.get("lead", hours) == hours]
        if found := same_field(fields, field):
            return choice, found
    raise ValueError(f"There is no analysis of this field for {when}.")


def at_analysis(p: dict) -> dict:
    """
    Return the request for the analysis instead of the forecast, if that is wanted.

    With ``behind``, it is the one for the layers of the other run of a difference.
    """
    if p.get("behind"):
        return other_side(p)
    if p.get("show") != "analysis":
        return p
    choice, field = analysis_of(p, p["field"])
    # It is only looked for once.
    more = {"show": "found", "field": field}
    if wind := p.get("barbs"):
        more["barbs"] = wind_in(choice, wind)
    return choice | more


def run_before(p: dict, field: dict) -> tuple[dict, dict]:
    """
    Return the file and the field of the forecast before this one.

    That is the newest older run with a forecast for the same time. The run just
    before is left out if it does not go that far, as most runs of the HRRR.
    """
    from herbie.v2._errors import HerbieError

    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    other_hours: datetime | None = None
    for older in runs_back(p, run, 3):
        if other_hours and older.date() < other_hours.date():
            break
        hours = (run - older).total_seconds() / 3600 + p["step"]
        if older >= run or hours != int(hours):
            continue
        steps = steps_of(p, older)
        if steps and int(hours) not in steps:
            continue
        choice = p | {"run": f"{older:%Y-%m-%d %H:%M}", "step": int(hours)}
        try:
            known = inventory(choice)
        except HerbieError:
            continue  # It is missing, or it does not go that far.
        fields = known["fields"] + known["specials"]
        wanted = covers(field, run)
        if wanted:
            same = [f for f in fields if covers(f, older) == wanted]
            other_hours = other_hours or (None if same else older)
            fields = same
        if found := same_field(fields, field):
            return choice, found
    if other_hours:
        raise ValueError(
            "The run before has no value for the same hours, because this one counts "
            "from its own start. Choose the field for the last hours instead, if there "
            "is one."
        )
    raise ValueError("There is no older run with a forecast for this time.")


def compared(p: dict) -> tuple[dict, dict]:
    """Return the file and the field that are subtracted from a forecast."""
    if p["show"] == "change":
        return run_before(p, p["field"])
    choice, field = analysis_of(p, p["field"])
    if choice["step"] and (choice["run"], choice["step"]) == (p["run"], p["step"]):
        raise ValueError(
            "The model has no analysis for this time, and this is its shortest "
            "forecast, so there is nothing to compare it with."
        )
    return choice, field


FAINT = ("mslp", "z500")
"""The contours that a difference also has of the other run. The terrain never changes."""


def other_side(p: dict) -> dict:
    """Return the request for the layers of what is subtracted from a forecast."""
    choice, field = compared(p)
    wind = p.get("barbs")
    return choice | {
        "field": field,
        "show": "",
        "behind": False,
        "barbs": wind_in(choice, wind) if wind else None,
        "overlays": [kind for kind in p.get("overlays", []) if kind in FAINT],
    }


def faint_layers(p: dict) -> tuple[dict, dict[str, tuple[dict, dict]]] | None:
    """
    Return the request for the other run of a difference, and where its contours are.

    It has no layers that are missing there, as the map is still right without them.
    """
    if p.get("show") not in ("change", "error"):
        return None
    if not p.get("barbs") and not set(FAINT) & set(p.get("overlays", [])):
        return None
    other = other_side(p)
    found = {}
    for kind in other["overlays"]:
        with contextlib.suppress(ValueError):
            found[kind] = find_overlay(other, kind, other["field"])
    return other, found


def named_run(p: dict) -> str:
    """Return the run and the lead time of a request."""
    return f"{p['run']} UTC F{p['step']:03d}"


def named_analysis(p: dict) -> str:
    """Return what the file of `analysis_of` has."""
    return "shortest forecast" if lead_of(p) else "analysis"


def changed(p: dict) -> tuple[Any, Any, str]:
    """
    Return the change since the run before, or the difference from the analysis.

    Also returns its style, and the title with a place for the name of the field.
    """
    import maps

    field = p["field"]
    if field.get("categories"):
        raise ValueError("These are categories, so there is no change to show.")
    other, before = compared(p)
    with ThreadPoolExecutor(2) as pool:
        new, old = pool.map(_layers.get, (p, other), (field, before))
    if new.attrs.get("GRIB_stepType") == "accum" and not period(field["time"]):
        raise ValueError(
            "This field is the total since the start of each run, so two runs "
            "cannot be compared."
        )
    one, look = maps.change(new, old, field, p.get("units"))
    run = named_run(other)
    if p["show"] == "change":
        return one, look, f"Change of {{}}, since the run {run}"
    return one, look, f"Difference in {{}}, from the {named_analysis(other)} {run}"


def minus(p: dict) -> tuple[Any, Any]:
    """Return how much a model differs from the reference in *minus*, and its style."""
    import compare
    import maps

    main, field = p["minus"], p["field"]
    with ThreadPoolExecutor(2) as pool:
        one, reference = pool.map(_layers.get, (p, main), (field, main["field"]))
    if "accum" in (x.attrs.get("GRIB_stepType") for x in (one, reference)):
        hours = [
            compare.window(
                file["field"],
                datetime.strptime(file["run"], "%Y-%m-%d %H:%M"),
                file["step"],
            )
            for file in (p, main)
        ]
        if hours[0] != hours[1]:
            raise ValueError(
                f"{p['model']} and {main['model']} have totals for different hours, so "
                "there is no difference to show. Choose a time, a run or a total that "
                "both have."
            )
    return maps.difference(one, reference, (field, main["field"]), p.get("units"))


_projections: dict[str, Any] = {}
"""Those that were shown, by their key. Other models can be drawn on them."""


def name_of(p: dict) -> str:
    """Return the model of a request for a title, and the member if there is one."""
    import ensemble

    member = p.get("member")
    return p["model"] if member is None else f"{p['model']} {ensemble.label(member)}"


def map_of(p: dict) -> tuple[Any, Any, str]:
    """Return the layer, the style and the title for the field in a request."""
    import maps
    import special

    p = at_analysis(p)
    field = p["field"]
    words = "{}"
    model = name_of(p)
    if p.get("minus"):
        one, look = minus(p)
        model = f"{model} minus {name_of(p['minus'])}"
    elif p.get("show") in ("change", "error"):
        one, look, words = changed(p)
    else:
        whole = _layers.get(p, field)
        if p.get("show"):
            words = f"{named_analysis(p).capitalize()} of {{}}"
        style = maps.spread if p.get("member") == "spread" else maps.prepare
        one, look = style(whole, field, p.get("units"))
        if whole.attrs.get("members", 0) < whole.attrs.get("of", 0):
            model += " of {members} of {of} members".format(**whole.attrs)
    if (first := p.get("onto")) and first["key"] in _projections:
        one = one.onto(_projections[first["key"]], tuple(first["box"]))
    _projections[one.key] = one.crs
    if near := p.get("around"):
        one = one.around(near["lat"], near["lon"], near["reach"])
    label = (
        field["variable"] if "derived" in field else field["name"] or field["variable"]
    )
    if "special" in field:
        label = special.title(field)
    label = ", ".join(filter(None, [label, field["level"]]))
    label = words.replace("{}", label)
    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    valid = run + timedelta(hours=lead_of(p)) + minutes_late(p)
    title = (
        f"{model}  {label}\n"
        f"Run {run:%Y-%m-%d %H:%M} UTC   F{lead_of(p):03g}   "
        f"Valid {valid:%Y-%m-%d %H:%M} UTC"
    )
    return one, look, title


def wind_of(p: dict) -> tuple[Any, Any]:
    """Return both parts of the wind for the barbs in a request."""
    if not p["barbs"]:
        raise ValueError("The analysis has no wind at this level.")
    with ThreadPoolExecutor(2) as pool:
        u, v = pool.map(lambda k: _layers.get(p, p["barbs"][k]), "uv")
    return u, v


_figures: dict[str, int] = {}
"""How many figures each panel of a page has asked for, so that old ones are not drawn."""


def figure(p: dict) -> dict:
    """Draw a finished figure of one field, or of a part of it."""
    import maps

    p = at_analysis(p)
    one, look, title = map_of(p)
    overlays = {
        kind: _layers.get(*find_overlay(p, kind, p["field"]))
        for kind in p.get("overlays", [])
        if kind != "fires"
    }
    wind = None
    if chosen := p.get("barbs"):
        wind = maps.Barbs(
            *wind_of(p), chosen["level"], chosen["density"], chosen["opacity"]
        )
    behind = None
    if both := faint_layers(p):
        other, found = both
        blown = None
        if chosen := other["barbs"]:
            blown = maps.Barbs(
                *wind_of(other), chosen["level"], chosen["density"], chosen["opacity"]
            )
        lines = {kind: _layers.get(*place) for kind, place in found.items()}
        behind = maps.Behind(named_run(other), lines, blown)
    names = None
    if chosen := p.get("cities"):
        import cities

        found = cities.on_map(one.crs, one.box)
        names = maps.Cities(found, chosen["density"], chosen["opacity"])
    burnt = None
    if "fires" in p.get("overlays", []):
        # Without the archive, there is still the figure.
        with contextlib.suppress(Exception):
            burnt, _ = fire_outlines(p, one.crs, one.box)
    night = None
    if chosen := p.get("night"):
        run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
        night = maps.Night(run + timedelta(hours=lead_of(p)), chosen["opacity"])
    area = p.get("area")
    # The map beside a time series has no key.
    box = area["box"] if area and area.get("key", one.key) == one.key else None
    if shown := p.get("limits"):
        # Those of the interactive map, which are for all of it and not for this part.
        look = maps.replace(look, limits=tuple(shown))
    with _drawing:
        if "token" in p and p["token"] != _figures[p.get("panel", "")]:
            raise ValueError("A newer figure was asked for.")
        return maps.figure(
            one,
            look,
            title,
            box=box,
            overlays=overlays,
            wind=wind,
            behind=behind,
            track=track_of(p),
            counties=p.get("counties", False),
            fires=burnt,
            cities=names,
            night=night,
            cmap=p.get("cmap"),
            vmin=p.get("vmin"),
            vmax=p.get("vmax"),
            file_format=p.get("format", "png"),
            dpi=p.get("dpi", 170),
        )


def searches_for(file: dict, field: dict) -> tuple[str | None, str | None]:
    """
    Return two searches for a field, or None for one that also finds others.

    The first has the variable and its level, which are the same at all lead times. The
    second has the whole text.
    """
    import bulk
    import polars as pl

    from herbie.v2._inventory import search_text

    rows = one_file(file).inventory()
    own = rows.filter(pl.col(field["column"]) == field["value"])
    if own.height > 1 and "submessage" in own.columns:
        own = own.filter(pl.col("submessage").fill_null(1) == field.get("sub", 1))
    if own.is_empty():
        raise ValueError(f"{field['variable']} was not found in the file.")
    if "lead" in field or file["model"] in (*PACKED, *SPANS):
        raise ValueError(
            "There is no Python code yet for files that have several lead times."
        )
    texts = rows.select(search_text(rows).alias("text"))["text"]
    text = own.select(search_text(own).alias("text"))["text"][0]
    # GFS has the rain of the first hours twice, under the same text.
    short, whole = (
        search if texts.filter(texts.str.contains(search)).n_unique() == 1 else None
        for search in (bulk.patterns(own)[0], bulk.escape(text))
    )
    return short, whole


def search_for(file: dict, field: dict) -> Any:
    """Return a search that finds only this field, and at other lead times too if possible."""
    if is_netcdf(file):
        import netcdf

        return netcdf.search_of(one_file(file), field)
    if search := next(filter(None, searches_for(file, field)), None):
        return search
    raise ValueError(
        f"The file has {field['variable']} more than once under the same name, so there "
        "is no search that finds only this one."
    )


def source_of(p: dict, field: dict) -> Any:
    """Return where a field of a map comes from, for the code that makes the same map."""
    import ensemble
    import products
    import script

    whole = _layers.get(p, field)
    if p.get("member") is None:
        p = products.one_home(p, field)
    parts = field["parts"] if "derived" in field else [field]

    def searches(file: dict, parts: list[dict]) -> list[tuple[str, str]]:
        return [
            (search_for(file, part), read_part(file, part).attrs["name"])
            for part in parts
        ]

    def read_part(file: dict, part: dict) -> Any:
        return whole if "derived" not in field else read_layer(file, part)

    member = p.get("member")
    if member is None:
        return script.Source(p, field, whole, searches(p, parts))
    if member not in ensemble.STATISTICS:
        file, own = member_field(p, field)
        parts = own["parts"] if "derived" in own else [own]
        return script.Source(file, own, whole, searches(file, parts))
    if found := official(p, field):
        file, own = found
        return script.Source(file, own, whole, searches(file, [own]))
    if field.get("derived") == "direction":
        raise ValueError(
            "There is no code yet for the mean direction of the wind. The one for the "
            "speed works."
        )
    one = ensemble_of(p)
    both = []
    for number in one.members[-2:] if one.together else one.members[:1]:
        file, own = member_field(p | {"member": number}, field)
        own_parts = own["parts"] if "derived" in own else [own]
        both.append((number, searches(file, own_parts)))
    number, found = both[0]
    if one.together:
        # The member is a part of the search.
        found = [(re.sub(rf":{number}:", ":{member}:", s), name) for s, name in found]
        other, wanted = both[1]
        if [(s.replace("{member}", str(other)), name) for s, name in found] != wanted:
            raise ValueError("There is no code for the members of this file.")
        # The control run can be in a file of its own.
        members = one.members[1:] if one.members[0] == 0 else one.members
        return script.Source(file, field, whole, found, members, member_option=False)
    return script.Source(file, field, whole, found, one.members)


def python(p: dict) -> dict:
    """Write Python code that makes the same image."""
    import tidy

    return {"code": tidy.tidy(code_of(p))}


def code_of(p: dict) -> str:
    """Write the code, before it is formatted."""
    if plot := p.get("plot"):
        return {"series": series_code, "sounding": sounding_code}[plot](p)
    import maps
    import script

    p = at_analysis(p)
    one, look, title = map_of(p)
    area = p.get("area")
    box = tuple(area["box"]) if area else one.box
    part = one.crop(box)
    cmap = p.get("cmap") or look.cmap
    vmin, vmax = p.get("vmin"), p.get("vmax")
    if shown := p.get("limits"):
        # Those of the interactive map, which are for all of it and not for this part.
        look = maps.replace(look, limits=tuple(shown))
    norm = maps.normalize(part.values, look, cmap, one.units, vmin, vmax)
    combine, other = "", None
    if p.get("minus"):
        combine, other = "minus", source_of(p["minus"], p["minus"]["field"])
    elif p.get("show") in ("change", "error"):
        combine, other = p["show"], source_of(*compared(p))
    elif p.get("member") == "spread":
        combine = "spread"
    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    picture = script.Picture(
        *(title, one, look, box, source_of(p, p["field"]), norm, cmap),
        run + timedelta(hours=lead_of(p)),
        other=other,
        combine=combine,
        counties=p.get("counties", False),
        track=track_of(p),
        night=p["night"]["opacity"] if p.get("night") else None,
        line=[(end["lat"], end["lon"]) for end in p.get("line") or []],
    )
    if (near := p.get("around")) and not picture.line:
        picture.point = near["lat"], near["lon"]
    problems = {"centers": "highs and lows", "fires": "wildfire outlines"}
    for kind in p.get("overlays", []):
        if kind in problems:
            picture.missing.append(problems[kind])
        else:
            choice, field = find_overlay(p, kind, p["field"])
            picture.contours[kind] = source_of(choice, field)
    if chosen := p.get("barbs"):
        u, v = (source_of(p, chosen[name]) for name in "uv")
        picture.barbs = maps.replace(u, parts=[*u.parts, *v.parts]), chosen
        if u.layer.regridded and u.layer.attrs.get("GRIB_uvRelativeToGrid") == 1:
            raise ValueError("The wind barbs of this model cannot be drawn.")
    if both := faint_layers(p):
        run_of, found = both
        for kind, place in found.items():
            picture.faint_contours[kind] = source_of(*place)
        if chosen := run_of["barbs"]:
            u, v = (source_of(run_of, chosen[name]) for name in "uv")
            picture.faint_barbs = (
                maps.replace(u, parts=[*u.parts, *v.parts]),
                chosen,
            )
        picture.behind = named_run(run_of)
    if chosen := p.get("cities"):
        import cities

        found = maps.Cities(cities.on_map(one.crs, box), chosen["density"])
        width = min(8.7, 8.0 * (box[1] - box[0]) / (box[3] - box[2]))
        picture.city_opacity = chosen["opacity"]
        picture.cities = [
            (name, *maps.PLATE.transform_point(x, y, one.crs))
            for name, x, y in maps.choose_cities(found, one.crs, box, width)
        ]
    with _drawing:
        return script.write(picture)


NO_CODE = (
    "There is no Python code yet for values at a point of models with NetCDF files. "
    "The maps have code."
)


def turn_at(p: dict, part: dict, place: tuple[float, float]) -> float:
    """Return the angle from the y axis of the grid to north at a point, in degrees."""
    return math.degrees(float(pick(p, part, [place]).north[0]))


def series_code(p: dict) -> str:
    """
    Write Python code for a time series at one point.

    ``files`` has the lead times of each run that were read, ``point`` is the number of
    the point, and ``units`` are those of each plot.
    """
    import maps
    import products
    import script
    import script_points

    if not p["files"]:
        raise ValueError("There are no values yet, so there is no code.")
    if is_netcdf(p):
        raise ValueError(NO_CODE)
    if p.get("picked"):
        raise ValueError(
            "There is no Python code yet for one forecast of each run. "
            "Click the box again for a whole run, which has code."
        )
    runs = {run: sorted(steps) for run, steps in sorted(p["files"].items())}
    # The files of all runs are alike, so one for each lead time is enough.
    newest = {step: run for run, steps in runs.items() for step in steps}
    at = p["points"][p["point"]]
    place = at["lat"], at["lon"]
    every = list(p.get("members") or [])
    one = ensemble_of(p) if every else None
    together = one is not None and one.together
    missing = []
    if together and every[0] == 0:
        # The control run can be in a file of its own.
        every, missing = every[1:], ["the control run"]
    if one and not every:
        raise ValueError("Choose more members than the control run.")
    number = every[-1] if every else None

    def find(field: dict, step: int) -> tuple[dict, dict] | None:
        """Return the request for a file, and the field there."""
        choice = p | {"run": newest[step], "step": step, "member": number}
        known = inventory(choice)
        found = same_field(known["fields"] + known["specials"], field)
        if found is None:
            return None
        file = member_file(choice)[0] if one else products.one_home(choice, found)
        return {k: v for k, v in file.items() if k != "member"}, found

    def searches(found: tuple[dict, dict] | None) -> list | None:
        if found is None:
            return None
        file, field = found
        texts = [searches_for(file, part) for part in field.get("parts", [field])]
        if together:
            mark = f":{number}:"
            texts = [(None, b and b.replace(mark, ":{member}:")) for _, b in texts]
            if not all(b and "{member}" in b for _, b in texts):
                raise ValueError("There is no code for the members of this file.")
        return texts

    plots = []
    for i, field in enumerate(p["fields"]):
        with ThreadPoolExecutor(8) as pool:
            files = dict(
                zip(
                    newest, pool.map(lambda s, f=field: find(f, s), newest), strict=True
                )
            )
            texts = dict(zip(newest, pool.map(searches, files.values()), strict=True))
        there = [step for step in sorted(files) if files[step]]
        if not there:
            raise ValueError(f"{field['variable']} is not in the files.")
        file, own = files[there[0]]
        parts = own.get("parts", [own])
        layers = [read_layer(file, part) for part in parts]
        about = at_points(file | {"points": [at]}, own)
        found, needs = [], []
        for k, layer in enumerate(layers):
            name = f"searches_{i + 1}" + (f"_{k + 1}" if len(layers) > 1 else "")
            search, lines = script_points.search_code(
                {step: texts[step][k] for step in there}, name
            )
            needs += lines
            found.append((search, layer.attrs["name"]))
        layer = layers[0]
        if own.get("derived") == "special":
            layer = maps.replace(layer, units=own["units"])
        is_wind = own.get("derived") in ("speed", "direction")
        title = (
            own["variable"] if "derived" in own else own.get("name") or own["variable"]
        )
        plots.append(
            script_points.Plot(
                p["names"][i] or title,
                p["units"][i],
                about.get("kind", ""),
                script.Source(
                    *(file, own, layer, found, tuple(every)),
                    member_option=not together,
                ),
                needs,
                turn_at(file, parts[0], place) if is_wind else 0,
                p["dots"][i],
                bool(p.get("barbs")) and not every and own.get("derived") == "speed",
            )
        )
    title = p["title"]
    return script_points.Series(
        title=title,
        place=place,
        runs=runs,
        plots=plots,
        members=every,
        view=p.get("view", "both"),
        missing=missing,
    ).write()


def sounding_code(p: dict) -> str:
    """Write Python code for a skew-T."""
    import bulk
    import polars as pl
    import script_points

    from herbie.v2._inventory import search_text

    if is_netcdf(p):
        raise ValueError(NO_CODE)
    at = p["points"][0]
    place = at["lat"], at["lon"]
    (choice, wanted), lower = profile_fields(p)
    rows = one_file(choice).inventory()
    rows = rows.with_columns(search_text(rows).alias("text"))
    levels, layer = {}, None
    turn = 0.0
    for key, names in zip(("t", "td", "rh", "q", "u", "v"), ON_LEVELS, strict=True):
        parts = [part for part in wanted if part["variable"] in names]
        if not parts:
            continue
        own = rows.filter(pl.col(parts[0]["column"]).is_in([f["value"] for f in parts]))
        if "submessage" in own.columns:
            sub = pl.col("submessage").fill_null(1)
            own = own.filter(sub == parts[0].get("sub", 1))
        search = script_points.level_search(
            own["text"].to_list(),
            bulk.patterns(own.drop("text")),
            rows["text"].to_list(),
        )
        one = read_layer(choice, parts[0])
        layer = layer or one
        levels[key] = search, one.attrs["name"]
        if key == "u":
            turn = turn_at(choice, parts[0], place)
    sounding = script_points.Sounding(
        sounding_title(p), place, choice, levels, layer, turn=turn
    )
    if lower:
        file, parts = lower
        found = {key: (part, read_layer(file, part)) for key, part in parts.items()}
        sounding.ground_file = file
        sounding.ground = {
            key: (search_for(file, part), one.attrs["name"])
            for key, (part, one) in found.items()
        }
        sounding.ground_layer = next(one for _, one in found.values())
    return script_points.SkewT(sounding).write()


def values(p: dict) -> dict:
    """Return the values of one field for the interactive map."""
    import maps

    one, look, title = map_of(p)
    return maps.interactive(one, look) | {"title": title, "other": other_file(p)}


def other_file(p: dict) -> dict | None:
    """Return the run and lead time of an analysis, or of what a map is compared with."""
    show = p.get("show")
    if p.get("minus") or show not in ("analysis", "change", "error"):
        return None
    choice, _ = analysis_of(p, p["field"]) if show == "analysis" else compared(p)
    return {"run": choice["run"], "step": choice["step"]}


def base(p: dict) -> dict:
    """Return coastlines and borders for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    with _drawing:
        return maps.base_lines(one.crs, one.box)


def counties(p: dict) -> dict:
    """Return the borders of US counties for the interactive map.

    The other lines are there too, with those of the United States from the same source.
    """
    import maps

    one, _, _ = map_of(p)
    with _drawing:
        lines = maps.county_lines(one.crs, one.box)
        base = maps.base_lines(one.crs, one.box, counties=True) if lines else None
        return {"counties": lines, "base": base}


def find_places(p: dict) -> dict:
    """Find cities by name. The list of cities is downloaded the first time."""
    import cities

    return {"places": cities.search(p["text"])}


def city_names(p: dict) -> dict:
    """Return the cities on the interactive map, the largest first."""
    import cities

    one, _, _ = map_of(p)
    digits = 1 if one.box[3] - one.box[2] > 400 else 4
    found = cities.on_map(one.crs, one.box)
    return {
        "names": found["name"].to_list(),
        "x": found["x"].round(digits).to_list(),
        "y": found["y"].round(digits).to_list(),
        "people": found["population"].to_list(),
    }


def storm_years(_: dict) -> dict:
    """List the years with best tracks. This does not use the network."""
    import storms

    return storms.years()


def storms_of(p: dict) -> dict:
    """List the storms of a year, which are downloaded the first time."""
    import storms

    return {"storms": storms.table(storms.of_year(p["year"]))}


def storm(p: dict) -> dict:
    """Return the best track of a storm."""
    import storms

    return {"points": storms.track(storms.of_year(p["year"]), p["id"])}


def track(p: dict) -> dict:
    """Return the places of a best track on the interactive map."""
    import maps

    one, _, _ = map_of(p)
    points = storm(p["track"])["points"]
    x, y = maps.track_on(
        one.crs, one.box, [q["lon"] for q in points], [q["lat"] for q in points]
    )
    return {
        "places": [
            [round(a, 3), round(b, 3)] if math.isfinite(a) else [None, None]
            for a, b in zip(x.tolist(), y.tolist(), strict=True)
        ]
    }


def track_of(p: dict) -> Any:
    """Return the best track for a figure, if one is wanted."""
    if not (chosen := p.get("track")):
        return None
    import maps
    import storms

    points = storm(chosen)["points"]
    valid = datetime.strptime(p["run"], "%Y-%m-%d %H:%M") + timedelta(hours=p["step"])
    valid += minutes_late(p)
    now = storms.place_at(points, valid)
    return maps.Track(
        chosen["name"],
        [(q["lon"], q["lat"], q["color"]) for q in points],
        (now["lon"], now["lat"]) if now else None,
        *(chosen["id"], chosen["year"]),
    )


def land(p: dict) -> dict:
    """Return land and lakes for the interactive map."""
    import maps

    one, _, _ = map_of(p)
    with _drawing:
        return maps.land_rings(one.crs, one.box)


def contours(p: dict) -> dict:
    """Return contour lines, highs and lows, or outlines for the interactive map."""
    import maps

    p = at_analysis(p)
    one, _, _ = map_of(p)
    if p["kind"] == "fires":
        found, note = fire_outlines(p, one.crs, one.box)
        return maps.outline_lines(found, one.crs) | {"note": note}
    source = _layers.get(*find_overlay(p, p["kind"], p["field"]))
    if p["kind"] == "centers":
        return {
            "lines": [],
            "colors": maps.CENTER_COLORS,
            "centers": maps.pressure_centers(source, one.crs, one.box),
        }
    lines = maps.contour_lines(p["kind"], source, one.crs, one.box)
    return lines | {"of": named_run(p)}


def barbs(p: dict) -> dict:
    """Return the wind for the interactive map."""
    import maps

    p = at_analysis(p)
    one, _, _ = map_of(p)
    return maps.barbs(*wind_of(p), one.crs, one.box) | {"of": named_run(p)}


def color_maps(_: dict) -> dict:
    """Return all color maps."""
    import maps

    return maps.color_maps()


# ---------------------------------------------------------------------------
# Points
# ---------------------------------------------------------------------------

MOST_FILES = 1500


def period(time: str) -> tuple[float, float, str] | None:
    """Read a time such as ``5-6 hour acc fcst``: the start, the length and the kind."""
    found = re.match(r"(\d+)-(\d+) (min|hour|day)\w* (\w+)", time)
    if found is None:
        return None
    hours = {"min": 1 / 60, "hour": 1, "day": 24}[found[3]]
    first, last = int(found[1]) * hours, int(found[2]) * hours
    return first, last - first, found[4]


def same_field(fields: list[dict], field: dict) -> dict | None:
    """
    Find the same field in a file for another time, as sameField in media/main.js.

    The total since the start stays the total, and that of one hour that of one hour.
    """
    wanted = period(field["time"])

    def distance(item: dict) -> float:
        if item.get("lead") != field.get("lead"):
            return 1e7 + abs(item.get("lead", 0) - field.get("lead", 0))
        found = period(item["time"])
        if wanted is None or found is None:
            return 0 if wanted is found else 1e6
        return (
            1e5 * (found[2] != wanted[2])
            + 1e4 * ((found[0] == 0) != (wanted[0] == 0))
            + (0 if wanted[0] == 0 else abs(found[1] - wanted[1]))
        )

    same = [
        item
        for item in fields
        if all(item[key] == field[key] for key in ("variable", "level", "extra"))
        and item.get("special") == field.get("special")
    ]
    found = min(same, key=distance, default=None)
    return found and found | {"limits": field.get("limits")}


# ---------------------------------------------------------------------------
# The same forecast from another model
# ---------------------------------------------------------------------------

_absent: dict[str, float] = {}
"""Files that were not there, and when that was, because each lead time asks again."""
ASK_AGAIN = 300
"""Seconds after which a file that was not there may be there."""
MOST_TRIES = 8
_products: dict[str, dict] = {}
"""The options with which a model has a variable, because looking takes a while. If no
product has it, these are the ones that the user has chosen."""


@functools.lru_cache(400)
def _runs_on(model: str, options: str, day: datetime) -> tuple:
    """Return the runs of one day with their lead times, the newest first."""
    p = {"model": model, "options": json.loads(options)}
    one = make(p, day, None)
    return tuple(
        (run, steps_of(p, run) or None)
        for hour in sorted(one.cycles, reverse=True)
        for minute in sorted(minutes_of(one), reverse=True)
        for run in [day + timedelta(hours=hour, minutes=minute)]
    )


def runs_of(p: dict, last: datetime, most: timedelta) -> list[tuple]:
    """Return the runs of a model until a time with their lead times, the newest first."""
    ended = make(p, last, None).LAST_RUN
    if ended:
        last = min(last, ended.replace(tzinfo=None))
    options = json.dumps(p["options"], sort_keys=True)
    today = last.replace(hour=0, minute=0)
    return [
        (run, steps)
        for back in range(most.days + 1)
        for run, steps in _runs_on(p["model"], options, today - timedelta(days=back))
        if run <= last
    ]


class NotThereError(ValueError):
    """No file fits now, but one may come later."""


def match(p: dict) -> dict:
    """
    Find the forecast of a model that fits the one of another model.

    *main* has the model, the run, the lead time and the field to compare with. *runs*
    is "same" for the same run or the last one before it, or "newest" for the newest
    run that has a forecast for that time.
    """
    import compare

    from herbie.v2._errors import HerbieError

    main, name = p["main"], p["model"]
    began = datetime.strptime(main["run"], "%Y-%m-%d %H:%M")
    valid = began + timedelta(hours=main["step"]) + minutes_late(main)
    now = datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0)
    last = min(valid, now) if p.get("runs") == "newest" else began
    base = {"model": name, "options": p.get("options") or {}}
    runs = runs_of(base, last, compare.MOST_BACK)
    fitting = compare.candidates(runs, valid, bool(p.get("closest")))
    if not fitting:
        times = compare.nearest(runs, valid)
        near = " and ".join(f"{time:%Y-%m-%d %H:%M}" for time in times)
        raise ValueError(
            f"{name} has no forecast for {valid:%Y-%m-%d %H:%M} UTC."
            + (f" The closest ones are for {near} UTC." if near else "")
        )
    wanted = compare.window(main["field"], began, main["step"])
    which = json.dumps(
        [base, compare.identity(main["field"])], sort_keys=True, default=str
    )
    lacks = False
    first = next(iter(make(base, *fitting[0]).SOURCES))
    # Asking every provider for a run that is not there yet can take long.
    for provider in (first, None):
        for run, step in fitting[:MOST_TRIES]:
            file = {
                **base,
                "options": _products.get(which, base["options"]),
                "provider": provider,
                "run": f"{run:%Y-%m-%d %H:%M}",
                "step": step,
            }
            key = _file_key(file)
            if key in _absent and monotonic() - _absent[key] < ASK_AGAIN:
                continue
            try:
                known = inventory(file)
            except HerbieError:
                _absent[key] = monotonic()
                continue
            field = compare.counterpart(
                main["field"], wanted, known["fields"] + known["specials"], run, step
            )
            if field is None and which not in _products:
                # The levels can be in another product than the surface.
                for choice, _ in islice(inventories(file), 1, None):
                    more = inventory(choice)
                    field = compare.counterpart(
                        main["field"],
                        wanted,
                        more["fields"] + more["specials"],
                        run,
                        step,
                    )
                    if field:
                        file, known = choice, more
                        break
                _products[which] = file["options"]
            if field is None:
                # The first lead time often has less, but other runs have the same.
                lacks = True
                break
            hours = compare.window(field, run, step)
            names = main["model"], name
            notes = (
                compare.remarks(
                    names, valid, run + timedelta(hours=step), (wanted, hours)
                ),
                compare.definition(names, (main["field"], field)),
            )
            note = " ".join(filter(None, notes))
            return {**known, "file": file, "field": field, "note": note}
        if lacks:
            break
    if lacks:
        raise ValueError(f"{name} does not have this variable for this time.")
    raise NotThereError(
        f"No run of {name} from {last:%Y-%m-%d %H:%M} UTC or before is available for "
        f"{valid:%Y-%m-%d %H:%M} UTC."
    )


def at_points(p: dict, field: dict) -> dict:
    """Return a field of one file at some points, in the first unit of its kind."""
    import maps
    import numpy as np
    import points
    import products
    import special

    if field.get("spatial"):
        raise ValueError(f"{field['variable']} compares neighbors, so it needs a map.")
    places = [(at["lat"], at["lon"]) for at in p["points"]]
    read = [
        pick(products.home(p, part), part, places)
        for part in field.get("parts", [field])
    ]
    units = read[0].units
    wind = None
    if field.get("derived") == "speed":
        # Speed in knots and where it comes from, for barbs.
        speeds = np.hypot(read[0].values, read[1].values) * maps.KNOTS
        both = zip(speeds.tolist(), points.direction(*read).tolist(), strict=True)
        wind = [
            [round(a, 1), round(b)] if np.isfinite([a, b]).all() else None
            for a, b in both
        ]
    match field.get("derived"):
        case None:
            values = read[0].values
        case "speed":
            values = np.hypot(read[0].values, read[1].values)
        case "direction":
            values, units = points.direction(*read), "°"
        case _:
            parts = (np.ma.masked_invalid(item.values) for item in read)
            inputs = dict(zip(field["inputs"], parts, strict=True))
            values, units = special.make(field, inputs), field["units"]
    values = np.ma.masked_invalid(np.ma.atleast_2d(values))
    if values.count() == 0:
        return {"values": [None] * len(p["points"])}
    row = maps.Layer(values.astype("float32"), (0, 1, 0, 1), maps.PLATE, units)
    one, look = maps.prepare(row, field)
    return {
        "values": [
            None if value is None else round(value, 4)
            for value in one.values[0].astype(float).tolist()
        ],
        "units": one.units,
        "kind": look.kind,
        "choices": maps.UNITS.get(look.kind, {}),
        "cmap": look.cmap,
        "limits": look.limits,
        "centered": look.centered,
        "hideBelow": look.hide_below,
        "least": maps.least(look.cmap),
        "wind": wind,
    }


def lead_times(p: dict, run: datetime, chosen: list[int] | None) -> list[int]:
    """Return the lead times that the user has chosen, or all of the run."""
    if p["model"] in PACKED and not chosen:
        find_leads(p, [run])
    steps = chosen or steps_of(p, run)
    if chosen and (there := steps_of(p, run)):
        # A range such as 0-48/3 is for runs of any length.
        steps = [step for step in chosen if step in there] or chosen
    if not steps:
        raise ValueError(
            "The lead times of this model are not known in advance. "
            "Enter them, such as 0-48/3."
        )
    return steps


def series_files(p: dict) -> list[tuple[str, list[int]]]:
    """
    Return the runs of a time series and their lead times, the newest run first.

    Either a run and some before it, or the runs with forecasts for a range of
    valid times; or the files that were chosen in the grid.
    """
    if p.get("files"):
        return [(run, list(steps)) for run, steps in p["files"]]
    chosen = parse_steps(p["steps"]) if p.get("steps") else None
    count, every = max(1, int(p.get("runs") or 1)), max(1, int(p.get("every") or 1))
    start = end = None
    if p["mode"] == "run":
        last = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    else:
        start, end = (
            datetime.strptime(p[key].replace("T", " ")[:16], "%Y-%m-%d %H:%M")
            for key in ("start", "end")
        )
        if end < start:
            raise ValueError("The end of the valid times is before their start.")
        last = min(end, datetime.now(UTC).replace(tzinfo=None))
    day = last.replace(hour=0, minute=0)
    model = make(p, day, chosen[0] if chosen else None)
    hours = [(hour, minute) for hour in model.cycles for minute in minutes_of(model)]
    found: list[tuple[str, list[int]]] = []
    newest = None
    furthest = 0
    for _ in range(60):
        for hour, minute in sorted(hours, reverse=True):
            run = day + timedelta(hours=hour, minutes=minute)
            # Counted from the newest one, so that every sixth hour can be 01, 07, …
            newest = newest or (run if run <= last else None)
            if newest is None or run > last:
                continue
            if (newest - run).total_seconds() % (every * 3600):
                continue
            steps = lead_times(p, run, chosen)
            furthest = max(furthest, *steps)
            if start and end:
                steps = [s for s in steps if start <= run + timedelta(hours=s) <= end]
            if steps:
                found.append((f"{run:%Y-%m-%d %H:%M}", steps))
            if len(found) == count:
                return found
        # Older runs do not reach the first valid time any more.
        if start and day + timedelta(hours=furthest) < start:
            break
        day -= timedelta(days=1)
    return found


#: How many runs without their last lead time `begin` looks at. More would take long for a
#: product that never has it.
MOST_PARTIAL = 6


def begin(p: dict) -> dict:
    """
    Return a run with its lead times and fields, to choose from.

    That is the run that is asked for, or the newest one that has files, of a day if
    there is one. With *whole*, it is the newest one that has the last of these lead
    times, because a run comes bit by bit.
    """
    from herbie.v2._errors import HerbieError

    chosen = parse_steps(p["steps"]) if p.get("steps") else None
    asked = p.get("run")
    last = (
        datetime.strptime(asked, "%Y-%m-%d %H:%M")
        if asked
        else datetime.now(UTC).replace(tzinfo=None)
    )
    if not asked and p.get("day"):
        last = datetime.strptime(p["day"], "%Y-%m-%d") + timedelta(hours=23, minutes=59)
    if not asked and not p.get("day"):
        last -= delay_of(make(p, last, None))
    ended = make(p, last, chosen[0] if chosen else 0).LAST_RUN
    if ended and not asked:
        last = min(last, ended.replace(tzinfo=None))
    day = last.replace(hour=0, minute=0)
    model = make(p, day, chosen[0] if chosen else 0)
    hours = [(hour, minute) for hour in model.cycles for minute in minutes_of(model)]
    problem: Exception | None = None
    partial: dict | None = None
    tried = 0
    # A chosen day is not silently replaced by another one.
    runs = [
        run
        for back in range(1 if p.get("day") else 4)
        for hour, minute in sorted(hours, reverse=True)
        if (run := day - timedelta(days=back) + timedelta(hours=hour, minutes=minute))
        <= last
        and (not asked or run == last)
    ][:30]
    places = [p.get("provider")]
    if not asked and not p.get("day") and places[0] in (None, "", "any"):
        # Asking every provider for a run that is not there yet can take a minute, if
        # one of them does not answer. So the first one is asked alone before that.
        places.insert(0, next(iter(model.SOURCES)))
    for provider in places:
        for run in runs:
            if p["model"] in PACKED and not chosen:
                find_leads(p | {"provider": provider}, [run])
            steps = chosen or steps_of(p, run) or [0]
            # The first one has no rain yet, so the list of its fields is shorter.
            step = steps[min(1, len(steps) - 1)]
            choice = {"run": f"{run:%Y-%m-%d %H:%M}", "step": step}
            try:
                known = inventory(p | choice | {"provider": provider})
            except HerbieError as error:
                problem = error
                continue
            result = (
                known
                | choice
                | {
                    "steps": chosen or known.get("steps") or steps,
                    "times": [f"{h:02d}:{m:02d}" for h, m in hours],
                }
            )
            if asked or "whole" not in p or p["model"] in PACKED:
                return result
            wished = parse_steps(p["whole"]) if p["whole"] else steps
            last_step = max((s for s in steps if s in wished), default=step)
            try:
                inventory(p | choice | {"step": last_step, "provider": provider})
            except HerbieError:
                partial = partial or result
                tried += 1
                if tried == MOST_PARTIAL:
                    return partial
                continue
            return result
        if partial:
            return partial
    raise problem or ValueError(f"{p['model']} has no run at that time.")


def plan(p: dict) -> dict:
    """Say how many files a time series needs. This does not use the network."""
    runs = series_files(p)
    return {
        "files": sum(len(steps) for _, steps in runs),
        "runs": [run for run, _ in runs],
        "steps": runs,
    }


# ---------------------------------------------------------------------------
# Bulk download
# ---------------------------------------------------------------------------

MOST_IN_BULK = 50_000


def bulk_files(p: dict) -> dict:
    """
    Find the runs and lead times that the user has chosen. This uses no network.

    ``times`` are the initialization times, all if it is None. ``steps`` is
    empty for the first lead time, which is the analysis of most models.
    """
    first, last = (datetime.strptime(p[key], "%Y-%m-%d") for key in ("first", "last"))
    if last < first:
        raise ValueError("The last date is before the first one.")
    text = (p.get("steps") or "").strip()
    chosen = parse_steps(text) if text and text != "all" else None
    model = make(p, last, chosen[0] if chosen else None)
    every = sorted(
        (hour, minute) for hour in model.cycles for minute in minutes_of(model)
    )
    times = [
        (hour, minute)
        for hour, minute in every
        if p.get("times") is None or f"{hour:02d}:{minute:02d}" in p["times"]
    ]
    now = datetime.now(UTC).replace(tzinfo=None)
    known: set[int] = set()
    files: list[tuple[datetime, int]] = []
    days = (last - first).days + 1
    if days * len(times) > MOST_IN_BULK:
        raise ValueError("Those are too many runs. Choose fewer dates or times.")
    for back in range(days):
        for hour, minute in times:
            run = first + timedelta(days=back, hours=hour, minutes=minute)
            if run > now:
                continue
            steps = make(p, run, None).steps
            known.update(steps or [])
            if p["model"] in PACKED:
                files.append((run, 0))
            elif steps is None:
                files += [(run, step) for step in chosen or [make(p, run, None).step]]
            elif text == "all":
                files += [(run, step) for step in steps]
            else:
                # Some runs of a day end earlier than others.
                files += [(run, s) for s in chosen or steps[:1] if s in steps]
            if len(files) > MOST_IN_BULK:
                raise ValueError(
                    f"Those are more than {MOST_IN_BULK:,} files. Choose fewer."
                )
    return {
        "first": first,
        "last": last,
        "every": every,
        "times": times,
        "known": sorted(known),
        "files": files,
    }


# ---------------------------------------------------------------------------
# The data of an image
# ---------------------------------------------------------------------------


def parts_of(p: dict, field: dict) -> Iterator[tuple[dict, dict]]:
    """Yield the file and the fields in it that a field is made of."""
    import ensemble
    import products

    from herbie.v2._errors import HerbieError

    member = p.get("member")
    if member in ensemble.STATISTICS:
        if found := official(p, field):
            yield found
            return
        there = False
        for number in ensemble_of(p).members:
            # The mean leaves out members that are missing.
            with contextlib.suppress(HerbieError, ValueError):
                yield from parts_of(p | {"member": number}, field)
                there = True
        if not there:
            raise ValueError("No member has this variable.")
        return
    if member is not None:
        p, field = member_field(p, field)
    if "derived" not in field:
        yield products.home(p, field), field
        return
    for part in field["parts"]:
        yield from parts_of(p, part)


def same_in(p: dict, field: dict) -> dict:
    """Return a field in the file of another time."""
    known = inventory(p)
    found = same_field(known["fields"] + known["specials"], field)
    if found is None:
        raise ValueError(f"{field['variable']} is not in this file.")
    return found


def map_parts(p: dict) -> Iterator[tuple[dict, dict]]:
    """Yield the files and fields of a map with its layers."""
    p = at_analysis(p)
    field = p["field"]
    yield from parts_of(p, field)
    if p.get("minus"):
        yield from parts_of(p["minus"], p["minus"]["field"])
    elif p.get("show") in ("change", "error"):
        yield from parts_of(*compared(p))
    for kind in p.get("overlays", []):
        if kind != "fires":
            yield from parts_of(*find_overlay(p, kind, field))
    if wind := p.get("barbs"):
        for name in "uv":
            yield from parts_of(p, wind[name])
    if both := faint_layers(p):
        other, found = both
        for place in found.values():
            yield from parts_of(*place)
        for name in "uv" if other["barbs"] else "":
            yield from parts_of(other, other["barbs"][name])


def image_parts(p: dict) -> list[tuple[dict, dict]]:
    """Return the files and fields of an image."""
    plot = p.get("plot")
    if plot == "sounding":
        (choice, fields), lower = profile_fields(p)
        ground = [(lower[0], part) for part in lower[1].values()] if lower else []
        return [*((choice, part) for part in fields), *ground]
    if plot == "section":
        known = levels_of(p)
        rows = section_fields(p, known).values()
        found = [(known["choice"], part) for row in rows for part in row.values()]
        return [*found, *([known["ground"]] if known["ground"] else [])]
    return list(map_parts(p))


def times_of(p: dict) -> list[dict]:
    """
    Return a request for each file time of an image, or of its movie.

    ``frames`` are the runs and lead times of a movie. Those of a time series are in
    ``files``, and it has a request for each member.
    """
    if p.get("plot") == "series":
        members = p.get("members") or [None]
        return [
            p | {"run": run, "step": step} | ({} if m is None else {"member": m})
            for run, steps in p["files"].items()
            for step in steps
            for m in members
        ]
    if not p.get("frames"):
        return [p]
    return [p | {"run": run, "step": step} for run, step in p["frames"]]


def parts_at(p: dict, first: dict) -> list[tuple[dict, dict]]:
    """Return the files and fields for one time of a movie that shows *first*."""
    if p.get("plot") == "series":
        known = inventory(p)
        every = known["fields"] + known["specials"]
        found = [same_field(every, field) for field in p["fields"]]
        return [item for f in found if f for item in parts_of(p, f)]
    if p.get("plot"):
        return image_parts(p)
    return image_parts(map_at(p, first))


def map_at(p: dict, first: dict) -> dict:
    """Return the request for one time of a movie of maps that shows *first*."""
    if (p["run"], p["step"]) == (first["run"], first["step"]):
        return p
    more: dict = {"field": same_in(p, p["field"])}
    if wind := p.get("barbs"):
        more["barbs"] = wind_in(p, wind)
    return p | more


def wind_in(p: dict, wind: dict) -> dict | None:
    """Return the wind for the barbs in another file, or None if it is not there."""
    levels = inventory(p)["winds"]
    found = next((w for w in levels if w["level"] == wind["level"]), None)
    return wind | found if found else None


def searches_in(file: dict, parts: list[dict]) -> list[str]:
    """Return searches that find these fields of a file, and no others if possible."""
    import bulk
    import polars as pl

    from herbie.v2._inventory import search_text

    if is_netcdf(file):
        import netcdf

        return netcdf.searches_of(one_file(file), parts)[0]
    column = parts[0]["column"]
    rows = one_file(file).inventory()
    rows = rows.with_columns(search_text(rows).alias("text"))
    values = {part["value"] for part in parts}
    own = rows.filter(pl.col(column).is_in(list(values)))
    found: dict[str, None] = {}
    for short, text in zip(bulk.patterns(own), own["text"], strict=True):
        # The short one is good for all lead times.
        others = rows.filter(pl.col("text").str.contains(short))[column]
        found[short if set(others) <= values else bulk.escape(text)] = None
    return list(found)


_wanted = Kept(8)


def data_of(p: dict) -> tuple[list[tuple[dict, Any]], int, int | None]:
    """
    Return the files of an image or a movie, and what is needed of each.

    Also returns how many times were left out, as they have no data, and the size.
    """
    import gather

    from herbie.v2._errors import HerbieError

    if p["model"] in PACKED:
        raise ValueError(
            "The files of this model have all lead times together. "
            "Download the whole file with a right click in the grid."
        )

    def look(one: dict) -> list[tuple[dict, dict]] | Exception:
        try:
            return parts_at(one, p)
        except (HerbieError, ValueError) as error:
            return error

    def need(item: tuple[dict, dict[Any, dict]]) -> tuple[dict, Any]:
        file, parts = item
        options = {
            name: value
            for name, value in (file.get("options") or {}).items()
            if value is not None and value != ""
        }
        if file.get("provider") and file["provider"] != "any":
            options["priority"] = [file["provider"]]
        levels: list[float] = []
        if is_netcdf(file):
            import netcdf

            levels = netcdf.searches_of(one_file(file), parts.values())[1]
        return file, gather.Need(
            *(file["model"], file["run"], file["step"], options),
            tuple(sorted({f"{f['variable']} {f['level']}" for f in parts.values()})),
            searches_in(file, list(parts.values())),
            tuple(levels),
        )

    times = times_of(p)
    if not times:
        raise ValueError("There are no values yet, so there is nothing to download.")
    if len(times) > MOST_FILES:
        raise ValueError(f"Those are more than {MOST_FILES:,} files. Choose fewer.")
    files: dict[str, tuple[dict, dict[Any, dict]]] = {}
    problems = []
    with ThreadPoolExecutor(8) as pool:
        for found in pool.map(look, times):
            if isinstance(found, Exception):
                problems.append(found)
                continue
            for file, part in found:
                key = _file_key(file)
                if is_netcdf(file):
                    # A file cannot be asked for levels that it does not have.
                    kind = part["level"].partition(" ")[2]
                    key += f" {kind if '#' in part['value'] else ''}"
                files.setdefault(key, (file, {}))[1][part["value"]] = part
        if not files:
            raise problems[0] if problems else ValueError("There is no data.")
        needs = list(pool.map(need, files.values()))
    sizes = [part.get("size") for _, parts in files.values() for part in parts.values()]
    return needs, len(problems), sum(sizes) if all(sizes) else None


def wanted_data(p: dict) -> tuple[list[tuple[dict, Any]], int, int | None]:
    """Return the same as `data_of`. The download needs it again after the plan."""
    names = {k: v for k, v in p.items() if k not in ("page", "token", "target")}
    return _wanted.get(json.dumps(names, sort_keys=True), lambda: data_of(p))


def data_plan(p: dict) -> dict:
    """Say what an image or a movie is made of, and how to download only that."""
    import gather
    import tidy

    files, left, size = wanted_data(p)
    needs = [need for _, need in files]
    found = gather.groups(needs)
    runs = sorted({need.run for need in needs})
    steps = sorted({need.step for need in needs})

    def ends(items: list, write: Callable[[Any], str]) -> str:
        return "-".join(dict.fromkeys(write(item) for item in (items[0], items[-1])))

    models = "_".join(dict.fromkeys(need.model for need in needs))
    name = "_".join(
        [
            *(models, ends(runs, lambda run: re.sub(r"\D", "", run)[:10])),
            *(ends(steps, lambda step: f"F{step:03d}"), p.get("plot") or "map"),
        ]
    )
    combine = f"{name}.grib2"
    folder = {"save_dir": p["saveDir"]} if p.get("saveDir") else {}
    return {
        "files": len(files),
        "fields": list(dict.fromkeys(f for need in needs for f in need.fields)),
        "size": size,
        "left": left,
        "name": combine,
        # GRIB files can be joined to one file, but NetCDF files cannot.
        "canJoin": not any(is_netcdf(file) for file, _ in files),
        "separate": {
            "words": gather.commands(found, folder),
            "python": tidy.tidy(gather.python_code(found, folder)),
        },
        "joined": {
            # The folder is only for files that are not joined.
            "words": gather.commands(found, {}, combine),
            "python": tidy.tidy(gather.python_code(found, {}, combine)),
        },
    }


def fetch(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """
    Download the fields of an image or a movie.

    With ``target``, they are joined into this file. It is only made if all are there.
    """
    from herbie.v2._errors import HerbieError

    files, _, _ = wanted_data(p)
    target = Path(p["target"]) if p.get("target") else None
    if target and any(is_netcdf(file) for file, _ in files):
        raise ValueError("NetCDF files cannot be joined. Save separate files.")

    def get(item: tuple[dict, Any], folder: str | None) -> Path | Exception | None:
        if not wanted():
            return None
        file, need = item
        choice = file | ({"saveDir": folder} if folder else {})
        search = "|".join(need.searches)
        try:
            more = {"sel": {"level": list(need.levels)}} if need.levels else {}
            found = one_file(choice).download(
                search, max_workers=3, verbose=False, **more
            )
            return found[0] if isinstance(found, list) else found
        except (HerbieError, ValueError) as error:
            return error

    def get_all(folder: str | None) -> list[Path]:
        paths, problems = [], []
        with ThreadPoolExecutor(4) as pool:
            for found in pool.map(lambda item: get(item, folder), files):
                if isinstance(found, Exception):
                    problems.append(found)
                elif found:
                    paths.append(found)
                tell({"done": len(paths) + len(problems), "total": len(files)})
        if problems and (target or not paths):
            raise problems[0]
        return paths

    if target is None:
        paths = get_all(None)
        path = str(paths[0]) if paths else ""
        return {"saved": len(paths), "total": len(files), "path": path}
    with tempfile.TemporaryDirectory(prefix="herbie-") as folder:
        paths = get_all(folder)
        if len(paths) < len(files):
            return {"saved": 0, "total": len(files), "path": ""}  # It was stopped.
        part = target.with_name(f"{target.name}.part")
        try:
            # GRIB messages stand on their own, so files can be joined end to end.
            with part.open("wb") as whole:
                for path in paths:
                    whole.write(path.read_bytes())
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
    return {"saved": len(files), "total": len(files), "path": str(target)}


MOST_IMAGES = 500


def movie(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """
    Save all images of a movie: as files in a new folder, or as one GIF or MP4.

    *params* are those of the image that the page shows, and *frames* has the run, the
    lead time and the name of each one. Times without data are left out.
    """
    import movie as movies

    from herbie.v2._errors import HerbieError

    first, frames, kind = p["params"], p["frames"], p["format"]
    isolated = kind not in ("gif", "mp4")
    if len(frames) > MOST_IMAGES:
        raise ValueError(f"Those are more than {MOST_IMAGES} images. Choose fewer.")
    counts = {"done": 0, "total": len(frames)}
    if kind == "mp4":
        # Before all the work, as this may fail.
        tell(counts | {"note": "Looking for ffmpeg, which writes the video…"})
        movies.encoder()
    how = {
        "format": kind if isolated else "png",
        "dpi": p["dpi"] if isolated else 150,
    }

    def draw(folder: Path, number: int) -> Any:
        """Return the image of one time, or the problem, or None after a stop."""
        if not wanted():
            return None
        run, step, name = frames[number]
        one = first | {"run": run, "step": step}
        try:
            if p["method"] == "section":
                made = cross_section(one | how, lambda _: None, wanted)
            else:
                made = figure(map_at(one, first) | how)
        except (HerbieError, ValueError) as error:
            return error
        if "image" not in made:
            return None
        # A name from the page must not lead to another folder.
        safe = re.sub(r"[^\w.()-]+", "-", name)
        path = folder / f"{safe if isolated else number}.{how['format']}"
        path.write_bytes(base64.b64decode(made["image"]))
        return path if isolated else movies.shot(path, made["frame"])

    with tempfile.TemporaryDirectory(prefix="herbie-") as temporary:
        folder = Path(temporary)
        made: list[Any] = [None] * len(frames)
        # The drawing is one by one, but the next data can come at the same time.
        with ThreadPoolExecutor(3) as pool:
            jobs = {pool.submit(draw, folder, i): i for i in range(len(frames))}
            for job in as_completed(jobs):
                made[jobs[job]] = job.result()
                counts["done"] += 1
                if wanted():
                    tell(counts)
        if not wanted():
            return {"saved": 0, "left": 0, "path": ""}
        problems = [one for one in made if isinstance(one, Exception)]
        good = [one for one in made if one and not isinstance(one, Exception)]
        if not good:
            raise problems[0] if problems else ValueError("There is no data.")
        target = Path(p["target"])
        if isolated:
            name = re.sub(r"[^\w.()-]+", "-", p["name"])
            target = movies.free(target / name)
            target.mkdir(parents=True)
            for path in good:
                shutil.move(path, target / path.name)
        else:
            tell(counts | {"note": "Writing the file…"})
            whole = folder / f"movie.{kind}"
            write = movies.write_mp4 if kind == "mp4" else movies.write_gif
            write(good, p["fps"], whole)
            shutil.move(whole, target)
    return {"saved": len(good), "left": len(problems), "path": str(target)}


def bulk_plan(p: dict) -> dict:
    """Say how many files these are, and write the code that gets them."""
    import bulk

    plan = bulk_files(p)
    files = plan["files"]
    options = {
        name: value
        for name, value in (p.get("options") or {}).items()
        if value is not None and value != ""
    }
    if p.get("provider") and p["provider"] != "any":
        options["priority"] = [p["provider"]]
    if p.get("saveDir"):
        options["save_dir"] = p["saveDir"]
    steps = sorted({step for _, step in files})
    runs = list(dict.fromkeys(run for run, _ in files))
    searches = p.get("searches") or []
    minutes = [hour * 60 + minute for hour, minute in plan["times"]]
    spans = plan["first"], plan["last"]
    return {
        "times": [f"{hour:02d}:{minute:02d}" for hour, minute in plan["every"]],
        "steps": plan["known"],
        "chosen": steps,
        "runs": len(runs),
        "files": len(files),
        "python": bulk.python_code(
            p["model"], *spans, minutes, steps, searches, options
        )
        if files
        else "",
        "words": bulk.words(p["model"], runs, steps, searches, options)
        if files
        else None,
    }


def bulk_fields(p: dict) -> dict:
    """
    List what can be chosen, from the newest of the files that exists.

    With ``newest``, nobody has chosen the dates yet. If the last day has no files, as
    shortly after midnight UTC, this also looks at the days before it.
    """
    import bulk

    from herbie.v2._errors import HerbieError

    furthest: dict[datetime, int] = {}
    places = [p.get("provider")]
    if p.get("newest"):
        last = datetime.strptime(p["last"], "%Y-%m-%d")
        p = p | {"first": f"{last - timedelta(days=3):%Y-%m-%d}"}
        if places[0] in (None, "", "any"):
            # Asking all of them for runs that are not there yet can take long.
            places.insert(0, next(iter(make(p, last, None).SOURCES)))
    for run, step in bulk_files(p)["files"]:
        furthest[run] = max(step, furthest.get(run, step))
    problem: Exception | None = None
    runs = sorted(furthest, reverse=True)[: 30 if p.get("newest") else 8]
    for provider, run in itertools.product(places, runs):
        # The analysis has no rain, so a later file knows more variables.
        choice = p | {"run": f"{run:%Y-%m-%d %H:%M}", "step": furthest[run]}
        try:
            df = one_file(choice | {"provider": provider}).inventory()
        except HerbieError as error:
            problem = error
            continue
        fields: dict[str, dict] = {}
        whole: dict[str, int | None] = {}
        rows, patterns = field_rows(df), bulk.patterns(df)
        if is_netcdf(p):
            import netcdf

            # Whole files, with all of their levels.
            rows = netcdf.whole_rows(one_file(choice), df.to_dicts())
            patterns = [f":{name}:" for name in df["variable"]]
        for row, search in zip(rows, patterns, strict=True):
            field = fields.setdefault(
                search,
                {key: row[key] for key in ("variable", "level", "name")}
                | {"search": search, "messages": {}},
            )
            # Two fields can be in one message, which counts only once.
            whole[row["value"]] = field["messages"][row["value"]] = row["size"]
        sizes = list(whole.values())
        # The index does not tell the size of the last message.
        some = [size for size in sizes if size is not None]
        return {
            "run": choice["run"],
            "step": choice["step"],
            "fields": list(fields.values()),
            "size": sum(some) if len(some) >= max(1, len(sizes) - 1) else None,
        }
    raise problem or ValueError("There are no runs for this choice.")


def bulk(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """
    Download many files, or the same fields of each, and tell how far it is.

    Each message has the numbers of files, and one file: its name, what happens to it
    ("now", "done", "here" if it was there before, or "failed"), its bytes, and its
    path or the problem.
    """
    from herbie.v2._download import watching
    from herbie.v2._errors import HerbieError

    search = "|".join(p.get("searches") or []) or None
    files = bulk_files(p)["files"]
    if not files:
        raise ValueError("There are no runs for this choice.")

    counts = {"done": 0, "total": len(files), "failed": 0}

    def named(run: datetime, step: int) -> str:
        return f"{run:%Y-%m-%d %H:%M} F{step:03d}"

    def get(run: datetime, step: int) -> tuple[list[Path], str, bool]:
        if not wanted():
            return [], "", False
        choice = p | {"run": run, "step": step}
        last = 0.0
        fetched = False

        def far(now: int, whole: int | None) -> None:
            nonlocal last, fetched
            fetched = True
            if monotonic() - last < 0.3:
                return
            last = monotonic()
            about = {"name": named(run, step), "state": "now", "size": now}
            tell(counts | {"file": about | {"whole": whole}})

        tell(counts | {"file": {"name": named(run, step), "state": "now", "size": 0}})
        try:
            # Herbie leaves out what is here already.
            with watching(far):
                found = one_file(choice).download(search, max_workers=3, verbose=False)
        except (HerbieError, ValueError) as error:
            return [], str(error).splitlines()[0], fetched
        # Models with NetCDF files have one for each variable.
        return found if isinstance(found, list) else [found], "", fetched

    done = saved = size = 0
    folder = ""
    failed: list[str] = []
    problem: Exception | None = None
    with ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(get, *file): file for file in files}
        for job in as_completed(jobs):
            if job.cancelled():
                continue
            try:
                paths, error, fetched = job.result()
            except Exception as trouble:  # noqa: BLE001
                # Such as a full disk; the others would fail too.
                problem = problem or trouble
                pool.shutdown(wait=False, cancel_futures=True)
                continue
            if not paths and not error:
                continue  # The user has stopped it.
            done += 1
            about: dict = {"name": named(*jobs[job])}
            if paths:
                saved += 1
                size += (own := sum(path.stat().st_size for path in paths))
                folder = folder or str(paths[0].parent)
                state = "done" if fetched else "here"
                about |= {"state": state, "size": own, "path": str(paths[0])}
            else:
                failed.append(f"{about['name']}: {error}")
                about |= {"state": "failed", "error": error}
            counts.update(done=done, failed=len(failed))
            tell(counts | {"file": about})
    if problem:
        raise problem
    return {
        "saved": saved,
        "total": len(files),
        "size": size,
        "folder": folder,
        "failed": failed[:200],
        "failures": len(failed),
        "stopped": done < len(files),
    }


class Job:
    """Work that sends its results one by one, and ends when a newer one begins."""

    def __init__(self, action: Callable[..., dict]) -> None:
        self._newest = 0
        self._action = action

    def begin(self) -> int:
        """Return a number for a new request, and stop the one before it."""
        self._newest += 1
        return self._newest

    def __call__(self, p: dict, tell: Callable[[dict], None]) -> dict:
        """Do the work."""
        return self._action(p, tell, lambda: self._newest == p["token"])


class Jobs:
    """The jobs of each page, where a new one ends the one before it."""

    def __init__(self) -> None:
        """Make no job yet."""
        self._kinds: dict[str, Callable[[], Any]] = {
            "grid": Grid,
            "series": lambda: Job(series),
            "heat": lambda: Job(heat),
            "members": lambda: Job(members),
            "sounding": lambda: Job(sounding),
            "bulk": lambda: Job(bulk),
            "section": lambda: Job(cross_section),
            "fetch": lambda: Job(fetch),
            "movie": lambda: Job(movie),
        }
        self._made: dict[tuple[str, str], Any] = {}

    def __contains__(self, kind: str) -> bool:
        """Tell whether a method is a job, and not a simple question."""
        return kind in self._kinds

    def of(self, kind: str, p: dict) -> Any:
        """Return the job of the page that asks."""
        key = (kind, p.get("page", ""))
        if key not in self._made:
            self._made.setdefault(key, self._kinds[kind]())
        return self._made[key]


def series(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """Get fields at some points from many files, and tell each file as it comes."""
    from herbie.v2._errors import DataNotFoundError

    files = [(run, step) for run, steps in series_files(p) for step in steps]
    if len(files) > MOST_FILES:
        raise ValueError(
            f"That would need {len(files):,} files, and {MOST_FILES:,} are the most. "
            "Choose fewer runs or lead times."
        )
    times = [
        datetime.strptime(run, "%Y-%m-%d %H:%M") + timedelta(hours=step)
        for run, step in files
    ]
    if not files:
        raise ValueError("No run has forecasts for these times.")
    ends = [f"{time:%Y-%m-%d %H:%M}" for time in (min(times), max(times))]
    tell({"files": len(files), "range": ends})

    def one(run: str, step: int) -> dict | None:
        if not wanted():
            return None
        result = {"run": run, "step": step}
        choice = {**p, "run": run, "step": step}
        try:
            known = inventory(choice)
            every = known["fields"] + known["specials"]
            found = [same_field(every, field) for field in p["fields"]]
            # Some are not in every file, such as the rain at the start.
            return result | {
                "fields": [field and at_points(choice, field) for field in found]
            }
        except DataNotFoundError:
            return result | {"missing": "file"}
        # One file that is damaged must not end all.
        except Exception as error:  # noqa: BLE001
            return result | {"error": str(error) or type(error).__name__}

    with ThreadPoolExecutor(12) as pool:
        jobs = [pool.submit(one, *file) for file in files]
        for job in as_completed(jobs):
            if (result := job.result()) is not None and wanted():
                tell(result)
    return {"stopped": not wanted()}


def members(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """
    Get fields at some points for all members of an ensemble.

    Each lead time is told once all its members are there, with a value or None for
    each point and member.
    """
    from herbie.v2._errors import DataNotFoundError

    every = ensemble_of(p).members
    files = [(run, step) for run, steps in series_files(p) for step in steps]
    if len(files) * len(every) > MOST_OF_MEMBERS:
        raise ValueError(
            f"That would need {len(files) * len(every):,} forecasts, and "
            f"{MOST_OF_MEMBERS:,} are the most. Choose fewer lead times, such as "
            "0-120/6."
        )
    if not files:
        raise ValueError("No run has forecasts for these times.")
    times = [
        datetime.strptime(run, "%Y-%m-%d %H:%M") + timedelta(hours=step)
        for run, step in files
    ]
    ends = [f"{time:%Y-%m-%d %H:%M}" for time in (min(times), max(times))]
    tell({"files": len(files), "range": ends, "members": every})

    def one(run: str, step: int, member: int) -> list | Exception | None:
        if not wanted():
            return None
        choice = {**p, "run": run, "step": step, "member": member}
        try:
            known = member_inventory(choice)
            found = [
                same_field(known["fields"] + known["specials"], field)
                for field in p["fields"]
            ]
            file = member_file(choice)[0]
            return [field and at_points(file, field) for field in found]
        # One member that is missing or damaged must not end all.
        except Exception as error:  # noqa: BLE001
            return error

    def together(answers: list) -> dict:
        """Put the members of one lead time together."""
        read = [item for item in answers if isinstance(item, list)]
        problems = [item for item in answers if isinstance(item, Exception)]
        if not read:
            if all(isinstance(item, DataNotFoundError) for item in problems):
                return {"missing": "file"}
            return {"error": str(problems[0]) or type(problems[0]).__name__}
        fields = []
        for i in range(len(p["fields"])):
            about = next(
                (item[i] for item in read if item[i] and "units" in item[i]), {}
            )
            values = [
                [
                    item[i]["values"][point]
                    if isinstance(item, list) and item[i]
                    else None
                    for item in answers
                ]
                for point in range(len(p["points"]))
            ]
            has = any(item[i] for item in read)
            fields.append(has and about | {"values": values, "wind": None} or None)
        return {"fields": fields, "failed": len(problems)}

    with ThreadPoolExecutor(12) as pool:
        jobs = {
            pool.submit(one, *file, member): (file, i)
            for file in files
            for i, member in enumerate(every)
        }
        waiting = {file: [None] * len(every) for file in files}
        left = dict.fromkeys(files, len(every))
        for job in as_completed(jobs):
            if not wanted():
                continue
            file, i = jobs[job]
            waiting[file][i] = job.result()
            left[file] -= 1
            if not left[file]:
                tell({"run": file[0], "step": file[1], **together(waiting.pop(file))})
    return {"stopped": not wanted()}


MOST_OF_MEMBERS = 6000


def heat(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """
    Get fields at some points from the files of several models, for a table.

    The first of *models* is the one that the others are compared with. Each of *cells*
    has the number of its model, the run and the lead time of the first model, and the
    numbers of its fields. It is told when a cell begins, and when it is there.
    """
    from herbie.v2._errors import DataNotFoundError

    cells = p["cells"]
    if len(cells) > MOST_FILES:
        raise ValueError(f"Those are more than {MOST_FILES:,} files. Choose fewer.")
    first = p["models"][0]

    def one(cell: dict, field: dict) -> dict:
        """Read a field for a cell, or say why that is not possible."""
        at = {"run": cell["run"], "step": cell["step"]}
        try:
            if cell["model"] == 0:
                file, note = {**first, **at}, ""
                known = inventory(file)
                found = same_field(known["fields"] + known["specials"], field)
                if found is None:
                    # Such as the rain at the start of a run.
                    return {"error": "The file does not have this variable."}
            else:
                other = p["models"][cell["model"]]
                main = {"model": first["model"], "field": field, **at}
                rule = {"runs": p.get("runs"), "closest": p.get("closest")}
                answer = match({**other, **rule, "main": main})
                file, found, note = answer["file"], answer["field"], answer["note"]
            values = at_points({**file, "points": p["points"]}, found)
            where = {"run": file["run"], "step": file["step"]}
            return {**values, "file": where, "note": note}
        except DataNotFoundError:
            return {"error": "This file is not available (yet).", "again": True}
        # One file that is damaged must not end all.
        except Exception as error:  # noqa: BLE001
            # What a model does not have, it will not have later either.
            lacks = type(error) is ValueError
            return {"error": str(error) or type(error).__name__, "again": not lacks}

    def read(number: int) -> None:
        if not wanted():
            return
        tell({"cell": number})
        cell = cells[number]
        fields = [one(cell, p["fields"][k]) for k in cell["fields"]]
        if wanted():
            tell({"cell": number, "fields": fields})

    with ThreadPoolExecutor(12) as pool:
        for job in [pool.submit(read, number) for number in range(len(cells))]:
            job.result()
    return {"stopped": not wanted()}


def moment(p: dict) -> dict:
    """Return the map around a point for one time of a time series."""
    import maps

    known = inventory(p)
    field = same_field(known["fields"] + known["specials"], p["field"])
    if field is None:
        raise ValueError(f"{p['field']['variable']} is not in this file.")
    data = values(p | {"field": field})
    near = p["around"]
    whole = _layers.get(p, field)
    # Near the date line, the map has another middle than the file.
    crs = whole.around(near["lat"], near["lon"], near["reach"]).crs
    place = crs.transform_point(near["lon"], near["lat"], maps.PLATE)
    wind = wind_with(known["fields"], field)
    # The page keeps its view as long as the key is the same.
    key = json.dumps([data["key"], near])
    way = None
    if ends := p.get("line"):
        import section

        lat, lon, _, _ = section.line(*((end["lat"], end["lon"]) for end in ends))
        way = [
            [round(a, 3), round(b, 3)] if math.isfinite(a) else None
            for a, b in zip(
                *(part.tolist() for part in maps.track_on(crs, whole.box, lon, lat)),
                strict=True,
            )
        ]
    return data | {
        "way": way,
        "key": key,
        "field": field,
        "place": place,
        "wind": wind,
        "winds": known["winds"],
    }


PRESSURE = re.compile(r"([\d.]+) (mb|hPa)")
ON_LEVELS = [
    {"TMP", "t", "AirTemp", "temperature_on_pressure_levels"},
    {"DPT"},
    {"RH", "r", "RelativeHumidity", "relative_humidity_on_pressure_levels"},
    {"SPFH", "q"},
    {"UGRD", "u", "WindU"},
    {"VGRD", "v", "WindV"},
]


def sounding_fields(fields: list[dict], extra: str, every: int) -> list[dict]:
    """Return the fields on pressure levels for a sounding, if the file has them."""
    kinds: list[list[dict]] = [[] for _ in ON_LEVELS]
    for field in fields:
        level = PRESSURE.fullmatch(field["level"])
        if level is None or "derived" in field or field["extra"] != extra:
            continue
        pressure = float(level[1])
        # The pressures in between take time, and few of them show more.
        between = every and pressure % every and pressure not in (925, 975, 1000)
        if pressure < 100 or between or period(field["time"]):
            continue
        for kind, names in zip(kinds, ON_LEVELS, strict=True):
            if field["variable"] in names:
                kind.append(field)
    t, td, rh, q, u, v = kinds
    # One kind of humidity is enough; all levels should have it.
    moist = max((td, rh, q), key=len)
    return [*t, *moist, *u, *v] if len(t) >= 5 and moist else []


# The surface files of some models have a few levels too, and another file has all.
ENOUGH_LEVELS = 10


def profile_fields(
    p: dict,
) -> tuple[tuple[dict, list[dict]], tuple[dict, dict[str, dict]] | None]:
    """Return the files and fields of a sounding: the levels, and those at the ground."""
    import special

    upper = lower = None
    most = 0
    for choice, fields in inventories(p):
        if most < ENOUGH_LEVELS:
            # In a file with many members, the first one is taken.
            for extra in dict.fromkeys(f["extra"] for f in fields):
                found = sounding_fields(fields, extra, p.get("every", 0))
                levels = len({f["level"] for f in found})
                if levels > most:
                    upper, most = (choice, found), levels
                    break
        if lower is None:
            for other in dict.fromkeys(f["extra"] for f in fields):
                if found := special.ground(fields, other):
                    lower = choice, found
                    break
        if most >= ENOUGH_LEVELS and lower:
            break
    if upper is None:
        raise ValueError(f"{p['model']} has no pressure levels for this time.")
    return upper, lower


def read_profile(p: dict, tell: Callable[[dict], None]) -> Any:
    """Download the levels above a point, and what is at the ground."""
    # This downloads whole grids to use one number of each. Zarr would be much faster;
    # see "Why points are slow" in DEVELOPING.md.
    import polars as pl

    place = [(p["points"][0]["lat"], p["points"][0]["lon"])]
    (choice, wanted), lower = profile_fields(p)
    # Both parts of the wind can be in one message.
    size = sum({f["value"]: f.get("size") or 0 for f in wanted}.values())
    tell({"size": size, "fields": len(wanted)})
    column = wanted[0]["column"]
    values = list(dict.fromkeys(f["value"] for f in wanted))
    if is_netcdf(choice):
        some = picked(choice, [{"value": value} for value in values], place)
        messages = [message for one in some for message in one]
        return ground_and_levels(p, place, messages, lower)
    with download_lock(f"{_file_key(choice)} {column} {values}"):
        path = for_reading(choice).download(
            pl.col(column).is_in(values), max_workers=12
        )
    return ground_and_levels(p, place, _picker(path, place), lower)


def ground_and_levels(
    p: dict,
    place: list[tuple[float, float]],
    messages: list[Any],
    lower: tuple[dict, dict[str, dict]] | None,
) -> Any:
    """Add what is at the ground to the levels above a point."""
    import points

    if messages and not any(m.places_inside for m in messages):
        raise ValueError(f"This point is outside of the area of {p['model']}.")

    ground: dict[str, float] = {}
    if lower is not None:
        choice, parts = lower

        def read(part: dict) -> Any:
            return pick(choice, part, place)

        with ThreadPoolExecutor(6) as pool:
            at = dict(zip(parts, pool.map(read, parts.values()), strict=True))
        ground = {name: float(item.values[0]) for name, item in at.items()}
        if {"u", "v"} <= at.keys():
            ground["u"], ground["v"] = points.true_wind(at["u"], at["v"], 0)
    return points.profile(messages, ground)


_profiles: OrderedDict[str, Any] = OrderedDict()


def sounding_title(p: dict) -> str:
    """Return the two lines above a skew-T."""
    at = p["points"][0]
    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    valid = run + timedelta(hours=p["step"]) + minutes_late(p)
    return (
        f"{p['model']}  {at['name']} ({at['lat']:.2f}, {at['lon']:.2f})\n"
        f"Run {run:%Y-%m-%d %H:%M} UTC   F{p['step']:03d}   "
        f"Valid {valid:%Y-%m-%d %H:%M} UTC"
    )


def sounding(p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]) -> dict:
    """Draw a skew-T of the air above a point."""
    import points

    keys = ("model", "options", "provider", "run", "step", "points", "every")
    name = json.dumps([p.get(key) for key in keys], sort_keys=True)
    one = _profiles.get(name)
    if one is None:
        one = _profiles[name] = read_profile(p, tell)
        while len(_profiles) > 20:
            _profiles.popitem(last=False)
    if not wanted():
        return {"stopped": True}
    with _drawing:
        return points.skew_t(one, sounding_title(p), p) | {
            "levels": [
                [round(value, 2) if math.isfinite(value) else None for value in row]
                for row in zip(
                    *(part.tolist() for part in (one.pressure, one.temperature)),
                    *(part.tolist() for part in (one.dewpoint, one.u, one.v)),
                    strict=True,
                )
            ],
        }


# ---------------------------------------------------------------------------
# Cross-sections
# ---------------------------------------------------------------------------

_levels: OrderedDict[str, dict] = OrderedDict()
"""What the files have on pressure levels, by the key of the file."""


def levels_of(p: dict) -> dict:
    """
    Return the fields on pressure levels, and the pressure at the ground.

    That is the product of the model that has the most levels, with the fields of each
    kind by their pressure.
    """
    import section
    import special

    name = _file_key(p)
    if name in _levels:
        _levels.move_to_end(name)
        return _levels[name]
    best: dict[str, Any] = {"kinds": {}, "count": 0, "choice": p}
    ground = None
    for choice, fields in inventories(p):
        if best["count"] < ENOUGH_LEVELS:
            found = on_levels(fields, section.KINDS)
            count = len(found.get("t", ()))
            if count > best["count"]:
                best = {"kinds": found, "count": count, "choice": choice}
        if ground is None:
            finder = special.Finder(fields)
            for time, extra in finder.moments:
                if part := finder.find("p", time, extra):
                    ground = choice, part
                    break
        if best["count"] >= ENOUGH_LEVELS and ground:
            break
    if best["count"] < section.ENOUGH:
        raise ValueError(
            f"{p['model']} has too few pressure levels for a cross-section at this "
            "time. Choose another model or lead time."
        )
    _levels[name] = best | {"ground": ground}
    while len(_levels) > 40:
        _levels.popitem(last=False)
    return _levels[name]


def on_levels(fields: list[dict], kinds: dict) -> dict[str, dict[float, dict]]:
    """Return the fields on pressure levels: those of each kind, and all others."""
    of_name = {name: kind for kind, names in kinds.items() for name in names}
    found: dict[str, dict[float, dict]] = {}
    first = None
    for field in fields:
        level = PRESSURE.fullmatch(field["level"])
        if level is None or "derived" in field or period(field["time"]):
            continue
        # In a file with many members, the first one is taken.
        first = field["extra"] if first is None else first
        if field["extra"] != first:
            continue
        kind = of_name.get(field["variable"], f"field:{field['variable']}")
        found.setdefault(kind, {}).setdefault(float(level[1]), field)
    return {kind: rows for kind, rows in found.items() if len(rows) >= 5}


def section_fields(p: dict, known: dict) -> dict[str, dict[float, dict]]:
    """Return the fields to download for a cross-section, by kind and pressure."""
    import section

    kinds = known["kinds"]
    wanted: dict[str, None] = {}
    for key in (p["shade"], p.get("lines")):
        if not key:
            continue
        parts = section.needs(key, kinds)
        if parts is None:
            raise ValueError(
                f"{p['model']} does not have what this needs. Choose another variable."
            )
        wanted |= dict.fromkeys(parts)
    if p.get("barbs") and {"u", "v"} <= kinds.keys():
        wanted |= {"u": None, "v": None}
    every, top = p.get("every", 0), float(p["top"])
    found = {}
    for kind in wanted:
        rows = kinds[kind]
        # One level above the top, so that the picture is full.
        last = max((level for level in rows if level <= top), default=top)
        found[kind] = {
            level: field
            for level, field in rows.items()
            if level >= last
            and not (every and level % every and level not in (925, 975, last))
        }
    return found


def section_plan(p: dict) -> dict:
    """Say what a cross-section can show and how much it downloads."""
    import section

    known = levels_of(p)
    kinds = known["kinds"]
    names = {
        key: next(iter(rows.values()))
        for key, rows in kinds.items()
        if key.startswith("field:")
    }
    choices = [
        {
            "key": key,
            "variable": item.label,
            "about": item.about,
            "group": "Heat, moisture and wind",
            "lines": bool(item.every),
        }
        for key, item in section.QUANTITIES.items()
        if section.needs(key, kinds)
    ] + [
        {
            "key": key,
            "variable": field["name"] or field["variable"],
            "about": f"{field['variable']}, as in the file",
            "group": "Other variables of the file",
            "lines": False,
        }
        for key, field in names.items()
    ]
    known_keys = [item["key"] for item in choices]
    # Another model may not have what was shown before.
    shade = p["shade"] if p["shade"] in known_keys else "t"
    lines = p.get("lines") if p.get("lines") in known_keys else ""
    parts = section_fields(p | {"shade": shade, "lines": lines}, known)
    fields = {
        json.dumps(field["value"]): field
        for rows in parts.values()
        for field in rows.values()
    }
    sizes = [field.get("size") for field in fields.values()]
    return {
        "choices": choices,
        "shade": shade,
        "lines": lines,
        "barbs": {"u", "v"} <= kinds.keys(),
        "levels": max(len(rows) for rows in parts.values()),
        "fields": len(fields),
        "size": sum(sizes) if all(sizes) else None,
    }


_columns = Kept(8)
_rows: OrderedDict[str, Any] = OrderedDict()
"""Values along the lines that were used last, so that new colors need no download."""


def read_air(
    p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]
) -> Any | None:
    """Read the levels along a line, or return None if nobody waits for them."""
    import numpy as np
    import section

    known = levels_of(p)
    parts = section_fields(p, known)
    lat, lon, _, bearing = section.line(*section.ends(p))
    way = list(zip(lat.round(5).tolist(), lon.round(5).tolist(), strict=True))
    place = json.dumps([section.ends(p)])

    def values_of(files: str) -> list[str]:
        """Return the levels of a file that are needed."""
        every = [one["value"] for rows in parts.values() for one in rows.values()]
        if known["ground"]:
            every.append(known["ground"][1]["value"])
        same = [v for v in every if v.partition("#")[0] == files]
        return list(dict.fromkeys(same))

    def read(choice: dict, field: dict) -> Any:
        """Return one field along the line."""
        name = json.dumps([_file_key(choice), field["value"], field["sub"], place])
        if name not in _rows:
            if not wanted():
                return None
            if is_netcdf(choice):
                # One read is enough for all levels of a file.
                same = values_of(field["value"].partition("#")[0])
                every = _columns.get(
                    json.dumps([_file_key(choice), same, place]),
                    lambda: dict(
                        zip(
                            same,
                            picked(choice, [{"value": v} for v in same], way, True),
                            strict=True,
                        )
                    ),
                )
                messages = every[field["value"]]
                _rows[name] = messages[min(field["sub"], len(messages)) - 1]
            else:
                _rows[name] = pick(choice, field, way, True)
            while len(_rows) > 1500:
                _rows.popitem(last=False)
        return _rows[name]

    jobs = [
        (kind, level, known["choice"], field)
        for kind, rows in parts.items()
        for level, field in rows.items()
    ]
    if known["ground"]:
        jobs.append(("ground", 0, *known["ground"]))
    sizes = [field.get("size") or 0 for *_, field in jobs]
    found: dict[str, dict[float, Any]] = {}
    with ThreadPoolExecutor(12) as pool:
        waiting = {
            pool.submit(read, choice, field): (kind, level, size)
            for (kind, level, choice, field), size in zip(jobs, sizes, strict=True)
        }
        done = 0
        for i, job in enumerate(as_completed(waiting), 1):
            kind, level, size = waiting[job]
            if (message := job.result()) is None:
                continue
            found.setdefault(kind, {})[level] = message
            done += size
            tell({"done": i, "total": len(jobs), "read": done, "size": sum(sizes)})
    if not wanted():
        return None
    messages = [one for rows in found.values() for one in rows.values()]
    if not any(one.places_inside for one in messages):
        raise ValueError(f"This line is outside of the area of {p['model']}.")
    ground = found.pop("ground", {}).get(0)
    rows = {
        kind: {level: one.values for level, one in some.items()}
        for kind, some in found.items()
    }
    if {"u", "v"} <= found.keys():
        for level in found["u"].keys() & found["v"].keys():
            u, v = found["u"][level], found["v"][level]
            speed = np.hypot(u.values, v.values)
            toward = np.arctan2(u.values, v.values) - u.north
            rows["u"][level] = speed * np.sin(toward)
            rows["v"][level] = speed * np.cos(toward)
    pressure = None
    if ground is not None and np.isfinite(ground.values).any():
        pressure = ground.values / 100
    units = {kind: next(iter(some.values())).units for kind, some in found.items()}
    return section.Air(rows, bearing, units, pressure)


def cross_section(
    p: dict, tell: Callable[[dict], None], wanted: Callable[[], bool]
) -> dict:
    """Draw the air between two places."""
    import section

    air = read_air(p, tell, wanted)
    if air is None:
        return {"stopped": True}
    run = datetime.strptime(p["run"], "%Y-%m-%d %H:%M")
    valid = run + timedelta(hours=p["step"]) + minutes_late(p)
    if p["shade"].startswith("field:"):
        about = next(iter(levels_of(p)["kinds"][p["shade"]].values()))
        p = p | {"about": about | {"level": ""}}
        label = about["name"] or about["variable"]
    else:
        label = section.QUANTITIES[p["shade"]].label
    title = (
        f"{p['model']}  {label}, {p['from']['name']} to {p['to']['name']}\n"
        f"Run {run:%Y-%m-%d %H:%M} UTC   F{p['step']:03d}   "
        f"Valid {valid:%Y-%m-%d %H:%M} UTC"
    )
    below = None
    if chosen := p.get("map"):
        # The map is in a file that is saved; the page has its own.
        field = same_in(p, chosen["field"])  # The page may have it from another time.
        asked = p | {"field": field, "around": chosen["around"]}
        one, look, name = map_of(asked)
        below = one, look, name.split("\n")[0].split("  ", 1)[-1]
    with _drawing:
        return section.draw(air, title, p, below)


def series_figure(p: dict) -> dict:
    """Draw time series that the page has, to save them."""
    import points

    with _drawing:
        return points.series_figure(p)


def fires(p: dict) -> dict:
    """List the wildfires that are not out, or those of a year, the largest first."""
    import wildfires

    from herbie.v2 import _http

    year = p.get("year")
    now = wildfires.today()
    # Those of past years do not change while the extension runs.
    name = f"{year} {now:%Y-%m-%d %H}" if not year or year == now.year else str(year)
    return {
        "fires": _fires.get(name, lambda: wildfires.fires(_http.get_text, year)),
        "years": list(range(now.year, wildfires.FIRST - 1, -1)),
        "least": wildfires.LEAST,
    }


_fires = Kept(8)
_outlines = Kept(40)
_lines: dict[tuple[str, int, float], list] = {}


def fire_outlines(p: dict, crs: Any, box: Any) -> tuple[list[dict], str]:
    """
    Return the outlines of wildfires at the valid time of a file, and what to say.

    Each has a name, its lines on the map, and whether it is from after that time.
    """
    import maps
    import wildfires

    from herbie.v2 import _http

    valid = datetime.strptime(p["run"], "%Y-%m-%d %H:%M") + timedelta(hours=p["step"])
    valid += minutes_late(p)
    region = maps.region(crs, box, wildfires.STATES)
    if region is None:
        return [], "This map does not show the United States."
    now = wildfires.today()
    every = []
    # The fires of the last weeks of a year burn on in the next one.
    for year in sorted({valid.year, (valid - timedelta(days=60)).year}):
        if not 2000 <= year <= now.year:
            continue
        # New outlines come all day long.
        fresh = f"{now:%d %H}{now.minute // 20}" if year == now.year else ""
        every += _outlines.get(
            f"{year} {region} {fresh}",
            lambda year=year: wildfires.known(_http.get_text, year, region),
        )
    chosen = wildfires.at_time(every, valid)
    off = wildfires.precision(region)
    if len(_lines) > 5000:
        _lines.clear()
    # Another request may empty it at any time.
    known = {(one.layer, one.number): None for one, _ in chosen}
    missing = defaultdict(list)
    for one, _ in chosen:
        known[one.layer, one.number] = _lines.get((one.layer, one.number, off))
        if known[one.layer, one.number] is None:
            missing[one.layer].append(one.number)
    parts = [
        (layer, numbers[i : i + 40])
        for layer, numbers in missing.items()
        for i in range(0, len(numbers), 40)
    ]
    with ThreadPoolExecutor(4) as pool:
        got = pool.map(lambda x: wildfires.lines(_http.get_text, *x, off), parts)
        for (layer, numbers), rings in zip(parts, got, strict=True):
            for number in numbers:
                known[layer, number] = rings.get(number, [])
                _lines[layer, number, off] = known[layer, number]
    found = [
        {
            "name": one.name,
            "later": later,
            "lines": maps.lines_on(crs, box, known[one.layer, one.number]),
        }
        for one, later in chosen
    ]
    near = None
    if (at := p.get("around")) and found:
        groups = [fire["lines"] for fire in found]
        near = maps.line_around(crs, box, groups, at["lat"], at["lon"])
    return found, wildfires.describe(chosen, near)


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

    needed = ("matplotlib", "cartopy", "cmcrameri", "cmocean", "cmweather", "metpy")
    missing = [name for name in needed if importlib.util.find_spec(name) is None]
    if missing:
        text = (
            f"The environment does not have {', '.join(missing)}. "
            'Install what the extension needs with: pip install "herbie-data[vscode]"'
        )
        send({"event": "failed", "reason": "missing", "message": text})
        return

    jobs = Jobs()

    def stop(p: dict) -> dict:
        jobs.of(p["what"], p).begin()
        return {}

    methods: dict[str, Callable[[dict], dict]] = {
        "models": list_models,
        "describe": describe,
        "check": check,
        "inventory": inventory,
        "indexText": index_text,
        "indexTable": index_table,
        "figure": figure,
        "python": python,
        "values": values,
        "base": base,
        "counties": counties,
        "cities": city_names,
        "findPlaces": find_places,
        "land": land,
        "contours": contours,
        "barbs": barbs,
        "windLevel": wind_level,
        "match": match,
        "colorMaps": color_maps,
        "begin": begin,
        "bulkFields": bulk_fields,
        "bulkPlan": bulk_plan,
        "dataPlan": data_plan,
        "plan": plan,
        "moment": moment,
        "seriesFigure": series_figure,
        "sectionPlan": section_plan,
        "fires": fires,
        "stormYears": storm_years,
        "storms": storms_of,
        "storm": storm,
        "track": track,
        "stop": stop,
    }

    def answer(request: dict) -> None:
        number, method, p = request["id"], request["method"], request.get("params", {})
        try:
            if method in jobs:
                tell = lambda data: send({"id": number, "event": data})
                result = jobs.of(method, p)(p, tell)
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
        if request["method"] in jobs:
            # Numbered here, because the pool may start requests in another order.
            p = request["params"]
            p["token"] = jobs.of(request["method"], p).begin()
        elif request["method"] == "figure" and "format" not in request["params"]:
            p = request["params"]
            panel = p.get("panel", "")
            p["token"] = _figures[panel] = _figures.get(panel, 0) + 1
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
