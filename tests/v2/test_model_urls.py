"""Model templates build the file names found on the servers in Dec 2026."""

from __future__ import annotations

import re

import pytest

from herbie.v2 import (
    AIFS,
    AIGEFS,
    CFS,
    CMCE,
    FENS,
    GALWEM,
    GDPS,
    GEFS,
    GEFS_BC,
    GFS,
    HAFSA,
    HAFSB,
    HGEFS,
    HIRESW,
    HRDPS,
    IFS,
    NAEFS,
    NAM,
    NAVGEM,
    NBM,
    RDPS,
    RRFS,
    RTMA,
    RTMA_RU,
    URMA,
    CORe,
    FourCastNetGFS,
    GDASWave,
    GEFSReforecast,
    GEFSWaveReforecast,
    GFSWave,
    GraphCastGFS,
    RAPHistorical,
)

RUN = "2026-12-22 12:00"


def test_gefs_products_that_do_not_exist_yet_are_refused():
    """Never return a different product from the one requested."""
    with pytest.raises(ValueError, match="wave"):
        GEFS("2018-01-01", product="wave")


def test_gefs_half_degree_chemistry():
    """``chem.5`` is the 0.5 degree file, not the 0.25 degree one."""
    url = GEFS(RUN, step=6, product="chem.5").SOURCES["aws"].url
    assert url.endswith("/chem/pgrb2ap5/gefs.chem.t12z.a3d_0p50.f006.grib2")


@pytest.mark.parametrize("member", ["pf", "cf"])
def test_aifs_ensemble(member):
    """The AIFS ensemble and its control run are under ``aifs-ens``."""
    url = AIFS(RUN, step=6, product="enfo", member=member).SOURCES["google"].url
    assert url.endswith(f"/aifs-ens/0p25/enfo/20261222120000-6h-enfo-{member}.grib2")
    assert AIFS(RUN, product="enfo").params["member"] == "pf"
    with pytest.raises(ValueError, match="enfo"):
        AIFS(RUN, member=member)


@pytest.mark.parametrize(
    ("member", "path"),
    [
        (0, "mem000/model/atmos/grib2/aigefs.t12z.sfc.f006.grib2"),
        (30, "mem030/model/atmos/grib2/aigefs.t12z.sfc.f006.grib2"),
        ("mean", "ensstat/products/atmos/grib2/aigefs.t12z.sfc.avg.f006.grib2"),
    ],
)
def test_aigefs_members_and_statistics(member, path):
    """Members and ensemble statistics are in different folders."""
    url = AIGEFS(RUN, step=6, member=member).SOURCES["nomads"].url
    assert url.endswith(f"aigefs.20261222/12/{path}")


@pytest.mark.parametrize(
    ("date", "options", "name"),
    [
        (RUN, {"domain": "hawaii"}, "hiurma.t12z.2dvaranl_ndfd.grb2"),
        (RUN, {"product": "pcp_06h"}, "urma2p5.2026122212.pcp_06h.wexp.grb2"),
        (
            RUN,
            {"product": "pcp_01h", "pcp_type": "mask"},
            "urma2p5.2026122212.pcp_01h.mask.grb2",
        ),
        ("2026-12-22 08:00", {"product": "minRH"}, "urma2p5.t08z.minRH_ndfd.grb2_wexp"),
        ("2026-12-22 20:00", {"product": "maxRH"}, "urma2p5.t20z.maxRH_ndfd.grb2_wexp"),
        (
            "2026-12-22 08:00",
            {"product": "minRH", "domain": "alaska"},
            "akurma.t08z.minRH_ndfd_3p0.grb2",
        ),
        (
            RUN,
            {"product": "pcp_06h", "domain": "alaska"},
            "akurma.20261222/pcpurma_ak.2026122212.06h.grb2",
        ),
        (
            RUN,
            {"product": "pcp_01h", "domain": "puertorico"},
            "prurma.20261222/pcpurma_pr.2026122212.01h.grb2",
        ),
    ],
)
def test_urma_names(date, options, name):
    """URMA names differ by product and domain."""
    assert URMA(date, **options).SOURCES["aws"].url.endswith("/" + name)


