from __future__ import annotations

import os
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urljoin

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response

from provider import MediaProvider

ADDON_ID = os.getenv("ADDON_ID", "org.personal.library")
ADDON_NAME = os.getenv("ADDON_NAME", "Personal Library")
ADDON_VERSION = os.getenv("ADDON_VERSION", "1.0.0")
PUBLIC_BASE_URL = (
    os.getenv("PUBLIC_BASE_URL")
    or os.getenv("RENDER_EXTERNAL_URL", "http://localhost:7000")
).rstrip("/")

provider = MediaProvider()

app = FastAPI(title=ADDON_NAME, version=ADDON_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

_CATALOGS = [
    {
        "type": "movie",
        "id": "personal_movies",
        "name": "Personal Movies",
        "extra": [
            {"name": "search", "isRequired": False},
            {"name": "skip", "isRequired": False},
        ],
    },
    {
        "type": "series",
        "id": "personal_series",
        "name": "Personal Series",
        "extra": [
            {"name": "search", "isRequired": False},
            {"name": "skip", "isRequired": False},
        ],
    },
]

_VALID_TYPES = {"movie", "series"}
_VALID_CATALOGS = {(c["type"], c["id"]) for c in _CATALOGS}


def _check_catalog(media_type: str, catalog_id: str) -> None:
    if media_type not in _VALID_TYPES or (media_type, catalog_id) not in _VALID_CATALOGS:
        raise HTTPException(status_code=404, detail="Unknown catalog")


def _check_type(media_type: str) -> None:
    if media_type not in _VALID_TYPES:
        raise HTTPException(status_code=404, detail="Unknown type")


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "name": ADDON_NAME,
        "version": ADDON_VERSION,
        "manifest": "/manifest.json",
        "playlist": "/playlist.m3u",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/manifest.json")
def manifest() -> dict[str, Any]:
    return {
        "id": ADDON_ID,
        "version": ADDON_VERSION,
        "name": ADDON_NAME,
        "description": "ONFLIX Personal Library Addon with built-in HLS Proxy.",
        "resources": ["catalog", "meta", "stream"],
        "types": ["movie", "series"],
        "catalogs": _CATALOGS,
        "idPrefixes": ["personal_"],
        "behaviorHints": {"configurable": False},
    }


@app.get("/catalog/{media_type}/{catalog_id}.json")
def catalog(media_type: str, catalog_id: str) -> dict[str, Any]:
    _check_catalog(media_type, catalog_id)
    return {"metas": provider.get_catalog(media_type, catalog_id)}


@app.get("/catalog/{media_type}/{catalog_id}/search={query}.json")
def catalog_search(media_type: str, catalog_id: str, query: str) -> dict[str, Any]:
    _check_catalog(media_type, catalog_id)
    return {"metas": provider.search_media(media_type, catalog_id, unquote(query))}


@app.get("/catalog/{media_type}/{catalog_id}/{extra}.json")
def catalog_extra(media_type: str, catalog_id: str, extra: str) -> dict[str, Any]:
    _check_catalog(media_type, catalog_id)
    params = dict(parse_qsl(unquote(extra), keep_blank_values=True))
    try:
        skip = max(int(params.get("skip", "0")), 0)
    except ValueError:
        skip = 0

    if "search" in params:
        metas = provider.search_media(media_type, catalog_id, params["search"])
        return {"metas": metas[skip:]}
    return {"metas": provider.get_catalog(media_type, catalog_id, skip=skip)}


@app.get("/meta/{media_type}/{media_id}.json")
def meta(media_type: str, media_id: str) -> dict[str, Any]:
    _check_type(media_type)
    result = provider.get_meta(media_type, unquote(media_id))
    if result is None:
        raise HTTPException(status_code=404, detail="Meta not found")
    return {"meta": result}


@app.get("/proxy.m3u8")
async def proxy_m3u8(url: str = Query(...), ref: str = Query("https://playembed.vip")) -> Response:
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
        "Referer": ref,
        "Origin": ref.rstrip("/"),
        "Accept": "*/*",
    }
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            text = resp.text

            # Nếu không phải file M3U8 hợp lệ, trả lỗi rõ ràng
            if "#EXTM3U" not in text:
                raise HTTPException(status_code=502, detail="Invalid M3U8 response from CDN")

            base_url = str(resp.url)
            out_lines = []
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("#"):
                    # Xử lý URI bên trong thẻ #EXT-X-KEY hoặc #EXT-X-STREAM-INF nếu có
                    if 'URI="' in stripped:
                        parts = stripped.split('URI="')
                        sub_uri = parts[1].split('"')[0]
                        abs_sub = urljoin(base_url, sub_uri)
                        if ".m3u8" in abs_sub:
                            proxied = f"{PUBLIC_BASE_URL}/proxy.m3u8?url={quote(abs_sub, safe='')}&ref={quote(ref, safe='')}"
                            stripped = stripped.replace(sub_uri, proxied)
                        else:
                            stripped = stripped.replace(sub_uri, abs_sub)
                    out_lines.append(stripped)
                else:
                    abs_url = urljoin(base_url, stripped)
                    if ".m3u8" in abs_url:
                        out_lines.append(
                            f"{PUBLIC_BASE_URL}/proxy.m3u8?url={quote(abs_url, safe='')}&ref={quote(ref, safe='')}"
                        )
                    else:
                        out_lines.append(abs_url)

            cleaned = "\n".join(out_lines) + "\n"
            return Response(
                content=cleaned,
                media_type="application/vnd.apple.mpegurl",
                headers={"Access-Control-Allow-Origin": "*"},
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Proxy error: {exc}") from exc


@app.get("/stream/{media_type}/{media_id}.json")
def stream(media_type: str, media_id: str) -> dict[str, Any]:
    _check_type(media_type)
    streams: list[dict[str, Any]] = []
    for entry in provider.get_stream(media_type, unquote(media_id)):
        url = entry.get("url")
        if not url:
            continue
        headers = {
            str(k): str(v)
            for k, v in (entry.get("headers") or {}).items()
            if v
        }
        ref = headers.get("Referer") or "https://playembed.vip"

        # Luồng 1: Chạy qua Proxy M3U8 trên Render (tương thích tốt nhất với iOS Nuvio & Android TV)
        proxy_url = f"{PUBLIC_BASE_URL}/proxy.m3u8?url={quote(url, safe='')}&ref={quote(ref, safe='')}"
        streams.append({
            "name": entry.get("name", ADDON_NAME),
            "title": f"{entry.get('title', '')} [Proxy]".strip(),
            "url": proxy_url,
            "behaviorHints": {"notWebReady": True},
        })

        # Luồng 2: Chạy trực tiếp kèm proxyHeaders của Stremio
        direct_obj: dict[str, Any] = {
            "name": entry.get("name", ADDON_NAME),
            "title": f"{entry.get('title', '')} [Direct]".strip(),
            "url": url,
        }
        if headers:
            direct_obj["behaviorHints"] = {
                "notWebReady": True,
                "proxyHeaders": {"request": headers},
            }
        streams.append(direct_obj)

    return {"streams": streams}


@app.get("/playlist.m3u", response_class=PlainTextResponse)
def playlist() -> PlainTextResponse:
    lines = ["#EXTM3U"]
    for entry in provider.iter_playlist_entries():
        title = str(entry["title"]).replace("\n", " ").strip()
        group = str(entry.get("group", "")).replace('"', "'")
        lines.append(f'#EXTINF:-1 group-title="{group}",{title}')
        headers = entry.get("headers") or {}
        user_agent = headers.get("User-Agent") or headers.get("user-agent")
        referer = headers.get("Referer") or headers.get("referer")
        if user_agent:
            lines.append(f"#EXTVLCOPT:http-user-agent={user_agent}")
        if referer:
            lines.append(f"#EXTVLCOPT:http-referrer={referer}")
        lines.append(str(entry["url"]))
    body = "\n".join(lines) + "\n"
    return PlainTextResponse(
        body,
        media_type="audio/x-mpegurl",
        headers={"Content-Disposition": 'inline; filename="playlist.m3u"'},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "7000")),
        reload=False,
    )
