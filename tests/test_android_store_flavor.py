"""Both flavors lack an installer. Only the direct flavor offers browser downloads."""
import glob
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android" / "app"
A = "{http://schemas.android.com/apk/res/android}"
INSTALL = "android.permission.REQUEST_INSTALL_PACKAGES"


def _merged(variant):
    hits = glob.glob(str(APP / "build/intermediates/merged_manifests" / variant / "*" / "AndroidManifest.xml"))
    if not hits:
        pytest.skip(f"no merged manifest for {variant}; run the Android build first")
    return ET.parse(hits[0]).getroot()


def _perms(root):
    return {e.get(A + "name") for e in root.iter("uses-permission")}


def _providers(root):
    return {e.get(A + "authorities") for e in root.iter("provider")}


@pytest.mark.parametrize("variant", ["storeRelease", "directRelease", "directQa"])
def test_merged_manifest_has_no_installer(variant):
    manifest = _merged(variant)
    assert manifest.get("package") == "app.myinventory"
    assert {"android.permission.RECEIVE_SMS", "android.permission.INTERNET"} <= _perms(manifest)
    assert INSTALL not in _perms(manifest)
    assert "app.myinventory.updates" not in _providers(manifest)


def test_flavors_declared_and_main_manifest_has_no_installer():
    gradle = (APP / "build.gradle.kts").read_text()
    assert re.search(r'create\("direct"\)\s*\{[^}]*isDefault = true[^}]*IN_APP_UPDATES", "true"', gradle)
    assert re.search(r'create\("store"\)\s*\{[^}]*IN_APP_UPDATES", "false"', gradle)
    assert 'applicationIdSuffix' not in gradle and 'versionNameSuffix' not in gradle
    manifest = ET.parse(APP / "src/main/AndroidManifest.xml").getroot()
    assert INSTALL not in _perms(manifest)
    assert "${applicationId}.updates" not in _providers(manifest)


def test_update_download_hands_off_to_browser_from_native_screens():
    source = APP / "src/main/java/app/myinventory"
    notifier = (source / "UpdateNotifier.kt").read_text()
    home = (source / "HomeActivity.kt").read_text()
    settings = (source / "SettingsActivity.kt").read_text()
    assert "updateNotifier.onHomeVisible()" in home
    assert "UpdateNotifier" not in (source / "MainActivity.kt").read_text()
    assert "val url = info?.let { UpdateCheck.resolveDownloadUrl(base, it.url, httpHost) }" in notifier
    assert "onPrimary = { if (openInBrowser(url)) snooze() }" in notifier
    assert "Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE)" in notifier
    assert "UpdateNotifier" not in settings
    assert "main.postDelayed(nextCheck, delay)" in notifier
    assert 'android:fontFamily="@font/vazirmatn"' in (APP / "src/main/res/layout/update_sheet.xml").read_text()
    theme = (source / "ui/theme/Theme.kt").read_text()
    assert "LocalContentColor provides scheme.onBackground" in theme


def test_direct_apk_path_unchanged():
    docker = (ROOT / "android/Dockerfile").read_text()
    assert "apk/direct/release/app-release.apk /src/out/my-inventory.apk" in docker
    assert "/src/out/my-inventory-store.apk" in docker


def test_sms_is_opt_in_with_persian_explanation():
    d = APP / "src/main/java/app/myinventory"
    prefs = (d / "SmsPrefs.kt").read_text()
    assert "getBoolean(KEY_ENABLED, false)" in prefs
    assert "fun isActive(c: Context): Boolean = isEnabledPref(c) && permissionGranted(c)" in prefs
    assert "SmsPrefs.isActive(context)" in (d / "SmsReceiver.kt").read_text()
    main = (d / "MainActivity.kt").read_text()
    assert "RECEIVE_SMS" not in main
    settings = (d / "SmsSettingsActivity.kt").read_text()
    assert "if (!wantOn) { SmsPrefs.setEnabled(this, false)" in settings
    assert settings.count("Manifest.permission.RECEIVE_SMS), REQ_SMS") == 1
    sheet = settings.split("private fun showPrePermissionSheet")[1].split("override fun")[0]
    assert "خودکار ثبت" in sheet and "اجازه" in sheet and "فعلاً نه" in sheet
    assert sheet.index("requestPermissions") > sheet.index("به سایت فرستاده")
