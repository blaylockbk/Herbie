Migration Guide
===============

Most code needs two changes: each model has its own class, and ``fxx`` is now
``step``. Searches stay the same.

You do not have to change everything at once. ``from herbie import Herbie`` still
gives you v1, and both versions can be used in one program.

An AI assistant can do most of the work, if you :doc:`give it the right file
<ai-assistants>`.

First, install v2:

.. code-block:: bash

   pip install "herbie-data[v2,cfgrib]"

At a Glance
-----------

.. list-table::
   :header-rows: 1
   :widths: 26 37 37

   * - What
     - v1
     - v2
   * - Model
     - ``Herbie(date, model="hrrr")``
     - ``HRRR(date)``
   * - Lead time
     - ``fxx=6``
     - ``step=6``
   * - Newest run
     - ``HerbieLatest(model="hrrr")``
     - ``HRRR.latest()``
   * - Wait for a run
     - ``HerbieWait(date, model="hrrr")``
     - ``HRRR(date).wait()``
   * - Does the file exist?
     - Looked up when the object is made
     - Looked up when you ask for data, or with ``H.resolve()``
   * - Inventory
     - pandas ``DataFrame``, column ``search_this``
     - Polars ``DataFrame``, a column for each part
   * - Fields that do not fit in one dataset
     - A list of datasets
     - One ``xarray.DataTree``
   * - Many files
     - ``FastHerbie(dates, model="hrrr", fxx=...)``
     - ``HRRR(dates, step=[...])``
   * - Save folder
     - ``~/data``
     - ``~/herbie-data``
   * - Settings
     - ``~/.config/herbie/config.toml``
     - ``~/.config/herbie/herbie.toml``, and :doc:`others <configuration>`
   * - Notebook view
     - Text
     - Status, contents, options and code to copy

Step by Step
------------

Create an object
~~~~~~~~~~~~~~~~

.. grid:: 1 1 2 2

   .. grid-item-card:: v1

      .. code-block:: python

         from herbie import Herbie

         H = Herbie(
             "2025-01-01",
             model="hrrr",
             product="prs",
             fxx=12,
         )

   .. grid-item-card:: v2

      .. code-block:: python

         from herbie.v2 import HRRR

         H = HRRR(
             "2025-01-01",
             product="prs",
             step=12,
         )

``from herbie.v2 import Herbie`` gives you all models in one place. Write
``Herbie.HRRR(...)``, not ``Herbie(..., model="hrrr")``.

Most classes have the name of the v1 model in capitals, such as ``GEFS`` and
``RRFS``. These are different:

.. list-table::
   :header-rows: 1

   * - v1
     - v2
   * - ``model="gfs_wave"``
     - ``GFSWave``
   * - ``model="rtma_hi"``, ``"urma_ak"``, ...
     - ``RTMA`` or ``URMA`` with ``domain="hawaii"``, ``"alaska"``, ...
   * - ``model="graphcast"``
     - ``GraphCastGFS``
   * - ``model="eagle_ensemble"``
     - ``AIGEFS``, which has the same files for the products ``pres`` and ``sfc``
   * - ``model="navgem_nomads"``
     - ``NAVGEM``
   * - ``model="navgem_godae"`` (removed from v1)
     - ``NAVGEM_GODAE``, without ``product``, ``level`` and ``variable``: choose
       the fields with a search, such as ``H.xarray(":TMP:500 mb:")``
   * - ``model="ecmwf"`` or ``"ifs"``
     - ``IFS``
   * - ``model="rap_ncei"`` or ``"rap_historical"``
     - ``RAPHistorical`` with ``grid="130"`` (13 km) or ``"252"`` (20 km, the
       default)

:doc:`Supported models <supported-models>` has all names.

Some options changed too:

