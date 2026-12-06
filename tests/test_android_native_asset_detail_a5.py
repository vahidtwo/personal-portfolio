"""A5 native asset detail/chart: static checks on the app source + Pass shots."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_prior_native_flags_stay_true():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "NATIVE_ASSET_DETAIL", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_ASSETS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_DEBTS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_NOTIFS_MCP", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SETTINGS", "true")' in g


def test_home_and_assets_open_native_chart():
    home = _read(KT / "HomeActivity.kt")
    assert "NATIVE_ASSET_DETAIL" in home
    assert "AssetDetailChartActivity" in home
    assert "AssetDetailChartModel.isChartableKey" in home
    assets = _read(KT / "AssetsActivity.kt")
    assert "NATIVE_ASSET_DETAIL" in assets
    assert "AssetDetailChartActivity" in assets
    assert "/api/assets/chart" in _read(KT / "AssetDetailChartActivity.kt")


def test_activity_registered_not_exported():
    m = _read(APP / "src" / "main" / "AndroidManifest.xml")
    block = m[m.index('android:name=".AssetDetailChartActivity"'):]
    assert 'android:exported="false"' in block[: block.index("/>")]


def test_chart_activity_has_web_parity_chrome():
    src = _read(KT / "AssetDetailChartActivity.kt")
    for needle in (
        "هفته",
        "ماه",
        "۳ ماه",
        "سال",
        "همه",
        "خط",
        "شمع",
        "قیمت واحد · تومان",
        "بیشترین",
        "کمترین",
        "تغییر",
        "تاریخچهٔ کافی برای نمودار نیست.",
    ):
        assert needle in src
    assert "window.confirm" not in src
    assert "AlertDialog" not in src


def test_model_mirrors_web_ranges():
    model = _read(KT / "assets" / "AssetDetailChartModel.kt")
    assert 'RANGE_LABEL' in model
    assert '"365"' in model and '"all"' in model
    assert "seriesFor" in model and "scrubChip" in model and "chipFrom" in model


def test_a5_pass_shots_exist():
    shots = ROOT / "docs" / "a5-native-asset-detail-shots"
    for name in (
        "01-light-line.png",
        "02-light-candle.png",
        "03-light-year.png",
        "04-dark-line.png",
        "05-dark-candle.png",
        "06-dark-year.png",
    ):
        assert (shots / name).is_file(), name
    readme = (shots / "README.md").read_text(encoding="utf-8")
    assert "قیمت واحد" in readme
    assert "خط" in readme and "شمع" in readme
