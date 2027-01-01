"""
Settings for Herbie v2.

They are read from these places; later ones win:

1. Built-in defaults
2. ``~/.config/herbie/herbie.toml`` (or ``$HERBIE_CONFIG_PATH/herbie.toml``)
3. ``[tool.herbie]`` in ``./pyproject.toml``
4. ``./herbie.toml``
5. The environment variable ``HERBIE_SAVE_DIR``

A section named after a model holds defaults for that model only, including
its own options::

    save_dir = "~/weather"
    priority = ["aws", "google"]

    [gfs]
    product = "pgrb2.0p50"
    step = 12

The section ``[plot]`` holds defaults for ``H.plot()``::

    [plot]
    theme = "dark"
    places = true
    units = ["F", "mph", "in"]

Arguments given in code always win over settings.

A mistake in a file never stops Herbie, but always gives a warning.
"""

from __future__ import annotations

import difflib
import os
import re
import tomllib
import warnings
from collections.abc import Collection, Iterator, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from herbie.v2._times import parse_step

_DEFAULTS: dict = {
    "save_dir": "~/herbie-data",
    "overwrite": False,
    "priority": None,  # None means use each model's source dict order
    "verbose": True,
    "index_fallback_method": "auto",
}

_PLOT_DEFAULTS: dict[str, Any] = {
    "theme": None,
    "places": False,
    "counties": False,
    "highs_lows": False,
    "units": [],
    "extent": None,
    "logo": True,
    "dpi": None,
    "save_dir": None,  # None means the folder "plots" in the save_dir of the model
}
"""The settings of the section ``[plot]``."""

SETTINGS = (*_DEFAULTS, "step")
"""Settings that every model has, besides its own options."""

SOURCES = frozenset(
    {
        *("aws", "azure", "google", "nomads", "ftpprd", "ncep", "ncei", "ecmwf"),
        *("msc", "ncar_gdex", "pando", "pando2"),
        *("godae", "dwd", "meteofrance"),
    }
)
"""The sources of all models in Herbie. A test compares them."""

# What people may write instead, if the right name does not look similar.
_MEANT = {
    "fxx": "step",
    "ecmwf": "ifs",
    "amazon": "aws",
    "s3": "aws",
    "gcp": "google",
    "gcs": "google",
    "microsoft": "azure",
    "ncar_rda": "ncar_gdex",  # The name in v1 before 2026.12.0.
}

_PLACES: dict[tuple[str, str], str] = {}
"""Where each ``(section, name)`` was written, for messages."""


def _warn(message: str) -> None:
    warnings.warn(message, UserWarning, stacklevel=2)


def plain(name: str) -> str:
    """Return the name of a model without what makes no difference."""
    return name.lower().replace("_", "")


def did_you_mean(name: str, known: Collection[str], form: str = "{!r}") -> str:
    """Return `` Did you mean ...?`` or nothing, to put after a message."""
    meant = _MEANT.get(name)
    if meant not in known:
        meant = next(iter(difflib.get_close_matches(name, known, 1)), None)
    return f" Did you mean {form.format(meant)}?" if meant else ""


def place_of(name: str, *sections: str) -> str:
    """Say where a setting was written, for example ``[gfs] in ~/herbie.toml``."""
    for section in (*map(plain, sections), "default", ""):
        if place := _PLACES.get((section, name)):
            return place
    return f"[{sections[0]}]" if sections and sections[0] else "herbie.toml"


# ── Reading ────────────────────────────────────────────────────────────────


def _load_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    text = ""
    try:
        # Some Windows programs start a file with a byte order mark.
        text = path.read_text(encoding="utf-8-sig")
        return tomllib.loads(text)
    except (OSError, ValueError) as error:
        hint = ""
        if re.search(r'"[^"\n]*\\', text):
            hint = " Write Windows paths in single quotes, such as 'C:\\data'."
        _warn(f"Ignoring the settings in {path}: {error}.{hint}")
        return {}


def _folder(value: str) -> str:
    """Fill in ``$NAME`` and ``~`` in the name of a folder."""
    if not value.isprintable():
        raise ValueError(
            "a backslash in double quotes has a special meaning. Write Windows "
            "paths in single quotes, such as 'C:\\data'"
        )
    filled = os.path.expandvars(value)
    if missing := re.search(r"\$(\w+|\{\w+\})", filled):
        raise ValueError(f"the environment variable {missing[0]} is not set")
    return str(Path(filled).expanduser())