.. list-table::
   :header-rows: 1

   * - v1
     - v2
   * - ``ifs``: ``levtype="pl"``
     - ``level_type="pl"``
   * - ``aifs``: ``product="enfo"``, ``get_control=True``
     - ``product="enfo"``, ``member="cf"``
   * - ``gfs``: ``product="goesimpgrb2.0p25"``
     - ``product="goessimpgrb2.0p25"``, as in the file name
   * - ``urma``: ``product="pcp_01"``
     - ``product="pcp_01h"``
   * - ``gefs_reforecast``: ``variable_level="tmp_2m"``
     - ``variable="tmp_2m"``, and ``days="10-16"`` for later lead times
   * - ``hrdps``: ``variable="TMP"``, ``level="AGL-2m"``
     - A search with the same names: ``H.xarray(":TMP:AGL-2m:")``
   * - ``gdps``, ``rdps``: ``variable="AirTemp"``, ``level="AGL-2m"``
     - ``H.xarray(":AirTemp:AGL-2m:")``
   * - ``graphcast``, ``navgem_nomads``, ``gdps``, ``rdps``, ``gefs_reforecast``,
       ``gefs_wave_reforecast``: ``product=...``
     - No ``product``, as there is only one

These products are not in v2: ``mmsf`` of the IFS, ``experimental`` of the AIFS,
``north`` of the HRDPS, and ``pgrb2.0p25`` of the EAGLE ensemble.

Find fields
~~~~~~~~~~~

Search strings are the same regular expressions as in v1:

.. code-block:: python

   H.inventory(":TMP:2 m above ground")

The result is a Polars DataFrame. If your code uses the columns of the inventory,
these are the new ones:

.. list-table::
   :header-rows: 1

   * - v1
     - v2
   * - ``inv.search_this``
     - ``variable``, ``level`` and ``forecast_time``
   * - ``inv.query("variable == 'TMP'")``
     - ``inv.filter(pl.col("variable") == "TMP")``
   * - ``inv.iloc[0].level``
     - ``inv["level"][0]``
   * - ``inv.start_byte.sum()``
     - ``inv["start_byte"].sum()``

``inv.to_pandas()`` gives you a pandas DataFrame if you prefer that.

New in v2: a search can also be a Polars expression, or a list of both kinds, and
names of NOAA and ECMWF are translated. See :doc:`Finding fields <search>`.

Download
~~~~~~~~

``H.download()`` works as before. Files are in other places, though: the folders
under ``~/herbie-data`` are the same as on the server. Files that v1 downloaded
stay where they are, but v2 does not find them.

``H.download()`` always returns the path of the file.

Open with xarray
~~~~~~~~~~~~~~~~

.. grid:: 1 1 2 2

   .. grid-item-card:: v1

      .. code-block:: python

         ds_list = H.xarray(":TMP:2 m|:UGRD:10 m")
         wind = ds_list[1]

   .. grid-item-card:: v2

      .. code-block:: python

         tree = H.xarray(":TMP:2 m|:UGRD:10 m")
         wind = tree["heightAboveGround_10"].to_dataset()

If everything fits in one dataset, you get a ``Dataset`` in both versions. See
:doc:`Opening data with xarray <example_datatree>`.

The accessor ``ds.herbie`` works for datasets of both versions.

Check if a file exists
~~~~~~~~~~~~~~~~~~~~~~

.. grid:: 1 1 2 2

   .. grid-item-card:: v1

      .. code-block:: python

         H = Herbie("2025-01-01", model="hrrr")
         if H.grib:
             H.download()

   .. grid-item-card:: v2

      .. code-block:: python

         H = HRRR("2025-01-01")
         if H:
             H.download()

In v2, ``H.grib`` and ``H.idx`` are ``None`` until Herbie has looked for the file,
so test the object itself. See :doc:`Where is my file? <example_status>`

Many files
~~~~~~~~~~

.. grid:: 1 1 2 2

   .. grid-item-card:: v1

      .. code-block:: python

         from herbie import FastHerbie

         FH = FastHerbie(
             ["2025-01-01", "2025-01-02"],
             model="hrrr",
             fxx=[0, 6],
         )
         files = FH.download(":TMP:2 m")

   .. grid-item-card:: v2

      .. code-block:: python

         from herbie.v2 import HRRR

         H = HRRR(
             ["2025-01-01", "2025-01-02"],
             step=[0, 6],
         )
         files = H.download(":TMP:2 m")

