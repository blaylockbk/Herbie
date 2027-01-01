============
v2 (Preview)
============

.. warning::
   Herbie v2 is under active development. The API may change before the
   stable release. For production use, see the :ref:`User Guide` for the
   current stable API.

Herbie v2 finds, downloads and opens weather model data from 80+ models and
observation products. Each has its own class:

.. code-block:: python

   from herbie.v2 import HRRR

   H = HRRR("2026-12-20 12:00", step=6)

   H.contents()                            # what is in the file?
   H.download(":TMP:2 m above ground")     # only this field
   ds = H.xarray(":TMP:2 m above ground")  # open it with xarray
   H.plot(":TMP:2 m above ground")         # see it on a map

Install
-------

With uv and pip, the v2 API is an extra of the ``herbie-data`` package. Without it
you get the v1 API only. The conda package always includes v2.

.. tab-set::

    .. tab-item:: uv

        .. code-block:: bash

            uv add "herbie-data[v2,cfgrib]"

    .. tab-item:: pip

        .. code-block:: bash

            pip install "herbie-data[v2,cfgrib]"

    .. tab-item:: mamba

        The conda package includes what v2 needs, from version 2026.12.0 on.

        .. code-block:: bash

            mamba install -c conda-forge herbie-data

    .. tab-item:: conda

        The conda package includes what v2 needs, from version 2026.12.0 on.

        .. code-block:: bash

            conda install -c conda-forge herbie-data

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Extra
     - Adds
   * - ``v2``
     - The v2 API and the new ``herbie`` command
   * - ``cfgrib``
     - xarray with cfgrib, the default reader
   * - ``gribberish``
     - xarray with gribberish, another reader; needs Python 3.12 or newer
   * - ``plot``
     - :doc:`Maps with H.plot() <plots>`, and EasyMap
   * - ``zarr``
     - :doc:`Zarr stores <example_zarr>`
   * - ``extras``
     - ``plot``, and more tools for datasets, such as ``ds.herbie.pick_points()``

``herbie show-versions`` shows what is installed, and what is missing.

wgrib2 is optional. Herbie uses it to make an index for the files it writes, and
ecCodes if it is not there. It is also needed to
:doc:`crop files while downloading <preprocess>`. On Linux and macOS, `Pixi <https://pixi.sh/>`_ is the
easiest way to get it:

.. code-block:: bash

    pixi global install wgrib2

Where to start
--------------

Prefer a terminal? See :doc:`the herbie command </user_guide/cli>`. Do you write code
with an AI assistant? :doc:`Give it this file <ai-assistants>`.

.. grid:: 1 2 2 2
    :gutter: 3

    .. grid-item-card:: 🏁 Getting started
        :link: getting-started
        :link-type: doc

        From nothing to a map in five steps

    .. grid-item-card:: 🔁 Coming from v1?
        :link: migration-guide
        :link-type: doc

        What changed, and how to update your code

    .. grid-item-card:: ✨ What's new
        :link: whats-new
        :link-type: doc

        Features and speed of v2

    .. grid-item-card:: 🌍 Supported models
        :link: supported-models
        :link-type: doc

        All models, their options, sources and dates

.. toctree::
   :maxdepth: 1
   :caption: Start here
   :hidden:

   getting-started
   migration-guide
   whats-new
   supported-models
   ai-assistants

.. toctree::
   :maxdepth: 1
   :caption: Guide
   :hidden:

   search
   example_step
   example_status
   many-files
   preprocess
   example_datatree
   plots
   example_zarr
   netcdf
   configuration
   sources
   add-a-model

.. toctree::
   :maxdepth: 1
   :caption: Models
   :hidden:

   models/GFS
   models/Ensembles
   models/IFS
   models/AI
   models/HRRR
   models/RRFS
   models/Analyses
   models/Canada
   models/GermanyFrance
   models/Hurricanes
   models/Observations
   models/AirQuality
   models/Waves
   models/OceanSurge
