/* Leave warning for forms marked data-leave-warn (the daily spend form).
   Dirty only after a real user input/change (or markDirty). Programmatic .value writes
   do not fire those events, so month AJAX / date init / category restore never warn alone.
   Submitting the form never warns. LeaveGuard.clear() resets after a successful save. */
(function () {
  "use strict";

  var forms = Array.prototype.slice.call(document.querySelectorAll("form[data-leave-warn]"));
  if (!forms.length) return;

  var dirty = new WeakMap();
  var submitting = false;

  function isDirty(form) {
    return !!dirty.get(form);
  }

  function markDirty(form) {
    if (form) dirty.set(form, true);
  }

  function clear(form) {
    if (form) {
      dirty.set(form, false);
      return;
    }
    forms.forEach(function (f) { dirty.set(f, false); });
  }

  forms.forEach(function (form) {
    dirty.set(form, false);
    form.addEventListener("input", function () { markDirty(form); });
    form.addEventListener("change", function () { markDirty(form); });
    form.addEventListener("submit", function (event) {
      // pwa.js cancels submits while offline (capture phase, so it already ran); then we still warn.
      submitting = !event.defaultPrevented;
    });
  });

  window.addEventListener("pageshow", function () { submitting = false; });

  window.addEventListener("beforeunload", function (event) {
    if (submitting) return;
    for (var i = 0; i < forms.length; i++) {
      var form = forms[i];
      if (!form.hasAttribute("data-leave-warn")) continue;
      if (isDirty(form)) {
        event.preventDefault();
        event.returnValue = ""; // older Chrome / WebView need returnValue set
        return "";
      }
    }
  });

  var api = { formDirty: isDirty, markDirty: markDirty, clear: clear };
  window.LeaveGuard = api;
  window.__leaveGuard = api;
})();
