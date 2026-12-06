"""Native دارایی‌ها tab: static checks on the app source (flag, activity, API paths)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_nav_open_native_assets():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "NATIVE_ASSETS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    home = _read(KT / "HomeActivity.kt")
    assert 'item.key == "assets" && BuildConfig.NATIVE_ASSETS' in home
    assert "AssetsActivity::class.java" in home
    settings = _read(KT / "SettingsActivity.kt")
    assert '"assets"' in settings and "AssetsActivity::class.java" in settings
    spends = _read(KT / "SpendsActivity.kt")
    assert "NATIVE_ASSETS" in spends and "AssetsActivity::class.java" in spends


def test_assets_activity_registered_not_exported():
    m = _read(APP / "src" / "main" / "AndroidManifest.xml")
    block = m[m.index('android:name=".AssetsActivity"'):]
    assert 'android:exported="false"' in block[: block.index("/>")]


def test_assets_uses_api_assets_not_webview_confirm():
    src = _read(KT / "AssetsActivity.kt")
    assert '"/api/assets"' in src and '"/api/custom-assets"' in src
    assert "window.confirm" not in src and "AlertDialog" not in src
    assert "ModalBottomSheet" in src
    assert "NativeSession.post" in src
    assert "NATIVE_DEBTS" not in src
    assert "اولین دارایی‌تان را اضافه کنید" in src
    assert "ارزش امروز (تومان)" in src
    assert "قیمت خرید (تومان، اختیاری)" in src
    assert "AmountField" in src


def test_assets_model_paths():
    model = _read(KT / "assets" / "AssetsModel.kt")
    assert "isAssetsPath" in model and "saveBody" in model
    assert "QUICK_ADDS" in model and "gold_grams" in model
