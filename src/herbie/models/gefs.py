## Added by Brian Blaylock
## March 11, 2022

"""A Herbie template for the GEFS (2017-Present) and GEFS Re-forecast (2000-2019) GRIB2 products."""

from datetime import datetime


class gefs:
    """Global Ensemble Forecast System (GEFS).

    Notes
    -----
    The NODD program provides GEFS data on all major cloud partners
    - aws: Archive begins 2017-01-01
    - google: Archive begins 2021-01-01
    - azure: Last 30 days?
    """

    def template(self):
        self.DESCRIPTION = "Global Ensemble Forecast System (GEFS)"
        self.DETAILS = {
            "Amazon Open Data": "https://registry.opendata.aws/noaa-gefs/",
            "NOMADS": "https://www.nco.ncep.noaa.gov/pmb/products/gens/",
        }

        self.PRODUCTS = {
            "atmos.5": "Half degree atmos PRIMARY fields (pgrb2ap5); ~83 most common variables.",
            "atmos.5b": "Half degree atmos SECONDARY fields (pgrb2bp5); ~500 least common variables",
            "atmos.25": "Quarter degree atmos PRIMARY fields (pgrb2sp25); ~35 most common variables",
            "wave": "Global wave products.",
            "chem.5": "Chemistry fields on 0.5 degree grid",
            "chem.25": "Chemistry fields on 0.25 degree grid",
        }

        if self.product is None:
            # Just select the first PRODUCT as default
            self.product = list(self.PRODUCTS)[0]

        if self.product == "wave":
            if self.member == "spr":
                self.member = "spread"
            elif self.member == "avg":
                self.member = "mean"
        elif self.product.startswith("atmos"):
            if self.member == "spread":
                self.member = "spr"
            elif self.member == "mean":
                self.member = "avg"

        if self.member == 0:
            self.member = "c00"
        elif isinstance(self.member, int):
            self.member = f"p{self.member:02d}"

        filedir = f"gefs.{self.date:%Y%m%d/%H}"

        if self.date < datetime(2018, 7, 27):
            filepaths = {
                "atmos.5": f"{filedir}/ge{self.member}.t{self.date:%H}z.pgrb2af{self.fxx:03d}",
                "atmos.5b": f"{filedir}/ge{self.member}.t{self.date:%H}z.pgrb2bf{self.fxx:03d}",
            }
        elif self.date < datetime(2020, 9, 23):
            # Update to GEFS system to put data in directories. Change in form for lead time to fxx.
            filepaths = {
                "atmos.5": f"{filedir}/pgrb2a/ge{self.member}.t{self.date:%H}z.pgrb2af{self.fxx:02d}",
                "atmos.5b": f"{filedir}/pgrb2b/ge{self.member}.t{self.date:%H}z.pgrb2bf{self.fxx:02d}",
            }
        else:
            # Update to GEFS system with wave and chem products. Change in form for lead time to fxxx.
            filepaths = {
                "atmos.5": f"{filedir}/atmos/pgrb2ap5/ge{self.member}.t{self.date:%H}z.pgrb2a.0p50.f{self.fxx:03d}",
                "atmos.5b": f"{filedir}/atmos/pgrb2bp5/ge{self.member}.t{self.date:%H}z.pgrb2b.0p50.f{self.fxx:03d}",
                "atmos.25": f"{filedir}/atmos/pgrb2sp25/ge{self.member}.t{self.date:%H}z.pgrb2s.0p25.f{self.fxx:03d}",
                "wave": f"{filedir}/wave/gridded/gefs.wave.t{self.date:%H}z.{self.member}.global.0p25.f{self.fxx:03d}.grib2",
                "chem.5": f"{filedir}/chem/pgrb2ap5/gefs.chem.t{self.date:%H}z.a3d_0p50.f{self.fxx:03d}.grib2",
                "chem.25": f"{filedir}/chem/pgrb2ap25/gefs.chem.t{self.date:%H}z.a2d_0p25.f{self.fxx:03d}.grib2",
            }

        valid_members = {
            "atmos.5": [f"p{i:02d}" for i in range(1, 31)] + ["c00", "spr", "avg"],
            "atmos.5b": [f"p{i:02d}" for i in range(1, 31)] + ["c00"],
            "atmos.25": [f"p{i:02d}" for i in range(1, 31)] + ["c00", "spr", "avg"],
            "wave": [f"p{i:02d}" for i in range(1, 31)]
            + ["c00", "spread", "mean", "prob"],
            "chem.5": None,
            "chem.25": None,
        }

        filepath = filepaths.get(self.product)
        if filepath is None:
            raise ValueError(
                f"product={self.product} not recognized. Must be one of {self.PRODUCTS.keys()}"
            )

        _member = valid_members.get(self.product)
        if _member is not None and self.member not in _member:
            raise ValueError(
                f"For GEFS product {self.product}, member must be one of {_member}"
            )

        self.SOURCES = {
            "aws": f"https://noaa-gefs-pds.s3.amazonaws.com/{filepath}",
            "nomads": f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/gens/prod/{filepath}",
            "google": f"https://storage.googleapis.com/gfs-ensemble-forecast-system/{filepath}",
            "azure": f"https://noaagefs.blob.core.windows.net/gefs/{filepath}",
        }

        self.IDX_SUFFIX = [".idx", ".grb2.idx", ".grib2.idx"]
        self.LOCALFILE = f"{self.get_remoteFileName}"


