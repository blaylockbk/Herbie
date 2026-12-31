"""
Update the NCEP part of ``src/herbie/v2/_variables.tsv``.

The names come from the GRIB2 tables that NCEP publishes:
https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-2.shtml

Only the rows marked ``ncep``, and those marked ``number``, which give the
abbreviation for a discipline, category and number, are replaced. The others are
kept by hand: the
names and units of ``ecmwf`` and ``aifs`` are those that ecCodes gives for real
files, those of ``era5`` are in its NetCDF files, ``msc`` has the names that only the Canadian models use, and ``wgrib2``
those that NCEP's table lacks or that wgrib2 writes as numbers.

    uv run python scripts/update_variable_names.py
"""

from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

TABLES = "https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/"
FILE = Path(__file__).parents[1] / "src/herbie/v2/_variables.tsv"


def _get(page: str) -> str:
    response = requests.get(TABLES + page, timeout=30)
    response.raise_for_status()
    return response.text


def _clean(cell: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", cell))
    text = re.sub(r"\(see note \d+\)", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def ncep_names() -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Return ``{abbreviation: (name, units)}`` and ``{number: abbreviation}``."""
    index = _get("grib2_table4-2.shtml")
    pages = sorted(set(re.findall(r"grib2_table4-2-\d+-\d+\.shtml", index)))
    with ThreadPoolExecutor(4) as pool:
        texts = list(pool.map(_get, pages))

    names: dict[str, tuple[str, str]] = {}
    numbers: dict[str, str] = {}
    for page, text in zip(pages, texts, strict=True):
        table = re.sub(r"grib2_table4-2-(\d+)-(\d+)\.shtml", r"\1-\2", page)
        for row in re.findall(
            r"<tr[^>]*>(.*?)(?=<tr|</table)", text, re.DOTALL | re.IGNORECASE
        ):
            cells = [
                _clean(c)
                for c in re.split(r"<t[dh][^>]*>", row, flags=re.IGNORECASE)[1:]
            ]
            # Number, name, units, abbreviation
            if len(cells) >= 4 and cells[0].isdigit() and cells[3] not in ("", "-"):
                units = "" if "table" in cells[2].lower() else cells[2]
                names.setdefault(cells[3], (cells[1], units))
                numbers[f"{table}-{cells[0]}"] = cells[3]
    return names, numbers


def main() -> None:
    """Rewrite the file."""
    lines = FILE.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.startswith(("ncep\t", "number\t"))]
    names, numbers = ncep_names()
    new = [
        f"ncep\t{abbreviation}\t{name}\t{units}"
        for abbreviation, (name, units) in sorted(names.items())
    ]
    new += [f"number\t{number}\t{short}\t" for number, short in sorted(numbers.items())]
    FILE.write_text("\n".join([*kept, *new]) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(new)} NCEP rows, {len(kept)} other lines → {FILE}")


if __name__ == "__main__":
    main()
