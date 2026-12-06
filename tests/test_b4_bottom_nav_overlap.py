"""B4: bottom tab bar must not cover sticky CTAs or the logout dialog on narrow phones."""
from pathlib import Path

from app.config import STATIC_ASSET_VERSION

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
CSS = (STATIC / "style.css").read_text(encoding="utf-8")


def _mobile_nav_block() -> str:
    block = CSS[CSS.index("Main navigation (Phase 1") :]
    return block[block.index("@media (max-width: 899px) {") :]


def test_sticky_ctas_stack_above_main_nav():
    """Save bar + spend add-bar must paint above the tab bar (z-index 55)."""
    assert ".assets-save-bar { display: flex; align-items: center; gap: 10px; z-index: 56; }" in CSS
    mobile = _mobile_nav_block()
    # fixed spend add-bar (not the desktop display:none rule)
    assert any(
        "z-index:56" in chunk and "position:fixed" in chunk
        for chunk in CSS.split(".sp-addbar{")[1:]
    )
    assert "z-index: 55" in mobile  # nav stays 55


def test_overlays_hide_main_nav_on_narrow():
    mobile = _mobile_nav_block()
    for sel in (
        "body:has(.v2-dlg) .main-nav",
        "body:has(.dv-scrim:not([hidden])) .main-nav",
        "body:has(.sp-scrim:not([hidden])) .main-nav",
        "body:has(.sp-form.open) .main-nav",
    ):
        assert sel in mobile
    assert "transform: translateY(110%); visibility: hidden;" in mobile
    assert "overflow: hidden;" in mobile  # nav labels must not paint over CTAs


def test_logout_dialog_clears_home_indicator():
    dlg = CSS[CSS.index(".v2-dlg{") : CSS.index(".v2-dlg{") + 280]
    assert "calc(16px + env(safe-area-inset-bottom))" in dlg
    assert STATIC_ASSET_VERSION >= "20261206f"
