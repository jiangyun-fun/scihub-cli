"""SciHub client — download papers from Sci-Hub, search Google Scholar."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from scihub_cli.exceptions import (
    CaptchaNeedException,
    MirrorExhaustedError,
    PaperNotFoundError,
)

logger = logging.getLogger("scihub_cli")

SCHOLAR_BASE_URL = "https://scholar.google.com/scholar"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SCIHUB_MIRRORS = [
    "https://sci-hub.vg",
    "https://sci-hub.al",
    "https://sci-hub.mk",
    "https://sci-hub.ru",
]

DOWNLOAD_DELAY = 3
_MAX_RETRIES = 10


class SciHub:
    """Search Google Scholar and fetch/download papers from Sci-Hub."""

    def __init__(
        self,
        mirrors: list[str] | None = None,
        proxy: str | None = None,
    ) -> None:
        self._mirrors = list(mirrors) if mirrors else list(SCIHUB_MIRRORS)
        self._available_mirrors = list(self._mirrors)
        self._base_url = self._available_mirrors[0] + "/"
        self._last_download_time = 0.0

        self._last_title: str | None = None

        self._client = httpx.Client(
            headers=HEADERS,
            follow_redirects=True,
            verify=False,
            timeout=30,
            proxy=proxy,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    # ── Mirror management ──────────────────────────────────────────────

    def _reset_mirrors(self) -> None:
        self._available_mirrors = list(self._mirrors)
        self._base_url = self._available_mirrors[0] + "/"

    def _next_mirror(self) -> None:
        if not self._available_mirrors:
            raise MirrorExhaustedError("Ran out of valid Sci-Hub mirrors")
        del self._available_mirrors[0]
        if not self._available_mirrors:
            raise MirrorExhaustedError("Ran out of valid Sci-Hub mirrors")
        self._base_url = self._available_mirrors[0] + "/"
        logger.info("Switching to %s", self._base_url)

    # ── Rate limiting ──────────────────────────────────────────────────

    def _rate_limit(self) -> None:
        elapsed = time.time() - self._last_download_time
        if elapsed < DOWNLOAD_DELAY:
            time.sleep(DOWNLOAD_DELAY - elapsed)
        self._last_download_time = time.time()

    # ── Google Scholar search ──────────────────────────────────────────

    def search(self, query: str, limit: int = 10) -> dict:
        """Search Google Scholar and return ``{'papers': [...]}``."""
        results: dict = {"papers": []}

        # Establish cookies
        try:
            self._client.get("https://scholar.google.com/", timeout=15)
            time.sleep(1)
        except httpx.HTTPError:
            pass

        start = 0
        while True:
            try:
                res = self._client.get(
                    SCHOLAR_BASE_URL,
                    params={"q": query, "start": start, "hl": "en"},
                    timeout=15,
                )
            except httpx.HTTPError:
                results["err"] = f"Failed to complete search with query {query} (connection error)"
                return results

            if res.status_code == 429:
                results["err"] = f"Failed to complete search with query {query} (rate limited)"
                return results

            soup = BeautifulSoup(res.content, "html.parser")

            if "CAPTCHA" in str(res.content) or "unusual traffic" in res.text.lower():
                results["err"] = f"Failed to complete search with query {query} (captcha)"
                return results

            papers = soup.find_all("div", class_="gs_r")
            if not papers:
                return results

            for paper in papers:
                gs_ri = paper.find("div", class_="gs_ri")
                if not gs_ri:
                    continue

                h3 = gs_ri.find("h3", class_="gs_rt")
                if not h3:
                    continue
                a = h3.find("a")
                if not a:
                    continue

                entry: dict = {"name": h3.text.strip(), "url": a["href"]}

                gs_a = gs_ri.find("div", class_="gs_a")
                if gs_a:
                    entry["authors"] = gs_a.text.strip()

                # Free PDF link
                pdf_url = None
                gs_ggs = paper.find("div", class_="gs_ggs")
                if gs_ggs:
                    pdf_a = gs_ggs.find("a")
                    if pdf_a:
                        pdf_url = pdf_a["href"]
                if not pdf_url:
                    gs_or = paper.find("div", class_="gs_or_ggsm")
                    if gs_or:
                        pdf_a = gs_or.find("a")
                        if pdf_a:
                            pdf_url = pdf_a["href"]
                if pdf_url:
                    entry["pdf"] = pdf_url

                results["papers"].append(entry)
                if len(results["papers"]) >= limit:
                    return results

            start += 10

    # ── Fetch / Download ───────────────────────────────────────────────

    def download(
        self,
        identifier: str,
        destination: str = "",
        path: str | None = None,
        title: str | None = None,
    ) -> dict:
        """Download a paper and save to disk. Returns ``{pdf, url, name}`` or ``{err}``."""
        self._rate_limit()
        self._reset_mirrors()

        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES):
            try:
                data = self.fetch(identifier)
            except MirrorExhaustedError:
                break
            except (httpx.HTTPError, CaptchaNeedException) as exc:
                last_exc = exc
                try:
                    self._next_mirror()
                except MirrorExhaustedError:
                    break
                continue

            if not data or "err" in data:
                return data

            # Use provided title or extracted title for filename
            if title:
                data["name"] = self._sanitize_filename(title)

            if destination:
                os.makedirs(destination, exist_ok=True)
            save_path = os.path.join(destination, path) if path else os.path.join(destination, data["name"])
            self._save(data["pdf"], save_path)
            return data

        return {"err": f"Failed after {_MAX_RETRIES} attempts: {last_exc}"}

    def fetch(self, identifier: str) -> dict:
        """Fetch paper content (not saved to disk). Returns ``{pdf, url, name, title}`` or ``{err}``."""
        self._last_title = None
        try:
            url = self._get_direct_url(identifier)
            if not url:
                self._next_mirror()
                raise PaperNotFoundError(f"Could not find PDF URL for {identifier}")

            res = self._client.get(url)

            content_type = res.headers.get("content-type", "")
            if "application/pdf" not in content_type:
                self._next_mirror()
                raise CaptchaNeedException(
                    f"Non-PDF response for {identifier} (url {url}) — likely CAPTCHA"
                )

            if not res.content[:5].startswith(b"%PDF-"):
                self._next_mirror()
                raise PaperNotFoundError(f"Invalid PDF content for {identifier} (url {url})")

            return {
                "pdf": res.content,
                "url": str(res.url),
                "name": self._generate_name(res, title=self._last_title),
            }

        except (CaptchaNeedException, PaperNotFoundError, MirrorExhaustedError):
            raise
        except httpx.ConnectError:
            logger.info("Cannot access %s, changing mirror", self._base_url)
            self._next_mirror()
            raise
        except httpx.HTTPError as exc:
            logger.info("Failed to fetch %s: %s", identifier, exc)
            return {"err": f"Failed to fetch {identifier}: {exc}"}

    # ── PDF URL extraction ─────────────────────────────────────────────

    def _get_direct_url(self, identifier: str) -> str | None:
        id_type = self._classify(identifier)
        return identifier if id_type == "url-direct" else self._search_direct_url(identifier)

    def _search_direct_url(self, identifier: str) -> str | None:
        """Find the direct PDF URL from a Sci-Hub page."""
        res = self._client.get(self._base_url + identifier)

        # Some mirrors return the PDF directly
        if "application/pdf" in res.headers.get("content-type", ""):
            self._last_title = None
            return str(res.url)

        soup = BeautifulSoup(res.content, "html.parser")

        # Extract paper title for filename
        self._last_title = self._extract_title(soup)

        # 1. iframe (sci-hub.vg style)
        iframe = soup.find("iframe")
        if iframe and iframe.get("src"):
            return self._normalize_url(iframe["src"])

        # 2. embed (sci-hub.al, sci-hub.mk)
        embed = soup.find("embed", type="application/pdf")
        if embed and embed.get("src"):
            return self._normalize_url(embed["src"])
        if not embed:
            embed = soup.find("embed")
            if embed and embed.get("src"):
                return self._normalize_url(embed["src"])

        # 3. object (sci-hub.ru uses <object data="...">)
        obj = soup.find("object")
        if obj and obj.get("data"):
            data_url = obj["data"]
            if ".pdf" in data_url or "/pdf/" in data_url or "/storage/" in data_url:
                return self._normalize_url(data_url)

        # 4. button onclick
        for btn in soup.find_all("button", onclick=True):
            match = re.search(r"location\.href\s*=\s*['\"]([^'\"]+\.pdf[^'\"]*)", btn["onclick"])
            if match:
                return self._normalize_url(match.group(1).replace("\\/", "/"))

        # 5. script tags for PDF URLs
        for script in soup.find_all("script"):
            txt = script.string or ""
            urls = re.findall(r"(https?://[^\s\"<>']+\.pdf(?:[^\s\"<>']*)?)", txt)
            if urls:
                return urls[0]

        return None

    # ── Helpers ────────────────────────────────────────────────────────

    def _normalize_url(self, url: str) -> str:
        """Normalize URL: protocol-relative, mirror-relative, fragment stripping."""
        url = url.strip()
        url = re.sub(r"#.*$", "", url)
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("/"):
            return self._base_url.rstrip("/") + url
        if url.startswith("http"):
            return url
        return self._base_url.rstrip("/") + "/" + url

    @staticmethod
    def _classify(identifier: str) -> str:
        if identifier.startswith("http"):
            return "url-direct" if identifier.endswith("pdf") else "url-non-direct"
        if identifier.isdigit():
            return "pmid"
        return "doi"

    @staticmethod
    def _extract_title(soup: BeautifulSoup) -> str | None:
        """Try to extract paper title from a Sci-Hub page."""
        cite = soup.find("cite")
        if cite:
            text = cite.get_text(strip=True)
            # Strip trailing DOI patterns
            text = re.sub(r"\s+10\.\d{4,}/\S+$", "", text)
            text = re.sub(r"\s+\d{7,}$", "", text)
            return text.strip() or None
        title_tag = soup.find("title")
        if title_tag:
            text = title_tag.get_text(strip=True)
            # Format: "Sci-Hub | title | DOI" or "Sci-Hub | title"
            if " | " in text:
                parts = text.split(" | ")
                # Take the middle part (title), skip "Sci-Hub" prefix and DOI suffix
                for part in parts[1:]:
                    stripped = part.strip()
                    # Skip if it looks like a DOI
                    if stripped.startswith("10.") and "/" in stripped:
                        continue
                    if stripped:
                        return stripped
            return text if text else None
        return None

    @staticmethod
    def _sanitize_filename(title: str) -> str:
        """Convert a paper title to a safe filename with underscores."""
        name = re.sub(r'[\\/:*?"<>|]', "", title)
        name = re.sub(r"[\s]+", "_", name)
        name = name.strip("_. ")
        if len(name) > 120:
            name = name[:120]
        if not name.endswith(".pdf"):
            name += ".pdf"
        return name

    @staticmethod
    def _save(data: bytes, path: str) -> None:
        with open(path, "wb") as f:
            f.write(data)

    @staticmethod
    def _generate_name(res: httpx.Response, title: str | None = None) -> str:
        if title:
            return SciHub._sanitize_filename(title)
        name = str(res.url).split("/")[-1]
        name = re.sub(r"#.*$", "", name)
        name = re.sub(r"\?.*$", "", name)
        if not name.endswith(".pdf"):
            name += ".pdf"
        pdf_hash = hashlib.md5(res.content).hexdigest()[:8]
        return f"{pdf_hash}-{name[-60:]}"