class gefs_reforecast:
    """Template for GEFS Re-forecast data.

    These grib files are organized different from other model types.
    The files are grouped into variables and clumped by forecast range.
    Thus, instead of a one file having all the variables for that lead time,
    a file has one variable for many lead times. This changes the way
    a user would use Herbie to access GEFS data. A user will need to supply
    the "variable". For getting specific grib messages, you will use the
    "search" argument to key in on the variable of interest. However,
    you will still need to give a value for "fxx" to tell Herbie which
    directory to look for. Yeah, it's a little different paradigm for Herbie,
    but we can work with it.

    Provide arguments for

    - date (2000-2019)
    - member {0,1,2,3,4}, and up to 10 for runs on Wednesday
    - fxx (0-384), and up to 840 for runs on Wednesday
    - variable_level (e.g., tmp_2m, apcp_sfc, ugrd_hgt, etc.)
    """

    def template(self):
        self.DESCRIPTION = "Global Ensemble Forecast System (GEFS)"
        self.DETAILS = {
            "aws": "https://registry.opendata.aws/noaa-gefs-reforecast/",
        }
        self.PRODUCTS = {
            "GEFSv12/reforecast": "reforecasts for 2000-2019",
        }

        # Runs on Wednesday have more members and a longer forecast.
        if self.date.weekday() == 2:
            last_member, later_days = 10, "10-35"
        else:
            last_member, later_days = 4, "10-16"

        # Adjust "member" argument
        # - Member 0 is the control member
        # - The other members are the perturbation members
        if self.member == 0:
            member = f"c{self.member:02d}"
        elif 0 < self.member <= last_member:
            member = f"p{self.member:02d}"
        else:
            raise ValueError(
                f"GEFS 'member' must be 0 to {last_member} for the run on "
                f"{self.date:%A, %Y-%m-%d}. Only runs on Wednesday have members 5 to 10."
            )

        # Adjust "fxx" argument (given in hours)
        # This is used to define the directory to enter rather than the filename.
        days = "1-10" if self.fxx <= 240 else later_days

        filename = f"{self.variable_level}_{self.date:%Y%m%d%H}_{member}.grib2"
        post_root = f"GEFSv12/reforecast/{self.date:%Y/%Y%m%d%H}/{member}/Days:{days}/{filename}"

        self.SOURCES = {
            "aws": f"https://noaa-gefs-retrospective.s3.amazonaws.com/{post_root}",
        }
        self.IDX_SUFFIX = [".grib2.idx"]
        # Both parts of the forecast have the same file name on the server.
        self.LOCALFILE = filename if days == "1-10" else f"days{days}.{filename}"


class gefs_wave_reforecast:
    """Template for NOAA Wave Ensemble Reforecast.

    Provide arguments for

    - date (2000-2019)
    - member {0,1,2,3,4}, and up to 10 for runs on Wednesday
    """

    def template(self):
        self.DESCRIPTION = "NOAA Wave Ensemble Reforecast"
        self.DETAILS = {
            "aws": "https://registry.opendata.aws/noaa-wave-ensemble-reforecast/",
        }
        self.PRODUCTS = {
            "GEFSv12/wave_reforecast": "wave reforecasts for 2000-2019",
        }

        # Runs on Wednesday have more members.
        last_member = 10 if self.date.weekday() == 2 else 4

        # Adjust "member" argument
        # - Member 0 is the control member
        # - The other members are the perturbation members
        if self.member == 0:
            member = f"c{self.member:02d}"
        elif 0 < self.member <= last_member:
            member = f"p{self.member:02d}"
        else:
            raise ValueError(
                f"GEFS 'member' must be 0 to {last_member} for the run on "
                f"{self.date:%A, %Y-%m-%d}. Only runs on Wednesday have members 5 to 10."
            )

        # https://noaa-nws-gefswaves-reforecast-pds.s3.amazonaws.com/GEFSv12/reforecast/2002/20020103/gridded/gefs.wave.20020103.c00.global.0p25.grib2
        post_root = f"GEFSv12/reforecast/{self.date:%Y/%Y%m%d}/gridded/gefs.wave.{self.date:%Y%m%d}.{member}.global.0p25.grib2"

        self.SOURCES = {
            "aws": f"https://noaa-nws-gefswaves-reforecast-pds.s3.amazonaws.com/{post_root}",
        }
        self.IDX_SUFFIX = [".idx"]
        self.LOCALFILE = f"{self.get_remoteFileName}"


