# The tests of Herbie

```bash
uv sync --extra extras --extra v2 --extra gribberish

uv run pytest -n auto                              # everything offline, under a minute
uv run pytest tests/v1/test_download.py -k name    # some of them
uv run pytest tests/live -m "live and smoke"       # most used models, real servers, a minute
uv run pytest tests/live -m live                   # all models, real servers, some minutes
```

| Folder | What it tests | When it runs |
|---|---|---|
| `v1/` | `from herbie import Herbie`, without internet | each change, on all systems |
| `v2/` | `herbie.v2`, the command and `scripts/`, without internet | each change, on all systems |
| `live/` | Both, from the date to the opened field, on the real servers | `smoke` for each change, all of it every night |

## Without internet

A test without the marker `live` cannot reach the internet. If it tries, it fails and says which address it wanted, also if Herbie hides the error. So a red test always means that something in Herbie changed.

Use the fixture **`web`** to put files at real addresses. Everything else on the internet is then "404 Not Found". The real templates, searches, downloads and GRIB readers are used, only the files are small:

```python
from ..fake_grib import publish


def test_download(web):
    H = HRRR("2024-03-01 12:00", 6)
    messages = publish(web, H.SOURCES["aws"].url, H.date, H.step)  # GRIB file and index
    assert H.download("TMP:2 m").read_bytes() == messages[2]

    web.fail(url, "503", "drop")  # the next two downloads fail
    web.take_down("host.example", requests.ConnectTimeout())
    web.asked("GET")  # the addresses that were used
```

`test_end_to_end.py`, in both folders, is the best place to start reading.

In `v2/`, the fixture `fake` makes small models of its own, for tests that are not about a real one.

### If you change a template of v1

`v1/addresses.txt` has all addresses that the templates of v1 make. If you changed one on purpose, update the file, and look at the difference before you commit it:

```bash
uv run python -m tests.v1.test_templates
git diff tests/v1/addresses.txt
```

## Real servers

**A server that does not answer never fails a test.** The test is skipped, and the end of the output lists each server, what was wrong, and the tests that could not run:

```text
===================== servers that did not answer =====================
dd.weather.gc.ca: timed out. This skipped 6 tests: hrdps-continental, ...
nomads.ncep.noaa.gov: 2x HTTP 503. No test was skipped because of it.
```

On GitHub, these lines are also notes at the top of the run and in its summary. `outages.py` does this, so tests need no `try` or `skip` for it.

A file that is *missing* on a server that answers is a failure: the template is wrong, or the weather centre moved it. The nightly run opens an issue for these.

- **New models of v2** are included by themselves. For v1, add a line to `CASES` in `live/test_v1.py`.
- **`smoke`** marks the few that also run for each pull request. Only use it for models in the cloud, which is seldom down.
- **Never use `-n`** for live tests. NOMADS blocks clients that ask too often, and Herbie can only count requests within one process. pytest refuses it.
- v1 says "not found" also if a server did not answer. Use `find()` in `live/test_v1.py`, which knows the difference.
