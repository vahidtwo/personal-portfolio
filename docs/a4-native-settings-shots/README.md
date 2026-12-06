# A4 native اعلان‌ها + MCP — Arabi Pass screenshots

Compose-chrome captures (token-matched HTML mock of `SettingsActivity` Notifs/MCP pages) for the A4 PR.
Not device APK captures; for design Pass gate only.

| File | Theme | State |
|------|-------|-------|
| 01-light-main.png | light | تنظیمات main: اعلان‌ها trailing روشن + اپ card with پیشرفته: توکن MCP trailing فعال |
| 02-light-notifs.png | light | اعلان‌ها page: switch + فعال‌سازی + آزمایشی |
| 03-light-mcp.png | light | توکن MCP page: url + ساخت جدید + غیرفعال |
| 04-light-mcp-confirm.png | light | confirm sheet «توکن MCP تازه ساخته شود؟» |
| 05-dark-main.png | dark | main with پیشرفته: توکن MCP trailing فعال |
| 06-dark-notifs.png | dark | اعلان‌ها |
| 07-dark-mcp.png | dark | MCP |
| 08-dark-mcp-confirm.png | dark | MCP regenerate confirm |

Admin stays WebView (`openWeb("/admin")`). No version bump in this PR.

Regenerate from repo parent workspace:

```bash
HTML="…/a4-screenshots/shot.html"
OUT="…/repo/docs/a4-native-settings-shots"
chrome=google-chrome-stable
for spec in \
  "01-light-main:main:light" "02-light-notifs:notifs:light" "03-light-mcp:mcp:light" \
  "04-light-mcp-confirm:confirm:light" "05-dark-main:main:dark" "06-dark-notifs:notifs:dark" \
  "07-dark-mcp:mcp:dark" "08-dark-mcp-confirm:confirm:dark"; do
  IFS=: read -r file state theme <<<"$spec"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=390,720 --screenshot="$OUT/$file.png" \
    "file://$HTML?s=$state&t=$theme"
done
```