@pytest.mark.parametrize(
    ("date", "grid", "grib", "index"),
    [
        ("2026-12-02 04:00", "130", "rap-130-13km/{}/rap_130_{}.grb2", ".grb2.inv"),
        ("2020-01-01 00:00", "252", "historical/{}/rap_252_{}.grb2", ".inv"),
        ("2012-03-15 00:00", "252", "historical/{}/ruc2anl_252_{}.grb2", ".inv"),
        ("2010-01-01 00:00", "252", "historical/{}/ruc2anl_252_{}.grb", ".inv"),
        ("2010-01-01 00:00", "130", "historical/{}/ruc2anl_130_{}.grb2", ".inv"),
    ],
)
def test_rap_archive_layouts(date, grid, grib, index):
    """NCEI names its files and indexes differently in each period."""
    model = RAPHistorical(date, grid=grid)
    day = f"{model.date:%Y%m%d}"
    path = grib.format(f"analysis/{day[:6]}/{day}", f"{day}_{model.date:%H%M}_000")
    source = model.SOURCES["ncei"]
    assert source.url.endswith("/oa/prod-model/rapid-refresh/access/" + path)
    assert source.index_urls == [source.url.rpartition(".")[0] + index]


def test_different_grids_never_share_a_local_file():
    """A cached 20 km file must not be returned for a 13 km request."""
    paths = {RAPHistorical("2010-01-01", grid=g).local_path for g in ("130", "252")}
    assert len(paths) == 2


def test_urma_products_that_do_not_exist():
    """Impossible combinations are refused with the reason."""
    with pytest.raises(ValueError, match="conus"):
        URMA(RUN, product="pcp_01h", domain="alaska")


@pytest.mark.parametrize(
    ("product", "name"),
    [
        ("global.0p16", "gfswave.t12z.global.0p16.f006.grib2"),
        ("global.0p25", "gfswave.t12z.global.0p25.f006.grib2"),
        ("arctic.9km", "gfswave.t12z.arctic.9km.f006.grib2"),
    ],
)
def test_gfs_wave_names(product, name):
    """GFS-Wave names have no extra suffix."""
    assert GFSWave(RUN, step=6, product=product).SOURCES["aws"].url.endswith(name)


def test_hgefs_index_name():
    """The index is the GRIB name plus ``.idx``, with one ``.grib2``."""
    source = next(iter(HGEFS(RUN, step=6).SOURCES.values()))
    assert all(".grib2.grib2" not in url for url in source.index_urls)


