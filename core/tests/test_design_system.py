"""The web interface serves the design system of docs/design-system/ (the
reference) from its static folder: both copies must stay identical, and
nothing may come from the Internet."""

import re
from pathlib import Path

import pytest

from osmiracore.web.templating import STATIC_DIR

DESIGN_SYSTEM = Path(__file__).parents[2] / "docs" / "design-system"
COPIES = ["fonts.css", "tokens.css", "components.css"]  # in loading order


@pytest.mark.parametrize("name", COPIES)
def test_static_copy_matches_the_design_system(name):
    assert (STATIC_DIR / name).read_bytes() == (DESIGN_SYSTEM / name).read_bytes(), (
        f"web/static/{name} differs from docs/design-system/{name}: copy the reference again"
    )


@pytest.mark.parametrize("name", COPIES)
def test_design_system_loads_nothing_from_the_internet(name):
    css = (STATIC_DIR / name).read_text()
    assert "http:" not in css and "https:" not in css and "@import" not in css


def test_every_font_file_is_served():
    css = (STATIC_DIR / "fonts.css").read_text()
    fonts = re.findall(r'url\("([^"]+)"\)', css)
    assert len(fonts) == 5
    for font in fonts:
        assert (STATIC_DIR / font).is_file(), font


def test_pages_load_the_design_system_before_style_css(client):
    page = client.get("/nodes").text
    positions = [page.index(f"/static/{name}?v=") for name in [*COPIES, "style.css"]]
    assert positions == sorted(positions)
    assert client.get("/static/fonts/Inter-Regular.woff2").status_code == 200
