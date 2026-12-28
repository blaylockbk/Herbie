"""Test the movies that are saved, without the network and without ffmpeg."""

import base64
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import movie
import server

RUN = "2026-12-20 06:00"
TMP = {"variable": "TMP", "level": "2 m above ground"}


def picture(step):
    """Return an image like that of a figure: its title makes some of them wider."""
    size = (40 + 2 * step, 31)
    image = Image.new("RGB", size, "white")
    image.paste((0, 0, 40 * step), (5, 10, 35, 25))
    image.paste((255, 0, 200), (5, 27, 6, 28))  # A color that is hardly there.
    file = io.BytesIO()
    image.save(file, "PNG")
    edges = [5 / size[0], 35 / size[0], 10 / size[1], 25 / size[1]]
    return {"image": base64.b64encode(file.getvalue()).decode(), "frame": edges}


@pytest.fixture
def request_for(monkeypatch, tmp_path):
    """Ask for a movie of three hours, of which one has no data."""

    def map_at(p, first):
        if p["step"] == 2:
            raise ValueError("TMP is not in this file.")
        return p

    monkeypatch.setattr(server, "map_at", map_at)
    monkeypatch.setattr(server, "figure", lambda p: picture(p["step"]))
    monkeypatch.setattr(movie, "encoder", lambda: "ffmpeg")

    def make(kind, target, wanted=True):
        told = []
        p = {
            "params": {"model": "HRRR", "run": RUN, "step": 1, "field": TMP},
            "method": "figure",
            "frames": [[RUN, step, f"../TMP F00{step}"] for step in (1, 2, 3)],
            "format": kind,
            "name": "HRRR/TMP",
            "dpi": 100,
            "fps": 4,
            "target": str(tmp_path / target),
        }
        return server.movie(p, told.append, lambda: wanted), told

    return make


def test_gif(request_for, tmp_path):
    """The map stays at its place, and colors of small areas are kept."""
    result, told = request_for("gif", "a.gif")
    assert result == {"saved": 2, "left": 1, "path": str(tmp_path / "a.gif")}
    assert told[-2]["done"] == 3
    with Image.open(tmp_path / "a.gif") as image:
        assert (image.n_frames, image.size) == (2, (46, 32))
        assert image.info["duration"] == 250
        for step in range(2):
            image.seek(step)
            seen = image.convert("RGB")
            assert seen.getpixel((0, 0)) == (255, 255, 255)
            assert seen.getpixel((4, 12)) == (255, 255, 255)
            assert seen.getpixel((5, 12)) != (255, 255, 255)
            red, green, blue = seen.getpixel((5, 27))
            assert red > 240
            assert green < 15
            assert 180 < blue < 220


def test_separate_images(request_for, tmp_path):
    """They go to a new folder, never over other files or into another place."""
    first, _ = request_for("png", "")
    second, _ = request_for("png", "")
    assert Path(first["path"]).parent == tmp_path
    assert first["path"] != second["path"]
    names = [path.name for path in Path(first["path"]).iterdir()]
    assert sorted(names) == ["..-TMP-F001.png", "..-TMP-F003.png"]


def test_mp4(request_for, monkeypatch, tmp_path):
    """The video gets all images in their order."""
    seen = []

    def write(shots, fps, target):
        seen.extend([len(shots), fps, [one.path.stem for one in shots]])
        target.write_bytes(b"video")

    monkeypatch.setattr(movie, "write_mp4", write)
    result, _ = request_for("mp4", "a.mp4")
    assert seen == [2, 4, ["0", "2"]]
    assert Path(result["path"]).read_bytes() == b"video"


def test_stop(request_for, tmp_path):
    """Nothing is left behind."""
    result, _ = request_for("gif", "a.gif", wanted=False)
    assert result["path"] == ""
    assert not list(tmp_path.iterdir())