@pytest.mark.parametrize(
    ("model", "name"),
    [
        (
            GFS(RUN, step=6, product="goes"),
            "/12/atmos/gfs.t12z.goessimpgrb2.0p25.f006",
        ),
        (
            RTMA(RUN, product="rqi"),
            "/rtma2p5.20261222/rqirtma.2026122212.grb2",
        ),
        (
            NBM(RUN, step=6, product="global"),
            "/core/blend.t12z.core.f006.global.grib2",
        ),
        (
            NAM("2026-10-15", step=6, product="awak3d"),
            "/nam.20261015/nam.t00z.awak3d06.tm00.grib2",
        ),
        (
            HIRESW(RUN, step=6, product="fv3_5km"),
            "/hiresw.20261222/hiresw.t12z.fv3_5km.f06.guam.grib2",
        ),
        (
            RRFS(RUN, step=6, product="2dfld_awipsubset"),
            "/rrfs.t12z.2dfld_awipsubset.3km.f006.na.grib2",
        ),
        (
            HAFSA("2026-09-15", step=6, storm="14e"),
            "/hfsa/20260915/00/14e.2026091500.hfsa.storm.atm.f006.grb2",
        ),
        (
            HAFSA("2026-09-15", step=6, storm="14e", product="ww3"),
            "/hfsa/20260915/00/14e.2026091500.hfsa.ww3.grb2",
        ),
        (
            IFS(RUN, product="enfo-ep", level_type="pl"),
            "/ifs/0p1/enfo/20261222120000-240h-enfo-ep-pl.grib2",
        ),
        (
            IFS(RUN, step=360, product="waef-ep", resolution="0p25"),
            "/ifs/0p25/waef/20261222120000-360h-waef-ep.grib2",
        ),
        (
            IFS("2026-05-01 06:00", step=6, product="scda"),
            "/ifs/0p25/scda/20260501060000-6h-scda-fc.grib2",
        ),
        (
            IFS(RUN, step=6, product="scwv"),
            "/ifs/0p1/wave/20261222120000-6h-wave-fc-sfc.grib2",
        ),
        (
            AIFS(RUN, step=6, product="wave"),
            "/aifs-single/0p25/wave/20261222120000-6h-wave-fc.grib2",
        ),
        (
            AIFS(RUN, step=6, product="waef", member="cf"),
            "/aifs-ens/0p25/waef/20261222120000-6h-waef-cf.grib2",
        ),
        (
            AIFS(RUN, product="enfo-ep"),
            "/aifs-ens/0p25/enfo/20261222120000-240h-enfo-ep.grib2",
        ),
        (
            GDASWave(RUN, step=6, product="arctic"),
            "/gdas.20261222/12/wave/gridded/gdaswave.t12z.arctic.9km.f006.grib2",
        ),
        (
            GEFSReforecast("2017-08-23", variable="apcp_sfc", days="10-35", member=10),
            "/reforecast/2017/2017082300/p10/Days:10-35/apcp_sfc_2017082300_p10.grib2",
        ),
        (
            GraphCastGFS("2024-06-15"),
            "/00/forecasts_13_levels/graphcastgfs.t00z.pgrb2.0p25.f006",
        ),
        (
            FourCastNetGFS("2026-02-01"),
            "/fcngfs.20260201/00/fcngfs.t00z.pgrb2.0p25.f000",
        ),
        (
            NAEFS(RUN, member="10pt"),
            "/naefs.20261222/12/pgrb2ap5_bc/naefs_ge10pt.t12z.pgrb2a.0p50_bcf003",
        ),
        (
            NAEFS(RUN, member="mean", grid="conus"),
            "/12/ndgd_gb2/naefs.t12z.geavg.f003.conus_ext_2p5.grib2",
        ),
        (
            NAEFS(RUN, product="efi"),
            "/pgrb2ap5_an/naefs_geefi.t12z.pgrb2a.0p50_bcf003",
        ),
        (
            GEFS_BC(RUN, step=6, member=7),
            "/gefs.20261222/12/pgrb2ap5_bc/gep07.t12z.pgrb2a.0p50_bcf006",
        ),
        (
            GEFS_BC(RUN, product="pqpf_24h", grid="conus"),
            "/ndgd_prcp_gb2/gepqpf.t12z.ndgd2p5_conus.24hf024.gb2",
        ),
        (
            GEFS_BC(RUN, product="qpf_06h"),
            "/prcp_bc_gb2/geprcp.t12z.pgrb2a.0p50.bc_06hf006",
        ),
        (
            CMCE(RUN, step=6),
            "/cmce.20261222/12/pgrb2ap5/cmc_gec00.t12z.pgrb2a.0p50.f006",
        ),
        (
            CMCE(RUN, step=6, product="bc", member=3),
            "/2026122212_CMC_naefsbc_hr_latlon0p5x0p5_P006_003.grib2",
        ),
        (
            FENS(RUN, step=6, member=3),
            "/pgrb2ap5/ENSEMBLE.halfDegree.MET.fcst_et003.006.2026122212",
        ),
        (
            FENS(RUN, step=6, grid="1p00"),
            "/pgrb2a/ENSEMBLE.MET.fcst_et000.006.2026122212",
        ),
        (GALWEM(RUN, step=6), "/557ww.20261222/GLOBAL.grib2.2026122212.0006"),
        (
            CORe("2026-12-22 03:00"),
            "/core.20261222/00/post/nceppost/core.t03z.pgb.ensmean.anl.grib2",
        ),
        (
            CORe("2026-12-22", product="flx", member=12),
            "/core.20261221/18/post/flx/core.t00z.flx.mem012.grib2",
        ),
        (
            CORe("2026-12-22 06:00", product="spgb", member="stats"),
            "/core.20261222/00/post/spost_stats/core.t06z.spgb.ensstats.grib2",
        ),
        (
            RTMA(RUN, domain="puertorico"),
            "/prrtma.20261222/prrtma.t12z.2dvaranl_ndfd.grb2",
        ),
        (
            RTMA(RUN, domain="alaska"),
            "/akrtma.20261222/akrtma.t12z.2dvaranl_ndfd_3p0.grb2",
        ),
        (
            RTMA_RU("2026-12-22 12:15"),
            "/rtma2p5_ru.20261222/rtma2p5_ru.t1215z.2dvaranl_ndfd.grb2",
        ),
        (GDPS(RUN, step=6), "/20261222/WXO-DD/model_gdps/15km/12/006/"),
        (RDPS(RUN, step=6), "/20261222/WXO-DD/model_rdps/10km/12/006/"),
        (HRDPS(RUN, step=6), "/WXO-DD/model_hrdps/continental/2.5km/12/006/"),
    ],
    ids=lambda value: getattr(value, "MODEL_NAME", ""),
)
def test_names_seen_on_the_servers(model, name):
    """One example of each layout, copied from a listing."""
    assert next(iter(model.SOURCES.values())).url.endswith(name)


