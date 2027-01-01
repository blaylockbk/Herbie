=============
herbie.wgrib2
=============

Crop, filter, regrid and convert GRIB2 files on your computer with NOAA's ``wgrib2``
command, which must be installed. The tutorial
:doc:`/user_guide/tutorial/wgrib2-wrapper` has examples.

.. code:: python

    from herbie import wgrib2

    wgrib2.region("file.grib2", (-114, -109, 37, 42))

The object ``wgrib2`` has all methods of the class ``_WGRIB2``.

.. currentmodule:: herbie.wgrib2

.. autosummary::
   :toctree: _autosummary

   _WGRIB2
   WGRIB2Error
