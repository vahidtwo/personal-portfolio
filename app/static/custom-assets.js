/* «دارایی دیگر»: add / edit sheet, «⋯» menu, «حذف این دارایی؟» and the 8 s undo toast.
   Works without this file (server-rendered ?custom=… states + plain POSTs); this only adds in-place use. */
(function () {
  var sheet = document.querySelector("[data-custom-sheet]");
  var zeroBox = document.querySelector("[data-custom-zero]");
  var toast = document.querySelector("[data-custom-toast]");
  if (!sheet || !zeroBox) return;
  var NF = window.NumberFa;
  var form = sheet.querySelector("[data-custom-form]");
  var nameInput = sheet.querySelector("#custom-name");
  var valueInput = sheet.querySelector("#custom-value");
  var buyInput = sheet.querySelector("#custom-buy");
  var countEl = sheet.querySelector("[data-custom-count]");
  var zeroForm = zeroBox.querySelector("[data-custom-delete-form]");
  var returnFocus = null, menu = null, toastTimer = null, editing = null;
  var fa = function (s) { return String(s).replace(/\d/g, function (d) { return "۰۱۲۳۴۵۶۷۸۹"[d]; }); };
  var MAX = 40;

  function holdingsDirty() {
    var bar = document.querySelector("[data-save-bar]");
    return bar && !bar.hidden;
  }
  function count() {
    var n = Array.from(nameInput.value).length;
    countEl.textContent = fa(n) + " از " + fa(MAX);
  }
  function setErr(field, msg) {
    var el = sheet.querySelector('[data-custom-err="' + field + '"]');
    var input = field === "name" ? nameInput : (field === "buy_price" ? buyInput : valueInput);
    if (!el) return;
    el.textContent = msg || "";
    el.hidden = !msg;
    if (input) {
      if (msg) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
    }
  }
  // amount-input strips [data-thousands] to Latin on submit; we stay on the page, so paint it back.
  function repaintAmounts() {
    form.querySelectorAll("[data-thousands]").forEach(function (f) { f.dispatchEvent(new Event("blur")); });
  }
  function closeAll() {
    sheet.hidden = true; zeroBox.hidden = true;
    if (returnFocus && document.contains(returnFocus)) returnFocus.focus();
    returnFocus = null;
  }
  function closeOtherDialogs() {
    var open = document.querySelector(".v2-sheet [data-v2-close]");
    if (open) open.click(); // the «افزودن دارایی» picker
  }
  function rowOf(id) { return document.querySelector('[data-custom-row="' + id + '"]'); }

  function openSheet(mode, opts) {
    closeOtherDialogs();
    returnFocus = opts.back || document.activeElement;
    editing = mode === "edit" ? opts.id : null;
    var title = sheet.querySelector("#custom-sheet-title");
    title.textContent = title.getAttribute("data-title-" + mode);
    var submit = form.querySelector('button[type="submit"]');
    submit.textContent = submit.getAttribute("data-label-" + mode);
    form.action = mode === "edit" ? "/assets/custom/" + opts.id : "/assets/custom";
    var row = mode === "edit" ? rowOf(opts.id) : null;
    var group = row ? row.getAttribute("data-group") : (opts.group || "deposit");
    sheet.querySelectorAll('input[name="group_key"]').forEach(function (r) { r.checked = r.value === group; });
    nameInput.value = row ? row.getAttribute("data-name") : "";
    var plain = row ? row.getAttribute("data-value") : ""; // filled only while amounts are shown
    valueInput.value = plain && plain !== "0" ? plain : "";
    valueInput.dispatchEvent(new Event("blur"));
    if (buyInput) {
      buyInput.value = row ? (row.getAttribute("data-buy") || "") : "";
      buyInput.dispatchEvent(new Event("blur"));
    }
    setErr("name", ""); setErr("value_toman", ""); setErr("buy_price", "");
    count();
    sheet.hidden = false;
    (mode === "edit" ? valueInput : nameInput).focus();
  }
  function openZero(id, back) {
    var row = rowOf(id);
    if (!row) return;
    returnFocus = back || document.activeElement;
    zeroBox.querySelector("[data-custom-zero-name]").textContent = row.getAttribute("data-name");
    var shown = row.querySelector(".p6-cval .num");
    var amount = shown ? shown.textContent.trim() : "";
    zeroBox.querySelector("[data-custom-zero-value]").textContent = amount;
    zeroBox.querySelector("[data-custom-zero-amt]").hidden = !amount; // masked: no number, not even an empty one
    zeroForm.action = "/assets/custom/" + id + "/delete";
    sheet.hidden = true;
    zeroBox.hidden = false;
    zeroBox.querySelector("[data-custom-close]").focus();
  }

  // ---- «⋯» menu on a custom row ----
  function closeMenu(focusBack) {
    if (!menu) return;
    menu.el.remove(); menu.btn.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", menu.outside, true);
    if (focusBack) menu.btn.focus();
    menu = null;
  }
  document.querySelectorAll("[data-custom-more]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (menu && menu.btn === btn) { closeMenu(true); return; }
      closeMenu(false);
      var id = btn.getAttribute("data-custom-more"), row = rowOf(id);
      var el = document.createElement("div");
      el.className = "v2-menu"; el.setAttribute("role", "menu"); el.setAttribute("aria-label", btn.getAttribute("aria-label"));
      el.innerHTML = '<button type="button" role="menuitem" data-act="edit">ویرایش</button><button type="button" role="menuitem" class="danger" data-act="del">حذف</button>';
      el.style.insetInlineEnd = "0"; el.style.top = btn.offsetTop + btn.offsetHeight + "px";
      row.appendChild(el);
      btn.setAttribute("aria-expanded", "true");
      var outside = function (e) { if (!el.contains(e.target) && !btn.contains(e.target)) closeMenu(false); };
      document.addEventListener("click", outside, true);
      menu = { el: el, btn: btn, outside: outside };
      el.addEventListener("keydown", function (e) {
        var items = Array.from(el.querySelectorAll("button")), i = items.indexOf(document.activeElement);
        if (e.key === "Escape") { e.preventDefault(); closeMenu(true); }
        if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      });
      el.querySelector("[data-act=edit]").addEventListener("click", function () { closeMenu(false); openSheet("edit", { id: id, back: btn }); });
      el.querySelector("[data-act=del]").addEventListener("click", function () { closeMenu(false); openZero(id, btn); });
      el.querySelector("button").focus();
    });
  });

  document.addEventListener("click", function (e) {
    var add = e.target.closest("[data-custom-add]");
    if (add) { e.preventDefault(); openSheet("add", { group: add.getAttribute("data-custom-add"), back: document.querySelector("[data-v2-add-open]") }); return; }
    var edit = e.target.closest("[data-custom-edit]");
    if (edit) { e.preventDefault(); openSheet("edit", { id: edit.getAttribute("data-custom-edit"), back: edit }); return; }
    var closer = e.target.closest("[data-custom-close]");
    if (closer) { e.preventDefault(); closeAll(); return; }
    if (e.target === sheet || e.target === zeroBox) closeAll();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && (!sheet.hidden || !zeroBox.hidden)) { e.preventDefault(); closeAll(); }
  });
  nameInput.addEventListener("input", function () { count(); if (nameInput.value.trim()) setErr("name", ""); });
  valueInput.addEventListener("input", function () { setErr("value_toman", ""); });
  if (buyInput) buyInput.addEventListener("input", function () { setErr("buy_price", ""); });

  function busy(btn, on) {
    if (on) {
      btn.dataset.idle = btn.innerHTML; btn.disabled = true; btn.classList.add("car-busy");
      btn.innerHTML = '<span class="spin" aria-hidden="true"></span>' + (btn.getAttribute("data-busy") || "");
    } else if (btn.dataset.idle !== undefined) {
      btn.disabled = false; btn.classList.remove("car-busy"); btn.innerHTML = btn.dataset.idle;
    }
  }
  function reload() {
    // a value moved in or out of the totals: reload so totals and the chart line are right
    var hf = document.querySelector("[data-assets-form]");
    if (hf) hf.dispatchEvent(new Event("assets:saved"));
    if (window.location.pathname === "/assets" && !window.location.search) {
      history.replaceState(null, "", "/assets#group-custom");
      window.location.reload();
    } else {
      window.location.assign("/assets#group-custom");
    }
  }
  function post(f, btn) {
    busy(btn, true);
    var body = new FormData(f);
    if (f === form) repaintAmounts();
    return fetch(f.action, { method: "POST", body: body, credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, message: "خطا؛ دوباره امتحان کنید." }; }); })
      .then(function (data) { busy(btn, false); return data; });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var btn = form.querySelector('button[type="submit"]');
    var name = nameInput.value.trim();
    var typed = NF ? NF.normalize(valueInput.value) : valueInput.value;
    var bad = false;
    if (!name) { setErr("name", "نام را وارد کنید."); bad = true; }
    if (typed === null || /^-/.test(typed || "")) { setErr("value_toman", "فقط عدد وارد کنید"); bad = true; }
    else if (typed === "" || Number(typed) === 0) {
      if (editing) { repaintAmounts(); openZero(editing, returnFocus); return; } // «حذف این دارایی؟»
      setErr("value_toman", "ارزش امروز را وارد کنید."); bad = true;
    }
    if (bad) { repaintAmounts(); (sheet.querySelector("[aria-invalid=true]") || nameInput).focus(); return; }
    if (holdingsDirty() && !window.confirm("تغییرهای ذخیره‌نشدهٔ بالای صفحه از بین می‌رود. ادامه می‌دهید؟")) { repaintAmounts(); return; }
    post(form, btn).then(function (data) {
      if (data.ok) { reload(); return; }
      var fields = data.fields || {};
      Object.keys(fields).forEach(function (k) {
        setErr(k === "value_toman" || k === "buy_price" || k === "name" || k === "group_key" ? k : "name", fields[k]);
      });
      if (!Object.keys(fields).length) setErr("value_toman", data.message || "ذخیره نشد؛ دوباره امتحان کنید.");
    }).catch(function () { busy(btn, false); form.submit(); });
  });
  zeroForm.addEventListener("submit", function (e) {
    e.preventDefault();
    if (holdingsDirty() && !window.confirm("تغییرهای ذخیره‌نشدهٔ بالای صفحه از بین می‌رود. ادامه می‌دهید؟")) return;
    post(zeroForm, zeroForm.querySelector('button[type="submit"]'))
      .then(function (data) { if (data.ok) reload(); else closeAll(); })
      .catch(function () { zeroForm.submit(); });
  });
  if (toast) {
    var undoForm = toast.querySelector("[data-custom-undo-form]");
    undoForm.addEventListener("submit", function (e) {
      e.preventDefault();
      post(undoForm, undoForm.querySelector("button")).then(function (data) {
        if (data.ok) reload(); else toast.hidden = true;
      }).catch(function () { undoForm.submit(); });
    });
    if (!toast.hidden) toastTimer = setTimeout(function () { toast.hidden = true; }, 8000);
  }

  count();
  if (!sheet.hidden) nameInput.focus();
  else if (!zeroBox.hidden) zeroBox.querySelector("[data-custom-close]").focus();
})();