class aigefs:
    """AI Global Ensemble Forecast System (AIGEFS).
    """

    def template(self):
        self.DESCRIPTION = "AI Global Ensemble Forecast System (AIGEFS)"
        self.DETAILS = {
            "NOMADS": "https://www.nco.ncep.noaa.gov/pmb/products/aigefs/",
        }

        self.PRODUCTS = {
            "pres": "pressure fields, 0.25 degree resolution",
            "sfc": "surface fields, 0.25 degree resolution",
        }

        if self.product is None:
            # Just select the first PRODUCT as default
            self.product = list(self.PRODUCTS)[0]

        if self.member == 0:
            self.member = "mem000"
        elif self.member == "control":
            self.member = "mem000"
        elif isinstance(self.member, int):
            self.member = f"mem{self.member:03d}"

        filedir = f"aigefs.{self.date:%Y%m%d/%H}"
        if self.member in ["spr", "avg"]:
            filepaths = {
                "sfc": f"{filedir}/ensstat/products/atmos/grib2/aigefs.t{self.date:%H}z.sfc.{self.member}.f{self.fxx:03d}",
                "pres": f"{filedir}/ensstat/products/atmos/grib2/aigefs.t{self.date:%H}z.pres.{self.member}.f{self.fxx:03d}",
            }
        else:
            filepaths = {
                "sfc": f"{filedir}/{self.member}/model/atmos/grib2/aigefs.t{self.date:%H}z.sfc.f{self.fxx:03d}",
                "pres": f"{filedir}/{self.member}/model/atmos/grib2/aigefs.t{self.date:%H}z.pres.f{self.fxx:03d}",
            }

        valid_members = {
            "pres": [f"mem{i:03d}" for i in range(0, 31)] + ["control", "spr", "avg"],
            "sfc": [f"mem{i:03d}" for i in range(0, 31)] + ["control", "spr", "avg"],
        }

        filepath = filepaths.get(self.product)
        if filepath is None:
            raise ValueError(
                f"product={self.product} not recognized. Must be one of {self.PRODUCTS.keys()}"
            )

        _member = valid_members.get(self.product)
        if _member is not None and self.member not in _member:
            raise ValueError(
                f"For AIGEFS product {self.product}, member must be one of {_member}"
            )

        self.SOURCES = {
            "nomads": f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigefs/prod/{filepath}.grib2"
        }

        self.IDX_SUFFIX = [".grib2.idx"]
        self.LOCALFILE = f"{self.get_remoteFileName}"
        if self.member not in ["spr", "avg"]:
            # The files of all members have the same name, in different folders.
            self.LOCALFILE = f"{self.member}.{self.LOCALFILE}"


