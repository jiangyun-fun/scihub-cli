"""Tests for scihub_cli.client."""

from __future__ import annotations

import httpx
import pytest

from scihub_cli.client import SciHub
from scihub_cli.exceptions import (
    CaptchaNeedException,
    MirrorExhaustedError,
    PaperNotFoundError,
)


class TestClassify:
    def test_doi(self) -> None:
        assert SciHub._classify("10.1038/nature12373") == "doi"

    def test_pmid(self) -> None:
        assert SciHub._classify("12345678") == "pmid"

    def test_url_direct(self) -> None:
        assert SciHub._classify("https://example.com/paper.pdf") == "url-direct"

    def test_url_non_direct(self) -> None:
        assert SciHub._classify("https://nature.com/articles/nature12373") == "url-non-direct"


class TestNormalizeUrl:
    def test_protocol_relative(self) -> None:
        sh = SciHub(mirrors=["https://sci-hub.test"])
        try:
            assert sh._normalize_url("//cdn.example.com/paper.pdf") == "https://cdn.example.com/paper.pdf"
        finally:
            sh.close()

    def test_absolute(self) -> None:
        sh = SciHub(mirrors=["https://sci-hub.test"])
        try:
            assert sh._normalize_url("https://cdn.example.com/paper.pdf") == "https://cdn.example.com/paper.pdf"
        finally:
            sh.close()

    def test_relative(self) -> None:
        sh = SciHub(mirrors=["https://sci-hub.test"])
        try:
            assert sh._normalize_url("/storage/paper.pdf") == "https://sci-hub.test/storage/paper.pdf"
        finally:
            sh.close()

    def test_fragment_stripped(self) -> None:
        sh = SciHub(mirrors=["https://sci-hub.test"])
        try:
            assert sh._normalize_url("https://example.com/p.pdf#view=FitH") == "https://example.com/p.pdf"
        finally:
            sh.close()


class TestFetchWithMockedTransport:
    """Test fetch() using an injected httpx.MockTransport."""

    def _make_client(self, routes: dict[str, httpx.Response]) -> SciHub:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url in routes:
                return routes[url]
            return httpx.Response(404)

        sh = SciHub.__new__(SciHub)
        sh._mirrors = ["https://sci-hub.test"]
        sh._available_mirrors = ["https://sci-hub.test"]
        sh._base_url = "https://sci-hub.test/"
        sh._last_download_time = 0.0
        sh._client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
        return sh

    def test_fetch_iframe(self) -> None:
        sh = self._make_client({
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><iframe src="//cdn.example.com/paper.pdf"></iframe></body></html>',
            ),
            "https://cdn.example.com/paper.pdf": httpx.Response(
                200,
                content=b"%PDF-1.4 fake",
                headers={"content-type": "application/pdf"},
            ),
        })
        try:
            result = sh.fetch("10.1234/test")
            assert "pdf" in result
            assert result["pdf"].startswith(b"%PDF-")
        finally:
            sh.close()

    def test_fetch_embed(self) -> None:
        sh = self._make_client({
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><embed type="application/pdf" src="https://cdn.example.com/paper.pdf"></body></html>',
            ),
            "https://cdn.example.com/paper.pdf": httpx.Response(
                200,
                content=b"%PDF-1.4 fake",
                headers={"content-type": "application/pdf"},
            ),
        })
        try:
            result = sh.fetch("10.1234/test")
            assert "pdf" in result
        finally:
            sh.close()

    def test_fetch_object_storage(self) -> None:
        sh = self._make_client({
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><object data="/storage/ab/paper.pdf"></object></body></html>',
            ),
            "https://sci-hub.test/storage/ab/paper.pdf": httpx.Response(
                200,
                content=b"%PDF-1.4 fake",
                headers={"content-type": "application/pdf"},
            ),
        })
        try:
            result = sh.fetch("10.1234/test")
            assert "pdf" in result
        finally:
            sh.close()

    def test_fetch_captcha_raises(self) -> None:
        sh = self._make_client({
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><iframe src="//cdn.example.com/paper.pdf"></iframe></body></html>',
            ),
            "https://cdn.example.com/paper.pdf": httpx.Response(
                200,
                content=b"<html>CAPTCHA</html>",
                headers={"content-type": "text/html"},
            ),
        })
        try:
            with pytest.raises((CaptchaNeedException, MirrorExhaustedError)):
                sh.fetch("10.1234/test")
        finally:
            sh.close()

    def test_fetch_no_pdf_url_raises(self) -> None:
        sh = self._make_client({
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text="<html><body>No PDF here</body></html>",
            ),
        })
        try:
            with pytest.raises((PaperNotFoundError, MirrorExhaustedError)):
                sh.fetch("10.1234/test")
        finally:
            sh.close()


class TestDownload:
    def test_download_saves_file(self, tmp_path) -> None:
        sh = SciHub.__new__(SciHub)
        sh._mirrors = ["https://sci-hub.test"]
        sh._available_mirrors = ["https://sci-hub.test"]
        sh._base_url = "https://sci-hub.test/"
        sh._last_download_time = 0.0

        routes = {
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><iframe src="//cdn.example.com/paper.pdf"></iframe></body></html>',
            ),
            "https://cdn.example.com/paper.pdf": httpx.Response(
                200,
                content=b"%PDF-1.4 fake content here",
                headers={"content-type": "application/pdf"},
            ),
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return routes.get(str(request.url), httpx.Response(404))

        sh._client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
        try:
            result = sh.download("10.1234/test", destination=str(tmp_path))
            assert "err" not in result
            assert result["name"].endswith(".pdf")
            saved = tmp_path / result["name"]
            assert saved.exists()
            assert saved.read_bytes().startswith(b"%PDF-")
        finally:
            sh.close()


class TestTitleNaming:
    def test_sanitize_filename(self) -> None:
        from scihub_cli.client import SciHub

        assert SciHub._sanitize_filename(
            "Classification and review of free PCR primer design software"
        ) == "Classification_and_review_of_free_PCR_primer_design_software.pdf"

    def test_sanitize_filename_strips_special_chars(self) -> None:
        from scihub_cli.client import SciHub

        assert SciHub._sanitize_filename('A "great" paper: part 2') == "A_great_paper_part_2.pdf"

    def test_download_with_title(self, tmp_path) -> None:
        sh = SciHub.__new__(SciHub)
        sh._mirrors = ["https://sci-hub.test"]
        sh._available_mirrors = ["https://sci-hub.test"]
        sh._base_url = "https://sci-hub.test/"
        sh._last_download_time = 0.0

        routes = {
            "https://sci-hub.test/10.1234/test": httpx.Response(
                200,
                text='<html><body><iframe src="//cdn.example.com/paper.pdf"></iframe></body></html>',
            ),
            "https://cdn.example.com/paper.pdf": httpx.Response(
                200,
                content=b"%PDF-1.4 fake content here",
                headers={"content-type": "application/pdf"},
            ),
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return routes.get(str(request.url), httpx.Response(404))

        sh._client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
        try:
            result = sh.download(
                "10.1234/test",
                destination=str(tmp_path),
                title="Classification and review of free PCR primer design software",
            )
            assert result["name"] == "Classification_and_review_of_free_PCR_primer_design_software.pdf"
            saved = tmp_path / result["name"]
            assert saved.exists()
        finally:
            sh.close()