@pytest.mark.parametrize(
    ("model", "file", "variable", "level"),
    [
        (HRDPS, "HRDPS_TMP_ISBL_0500_RLatLon0.0225", "TMP", "ISBL_0500"),
        (HRDPS, "HRDPS_APCP-Accum12h_Sfc_RLatLon0.0225", "APCP-Accum12h", "Sfc"),
        (RDPS, "RDPS_Precip-Accum6h_Sfc_RLatLon0.09", "Precip-Accum6h", "Sfc"),
        (GDPS, "GDPS_AirTemp-Max_AGL-2m_LatLon0.15", "AirTemp-Max", "AGL-2m"),
        (GDPS, "GDPS_Pressure_PVU-1.5_LatLon0.15", "Pressure", "PVU-1.5"),
    ],
)
def test_canadian_file_names_are_taken_apart(model, file, variable, level):
    """The variable and the level are read from the name of the file."""
    source = model(RUN, step=6).SOURCES["msc"]
    name = f"20261222T12Z_MSC_{file}_PT006H.grib2"
    found = re.fullmatch(source.file_pattern, name)
    assert (found["variable"], found["level"]) == (variable, level)
    assert source.parse_metadata(name)["resolution"] in file


def test_storms_can_be_given_by_their_atcf_id():
    """``al052023`` is the storm that the files call ``05l``."""
    for given, name in (("al052023", "05l"), ("EP142026", "14e"), ("14E", "14e")):
        url = HAFSB("2026-09-15", storm=given).SOURCES["aws"].url
        assert f"/00/{name}.2026091500." in url


def test_rrfs_ensemble_products():
    """A member and the products that only members have imply each other."""
    first = RRFS(RUN, product="2dfldnomads")
    assert first.params["member"] == 1
    third = RRFS(RUN, member=3)
    assert third.params["product"] == "prslevnomads"
    assert "/m003/rrfs.t12z.m003.prslevnomads.3km." in third.SOURCES["aws"].url
    for options in ({"product": "subh"}, {"domain": "na"}):
        with pytest.raises(ValueError, match="RRFS ensemble has no"):
            RRFS(RUN, member=1, **options)


def test_the_first_step_is_used_if_none_is_given():
    """Not every file starts at step 0."""
    assert RRFS(RUN, product="subh").step == 1
    assert NBM(RUN, product="global").step == 6
    assert AIFS(RUN, product="waef-ep").step == 240
    assert GFS(RUN).step == 0


def test_cfs_ocean_files():
    """The finer ocean data only exist as monthly means."""
    with pytest.raises(ValueError, match="ocnf"):
        CFS(RUN, kind="ocnh")
    url = CFS(RUN, kind="ocnh", product="monthly_means").SOURCES["aws"].url
    assert url.endswith("monthly_grib_01/ocnh.01.2026122212.202612.avrg.grib.grb2")


def test_files_without_an_index_say_what_to_do(tmp_path):
    """The notebook view does not promise an index that is not there."""
    model = NAVGEM(RUN, save_dir=tmp_path)
    assert "No index is published" in model._repr_html_()
    assert "H.contents()" in model._repr_html_()


def test_reforecast_files_can_be_saved_and_indexed(tmp_path):
    """Windows allows no colon in a name, and the wave index replaces ``.grib2``."""
    model = GEFSReforecast("2017-08-22", save_dir=tmp_path)
    assert "Days:1-10" in model.SOURCES["aws"].url
    assert ":" not in str(model.local_path.relative_to(tmp_path))
    source = GEFSWaveReforecast("2010-01-05 03:00").SOURCES["aws"]
    assert source.index_urls == [source.url.replace(".grib2", ".idx")]


@pytest.mark.parametrize(
    ("model", "options", "reason"),
    [
        (NAEFS, {"product": "an", "grid": "conus"}, "regional grids"),
        (GEFS_BC, {"grid": "alaska"}, "only has statistics"),
        (GEFS_BC, {"product": "an", "member": "spr"}, "no member='spr'"),
        (GEFS_BC, {"product": "qpf_06h", "grid": "alaska"}, "no grid='alaska'"),
        (CMCE, {"product": "bc", "member": "avg"}, "only 0–20"),
        (CORe, {"member": 4}, "product='spgb'"),
        (RTMA, {"product": "pcp", "domain": "guam"}, "only for domain='conus'"),
    ],
)
def test_combinations_that_do_not_exist(model, options, reason):
    """They are refused at once, with what does exist."""
    with pytest.raises(ValueError, match=reason):
        model(RUN, **options)


def test_reforecasts_go_further_on_wednesdays():
    """A missing file is explained by the day of the week."""
    tuesday = GEFSReforecast("2017-08-22", days="10-35", member=7)
    assert len(tuesday._reasons()) == 2
    assert not GEFSReforecast("2017-08-23", days="10-35", member=7)._reasons()
