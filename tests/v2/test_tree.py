"""Variables on the same kind of level belong in one dataset, whatever levels they have."""

from __future__ import annotations

import itertools

import numpy as np
import pytest
import xarray as xr

from herbie.v2._tree import make_tree


def dataset(name, levels, kind="isobaricInhPa", step_type="instant", **coords):
    """Return what cfgrib gives for one variable; its values are the levels."""
    single = np.ndim(levels) == 0
    shape = (4, 5) if single else (len(levels), 4, 5)
    dims = ("y", "x") if single else (kind, "y", "x")
    places = np.arange(20).reshape(4, 5) / 100
    values = np.reshape(levels, (-1, 1, 1)) + places
    return xr.Dataset(
        {name: (dims, values.reshape(shape), {"GRIB_stepType": step_type})},
        coords={
            kind: ((), levels) if single else (kind, levels, {"units": "hPa"}),
            "latitude": (("y", "x"), np.ones((4, 5))),
            "step": np.timedelta64(6, "h"),
        }
        | coords,
        attrs={"GRIB_centre": "kwbc", "history": name},
    )


# ── Pressure levels ────────────────────────────────────────────────────────


def test_pressure_levels_are_one_dataset():
    """As in the surface file of the HRRR, where these were four branches."""
    ds = make_tree(
        [
            dataset("t", [1000.0, 850.0, 500.0]),
            dataset("u", [1000.0, 850.0, 500.0, 250.0]),
            dataset("gh", [850.0, 700.0]),
            dataset("wz", 700.0),
        ]
    )
    assert isinstance(ds, xr.Dataset)
    assert list(ds.data_vars) == ["t", "u", "gh", "wz"]
    assert ds.isobaricInhPa.values.tolist() == [1000, 850, 700, 500, 250]
    assert ds.isobaricInhPa.attrs == {"units": "hPa"}
    assert list(ds.sizes.items()) == [("isobaricInhPa", 5), ("y", 4), ("x", 5)]
    for name, levels in {
        "t": [1000, 850, 500],
        "u": [1000, 850, 500, 250],
        "gh": [850, 700],
        "wz": [700],
    }.items():
        profile = ds[name].isel(y=0, x=0).dropna("isobaricInhPa")
        assert profile.values.tolist() == levels
        assert profile.isobaricInhPa.values.tolist() == levels
        assert ds[name].dims == ("isobaricInhPa", "y", "x")
        assert ds[name].attrs == {"GRIB_stepType": "instant"}


def test_levels_in_pascal_continue_the_others():
    """As in the GFS, which has levels up to 1 Pa."""
    pascal = "isobaricInPa"
    ds = make_tree(
        [
            dataset("t", [70.0, 7.0], pascal),
            dataset("gh", 40.0, pascal),
            dataset("t", [1000.0, 1.0]),
            dataset("u", [1000.0, 500.0, 1.0]),
        ]
    )
    assert isinstance(ds, xr.Dataset)
    assert ds.isobaricInhPa.values.tolist() == [1000, 500, 1, 0.7, 0.4, 0.07]
    assert ds.isobaricInhPa.attrs["units"] == "hPa"
    corner = ds.isel(y=0, x=0)
    np.testing.assert_array_equal(corner.t, [1000, np.nan, 1, 70, np.nan, 7])
    np.testing.assert_array_equal(corner.gh, [np.nan] * 4 + [40, np.nan])
    assert corner.t.sel(isobaricInhPa=0.7) == 70
    assert make_tree([dataset("t", 40.0, pascal)]).isobaricInhPa == 0.4


def test_another_variable_with_the_same_name_is_not_a_continuation():
    """The mean of some hours is not the value of a moment."""
    parts = [
        dataset("t", [1000.0, 850.0]),
        dataset("t", [500.0, 250.0], step_type="avg"),
    ]
    assert list(make_tree(parts).children) == ["isobaricInhPa", "isobaricInhPa_avg"]


def test_single_pressure_levels_stay_apart():
    """If no variable has several, nothing is gained with a dimension."""
    tree = make_tree([dataset("t", 500.0), dataset("gh", 850.0)])
    assert list(tree.children) == ["isobaricInhPa_500", "isobaricInhPa_850"]


@pytest.mark.parametrize(
    "other",
    [
        dataset("u", [850.0, 700.0], step=np.timedelta64(3, "h")),
        dataset("u", [850.0, 700.0], latitude=(("y", "x"), np.zeros((4, 5)))),
        dataset("u", [850.0, 700.0], number=1),
        dataset("t", [850.0, 700.0]),
        dataset("u", [850.0, 700.0]).assign_attrs(GRIB_centre="ecmf"),
    ],
    ids=["time", "grid", "member", "variable", "centre"],
)
def test_only_the_levels_may_differ(other):
    """Nothing may be overwritten, or get coordinates that are not its own."""
    first = dataset("t", [1000.0, 850.0])
    tree = make_tree([first, other])
    names = ["isobaricInhPa", "isobaricInhPa_instant"]
    assert list(tree.children) == names
    for name, ds in zip(names, (first, other), strict=True):
        xr.testing.assert_identical(tree[name].to_dataset(), ds)