def _checked(name: str, value: Any) -> Any:
    """Return the value to use, or raise ValueError if it cannot be right."""
    match name, value:
        case "save_dir", str() if value:
            return _folder(value)
        case "save_dir", _:
            raise ValueError("it must be the name of a folder")
        case "overwrite" | "verbose", bool():
            return value
        case "overwrite" | "verbose", _:
            raise ValueError("it must be true or false, without quotes")
        case "index_fallback_method", "auto" | "wgrib2" | "eccodes":
            return value
        case "index_fallback_method", _:
            raise ValueError("it must be 'auto', 'wgrib2' or 'eccodes'")
        case "priority", str():
            return value
        case "priority", list() if value and all(isinstance(v, str) for v in value):
            return value
        case "priority", _:
            raise ValueError("it must be the name of a source, or a list of names")
        case "step", int() | str():
            parse_step(value)
        case _, list() | dict():
            raise ValueError(
                "a setting has one value. Ask for several in your code instead"
            )
    return value


def _checked_for_plots(name: str, value: Any) -> Any:
    """Do the same for a setting of the section ``[plot]``."""
    match name, value:
        case "save_dir", _:
            return _checked(name, value)
        case "counties" | "highs_lows" | "logo", bool():
            return value
        case "counties" | "highs_lows" | "logo", _:
            raise ValueError("it must be true or false, without quotes")
        case "places", _ if value in (False, True, 1, 2, 3, 4, 5):
            return value
        case "places", _:
            raise ValueError("it must be true, false, or a number from 1 to 5")
        case "theme", str():
            return value
        case "theme", _:
            raise ValueError("it must be the name of a theme")
        case "dpi", int() | float() if not isinstance(value, bool) and value > 0:
            return value
        case "dpi", _:
            raise ValueError("it must be a number")
        case "units", str():
            return [value]
        case "units", list() if all(isinstance(unit, str) for unit in value):
            return value
        case "units", _:
            raise ValueError("it must be the name of a unit, or a list of names")
        case "extent", str():
            return value
        case "extent", list() if len(value) == 4 and all(
            isinstance(edge, (int, float)) for edge in value
        ):
            return tuple(value)
        case "extent", _:
            raise ValueError("it must be [west, east, south, north] or a name")
    return value


def _tidy(layer: Mapping[str, Any], file: str, prefix: str = "") -> dict[str, Any]:
    """Return the settings of one file, without those that cannot be right."""
    result: dict[str, Any] = {}
    if not prefix and isinstance(layer.get("tool"), dict):
        layer = {k: v for k, v in layer.items() if k != "tool"}
        _warn(
            f"Ignoring [tool...] in {file}. That is only for pyproject.toml; "
            "in herbie.toml, write [gfs] instead of [tool.herbie.gfs]."
        )
    sections = {k: v for k, v in layer.items() if isinstance(v, dict)}
    general = {k: v for k, v in layer.items() if k not in sections}
    for section, values in [("", general), *sections.items()]:
        place = f"[{prefix}{section}] in {file}" if section else file
        if section:
            _PLACES[plain(section), ""] = place
        kept: dict[str, Any] = {}
        check = _checked_for_plots if plain(section) == "plot" else _checked
        for name, value in values.items():
            try:
                kept[name] = check(name, value)
            except ValueError as error:
                _warn(
                    f"Ignoring {name} = {value!r} of {place}: {str(error).rstrip('.')}."
                )
            else:
                _PLACES[plain(section), name] = place
        if section:
            result[plain(section)] = result.get(plain(section), {}) | kept
        else:
            result |= kept
    return result


def _merge(base: dict, update: dict) -> dict:
    """Return *base* with the settings of a file that wins over it."""
    sections = {
        name: base.get(name, {}) | values
        for name, values in update.items()
        if isinstance(values, dict)
    }
    return base | update | sections


