# A6 drop WebView shell — Arabi Pass screenshots

Compose-chrome captures (token-matched HTML mock of `SettingsActivity` اپ card with **مدیریت**) for the A6 PR.
Not device APK captures; for design Pass gate only.

| File | Theme | State |
|------|-------|-------|
| 01-light-admin.png | light | تنظیمات main: اپ card with مدیریت · تنها صفحهٔ وب باقی‌مانده |
| 02-dark-admin.png | dark | same admin row |

A1–A5 NATIVE flags stay true. `WEBVIEW_ADMIN_ONLY=true`. Admin `/admin` + optional force-web (خودرو) remain. No version bump in this PR.

Regenerate from repo parent workspace:

```bash
HTML="…/a6-screenshots/shot.html"
OUT="…/repo/docs/a6-webview-admin-shots"
chrome=google-chrome-stable
for spec in "01-light-admin:light" "02-dark-admin:dark"; do
  IFS=: read -r file theme <<<"$spec"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=390,720 --screenshot="$OUT/$file.png" \
    "file://$HTML?t=$theme"
done
```
