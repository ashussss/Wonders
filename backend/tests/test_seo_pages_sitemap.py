import re
from pathlib import Path

import pseo

SEO_JS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "seoPages.js"
LANDINGS_JS = SEO_JS.with_name("seoLandings.js")


def _keys(block_name: str, file: Path = SEO_JS) -> set:
    src = file.read_text()
    block = src.split(f"export const {block_name} = {{", 1)[1]
    # top-level keys are indented by exactly two spaces
    return set(re.findall(r'^  "?([a-z0-9-]+)"?: \{', block.split("\n};", 1)[0], re.M))


def test_sitemap_lists_every_compare_and_tool_page():
    pages = set(pseo.SEO_PAGES)
    for k in _keys("COMPARE"):
        assert f"/compare/{k}" in pages, k
    for k in _keys("TOOLS"):
        assert f"/tools/{k}" in pages, k
    assert {"/compare", "/tools", "/webinar-attendance"} <= pages
    assert len(pages) == len(pseo.SEO_PAGES)


def test_sitemap_lists_every_use_case_and_platform_page():
    pages = set(pseo.SEO_PAGES)
    for k in _keys("USE_CASES", LANDINGS_JS):
        assert f"/use-cases/{k}" in pages, k
    for k in _keys("PLATFORMS", LANDINGS_JS):
        assert f"/integrations/{k}" in pages, k
    assert {"/use-cases", "/integrations"} <= pages


def test_sitemap_has_no_trailing_slashes_or_noindex_pages():
    for p in pseo.SEO_PAGES:
        assert p == "/" or not p.endswith("/"), p
        assert not p.startswith("/embed/"), p