def load_config() -> dict:
    """Read all places. Names of sections are lowercase and without ``_``."""
    _PLACES.clear()
    cfg = deepcopy(_DEFAULTS)
    cfg["save_dir"] = _folder(cfg["save_dir"])

    folder = os.getenv("HERBIE_CONFIG_PATH") or "~/.config/herbie"
    for path in (
        Path(folder).expanduser() / "herbie.toml",
        Path("pyproject.toml"),
        Path("herbie.toml"),
    ):
        layer, prefix = _load_toml(path), ""
        if path.name == "pyproject.toml":
            layer, prefix = layer.get("tool", {}).get("herbie", {}), "tool.herbie."
        cfg = _merge(cfg, _tidy(layer, str(path), prefix))

    if save_dir := os.getenv("HERBIE_SAVE_DIR"):
        for section, values in cfg.items():
            if isinstance(values, dict) and section != "plot":
                values.pop("save_dir", None)
        cfg["save_dir"] = str(Path(os.path.expandvars(save_dir)).expanduser())
    return cfg


# Loaded once at import time
CONFIG = load_config()


# ── Using ──────────────────────────────────────────────────────────────────


def settings_for(*names: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Return ``(general settings, settings of one model)``.

    *names* are the names a model goes by; section names match in any letter
    case, with or without ``_``. General settings may also be written in a
    ``[default]`` section.
    """
    general = {k: v for k, v in CONFIG.items() if not isinstance(v, dict)}
    general |= CONFIG.get("default", {})
    wanted = {plain(name) for name in names}
    own: dict[str, Any] = {}
    for section, values in CONFIG.items():
        if isinstance(values, dict) and plain(section) in wanted:
            own |= values
    return general, own


def plot_settings() -> dict[str, Any]:
    """Return the settings for ``H.plot()``."""
    report_problems()
    return _PLOT_DEFAULTS | CONFIG.get("plot", {})


def problems(
    config: Mapping[str, Any],
    models: Mapping[str, Collection[str]],
    *,
    sources: Collection[str] | None = SOURCES,
) -> Iterator[str]:
    """
    Describe what is in the settings but would never be used.

    *models* maps the names of all models to their options. The names of
    settings in a model's own section are checked when the model is used.
    """
    names_of_models = [name.lower() for name in models]
    known_sections = {plain(name) for name in models}
    options = {option for names in models.values() for option in names}
    sections = {k: v for k, v in config.items() if isinstance(v, dict)}
    general = {k: v for k, v in config.items() if k not in sections}

    for section, values in [("", general), *sections.items()]:
        if section in ("", "default"):
            known = [*SETTINGS, *sorted(options)]
            for name in values:
                if name not in known:
                    yield (
                        f"Ignoring the unknown setting {name!r} in "
                        f"{place_of(name, section)}.{did_you_mean(name, known)}"
                    )
        elif section == "plot":
            for name in values:
                if name not in _PLOT_DEFAULTS:
                    yield (
                        f"Ignoring the unknown setting {name!r} in "
                        f"{place_of(name, section)}."
                        f"{did_you_mean(name, _PLOT_DEFAULTS)}"
                    )
        elif plain(section) not in known_sections:
            hint = did_you_mean(section, names_of_models, "[{}]")
            yield (
                f"Ignoring {place_of('', section)}, as no model has that name.{hint}"
                " 'herbie list' shows all models."
            )
        priority = values.get("priority") or []
        for name in [priority] if isinstance(priority, str) else priority:
            if sources is not None and name not in sources:
                yield (
                    f"No model has the source {name!r}, which is in the priority of "
                    f"{place_of('priority', section)}.{did_you_mean(name, sources)} "
                    f"Sources: {', '.join(sorted(sources))}."
                )


_reported: dict | None = None


def report_problems() -> None:
    """
    Warn about settings that would never be used, once.

    This waits until a model is used, so that your own models are known too.
    """
    global _reported
    if _reported is CONFIG:
        return
    _reported = CONFIG

    from herbie.v2._base import HerbieModel

    found: list[type[HerbieModel]] = [HerbieModel]
    for model in found:
        found += model.__subclasses__()
    models = {
        name: model.PARAMS
        for model in found
        if model.MODEL_NAME
        for name in (model.__name__, model.MODEL_NAME)
    }
    # The sources of models from elsewhere are not known.
    all_ours = all(m.__module__.startswith("herbie.v2.") for m in found)
    for problem in problems(CONFIG, models, sources=SOURCES if all_ours else None):
        _warn(problem)
