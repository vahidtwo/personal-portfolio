# B4 bottom-nav overlap — Arabi Pass screenshots

Narrow-phone (390×844) light+dark captures of the web chrome fix: tab bar no longer covers sticky CTAs or the logout dialog.

| File | Theme | State |
|------|-------|-------|
| 01-light-logout.png | light | خروج dialog; tab bar hidden while open |
| 02-dark-logout.png | dark | same |
| 03-light-save.png | light | دارایی‌ها save bar above tab bar |
| 04-dark-save.png | dark | same |
| 05-light-loan-sheet.png | light | افزودن وام sheet sticky save; tab bar hidden |
| 06-dark-loan-sheet.png | dark | same |

Web-only. No Android version bump. STATIC `20261206f`.

```bash
ROOT="$(git rev-parse --show-toplevel)"
HTML="$ROOT/docs/b4-bottom-nav-shots/shot.html"
OUT="$ROOT/docs/b4-bottom-nav-shots"
chrome=google-chrome-stable
for spec in \
  "01-light-logout:light:logout" \
  "02-dark-logout:dark:logout" \
  "03-light-save:light:save" \
  "04-dark-save:dark:save" \
  "05-light-loan-sheet:light:loan" \
  "06-dark-loan-sheet:dark:loan"
do
  IFS=: read -r file theme state <<<"$spec"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=390,844 --screenshot="$OUT/$file.png" \
    "file://$HTML?t=$theme&s=$state"
done
```
