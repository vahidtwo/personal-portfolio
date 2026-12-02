"""Daily-spend amount chips (amount-input.js) are client-side; test the pure helpers with node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parent.parent / "app" / "static" / "amount-input.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _run(expr: str):
    code = f"const m = require({json.dumps(str(JS))}); console.log(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_no_chip_above_100x_the_typed_value_from_1000_up():
    for typed in ("150000", "1000", "1234.5", "1500000000"):
        opts = _run(f"m.chipOptions({json.dumps(typed)})")
        for o in opts:
            assert float(o["plain"]) <= float(typed) * 100, (typed, o)


def test_typed_150000_never_offers_150_million_or_more():
    opts = _run('m.chipOptions("150000")')
    assert all(float(o["plain"]) < 150_000_000 for o in opts)
    assert [o["label"] for o in opts] == ["۱٫۵ میلیون تومان", "۱۵ میلیون تومان"]


def test_amount_in_words_labels():
    assert _run("m.amountInWords(150000)") == "۱۵۰ هزار تومان"
    assert _run("m.amountInWords(1500000)") == "۱٫۵ میلیون تومان"
    assert _run("m.amountInWords(2000000000)") == "۲ میلیارد تومان"
    assert _run("m.amountInWords(950)") == "۹۵۰ تومان"
    assert _run("m.amountInWords(0)") == ""


def test_zero_or_empty_has_no_chips_and_persian_input_parses():
    assert _run('m.chipOptions("")') == []
    assert _run('m.chipOptions("0")') == []
    assert _run('m.plainNumber("۱۵۰٬۰۰۰")') == "150000"


def test_under_1000_offers_exactly_one_thousand_times_chip():
    assert _run('m.chipOptions("150")') == [{"plain": "150000", "label": "۱۵۰ هزار تومان"}]
    assert _run('m.chipOptions("999")') == [{"plain": "999000", "label": "۹۹۹ هزار تومان"}]
    assert _run('m.chipOptions("2.5")') == [{"plain": "2500", "label": "۲٫۵ هزار تومان"}]
    assert len(_run('m.chipOptions("1000")')) == 2 and all(
        float(o["plain"]) <= 100_000 for o in _run('m.chipOptions("1000")'))


def test_words_line_uses_approx_sign_only_when_rounded():
    assert _run("m.amountWordsLine(1234567)") == "≈ ۱٫۲۳ میلیون تومان"
    assert _run("m.amountWordsLine(1234)") == "≈ ۱٫۲۳ هزار تومان"
    assert _run("m.amountWordsLine(150000)") == "= ۱۵۰ هزار تومان"
    assert _run("m.amountWordsLine(1500000)") == "= ۱٫۵ میلیون تومان"
    assert _run("m.amountWordsLine(1230000)") == "= ۱٫۲۳ میلیون تومان"
    assert _run("m.amountWordsLine(950)") == "= ۹۵۰ تومان"
    assert _run("m.amountWordsLine(0)") == ""


def test_rounded_chip_labels_carry_approx_sign():
    labels = [o["label"] for o in _run('m.chipOptions("1234567")')]
    assert labels == ["≈ ۱۲٫۳۵ میلیون تومان", "≈ ۱۲۳٫۴۶ میلیون تومان"]
    assert [o["label"] for o in _run('m.chipOptions("150000")')] == ["۱٫۵ میلیون تومان", "۱۵ میلیون تومان"]
    assert _run('m.chipOptions(m.plainNumber("۱٫۵"))') == [{"plain": "1500", "label": "۱٫۵ هزار تومان"}]  # ٫ is a decimal point


def test_no_chips_when_a_decimal_separator_is_typed():
    for typed in ("1500.5", "۱۵۰۰٫۵", "1500/5", "۱٬۵۰۰٫۵"):
        assert _run(f"m.suggestionsFor({json.dumps(typed)})") == [], typed


def test_integer_inputs_still_get_correct_chips():
    want = ["۱۵ هزار تومان", "۱۵۰ هزار تومان"]
    for typed in ("1,500", "۱۵۰۰", "۱٬۵۰۰", "1500"):
        opts = _run(f"m.suggestionsFor({json.dumps(typed)})")
        assert [o["label"] for o in opts] == want and [o["plain"] for o in opts] == ["15000", "150000"], typed


def _type_keys(text: str):
    """Per-key typing through the same repaint the input handler uses (reformat), caret included."""
    code = (f"const m = require({json.dumps(str(JS))});let v='',c=0;"
            f"for (const k of [...{json.dumps(text)}]) {{ v=v.slice(0,c)+k+v.slice(c); c+=1; const r=m.reformat(v,c); v=r.value; c=r.caret; }}"
            "console.log(JSON.stringify({shown:v, caret:c, submitted:m.plainNumber(v)}));")
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


@pytest.mark.parametrize("typed,shown,submitted", [
    ("1500.5", "۱٬۵۰۰٫۵", "1500.5"),       # was «۱۵٬۰۰۵٫» / 15005: the caret jumped before the new «٫»
    ("۱۵۰۰٫۵", "۱٬۵۰۰٫۵", "1500.5"),
    ("1,500.25", "۱٬۵۰۰٫۲۵", "1500.25"),
    ("150000", "۱۵۰٬۰۰۰", "150000"),
])
def test_per_key_typing_keeps_the_decimal_and_submits_what_was_typed(typed, shown, submitted):
    out = _type_keys(typed)
    assert (out["shown"], out["submitted"]) == (shown, submitted)
    assert out["caret"] == len(out["shown"])  # caret stays at the end while typing


def test_caret_stays_after_the_same_digit_on_a_mid_edit():
    assert _run('m.reformat("12٬500", 2)') == {"value": "۱۲٬۵۰۰", "caret": 2}
    assert _run('m.reformat("1500.", 5)') == {"value": "۱٬۵۰۰٫", "caret": 6}


def test_prevented_submit_restores_persian_grouped_digits():
    """amount-input strips to Latin on submit so the server gets ASCII; if another listener
    preventDefaults (validation, a confirm step, an in-place fetch), the field is painted again."""
    js = r"""
    const JS = process.argv[1];
    function field(start) {
      const input = { value: start, dataset: {}, form: null, selectionStart: 0,
                      addEventListener() {}, setSelectionRange() {} };
      const handlers = [];
      const form = {
        dataset: {},
        querySelectorAll(sel) { return String(sel).includes("[data-thousands]") || String(sel).includes("data-thousands") ? [input] : []; },
        addEventListener(type, fn) { if (type === "submit") handlers.push(fn); },
      };
      input.form = form;
      global.document = {
        activeElement: null,
        querySelectorAll(sel) { return sel === "[data-thousands]" ? [input] : []; },
      };
      delete require.cache[require.resolve(JS)];
      require(JS);
      return { input, form, handlers };
    }
    function fire(handlers, prevent) {
      const ev = { type: "submit", defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
      let during = null;
      handlers.push(function (e) { if (prevent) e.preventDefault(); during = ev.targetValue; });
      // The first handler is the stripper; give it a way to... actually capture after all sync handlers
      // by wrapping: we snapshot input.value in our listener, which runs after the stripper.
      const snap = { during: null };
      const user = handlers.pop();
      handlers.push(function (e) { snap.during = inputRef.value; user(e); });
      var inputRef = currentInput;
      handlers.forEach((fn) => fn(ev));
      return new Promise((resolve) => setTimeout(() => resolve({ during: snap.during, after: inputRef.value, prevented: ev.defaultPrevented }), 0));
    }
    let currentInput;
    (async () => {
      const a = field("۳۵۰٬۰۰۰٬۰۰۰");
      currentInput = a.input;
      const prevented = await fire(a.handlers, true);
      const b = field("۳۵۰٬۰۰۰٬۰۰۰");
      currentInput = b.input;
      const posted = await fire(b.handlers, false);
      console.log(JSON.stringify({ prevented, posted }));
    })();
    """
    out = subprocess.run(
        ["node", "-e", js, str(JS)], capture_output=True, text=True, check=True
    ).stdout
    data = json.loads(out)
    # In both cases the field is Latin while other listeners (and FormData) run, then
    # painted back. A real navigation would unload before the paint; this document stays.
    for case in ("prevented", "posted"):
        assert data[case]["during"] == "350000000", case
        assert data[case]["after"] == "۳۵۰٬۰۰۰٬۰۰۰", case
    assert data["prevented"]["prevented"] is True
    assert data["posted"]["prevented"] is False
