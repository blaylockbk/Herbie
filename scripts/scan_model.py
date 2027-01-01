"""
Show what a data server has, as a short list of file name patterns.

This is the first step of writing a model template. Give it one run of a model,
in a web folder or a public cloud bucket::

    python scripts/scan_model.py https://nomads.ncep.noaa.gov/pub/data/nccf/com/glwu/prod/glwu.20261223/
    python scripts/scan_model.py s3://noaa-hrrr-bdp-pds/hrrr.20261223/conus/hrrr.t00z.
    python scripts/scan_model.py gs://global-forecast-system/gfs.20261223/00/atmos/

Dates, run hours, lead times and member numbers in the names are replaced, and
files with the same pattern are counted once::

    files  index  steps       pattern
       49  .idx   0-48        hrrr.{date}/conus/hrrr.t{HH}z.wrfsfcf{step}.grib2

Please be gentle with NOMADS, which blocks clients that ask too often.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from urllib.parse import quote, unquote, urljoin

from herbie.v2._base import spans
from herbie.v2._errors import HerbieError
from herbie.v2._http import get_text

INDEX = (".idx", ".index", ".inv")
GRIB = re.compile(r"gri?b|\.gb2", re.IGNORECASE)


def bucket(address: str, prefix: str, limit: int) -> list[str]:
    """List a public bucket; Amazon and Google answer in the same format."""
    names: list[str] = []
    token = ""
    while len(names) < limit:
        query = f"list-type=2&prefix={quote(prefix, safe='')}"
        if token:
            query += f"&continuation-token={quote(token, safe='')}"
        page = get_text(f"{address}/?{query}")
        names += re.findall(r"<Key>([^<]*)</Key>", page)
        more = re.search(r"<NextContinuationToken>([^<]*)<", page)
        if not more:
            break
        token = more[1]
    return names


def folder(url: str, limit: int, depth: int) -> list[str]:
    """List a web folder, and the folders in it down to *depth*."""
    names: list[str] = []
    todo = [(url, depth)]
    while todo and len(names) < limit:
        here, left = todo.pop(0)
        for link in dict.fromkeys(re.findall(r'(?i)href="([^"?#]+)"', get_text(here))):
            full = urljoin(here, link)
            if not full.startswith(here) or full == here:
                continue  # Links to other places, such as the parent folder.
            if not full.endswith("/"):
                names.append(unquote(full.removeprefix(url)))
            elif left:
                todo.append((full, left - 1))
    return names


def simplify(name: str) -> tuple[str, int | None]:
    """Replace what changes between files. Return the pattern and lead time."""
    step = None
    if found := re.search(
        r"(?<![a-zA-Z])(?:[fF]|fh|h)(\d{2,4})(?!\d)|f(\d{2,4})(?!\d)", name
    ):
        group = 1 if found[1] else 2
        step = int(found[group])
        name = f"{name[: found.start(group)]}{{step}}{name[found.end(group) :]}"
    for pattern, new in (
        (r"(?<!\d)(?:19|20)\d{8}(?!\d)", "{date}{HH}"),
        (r"(?<!\d)(?:19|20)\d{6}(?!\d)", "{date}"),
        (r"(?<=\bt)\d\d(?=z)", "{HH}"),
        (r"(?<=\bt)\d{4}(?=z)", "{HHMM}"),
        (r"(?:(?<=/)|^)[012]\dz?(?=/)", "{HH}"),
        (r"(?<=[._/])(ge[pc]|m(?:em)?|p|c)\d{2,3}(?=[._/])", r"\1{member}"),
    ):
        name = re.sub(pattern, new, name)
    return name, step


def report(names: list[str], *, everything: bool = False) -> list[str]:
    """Return one line for each pattern."""
    index_of: dict[str, str] = {}
    for name in names:
        for suffix in INDEX:
            if name.endswith(suffix):
                index_of[name.removesuffix(suffix)] = suffix
    groups: dict[str, list[tuple[int | None, str]]] = defaultdict(list)
    for name in names:
        if name.endswith(INDEX) or not (everything or GRIB.search(name)):
            continue
        pattern, step = simplify(name)
        stem = re.sub(r"\.(grib2?|grb2?)$", "", name)
        index = index_of.get(name) or index_of.get(stem) or "-"
        groups[pattern].append((step, index))
    lines = []
    for pattern, files in groups.items():
        steps = spans(sorted({s for s, _ in files if s is not None})).replace("–", "-")
        kinds = "/".join(sorted({index for _, index in files}))
        lines.append(f"{len(files):5}  {kinds:6} {steps or '-':24} {pattern}")
    return lines


def main() -> None:
    """Run the script."""
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("address", nargs="+", help="https:// folder, s3:// or gs://")
    parser.add_argument("--depth", type=int, default=1, help="folders to go down")
    parser.add_argument("--limit", type=int, default=20_000, help="most files to list")
    parser.add_argument("--all", action="store_true", help="also files not in GRIB")
    args = parser.parse_args()
    for address in args.address:
        scheme, _, rest = address.partition("://")
        name, _, prefix = rest.partition("/")
        try:
            if scheme == "s3":
                names = bucket(f"https://{name}.s3.amazonaws.com", prefix, args.limit)
            elif scheme == "gs":
                host = f"https://storage.googleapis.com/{name}"
                names = bucket(host, prefix, args.limit)
            elif scheme in ("http", "https"):
                names = folder(address.rstrip("/") + "/", args.limit, args.depth)
            else:
                sys.exit(f"Not an address: {address}")
        except HerbieError as error:
            print(f"# {error}")
            continue
        cut = " (more were not listed)" if len(names) >= args.limit else ""
        print(f"# {address}: {len(names)} files{cut}")
        print("files  index  steps                    pattern")
        print("\n".join(report(names, everything=args.all)))


if __name__ == "__main__":
    main()
