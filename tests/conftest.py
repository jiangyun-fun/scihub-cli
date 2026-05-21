"""Shared test fixtures for the scihub_cli package."""

from __future__ import annotations

import httpx
import pytest

SCIHUB_IFRAME_HTML = """
<html><body>
<iframe src="//cdn.example.com/paper.pdf"></iframe>
</body></html>
"""

SCIHUB_EMBED_HTML = """
<html><body>
<embed type="application/pdf" src="https://cdn.example.com/paper.pdf">
</body></html>
"""

SCIHUB_OBJECT_HTML = """
<html><body>
<object data="/storage/12ab/paper.pdf" type="application/pdf"></object>
</body></html>
"""

SCHOLAR_HTML = """
<html><body>
<div class="gs_r">
  <div class="gs_ri">
    <h3 class="gs_rt"><a href="https://nature.com/articles/nature12373">A great paper</a></h3>
    <div class="gs_a">Smith J, Doe A - Nature, 2014</div>
  </div>
  <div class="gs_ggs"><a href="https://example.com/paper.pdf"></a></div>
</div>
<div class="gs_r">
  <div class="gs_ri">
    <h3 class="gs_rt"><a href="https://science.org/article">Another paper</a></h3>
    <div class="gs_a">Lee B - Science, 2023</div>
  </div>
</div>
</body></html>
"""

PDF_CONTENT = b"%PDF-1.4\nfake pdf content for testing"


@pytest.fixture()
def client():
    """Provide a SciHub client with mocked HTTP."""
    from scihub_cli.client import SciHub

    sh = SciHub(mirrors=["https://sci-hub.test"])
    yield sh
    sh.close()


@pytest.fixture()
def mock_transport():
    """Create a mock transport with common routes pre-configured."""
    routes: dict[str, httpx.Response] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in routes:
            return routes[url]
        return httpx.Response(404, text="Not mocked")

    transport = httpx.MockTransport(handler)
    return transport, routes
