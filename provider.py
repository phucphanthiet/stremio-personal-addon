import os
import re
import time
from typing import Any, Dict, List, Optional
import httpx
from bs4 import BeautifulSoup


class MediaProvider:
    def __init__(self) -> None:
        self.site_url = os.getenv("SITE_BASE_URL", "https://onflix.lat").rstrip("/")
        self.api_base_url = os.getenv("MEDIA_API_BASE_URL", "https://onflixcdn.com").rstrip("/")
        self.api_key = os.getenv("MEDIA_API_KEY", "")
        self._cache: Dict[str, Any] = {}
        self._cache_ttl = 300

    def _get_headers(self, is_api: bool = True) -> Dict[str, str]:
        headers = {
            "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "vi,en-US;q=0.9,en;q=0.8",
            "Referer": f"{self.site_url}/",
            "Origin": self.site_url,
        }
        if is_api:
            headers["Accept"] = "application/json, text/plain, */*"
            if self.api_key:
                headers["x-api-token"] = self.api_key
        else:
            headers["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        return headers

    def _get_cached(self, key: str) -> Optional[Any]:
        item = self._cache.get(key)
        if item and (time.time() - item["ts"] < self._cache_ttl):
            return item["data"]
        return None

    def _set_cached(self, key: str, data: Any) -> None:
        self._cache[key] = {"ts": time.time(), "data": data}

    def _map_movie_item(self, item: Dict[str, Any], force_type: Optional[str] = None) -> Dict[str, Any]:
        slug = item.get("slug", "")
        raw_type = item.get("type", "")
        stremio_type = force_type or ("series" if raw_type == "phim-bo" else "movie")
        prefix = "personal_series_" if stremio_type == "series" else "personal_movie_"

        genres = [g.strip() for g in str(item.get("categories", "")).split(",") if g.strip()]
        ep_info = item.get("episode_current", "")
        lang = item.get("lang", "")
        desc = f"[{lang} - {ep_info}] {item.get('original_title', '')}".strip()

        return {
            "id": f"{prefix}{slug}",
            "type": stremio_type,
            "name": item.get("title", slug),
            "poster": item.get("poster_url") or item.get("thumb_url") or "",
            "background": item.get("thumb_url") or item.get("poster_url") or "",
            "genres": genres,
            "description": desc,
            "releaseInfo": str(item.get("year", "")),
            "year": item.get("year"),
        }

    def get_catalog(self, media_type: str, catalog_id: str, skip: int = 0) -> List[Dict[str, Any]]:
        limit = 24
        page = (skip // limit) + 1
        api_type = "phim-bo" if media_type == "series" else "phim-le"
        cache_key = f"catalog_{api_type}_{page}"

        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        url = f"{self.api_base_url}/movies?sort=year_desc&page={page}&limit={limit}&type={api_type}"
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                resp = client.get(url, headers=self._get_headers(is_api=True))
                resp.raise_for_status()
                items = resp.json().get("data", [])
                metas = [self._map_movie_item(x, force_type=media_type) for x in items]
                self._set_cached(cache_key, metas)
                return metas
        except Exception as e:
            print(f"[Catalog Error] {e}")
            return []

    def search_media(self, media_type: str, catalog_id: str, query: str) -> List[Dict[str, Any]]:
        api_type = "phim-bo" if media_type == "series" else "phim-le"
        url = f"{self.api_base_url}/movies?search={query}&page=1&limit=24&type={api_type}"
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                resp = client.get(url, headers=self._get_headers(is_api=True))
                resp.raise_for_status()
                items = resp.json().get("data", [])
                return [self._map_movie_item(x, force_type=media_type) for x in items]
        except Exception as e:
            print(f"[Search Error] {e}")
            return []

    def _discover_watch_paths(self, slug: str) -> List[str]:
        cache_key = f"paths_{slug}"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        paths: List[str] = []
        detail_url = f"{self.site_url}/phim/{slug}"
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                resp = client.get(detail_url, headers=self._get_headers(is_api=False))
                unescaped = resp.text.replace('\\"', '"').replace("\\/", "/")
                matches = re.findall(
                    rf'/xem-phim/{re.escape(slug)}/([a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+)',
                    unescaped,
                )
                seen = set()
                for m in matches:
                    if m not in seen:
                        seen.add(m)
                        paths.append(m)
        except Exception as e:
            print(f"[Discover Paths Error] {e}")

        self._set_cached(cache_key, paths)
        return paths

    def _extract_watch_data(self, slug: str, server_path: str) -> Dict[str, Any]:
        cache_key = f"watch_{slug}_{server_path}"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        watch_url = f"{self.site_url}/xem-phim/{slug}/{server_path}"
        result: Dict[str, Any] = {"m3u8": [], "episodes": [], "title": slug, "poster": "", "description": ""}

        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                resp = client.get(watch_url, headers=self._get_headers(is_api=False))
                html = resp.text

                unescaped = html.replace('\\"', '"').replace("\\/", "/")
                m3u8_matches = re.findall(r'https?://[^\s"\'<>\\]+\.m3u8[^\s"\'<>\\]*', unescaped)
                seen = set()
                for link in m3u8_matches:
                    if link not in seen:
                        seen.add(link)
                        result["m3u8"].append(link)

                ep_links = re.findall(
                    rf'/xem-phim/{re.escape(slug)}/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+/(\d+)',
                    unescaped,
                )
                ep_nums = sorted({int(m) for m in ep_links})
                if not ep_nums:
                    ep_nums = [1]
                result["episodes"] = ep_nums

                soup = BeautifulSoup(html, "html.parser")
                og_title = soup.find("meta", property="og:title")
                og_image = soup.find("meta", property="og:image")
                og_desc = soup.find("meta", property="og:description")
                if og_title and og_title.get("content"):
                    result["title"] = og_title["content"].replace("Xem phim ", "").split(" - ")[0].strip()
                if og_image and og_image.get("content"):
                    result["poster"] = og_image["content"]
                if og_desc and og_desc.get("content"):
                    result["description"] = og_desc["content"]

                self._set_cached(cache_key, result)
        except Exception as e:
            print(f"[Extract Watch Error] {e}")

        return result

    def get_meta(self, media_type: str, media_id: str) -> Optional[Dict[str, Any]]:
        slug = media_id.replace("personal_series_", "").replace("personal_movie_", "")
        paths = self._discover_watch_paths(slug)
        first_path = paths[0] if paths else ("vietsub-1-nc/vietsub/full" if media_type == "movie" else "vietsub-sn/vietsub/1")
        watch_data = self._extract_watch_data(slug, first_path)

        meta: Dict[str, Any] = {
            "id": media_id,
            "type": media_type,
            "name": watch_data.get("title") or slug,
            "poster": watch_data.get("poster", ""),
            "background": watch_data.get("poster", ""),
            "description": watch_data.get("description", ""),
        }

        if media_type == "series":
            videos = []
            for ep in watch_data.get("episodes", [1]):
                videos.append({
                    "id": f"{media_id}:1:{ep}",
                    "title": f"Tập {ep}",
                    "season": 1,
                    "episode": ep,
                    "released": "2026-01-01T00:00:00.000Z",
                })
            meta["videos"] = videos

        return meta

    def get_stream(self, media_type: str, media_id: str) -> List[Dict[str, Any]]:
        parts = media_id.split(":")
        base_id = parts[0]
        is_movie = media_type == "movie" or base_id.startswith("personal_movie_")
        episode = "full" if is_movie else (parts[2] if len(parts) >= 3 else "1")
        slug = base_id.replace("personal_series_", "").replace("personal_movie_", "")

        discovered = self._discover_watch_paths(slug)
        server_prefixes: List[str] = []
        seen_prefix = set()

        for p in discovered:
            seg = p.split("/")
            if len(seg) >= 2:
                prefix = f"{seg[0]}/{seg[1]}"
                if prefix not in seen_prefix:
                    seen_prefix.add(prefix)
                    server_prefixes.append(prefix)

        fallbacks = [
            "vietsub-1-nc/vietsub",
            "vietsub-sn/vietsub",
            "thuyet-minh-1-nc/thuyet-minh",
            "thuyet-minh-sn/thuyet-minh",
            "long-tieng-1-nc/long-tieng",
            "long-tieng-sn/long-tieng",
        ]
        for fb in fallbacks:
            if fb not in seen_prefix:
                seen_prefix.add(fb)
                server_prefixes.append(fb)

        ep_candidates = ["full", "1"] if is_movie else [episode]
        streams: List[Dict[str, Any]] = []
