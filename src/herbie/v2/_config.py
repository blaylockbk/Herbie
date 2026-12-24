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

Arguments given in code always win over settings.
"""

from __future__ import annotations

import os
import tomllib
import warnings
from copy import deepcopy
from pathlib import Path
from typing import Any

_DEFAULTS: dict = {
    "save_dir": "~/herbie-data",
    "overwrite": False,
    "priority": None,  # None means use each model's source dict order
    "index_fallback_method": "auto",
}


def _load_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as error:
        warnings.warn(f"Ignoring the settings in {path}: {error}", stacklevel=2)
        return {}


def _deep_update(base: dict, update: dict) -> dict:
    result = base.copy()
    for k, v in update.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_update(result[k], v)
        else:
            result[k] = v
    return result


def load_config() -> dict:
    cfg = deepcopy(_DEFAULTS)

    # Global config file
    config_dir = os.getenv("HERBIE_CONFIG_PATH")
    global_path = (
        Path(config_dir).expanduser() / "herbie.toml"
        if config_dir
        else Path("~/.config/herbie/herbie.toml").expanduser()
    )
    cfg = _deep_update(cfg, _load_toml(global_path))

    # pyproject.toml [tool.herbie]
    pp = _load_toml(Path("pyproject.toml"))
    if herbie_cfg := pp.get("tool", {}).get("herbie"):
        cfg = _deep_update(cfg, herbie_cfg)

    # Local herbie.toml
    cfg = _deep_update(cfg, _load_toml(Path("herbie.toml")))

    # Environment overrides
    if save_dir_env := os.getenv("HERBIE_SAVE_DIR"):
        for section in [cfg, *(v for v in cfg.values() if isinstance(v, dict))]:
            section.pop("save_dir", None)
        cfg["save_dir"] = save_dir_env

    cfg["save_dir"] = str(Path(cfg["save_dir"]).expanduser())
    return cfg


# Loaded once at import time
CONFIG = load_config()


def settings_for(*names: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Return ``(general settings, settings of one model)``.

    *names* are the names a model goes by; section names match in any letter
    case. General settings may also be written in a ``[default]`` section.
    """
    general = {k: v for k, v in CONFIG.items() if not isinstance(v, dict)}
    general |= CONFIG.get("default", {})
    wanted = {name.lower() for name in names}
    own: dict[str, Any] = {}
    for section, values in CONFIG.items():
        if isinstance(values, dict) and section.lower() in wanted:
            own |= values
    return general, own