There is no ``FastHerbie`` in v2: a model class takes one value or several. Both
versions make one file for each run and lead time. ``write_grib()`` joins them into
one:

.. code-block:: python

   file = H.write_grib("temperature.grib2", ":TMP:2 m")

   # temperature__step-0.grib2 and temperature__step-6.grib2
   files = H.write_grib("temperature.grib2", ":TMP:2 m", partition_by="step")

v2 also takes several products at once, which v1 could not do. Products often have
fields in common, and ``unique_fields=True`` gives you each of them only once:

.. code-block:: python

   H = HRRR("2025-01-01", product=["sfc", "prs"])
   H.inventory(":TMP:", unique_fields=True)  # the column "product" tells which file
   H.write_grib("temperature.grib2", ":TMP:", unique_fields=True)

See :doc:`Many files at once <many-files>`.

If you cropped the files of v1 with ``wgrib2.region()`` after the download, v2 can do it
for you, and does not keep the large files. See
:doc:`Crop and change data while downloading <preprocess>`.

Download What You See
---------------------

In v2 you can filter an inventory with Polars, and use the rows that are left. In v1
you had to turn them into a search string first:

.. code-block:: python

   H = HRRR("2025-01-01", step=6)
   ds = H.inventory().filter(pl.col("level") == "500 mb").xarray()

This works with ``download()``, ``write_grib()`` and ``contents()`` too. See
:doc:`Finding fields <search>`.

Stricter Than v1
----------------

v2 stops with a clear message where v1 guessed or went on in silence:

- **Unknown arguments** are an error. ``HRRR("2025-01-01", prodct="prs")`` suggests
  ``product``.
- **Dates as text must start with the year**, because ``"01/02/2025"`` means two
  different days. ``"2025-01-02"`` and ``"2025010212"`` are fine.
- **Time zones are converted** to UTC. Without one, a time is UTC.
- **Lead times are whole hours.** Text such as ``"6h"`` or ``"1 day"`` works too.
- **Files that are missing in a long period** are named in a warning, or stop the
  program with ``errors="raise"``.
- **A missing file raises an error** when you ask for its data:
  ``DataNotFoundError`` if no server has it, and ``SourceUnavailableError`` if a
  server did not answer.

Other Values Than in v1
-----------------------

- **Some defaults changed.** If your v1 code did not name the product or the
  domain, the same code in v2 gives you other data, without an error. To get what
  you had, write the value from v1:

  .. list-table::
     :header-rows: 1

     * - Model
       - Default in v1
       - Default in v2
     * - ``GFSWave``, ``GDASWave``
       - ``product="arctic.9km"``
       - ``product="global.0p16"``
     * - ``AIGEFS``, also for ``eagle_ensemble``
       - ``product="pres"``
       - ``product="sfc"``
     * - ``HIRESW``
       - ``domain="conus"``
       - ``domain="guam"``

- Without ``step``, you get the first lead time of the product. For most models
  that is 0; the NBM starts at 1.
- The Canadian models have one row for each file, and the variable and the level
  are the first two parts of its name, such as ``:TMP:AGL-2m:``.

The Command Line
----------------

The ``herbie`` command only uses v2 now, and needs the ``[v2]`` extra. It replaces
the earlier command, which was a preview:

- The options have the same names, ``--fxx`` too. The names of products and the
  columns of the inventory are those of v2.
- Files are saved in ``~/herbie-data``.
- Dates must start with the year.
- The exit code is 1 if a file is missing.

See :doc:`the page about the command </user_guide/cli>`.

Not in v2
---------

These models are only in v1 for now, and the ``herbie`` command does not have them
either:

- GEPS and REPS, the ensembles of Canada (``geps``, ``reps``)
- NEXRAD radar data (``nexrad``)
- NOGAPS, the earlier global model of the US Navy (``nogaps_ncei``)
