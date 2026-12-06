# A3 native بدهی‌ها — Arabi Pass screenshots

Compose-chrome captures (token-matched HTML mock of `DebtsActivity`) for the A3 PR.
Not device APK captures; for design Pass gate only.

| File | Theme | State |
|------|-------|-------|
| 01-light-list.png | light | summary + next strip + وام row ⋯ menu + یک هزینه |
| 02-light-add-debt.png | light | افزودن وام یا قسط sheet (تومان AmountField, months, due date, reminder chips) |
| 03-light-delete.png | light | delete confirm (عنوان · مبلغ · قسط مانده) |
| 04-light-empty.png | light | first-empty welcome + افزودن وام یا قسط / افزودن هزینهٔ ماهانه |
| 05-dark-list.png | dark | summary + next strip + وام row ⋯ menu + یک هزینه |
| 06-dark-add-debt.png | dark | افزودن وام یا قسط sheet |
| 07-dark-delete.png | dark | delete confirm |
| 08-dark-empty.png | dark | first-empty welcome |
| 09-light-add-expense.png | light | افزودن هزینهٔ ماهانه sheet (تومان) |
| 10-dark-add-expense.png | dark | افزودن هزینهٔ ماهانه sheet |

Salary «مانده از حقوق» stays masked until eye tap (not a separate Pass frame). Payment history stays in-row on the real screen.

Regenerate from repo parent workspace:

```bash
HTML="…/a3-screenshots/shot.html"
OUT="…/repo/docs/a3-native-debts-shots"
chrome=google-chrome-stable
for spec in \
  "01-light-list:list:light" "02-light-add-debt:add-debt:light" "03-light-delete:delete:light" \
  "04-light-empty:empty:light" "05-dark-list:list:dark" "06-dark-add-debt:add-debt:dark" \
  "07-dark-delete:delete:dark" "08-dark-empty:empty:dark" \
  "09-light-add-expense:add-expense:light" "10-dark-add-expense:add-expense:dark"; do
  IFS=: read -r file state theme <<<"$spec"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=390,720 --screenshot="$OUT/$file.png" \
    "file://$HTML?s=$state&t=$theme"
done
```