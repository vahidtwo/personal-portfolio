# A5 native asset detail/chart — Arabi Pass screenshots

Compose-chrome captures (token-matched HTML mock of `AssetDetailChartActivity`) for the A5 PR.
Not device APK captures; for design Pass gate only.

| File | Theme | State |
|------|-------|-------|
| 01-light-line.png | light | خط + ماه, قیمت واحد · تومان |
| 02-light-candle.png | light | شمع mode |
| 03-light-year.png | light | بازه سال |
| 04-dark-line.png | dark | خط + ماه |
| 05-dark-candle.png | dark | شمع |
| 06-dark-year.png | dark | سال |

Matches live web `#asset-chart-sheet`: ranges هفته/ماه/۳ ماه/سال/همه, modes خط/شمع, hero %, foot بیشترین/کمترین/تغییر.
No version bump in this PR. A1–A4 NATIVE flags stay true. A6 not started.

Regenerate from repo parent workspace:

```bash
HTML="…/a5-screenshots/shot.html"
OUT="…/repo/docs/a5-native-asset-detail-shots"
chrome=google-chrome-stable
for spec in \
  "01-light-line:line:30:light" "02-light-candle:candle:30:light" "03-light-year:line:365:light" \
  "04-dark-line:line:30:dark" "05-dark-candle:candle:30:dark" "06-dark-year:line:365:dark"; do
  IFS=: read -r file mode range theme <<<"$spec"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=390,720 --screenshot="$OUT/$file.png" \
    "file://$HTML?m=$mode&r=$range&t=$theme"
done
```
