/* Settings → حساب: «دریافت داده‌های من» (one synchronous zip download) and the 3-step «حذف حساب» flow.
   Step 1 explains, step 2 asks for the password and the word «حذف» (checked on the server), step 3 is a
   confirm dialog with «انصراف» focused first. The server does all checking; this file only drives the UI. */
(function () {
  var root = document.getElementById("account-data");
  if (!root) return;
  var csrf = root.getAttribute("data-csrf") || "";
  var $ = function (sel, el) { return (el || root).querySelector(sel); };

  /* ---- export ---- */
  var form = $("[data-export-form]");
  var btn = $("[data-export-btn]");
  var err = $("[data-export-error]");
  var IDLE = "دریافت داده‌های من", BUSY = "در حال آماده‌سازی…", RETRY = "تلاش دوباره";
  var busy = false;

  function setBtn(text, spinning) {
    btn.textContent = "";
    if (spinning) {
      var s = document.createElement("span");
      s.className = "p6-spin";
      s.setAttribute("aria-hidden", "true");
      btn.appendChild(s);
    }
    btn.appendChild(document.createTextNode(text));
  }
  function fileName(res) {
    var m = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") || "");
    return m ? m[1] : "daraiito-data.zip";
  }
  function startExport() {
    if (busy) return;
    busy = true;
    err.hidden = true;
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    setBtn(BUSY, true);
    var body = new URLSearchParams(new FormData(form));
    fetch(form.action, { method: "POST", body: body, credentials: "same-origin", headers: { Accept: "application/zip" } })
      .then(function (res) {
        if (!res.ok) throw new Error("export " + res.status);
        return res.blob().then(function (blob) { return { blob: blob, name: fileName(res) }; });
      })
      .then(function (file) {
        var url = URL.createObjectURL(file.blob);
        var a = document.createElement("a");
        a.href = url; a.download = file.name; a.hidden = true;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
        setBtn(IDLE, false);
      })
      .catch(function () {
        err.hidden = false;
        setBtn(RETRY, false);
        btn.focus();
      })
      .then(function () {
        busy = false;
        btn.disabled = false;
        btn.removeAttribute("aria-busy");
      });
  }
  if (form && btn && err) {
    form.addEventListener("submit", function (e) { e.preventDefault(); startExport(); });
  }

  /* ---- close account ---- */
  var openBtn = $("[data-close-open]");
  if (!openBtn) return;
  var layer = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function steps(n) {
    var s = el("div", "p6-steps");
    s.setAttribute("aria-label", "مرحله " + ["۱", "۲", "۳"][n - 1] + " از ۳");
    for (var i = 1; i <= 3; i++) s.appendChild(el("i", i <= n ? "on" : ""));
    return s;
  }
  function focusables(box) {
    return Array.prototype.slice.call(box.querySelectorAll("button, a[href], input")).filter(function (n) { return !n.disabled && !n.hidden; });
  }
  function trap(box, e) {
    if (e.key === "Escape") { e.preventDefault(); closeFlow(); return; }
    if (e.key !== "Tab") return;
    var f = focusables(box);
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && (document.activeElement === first || !box.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (document.activeElement === last || !box.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
  }
  function mount(box, back, focusEl) {
    unmount();
    document.body.classList.add("sp-locked");
    layer = { box: box, back: back, onKey: function (e) { trap(box, e); } };
    document.addEventListener("keydown", layer.onKey, true);
    document.body.appendChild(back);
    document.body.appendChild(box);
    (focusEl || focusables(box)[0]).focus();
  }
  function unmount() {
    if (!layer) return;
    document.removeEventListener("keydown", layer.onKey, true);
    layer.box.remove();
    layer.back.remove();
    layer = null;
  }
  function closeFlow() {
    unmount();
    document.body.classList.remove("sp-locked");
    openBtn.focus();
  }
  function scrim() {
    var s = el("div", "p6-scrim");
    s.setAttribute("aria-hidden", "true");
    s.addEventListener("click", closeFlow);
    return s;
  }
  function sheet(titleId, title, n) {
    var box = el("section", "p6-sheet");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", titleId);
    var handle = el("div", "p6-handle");
    handle.setAttribute("aria-hidden", "true");
    var head = el("div", "p6-shead");
    var h = el("h2", null, title);
    h.id = titleId;
    var x = el("button", "v2-x", "×");
    x.type = "button";
    x.setAttribute("aria-label", "بستن");
    x.addEventListener("click", closeFlow);
    head.appendChild(h); head.appendChild(x);
    box.appendChild(handle); box.appendChild(steps(n)); box.appendChild(head);
    return box;
  }
  function row(btns) {
    var r = el("div", "p6-btnrow");
    btns.forEach(function (b) { r.appendChild(b); });
    return r;
  }
  function button(text, cls, handler) {
    var b = el("button", "btn " + cls, text);
    b.type = "button";
    b.addEventListener("click", handler);
    return b;
  }

  function stepOne() {
    var box = sheet("acct-close-1", "حذف حساب", 1);
    var body = el("div", "p6-close");
    body.appendChild(el("p", "p6-close-text", "همهٔ دارایی‌ها، بدهی‌ها، خرج‌ها و تنظیمات شما پاک می‌شود. قبلش می‌توانید داده‌هایتان را دریافت کنید."));
    var link = el("a", "btn v2-ghost p6-close-link", "دریافت داده‌ها");
    link.href = "#data-export";
    link.addEventListener("click", function (e) {
      e.preventDefault();
      closeFlow();
      root.scrollIntoView({ block: "start" });
      btn.focus();
    });
    var cancel = button("انصراف", "v2-ghost", closeFlow);
    var next = button("ادامه", "btn-danger", stepTwo);
    body.appendChild(link);
    body.appendChild(row([cancel, next]));
    box.appendChild(body);
    mount(box, scrim(), next);
  }

  function field(id, label, type, dir) {
    var wrap = el("div");
    var l = el("label", "lbl", label);
    l.setAttribute("for", id);
    var inp = el("input", "p6-inp");
    inp.id = id; inp.type = type; inp.autocomplete = type === "password" ? "current-password" : "off";
    if (dir) inp.setAttribute("dir", dir);
    var msg = el("span", "v2-err");
    msg.id = id + "-err"; msg.hidden = true;
    wrap.appendChild(l); wrap.appendChild(inp); wrap.appendChild(msg);
    return { wrap: wrap, input: inp, msg: msg };
  }
  function showError(f, text) {
    f.msg.textContent = text; f.msg.hidden = false;
    f.msg.setAttribute("role", "alert");
    f.input.setAttribute("aria-invalid", "true");
    f.input.setAttribute("aria-describedby", f.msg.id);
  }
  function clearError(f) {
    f.msg.hidden = true; f.msg.textContent = "";
    f.input.removeAttribute("aria-invalid"); f.input.removeAttribute("aria-describedby");
  }
  function post(url, data) {
    var body = new URLSearchParams(data);
    body.set("csrf", csrf);
    return fetch(url, { method: "POST", body: body, credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (j) { return { status: res.status, json: j }; }); });
  }

  function stepTwo() {
    var box = sheet("acct-close-2", "تأیید هویت", 2);
    var body = el("div", "p6-close");
    var pw = field("acct-close-pw", "رمز عبور فعلی", "password", "ltr");
    var word = field("acct-close-word", "برای تأیید بنویسید «حذف»", "text", "rtl");
    var back = button("بازگشت", "v2-ghost", stepOne);
    var next = button("ادامه", "btn-danger", go);
    body.appendChild(pw.wrap); body.appendChild(word.wrap); body.appendChild(row([back, next]));
    box.appendChild(body);
    mount(box, scrim(), pw.input);
    [pw, word].forEach(function (f) {
      f.input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); go(); } });
    });
    function go() {
      clearError(pw); clearError(word);
      var data = { password: pw.input.value, confirm: word.input.value.trim() };
      if (!data.password) { showError(pw, "رمز عبور نادرست است."); pw.input.focus(); return; }
      next.disabled = true;
      post("/profile/close/check", data).then(function (r) {
        next.disabled = false;
        if (r.json && r.json.ok) { stepThree(data); return; }
        var target = r.json && r.json.field === "confirm" ? word : pw;
        showError(target, (r.json && r.json.error) || "ذخیره نشد؛ دوباره بزنید");
        target.input.focus();
      }).catch(function () {
        next.disabled = false;
        showError(pw, "ذخیره نشد؛ دوباره بزنید");
      });
    }
  }

  function stepThree(data) {
    var box = el("section", "v2-dlg p6-final");
    box.setAttribute("role", "alertdialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "acct-close-3");
    box.setAttribute("aria-describedby", "acct-close-3d");
    var h = el("h2", null, "مطمئنید می‌خواهید حسابتان حذف شود؟");
    h.id = "acct-close-3";
    var p = el("p", null, "بلافاصله از حساب خارج می‌شوید و داده‌هایتان تا ۷ روز برای بازگردانی نگه داشته می‌شود.");
    p.id = "acct-close-3d";
    var msg = el("p", "v2-err");
    msg.hidden = true; msg.setAttribute("role", "alert");
    var cancel = button("انصراف", "btn-primary", closeFlow);
    var ok = button("حذف حساب", "btn-danger", function () {
      ok.setAttribute("aria-disabled", "true"); ok.disabled = true; msg.hidden = true;
      post("/profile/close", data).then(function (r) {
        if (r.json && r.json.ok) { window.location.assign(r.json.redirect || "/account/closed"); return; }
        ok.disabled = false; ok.removeAttribute("aria-disabled");
        msg.textContent = (r.json && r.json.error) || "ذخیره نشد؛ دوباره بزنید";
        msg.hidden = false;
      }).catch(function () {
        ok.disabled = false; ok.removeAttribute("aria-disabled");
        msg.textContent = "ذخیره نشد؛ دوباره بزنید"; msg.hidden = false;
      });
    });
    var actions = el("div", "v2-actions");
    actions.appendChild(cancel); actions.appendChild(ok);
    box.appendChild(steps(3)); box.appendChild(h); box.appendChild(p); box.appendChild(msg); box.appendChild(actions);
    var back = el("div", "v2-dlg-back");
    back.setAttribute("aria-hidden", "true");
    mount(box, back, cancel);
  }

  openBtn.addEventListener("click", stepOne);
})();
