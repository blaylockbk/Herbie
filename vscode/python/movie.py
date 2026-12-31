"""Save the images of a movie: each one alone, or all as a GIF or an MP4."""

from __future__ import annotations

import contextlib
import functools
import importlib
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HOLD = 1.0
"""Seconds for which the last image stays."""


@dataclass
class Shot:
    """An image in a file, and where the map or the plot begins in it, in pixels."""

    path: Path
    size: tuple[int, int]
    corner: tuple[int, int]


def shot(path: Path, frame: list[float]) -> Shot:
    """Read the size of an image. *frame* has the edges of its map, as parts of it."""
    from PIL import Image

    with Image.open(path) as image:
        width, height = image.size
    return Shot(
        path, (width, height), (round(frame[0] * width), round(frame[2] * height))
    )


def canvas(shots: list[Shot]) -> tuple[tuple[int, int], tuple[int, int]]:
    """Return a size that fits all images, and where the maps begin in it."""
    left, top = (max(one.corner[i] for one in shots) for i in (0, 1))
    right, below = (max(one.size[i] - one.corner[i] for one in shots) for i in (0, 1))
    # Videos need even numbers.
    width, height = (n + n % 2 for n in (left + right, top + below))
    return (width, height), (left, top)


def images(shots: list[Shot]) -> Iterator[Any]:
    """Return images of the same size, on which the map does not move."""
    from PIL import Image

    size, (left, top) = canvas(shots)
    for one in shots:
        whole = Image.new("RGB", size, "white")
        with Image.open(one.path) as image:
            whole.paste(
                image.convert("RGB"), (left - one.corner[0], top - one.corner[1])
            )
        yield whole


def palette(shots: list[Shot]) -> Any:
    """
    Return 256 colors for all images of a GIF.

    Each color counts once, however large its area is. Otherwise, the few of a color bar
    would get the nearest color of the map, which means another value.
    """
    import numpy as np
    from PIL import Image

    found = np.zeros(32**3, dtype=bool)
    for one in shots:
        with Image.open(one.path) as image:
            red, green, blue = np.moveaxis(np.asarray(image.convert("RGB")) >> 3, -1, 0)
        found[(red.astype(int) << 10) | (green.astype(int) << 5) | blue] = True
    codes = np.flatnonzero(found)
    colors = np.stack([codes >> 10, codes >> 5 & 31, codes & 31], axis=-1)
    # Pillow takes a color close to white for white, if there is one.
    colors = colors[(colors.min(axis=1) < 30) & (colors.max(axis=1) > 1)]
    colors = np.round(colors * (255 / 31)).astype(np.uint8)
    chosen: list[int] = []
    if len(colors):
        few = Image.fromarray(colors[None]).quantize(254, kmeans=3)
        chosen = few.getpalette() or []
    # The background and the text stay as they are.
    whole = Image.new("P", (1, 1))
    whole.putpalette([0, 0, 0, 255, 255, 255, *chosen[: 3 * 254]])
    return whole


def write_gif(shots: list[Shot], fps: float, target: Path) -> None:
    """Write a GIF that starts again at its end."""
    from PIL import Image

    # The same colors for all, and no dots that mix two of them, so nothing flickers.
    colors = palette(shots)
    few = (
        image.quantize(palette=colors, dither=Image.Dither.NONE)
        for image in images(shots)
    )
    stay = [round(1000 / fps)] * len(shots)
    stay[-1] += round(1000 * HOLD)
    next(few).save(
        target, "GIF", save_all=True, append_images=few, duration=stay, loop=0
    )


def _run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
    """Run a program without a window, and return what it says."""
    return subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        **options,
    )


@functools.cache
def encoder() -> str:
    """
    Return the path of an ffmpeg that writes H.264, which every player can show.

    If there is none, uv gets the package ``imageio-ffmpeg``, once and only for a video.
    """
    if own := shutil.which("ffmpeg"):
        with contextlib.suppress(OSError):
            if "libx264" in _run([own, "-hide_banner", "-encoders"]).stdout:
                return own
    with contextlib.suppress(ImportError, RuntimeError):
        return importlib.import_module("imageio_ffmpeg").get_ffmpeg_exe()
    if uv := os.environ.get("UV") or shutil.which("uv"):
        code = "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())"
        package = ["tool", "run", "--from", "imageio-ffmpeg", "python", "-c", code]
        found = _run([uv, *package]).stdout.strip()
        if found and Path(found).is_file():
            return found
    raise ValueError(
        "The program ffmpeg, which writes MP4 files, could not be downloaded. Check your "
        "connection, install ffmpeg yourself, or save a GIF instead."
    )


def write_mp4(shots: list[Shot], fps: float, target: Path) -> None:
    """Write a video for all common players and slides."""
    (width, height), _ = canvas(shots)
    command = [
        *(encoder(), "-y", "-loglevel", "error"),
        *("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}"),
        *("-framerate", str(fps), "-i", "-"),
        *("-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"),
        # Some players have trouble with only a few images for each second.
        *("-r", "30", "-movflags", "+faststart", "-f", "mp4", str(target)),
    ]
    with tempfile.TemporaryFile() as said:
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=said,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as program:
            assert program.stdin
            # If ffmpeg has ended, it has said why.
            with contextlib.suppress(OSError):
                last = b""
                for image in images(shots):
                    last = image.tobytes()
                    program.stdin.write(last)
                for _ in range(round(fps * HOLD)):
                    program.stdin.write(last)
        if program.returncode:
            said.seek(0)
            words = said.read().decode(errors="replace").strip().splitlines()
            raise ValueError(f"The video was not made. {words[-1] if words else ''}")


def free(path: Path) -> Path:
    """Return a path that does not exist yet, with a number if necessary."""
    found, number = path, 2
    while found.exists():
        found = path.with_name(f"{path.name} ({number})")
        number += 1
    return found
