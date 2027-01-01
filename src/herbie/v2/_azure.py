"""Temporary access tokens for data on Azure.

ECMWF's open data on Azure can only be read with a token that Microsoft's
Planetary Computer hands out for free and that expires after about a day. One
token covers the whole container, so it is fetched once and shared.

Tokens are added to a URL at the moment a request is sent. They are never
stored in an inventory, a file name, a display or an error message.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from threading import Lock
from urllib.parse import urlsplit

import requests

from herbie.v2._errors import SourceUnavailableError

TOKEN_ENDPOINT = "https://planetarycomputer.microsoft.com/api/sas/v1/token"

SIGNED_CONTAINERS: frozenset[tuple[str, str]] = frozenset({("ai4edataeuwest", "ecmwf")})
"""``(storage account, container)`` pairs that refuse unsigned requests.

NOAA's Azure containers are public and are deliberately not listed.
"""

_BLOB_HOST = ".blob.core.windows.net"
_REFRESH_MARGIN = timedelta(minutes=5)

_tokens: dict[tuple[str, str], tuple[str, datetime]] = {}
_lock = Lock()


def container_of(url: str) -> tuple[str, str] | None:
    """Return ``(account, container)`` if *url* needs a token, else ``None``."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host.endswith(_BLOB_HOST):
        return None
    key = (host.removesuffix(_BLOB_HOST), parts.path.lstrip("/").split("/")[0])
    return key if key in SIGNED_CONTAINERS else None


def sign(url: str) -> str:
    """Return *url* with a valid token, or unchanged if it does not need one."""
    key = container_of(url)
    if key is None:
        return url
    # Holding the lock while fetching means many threads share one request.
    with _lock:
        cached = _tokens.get(key)
        if cached is None or cached[1] <= datetime.now(UTC) + _REFRESH_MARGIN:
            cached = _tokens[key] = _fetch_token(*key)
    return f"{url}?{cached[0]}"


def forget(url: str) -> None:
    """Drop the cached token for *url*, so the next request gets a new one."""
    key = container_of(url)
    if key is not None:
        with _lock:
            _tokens.pop(key, None)


def _fetch_token(account: str, container: str) -> tuple[str, datetime]:
    problem = "no answer"
    for _ in range(3):
        try:
            response = requests.get(
                f"{TOKEN_ENDPOINT}/{account}/{container}", timeout=30
            )
            response.raise_for_status()
            # A throttled request can still be answered with status 200 and a
            # body that has no token in it.
            answer = response.json()
            expires = datetime.fromisoformat(answer["msft:expiry"])
            return answer["token"], expires.astimezone(UTC)
        except requests.RequestException as error:
            problem = type(error).__name__
        except (KeyError, TypeError, ValueError):
            problem = "the answer had no token"
    raise SourceUnavailableError(
        f"Could not get an access token for {account}/{container} on Azure "
        f"({problem}). Try again later or use another source, for example "
        "priority=['google', 'aws', 'ecmwf']."
    )