# ── Heights ────────────────────────────────────────────────────────────────


def test_no_branch_is_lost():
    """The second dataset with several heights once replaced that of 2 m."""
    kind = "heightAboveGround"
    parts = [
        dataset("t2m", 2.0, kind),
        dataset("refd", [1000.0, 4000.0], kind),
        dataset("LTNGSD", [1.0, 2.0], kind),
        dataset("u10", 10.0, kind),
    ]
    for order in itertools.permutations(parts):
        tree = make_tree(order)
        assert {name: set(ds.data_vars) for name, ds in tree.children.items()} == {
            "heightAboveGround_2": {"t2m"},
            "heightAboveGround": {"refd", "LTNGSD"},
            "heightAboveGround_10": {"u10"},
        }
        assert tree["heightAboveGround_2/t2m"].dims == ("y", "x")
    levels = tree["heightAboveGround"].heightAboveGround.values.tolist()
    assert levels == [1, 2, 1000, 4000]


def test_names_say_what_is_different():
    """A number would look like a level."""
    parts = [
        dataset("sdwe", 0.0, "surface", step_type)
        for step_type in ("instant", "accum", "max", "max", "")
    ]
    assert list(make_tree(parts).children) == [
        "surface_0",
        "surface_0_accum",
        "surface_0_max",
        "surface_0_max_2",
        "surface_0_other",
    ]


# ── Reading ────────────────────────────────────────────────────────────────


def test_every_way_to_index():
    """The gaps are filled when a part is read, which must give the same as before."""
    steps = np.arange(3) * np.timedelta64(1, "h")
    several = dataset("t", [1000.0, 850.0, 500.0]).drop_vars("step")
    several = several.expand_dims(step=steps).copy(deep=True)
    several["t"] = several.t + xr.DataArray([0, 0.001, 0.002], dims="step")
    levels = [1000.0, 925.0, 850.0, 700.0, 500.0]
    longest = dataset("u", levels).drop_vars("step").expand_dims(step=steps)
    single = dataset("wz", 700.0).drop_vars("step").expand_dims(step=steps)

    def joined():
        return make_tree([several, longest, single])

    full = {
        "t": several.t.reindex(isobaricInhPa=levels).values,
        "wz": single.wz.expand_dims(isobaricInhPa=[700.0], axis=1)
        .reindex(isobaricInhPa=levels)
        .values,
    }
    keys = [
        [0, slice(None), slice(None, None, 2), [2, 0]],
        [1, 2, 3, slice(None), slice(None, None, -1), [4, 0, 2], []],
        [0, slice(1, 3), [3, 1]],
        [2, slice(None), [4, 0]],
    ]
    for name, values in full.items():
        np.testing.assert_array_equal(joined()[name].values, values)
        for key in itertools.product(*keys):
            result = joined()[name].isel(
                dict(zip(("step", "isobaricInhPa", "y", "x"), key, strict=True))
            )
            expected = values
            for axis in reversed(range(4)):
                expected = expected[(slice(None),) * axis + (key[axis],)]
            np.testing.assert_array_equal(result.values, expected, err_msg=str(key))


def test_nothing_is_read_before_it_is_needed():
    """A whole file can have many gigabytes."""
    reads = []

    class Watched(xr.backends.BackendArray):
        shape, dtype = (2, 4, 5), np.dtype("float32")

        def __getitem__(self, key):
            return xr.core.indexing.explicit_indexing_adapter(
                key, self.shape, xr.core.indexing.IndexingSupport.BASIC, self.read
            )

        def read(self, key):
            reads.append(key)
            return np.ones(self.shape, self.dtype)[key]

    t = dataset("t", [1000.0, 850.0])
    lazy = xr.core.indexing.LazilyIndexedArray(Watched())
    t["t"] = xr.Variable(t.t.dims, lazy)
    ds = make_tree([t, dataset("u", [1000.0, 850.0, 500.0])])
    assert "t " in repr(ds)
    corner = ds.t.isel(y=0, x=0)
    assert np.isnan(corner.sel(isobaricInhPa=500))
    assert reads == []
    assert corner.sel(isobaricInhPa=850) == 1
    assert len(reads) == 1
    assert np.isnan(ds.t.values).sum() == 20
    assert ds.t.dtype == "float32"
    assert float(ds.t.sum()) == 40
    assert len(reads) == 2, "It must stay in memory after it was read."
