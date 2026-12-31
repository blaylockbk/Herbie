## Added by Brian Blaylock
## July 28, 2021


class navgem_nomads:
    """NAVGEM data from NOMADS (last two days)."""

    def template(self):
        self.DESCRIPTION = "Navy Global Environment Model (NAVGEM) from NOMADS."
        self.DETAILS = {
            "NRL description": "https://www.nrlmry.navy.mil/metoc/nogaps/navgem.html",
            "NOMADS": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/fnmoc/prod/",
        }
        self.PRODUCTS = {
            "none": "",
        }
        self.SOURCES = {
            "nomads": f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/fnmoc/prod/navgem.{self.date:%Y%m%d}/navgem_{self.date:%Y%m%d%H}f{self.fxx:03d}.grib2",
        }
        self.LOCALFILE = f"{self.get_remoteFileName}"


class nogaps_ncei:
    """Historical NOGAPS data from NCEI."""

    def template(self):
        self.DESCRIPTION = (
            "Navy Operational Global Atmospheric Prediction System (1997-2008; GRIB1)"
        )
        self.DETAILS = {
            "NCEI description": "https://www.ncei.noaa.gov/products/weather-climate-models/navy-operational-global-atmospheric-prediction?msclkid=ee48a0e7cdb911eca49b9d0ed06548f8",
        }
        self.PRODUCTS = {
            "058_240": "?",
            "058_056": "?",
            "008_240": "?",
            "028_240": "?",
            "041_240": "?",
            "078_240": "?",
            "110_240": "?",
        }
        self.SOURCES = {
            "ncei": f"https://www.ncei.noaa.gov/data/navy-operational-atmostpheric-prediction-system/access/{self.date:%Y%m}/{self.date:%Y%m%d}/nogaps-{self.product}_{self.date:%Y%m%d_%H%M}_000.grb",
        }
        self.LOCALFILE = f"{self.get_remoteFileName}"
        self.IDX_SUFFIX = [".inv"]
