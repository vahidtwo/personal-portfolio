"""Native بدهی‌ها tab: static checks on the app source (flag, activity, API paths)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_nav_open_native_debts():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "NATIVE_DEBTS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_ASSETS", "true")' in g
    home = _read(KT / "HomeActivity.kt")
    assert 'item.key == "debts" && BuildConfig.NATIVE_DEBTS' in home
    assert "DebtsActivity::class.java" in home
    for name in ("SettingsActivity.kt", "SpendsActivity.kt", "AssetsActivity.kt"):
        src = _read(KT / name)
        assert "NATIVE_DEBTS" in src and "DebtsActivity::class.java" in src


def test_debts_activity_registered_not_exported():
    m = _read(APP / "src" / "main" / "AndroidManifest.xml")
    block = m[m.index('android:name=".DebtsActivity"'):]
    assert 'android:exported="false"' in block[: block.index("/>")]


def test_debts_uses_api_not_webview_confirm():
    src = _read(KT / "DebtsActivity.kt")
    assert '"/api/debts"' in src and '"/api/expenses"' in src
    assert "window.confirm" not in src and "AlertDialog" not in src
    assert "ModalBottomSheet" in src
    assert "NativeSession.post" in src
    assert "AmountField" in src
    assert "وام یا قسطی ثبت نشده است" in src
    assert "هزینهٔ ماهانه" in src
    assert "/api/salary" in src
    assert 'LabeledField("سال"' in src
    assert 'LabeledField("ماه"' in src
    assert 'LabeledField("روز"' in src
    assert "تاریخ قسط بعدی" in src


def test_debts_model_paths():
    model = _read(KT / "debts" / "DebtsModel.kt")
    assert "isDebtsPath" in model and "debtBody" in model and "expenseBody" in model
    assert "REMINDER_OPTIONS" in model
