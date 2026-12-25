"""Native خرج‌ها tab: static checks on the app source (flag, activity, API paths)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_nav_open_native_spends():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    home = _read(KT / "HomeActivity.kt")
    assert 'item.key == "spending" && BuildConfig.NATIVE_SPENDS' in home
    assert "SpendsActivity::class.java" in home
    settings = _read(KT / "SettingsActivity.kt")
    assert '"spending"' in settings and "SpendsActivity::class.java" in settings


def test_spends_activity_registered_not_exported():
    m = _read(APP / "src" / "main" / "AndroidManifest.xml")
    block = m[m.index('android:name=".SpendsActivity"'):]
    assert 'android:exported="false"' in block[: block.index("/>")]


def test_spends_uses_api_spends_not_webview_confirm():
    src = _read(KT / "SpendsActivity.kt")
    assert '"/api/spends"' in src and '"/api/categories"' in src
    assert "window.confirm" not in src and "AlertDialog" not in src
    assert "ModalBottomSheet" in src
    assert "NativeSession.post" in src


def test_spends_model_paths():
    model = _read(KT / "spends" / "SpendsModel.kt")
    assert "isDailyPath" in model and "monthQuery" in model


def test_native_expenses_add_button_stays_above_the_bottom_tabs():
    src = _read(KT / "SpendsActivity.kt")
    root = src[src.index("private fun SpendsRoot()"):src.index("private fun Skeleton()")]
    assert "MobileWebHeader(mask)" in root
    add_bar = root[root.index("val readyMonth"):root.index('BottomNav("spending")')]
    assert 'enabled = !readyMonth.isFutureMonth' in add_bar
    assert 'form = blankForm(readyMonth)' in add_bar
