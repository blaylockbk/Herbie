"""
Run the notebooks of the v2 documentation and save their output.

    uv run --group docs --all-extras python scripts/run_notebooks.py
    uv run --group docs --all-extras python scripts/run_notebooks.py docs/v2/search.ipynb

Read the Docs shows the saved output and runs nothing itself, so do this after
changing a notebook, or a part of Herbie that they show. It needs the internet.

Each notebook gets an empty download folder and Herbie's default settings, so
the result does not depend on who runs it. Progress bars and the folder names of
your computer are left out of what is saved.
"""

from __future__ import annotations

import argparse
import base64
import io
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import nbformat
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError
from PIL import Image

DOCS = Path(__file__).parents[1] / "docs" / "v2"
SAVE_DIR = "herbie-data"  # Relative, so that printed paths are as long as usual.
LARGE = 1_000_000  # Letters of an image. Above this, it is saved as a JPEG.


# The rest of a path, with the colours that Rich may put in the middle of it.
REST = r"(?:[\w.=+/\\-]|\x1b\[[\d;]*m|<[^<>]*>)*"
START = r"(^|\x1b\[[\d;]*m|[^\w/\\~.-])"  # Not in the middle of a path.


def clean(value: Any, folder: Path) -> Any:
    """Replace the folders of this computer in every text of an output."""
    if isinstance(value, dict):
        return {
            # The letters of an image can look like a folder, such as "/root".
            key: item if key.startswith("image/") else clean(item, folder)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [clean(item, folder) for item in value]
    if not isinstance(value, str):
        return value
    names = [
        re.escape(name)
        for place in (folder, Path.home())
        for name in (str(place).replace("\\", "\\\\"), str(place), place.as_posix())
    ]
    value = re.sub(
        f"(?:{'|'.join(names)}){REST}|{START}{SAVE_DIR}[/\\\\]{REST}",
        lambda match: re.sub(r"\\+", "/", match[0]),
        value,
        flags=re.IGNORECASE,
    )
    for place in (folder, Path.home()):
        value = re.sub(re.escape(place.as_posix()), "~", value, flags=re.IGNORECASE)
    value = re.sub(rf"{START}{SAVE_DIR}/", rf"\1~/{SAVE_DIR}/", value)
    # Warnings name the file that they are from.
    value = re.sub(r"~/[^\s]*?/(site-packages/)", r"\1", value)
    value = re.sub(r"~/[^\s]*?ipykernel_\d+/\d+\.py", "notebook", value)
    return value.replace("WindowsPath(", "PosixPath(")


def shrink(data: dict[str, Any]) -> None:
    """Save a large image as a JPEG, which is much smaller for maps of a model."""
    if len(data.get("image/png", "")) > LARGE:
        image = Image.open(io.BytesIO(base64.b64decode(data.pop("image/png"))))
        image.thumbnail((1400, 1400))
        file = io.BytesIO()
        image.convert("RGB").save(file, "JPEG", quality=80, optimize=True)
        data["image/jpeg"] = base64.b64encode(file.getvalue()).decode()


def tidy(notebook: nbformat.NotebookNode, folder: Path) -> None:
    """Remove what differs between computers and runs."""
    notebook.metadata = nbformat.from_dict(
        {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python"},
        }
    )
    for cell in notebook.cells:
        cell.metadata.pop("execution", None)
        if cell.cell_type != "code":
            continue
        kept = []
        for output in cell.outputs:
            data = output.get("data", {})
            if "application/vnd.jupyter.widget-view+json" in data:
                continue  # A progress bar, which only works while running.
            if set(data) == {"text/html", "text/plain"} and not data["text/plain"]:
                continue  # What is left of one.
            shrink(data)
            kept.append(nbformat.from_dict(clean(output, folder)))
        cell.outputs = kept


def run(path: Path) -> str | None:
    """Run one notebook and save it. Return the error, if there is one."""
    notebook = nbformat.read(path, as_version=4)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        (folder / "settings").mkdir()
        # The second file is for v1, which would otherwise say that it made one.
        for file, head in (("herbie.toml", ""), ("config.toml", "[default]\n")):
            text = f'{head}save_dir = "{SAVE_DIR}"\n'
            (folder / "settings" / file).write_text(text, encoding="utf-8")
        env = os.environ | {"HERBIE_CONFIG_PATH": str(folder / "settings")}
        env.pop("HERBIE_SAVE_DIR", None)
        client = NotebookClient(
            notebook,
            timeout=600,
            kernel_name="python3",
            resources={"metadata": {"path": str(folder)}},
        )
        try:
            client.execute(env=env)
        except CellExecutionError as error:
            return str(error)
        tidy(notebook, folder)
    _, notebook = nbformat.validator.normalize(notebook)
    text = nbformat.writes(notebook)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return None


def main() -> None:
    """Run the script."""
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("notebooks", nargs="*", type=Path, help="default: all of v2")
    parser.add_argument("--jobs", type=int, default=3, help="how many at once")
    args = parser.parse_args()
    paths = args.notebooks or sorted(DOCS.rglob("*.ipynb"))
    failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for path, error in zip(paths, pool.map(run, paths), strict=True):
            print(f"{'FAILED' if error else 'ok':7} {path}", flush=True)
            if error:
                failed += 1
                print(error)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