class hgefs:
    """Hybrid Ensemble Forecast System (HGEFS).
    """

    def template(self):
        self.DESCRIPTION = "Hybrid Global Ensemble Forecast System (HGEFS)"
        self.DETAILS = {
            "NOMADS": "https://www.nco.ncep.noaa.gov/pmb/products/hgefs/",
        }

        self.PRODUCTS = {
            "pres": "pressure fields, 0.25 degree resolution",
            "sfc": "surface fields, 0.25 degree resolution",
        }

        if self.product is None:
            # Just select the first PRODUCT as default
            self.product = list(self.PRODUCTS)[0]

        if self.member == 0:
            self.member = "mem000"
        elif self.member == "control":
            self.member = "mem000"
        elif isinstance(self.member, int):
            self.member = f"mem{self.member:02d}"

        filedir = f"hgefs.{self.date:%Y%m%d/%H}"
        if self.member in ["spr", "avg"]:
            filepaths = {
                "sfc": f"{filedir}/ensstat/products/atmos/grib2/hgefs.t{self.date:%H}z.sfc.{self.member}.f{self.fxx:03d}",
                "pres": f"{filedir}/ensstat/products/atmos/grib2/hgefs.t{self.date:%H}z.pres.{self.member}.f{self.fxx:03d}",
            }
        else:
            filepaths = {
                "sfc": f"{filedir}/{self.member}/model/atmos/grib2/hgefs.t{self.date:%H}z.sfc.f{self.fxx:03d}",
                "pres": f"{filedir}/{self.member}/model/atmos/grib2/hgefs.t{self.date:%H}z.pres.f{self.fxx:03d}",
            }

        valid_members = {
            "pres": ["spr", "avg"],
            "sfc": ["spr", "avg"],
        }

        filepath = filepaths.get(self.product)
        if filepath is None:
            raise ValueError(
                f"product={self.product} not recognized. Must be one of {self.PRODUCTS.keys()}"
            )

        _member = valid_members.get(self.product)
        if _member is not None and self.member not in _member:
            raise ValueError(
                f"For HGEFS product {self.product}, member must be one of {_member}"
            )

        self.SOURCES = {
            "nomads": f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/hgefs/prod/{filepath}.grib2"
        }

        self.IDX_SUFFIX = [".grib2.idx"]
        self.LOCALFILE = f"{self.get_remoteFileName}"


class eagle_ensemble:
    """NOAA Project EAGLE global ensemble (EXPERIMENTAL).

    A 31-member AI ensemble. Forecasts are every 6 hours out to 384 hours,
    for the 00z, 06z, 12z, and 18z cycles.

    The EAGLE_ensemble directory on AWS has two sets of forecasts

    - ``product="pres"`` and ``product="sfc"``: development version of the
      AIGEFS. Archive begins 2025-06-01 and is still updated, one to two
      days behind real time.
    - ``product="pgrb2.0p25"``: EAGLE ensemble version 1.0, based on
      GraphCast and the predecessor of the operational AIGEFS. Archive is
      2025-04-29 to 2025-12-18.

    The deterministic forecast, EAGLE Solo, is ``model="graphcast"``.

    Provide arguments for

    - member {0-30} (0 is the control member; "control" also works)
    """

    def template(self):
        self.DESCRIPTION = "NOAA Project EAGLE Global Ensemble (EXPERIMENTAL)"
        self.DETAILS = {
            "aws document": "https://registry.opendata.aws/noaa-nws-graphcastgfs-pds/",
            "Project EAGLE": "https://www.epic.noaa.gov/ai/eagle-overview/",
        }

        self.PRODUCTS = {
            "pres": "AIGEFS development version; pressure fields, 0.25 degree resolution",
            "sfc": "AIGEFS development version; surface fields, 0.25 degree resolution",
            "pgrb2.0p25": "EAGLE ensemble v1.0; surface and pressure fields, 0.25 degree resolution",
        }

        if self.product is None:
            # Just select the first PRODUCT as default
            self.product = list(self.PRODUCTS)[0]

        member = getattr(self, "member", None)
        if member == "control":
            member = 0
        if member not in range(31):
            raise ValueError(
                "For the EAGLE ensemble, member must be 'control' or an integer from 0 to 30."
            )

        filedir = f"{self.date:%Y%m%d/%H}"
        if self.product == "pgrb2.0p25":
            # Member 0 is initialized with the GEFS control member (c00) and
            # members 1-30 with the GEFS perturbation members (p01-p30).
            ic = "c00" if member == 0 else f"p{member:02d}"
            filename = f"pmlgefs{ic}.t{self.date:%H}z.pgrb2.0p25.f{self.fxx:03d}"
            filepath = (
                f"pmlgefs.{filedir}/forecasts_13_levels_{ic}_model_{member}/{filename}"
            )
            self.LOCALFILE = filename
            self.IDX_SUFFIX = [".idx"]
        else:
            filename = f"aigefs.t{self.date:%H}z.{self.product}.f{self.fxx:03d}.grib2"
            filepath = f"aigefs.{filedir}/mem{member:03d}/model/atmos/grib2/{filename}"
            # The remote file name is the same for every member.
            self.LOCALFILE = f"mem{member:03d}.{filename}"
            self.IDX_SUFFIX = [".grib2.idx"]

        self.SOURCES = {
            "aws": f"https://noaa-nws-graphcastgfs-pds.s3.amazonaws.com/EAGLE_ensemble/{filepath}",
        }
