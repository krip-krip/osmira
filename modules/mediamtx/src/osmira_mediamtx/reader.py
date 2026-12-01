"""Reads the MediaMTX API, read only, and keeps the answers as they are: the
Core parses them with the same code as when it reads MediaMTX itself.

Only `srt` and `srtAddress` are kept from the global configuration: the rest
may hold credentials (authInternalUsers...) and must not leave the machine.
"""

from typing import Any
from urllib.parse import quote

import httpx2

# Several requests per report, every few seconds: never wait long.
TIMEOUT_S = 2.0


async def read(http: httpx2.AsyncClient) -> dict[str, Any]:
    """What the Core needs from one MediaMTX, or the reason it is unreachable."""
    try:
        info = await _get(http, "/v3/info")
        config = await _get(http, "/v3/config/global/get")
        paths = (await _get(http, "/v3/paths/list?itemsPerPage=1000"))["items"]
        static: dict[str, Any] = {}
        for path in paths:
            if (path.get("source") or {}).get("type") != "srtSource":
                continue
            try:
                static[path["name"]] = await _get(
                    http, f"/v3/paths/static-sources/get/{quote(path['name'])}"
                )
            except httpx2.HTTPStatusError:
                continue  # older MediaMTX without this endpoint, or source just gone
        conns = (await _get(http, "/v3/srtconns/list?itemsPerPage=1000"))["items"]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
        return {"reachable": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "reachable": True,
        "error": None,
        "info": info,
        "config": {"srt": config.get("srt"), "srtAddress": config.get("srtAddress")},
        "paths": paths,
        "static_sources": static,
        "srtconns": conns,
    }


async def _get(http: httpx2.AsyncClient, path: str) -> Any:  # noqa: ANN401  (JSON)
    response = await http.get(path)
    response.raise_for_status()
    return response.json()
