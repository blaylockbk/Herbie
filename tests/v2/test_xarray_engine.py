"""Tests for optional xarray GRIB engines in the v2 API."""

from unittest.mock import Mock, patch

import pytest

from herbie.v2._xarray import load_xarray
from herbie.v2.models.hrrr import HRRR


def test_gribberish_opens_local_file_as_datatree(tmp_path, monkeypatch):
    """Pass gribberish options to xarray's DataTree opener."""
    grib_file = tmp_path / "subset.grib2"
    expected = object()
    open_datatree = Mock(return_value=expected)
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: object())
    monkeypatch.setattr("herbie.v2._xarray.xr.open_datatree", open_datatree)

    result = load_xarray(
        grib_file,
        engine="gribberish",
        backend_kwargs={"collapse_groups": True},
    )

    assert result is expected
    open_datatree.assert_called_once_with(
        grib_file,
        engine="gribberish",
        collapse_groups=True,
    )


def test_gribberish_engine_explains_optional_install(tmp_path, monkeypatch):
    """Give a helpful install command when the optional backend is absent."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: None)

    with pytest.raises(ImportError, match=r"herbie-data\[gribberish\]"):
        load_xarray(tmp_path / "subset.grib2", engine="gribberish")


def test_herbie_xarray_forwards_engine_to_loader(tmp_path):
    """Expose the engine option on the model-level xarray method."""
    model = HRRR("2025-01-01", save_dir=tmp_path, verbose=False)
    local_file = model._subset_path(None)
    local_file.parent.mkdir(parents=True, exist_ok=True)
    local_file.touch()
    expected = object()

    with patch(
        "herbie.v2._xarray.load_xarray",
        return_value=expected,
    ) as load:
        result = model.xarray(engine="gribberish", remove_grib=False)

    assert result is expected
    load.assert_called_once_with(
        local_file,
        engine="gribberish",
        backend_kwargs=None,
    )
