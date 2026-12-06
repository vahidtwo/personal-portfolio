(function (root) {
  "use strict";

  const RANGE_LABEL = { "7": "این هفته", "30": "این ماه", "90": "۳ ماه", "365": "این سال", all: "کل دوره" };
  const FA = "۰۱۲۳۴۵۶۷۸۹";
  const toFa = (t) => String(t).replace(/\d/g, (d) => FA[d]);

  /** Hero chip from first→last close of the visible series (or scrub end). */
  function chipFrom(first, last) {
    if (!(first > 0) || !Number.isFinite(last)) return { kind: "flat", label: "—", pct: null };
    const pct = ((last - first) / Math.abs(first)) * 100;
    const rounded = Math.round(pct * 100) / 100;
    if (Math.abs(rounded) < 0.005) return { kind: "flat", label: "۰٪", pct: 0 };
    const fmtPct = (p) => {
      const a = Math.abs(p);
      const r = Math.round(a * 10) / 10;
      return String(r).replace(/\d/g, (d) => FA[d]) + "٪";
    };
    if (rounded > 0) return { kind: "up", label: "▲ " + fmtPct(rounded), pct: rounded };
    return { kind: "down", label: "▼ " + fmtPct(-rounded), pct: rounded };
  }

  /**
   * Client range filter for the asset detail sheet.
   * - 7/30/90 → daily bars inside the last N days
   * - 365 (سال) → weekly when ≥2 bars, else daily; cutoff ≈ last 365 days
   * - all (همه) → full weekly when ≥2 bars, else full daily series from the payload
   * Hero % is always first→last of this returned series (or scrub to hover close).
   */
  function seriesFor(asset, range, nowMs) {
    const weekly = (asset && asset.weekly) || [];
    const daily = (asset && asset.daily) || [];
    const useWeekly = range === "365" || range === "all";
    const src = useWeekly && weekly.length >= 2 ? weekly : daily;
    if (!src.length) return [];
    if (range === "all") return src.slice();
    const days = Number(range);
    if (!Number.isFinite(days) || days <= 0) return src.slice();
    const cutoff = (nowMs || Date.now()) - days * 86400000;
    let start = src.findIndex((b) => b.t >= cutoff);
    if (start < 0) start = Math.max(0, src.length - 2);
    start = Math.min(start, Math.max(0, src.length - 2));
    return src.slice(start);
  }

  /** TradingView-style scrub: change from range first close to hovered bar close. */
  function scrubChip(bars, hoverIndex) {
    if (!bars || bars.length < 2) return chipFrom(NaN, NaN);
    const first = bars[0].c;
    const end =
      hoverIndex != null && hoverIndex >= 0 && hoverIndex < bars.length
        ? bars[hoverIndex].c
        : bars[bars.length - 1].c;
    return chipFrom(first, end);
  }

  const api = { chipFrom: chipFrom, seriesFor: seriesFor, scrubChip: scrubChip, RANGE_LABEL: RANGE_LABEL };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) root.AssetDetailChart = api;

  const sheet = typeof document !== "undefined" ? document.getElementById("asset-chart-sheet") : null;
  const canvas = typeof document !== "undefined" ? document.getElementById("asset-chart-canvas") : null;
  const plot = typeof document !== "undefined" ? document.getElementById("asset-chart-plot") : null;
  const emptyEl = typeof document !== "undefined" ? document.getElementById("asset-chart-empty") : null;
  const readout = typeof document !== "undefined" ? document.getElementById("asset-chart-readout") : null;
  if (!sheet || !canvas || !plot) return;

  const state = { key: null, range: "30", mode: "line", hover: null, scrubbing: false, payload: null };

  function loadPayload() {
    const el = document.getElementById("asset-detail-chart-data");
    if (!el) return { now: Date.now(), assets: {} };
    try {
      return JSON.parse(el.textContent || "{}") || { now: Date.now(), assets: {} };
    } catch (_) {
      return { now: Date.now(), assets: {} };
    }
  }

  function fmtPrice(n) {
    if (window.NumberFa && window.NumberFa.format) return window.NumberFa.format(n, 0);
    return toFa(Math.round(n).toLocaleString("en-US"));
  }

  function fmtPct(pct) {
    const a = Math.abs(pct);
    const rounded = Math.round(a * 10) / 10;
    if (window.NumberFa && window.NumberFa.format) return window.NumberFa.format(rounded, 1) + "٪";
    return toFa(String(rounded)) + "٪";
  }

  function chipFromUi(first, last) {
    if (!(first > 0) || !Number.isFinite(last)) return { kind: "flat", label: "—", pct: null };
    const pct = ((last - first) / Math.abs(first)) * 100;
    const rounded = Math.round(pct * 100) / 100;
    if (Math.abs(rounded) < 0.005) return { kind: "flat", label: "۰٪", pct: 0 };
    if (rounded > 0) return { kind: "up", label: "▲ " + fmtPct(rounded), pct: rounded };
    return { kind: "down", label: "▼ " + fmtPct(-rounded), pct: rounded };
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function mc(name) {
    const rootEl = document.documentElement;
    return getComputedStyle(rootEl).getPropertyValue(name).trim() || cssVar(name);
  }

  function currentBars() {
    if (!state.key || !state.payload) return [];
    const asset = state.payload.assets[state.key];
    if (!asset) return [];
    const nowMs = state.payload.now || Date.now();
    return seriesFor(asset, state.range, nowMs);
  }

  function draw(bars) {
    const wrap = plot;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = wrap.clientWidth || 320;
    const h = wrap.clientHeight || 260;
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const pad = { t: 16, r: 12, b: 28, l: 12 };
    const plotW = w - pad.l - pad.r;
    const plotH = h - pad.t - pad.b;
    const highs = bars.map((b) => b.h);
    const lows = bars.map((b) => b.l);
    let mn = Math.min.apply(null, lows);
    let mx = Math.max.apply(null, highs);
    if (mn === mx) {
      mn *= 0.99;
      mx *= 1.01;
    }
    const span = mx - mn || 1;
    mn -= span * 0.06;
    mx += span * 0.06;

    const n = bars.length;
    const xAt = (i) => pad.l + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW);
    const yAt = (v) => pad.t + (1 - (v - mn) / (mx - mn)) * plotH;

    const grid = mc("--border-subtle") || "rgba(255,255,255,.06)";
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    for (let g = 0; g < 4; g++) {
      const y = pad.t + (g / 3) * plotH;
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(pad.l + plotW, y);
      ctx.stroke();
    }

    const closes = bars.map((b) => b.c);
    const kind = chipFromUi(closes[0], closes[closes.length - 1]).kind;
    const up = mc("--mc-up") || mc("--up") || "#3ee0b8";
    const down = mc("--mc-down") || mc("--danger") || "#ff8a80";
    const flat = mc("--mc-flat") || "#9aa3b2";
    const stroke = kind === "up" ? up : kind === "down" ? down : flat;
    const light = document.documentElement.getAttribute("data-theme") === "light";

    if (state.mode !== "candle") {
      ctx.beginPath();
      bars.forEach((b, i) => {
        const x = xAt(i);
        const y = yAt(b.c);
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      });
      ctx.lineTo(xAt(n - 1), pad.t + plotH);
      ctx.lineTo(xAt(0), pad.t + plotH);
      ctx.closePath();
      ctx.fillStyle =
        kind === "up"
          ? light
            ? "rgba(13,159,122,0.10)"
            : "rgba(62,224,184,0.12)"
          : kind === "down"
            ? light
              ? "rgba(180,35,24,0.08)"
              : "rgba(255,138,128,0.10)"
            : light
              ? "rgba(91,100,117,0.08)"
              : "rgba(154,163,178,0.10)";
      ctx.fill();
      ctx.beginPath();
      bars.forEach((b, i) => {
        const x = xAt(i);
        const y = yAt(b.c);
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      });
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.stroke();
      const last = bars[n - 1];
      ctx.beginPath();
      ctx.arc(xAt(n - 1), yAt(last.c), 3.2, 0, Math.PI * 2);
      ctx.fillStyle = stroke;
      ctx.fill();
    } else {
      const bw = Math.max(3, (plotW / n) * 0.55);
      bars.forEach((b, i) => {
        const x = xAt(i);
        const upC = b.c >= b.o;
        const col = upC ? up : down;
        ctx.strokeStyle = col;
        ctx.fillStyle = col;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(x, yAt(b.h));
        ctx.lineTo(x, yAt(b.l));
        ctx.stroke();
        const y1 = yAt(Math.max(b.o, b.c));
        const y2 = yAt(Math.min(b.o, b.c));
        ctx.fillRect(x - bw / 2, y1, bw, Math.max(1, y2 - y1));
      });
    }

    const muted = cssVar("--text-muted") || "#8b93a8";
    ctx.fillStyle = muted;
    ctx.font = '11px Vazirmatn, Tahoma, sans-serif';
    ctx.textAlign = "center";
    [0, Math.floor((n - 1) / 2), n - 1].forEach((i) => {
      if (i < 0 || i >= n) return;
      ctx.fillText(bars[i].label || "", xAt(i), h - 8);
    });

    if (state.hover != null && bars[state.hover]) {
      const i = state.hover;
      const b = bars[i];
      const x = xAt(i);
      const y = yAt(state.mode === "line" ? b.c : (b.h + b.l) / 2);
      ctx.strokeStyle = muted;
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + plotH);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(pad.l + plotW, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (readout) {
        if (state.mode === "line") {
          readout.innerHTML = "<div>" + (b.label || "") + "</div><b>" + fmtPrice(b.c) + "</b> تومان";
        } else {
          readout.innerHTML =
            "<div>" +
            (b.label || "") +
            "</div>O <b>" +
            fmtPrice(b.o) +
            "</b> · H <b>" +
            fmtPrice(b.h) +
            "</b><br>L <b>" +
            fmtPrice(b.l) +
            "</b> · C <b>" +
            fmtPrice(b.c) +
            "</b>";
        }
        readout.hidden = false;
      }
    } else if (readout) {
      readout.hidden = true;
    }

    canvas._hit = { bars: bars, xAt: xAt, pad: pad, plotW: plotW };
  }

  function applyHero(chip) {
    const pctEl = document.getElementById("asset-chart-pct");
    pctEl.className = "asset-chart-pct " + chip.kind;
    document.getElementById("asset-chart-pct-main").textContent = chip.label;
    document.getElementById("asset-chart-pct-sub").textContent = RANGE_LABEL[state.range] || "";
    const chg = document.getElementById("asset-chart-chg");
    chg.textContent = chip.label;
    chg.className = chip.kind;
  }

  function render() {
    if (!state.key || !state.payload) return;
    const asset = state.payload.assets[state.key];
    if (!asset) return;
    document.getElementById("asset-chart-name").textContent = asset.name || state.key;
    document.getElementById("asset-chart-price").textContent = fmtPrice(asset.price);
    const bars = currentBars();
    const foot = document.getElementById("asset-chart-foot");
    if (bars.length < 2) {
      plot.hidden = true;
      emptyEl.hidden = false;
      if (foot) foot.hidden = true;
      applyHero({ kind: "flat", label: "—", pct: null });
      return;
    }
    plot.hidden = false;
    emptyEl.hidden = true;
    if (foot) foot.hidden = false;
    const closes = bars.map((b) => b.c);
    // While scrubbing/dragging: hero = first→hovered close; otherwise full-range first→last.
    const scrubbing = state.scrubbing && state.hover != null;
    const chip = scrubbing
      ? chipFromUi(closes[0], bars[state.hover].c)
      : chipFromUi(closes[0], closes[closes.length - 1]);
    applyHero(chip);
    document.getElementById("asset-chart-max").textContent = fmtPrice(Math.max.apply(null, closes));
    document.getElementById("asset-chart-min").textContent = fmtPrice(Math.min.apply(null, closes));
    draw(bars);
  }

  function openAsset(key) {
    state.payload = loadPayload();
    if (!state.payload.assets || !state.payload.assets[key]) return;
    state.key = key;
    state.hover = null;
    state.scrubbing = false;
    if (typeof sheet.showModal === "function") sheet.showModal();
    else sheet.setAttribute("open", "");
    document.documentElement.classList.add("asset-chart-open");
    requestAnimationFrame(render);
  }

  function closeSheet() {
    state.key = null;
    state.hover = null;
    state.scrubbing = false;
    if (typeof sheet.close === "function" && sheet.open) sheet.close();
    else sheet.removeAttribute("open");
    document.documentElement.classList.remove("asset-chart-open");
  }

  function onActivate(el) {
    const key = el.getAttribute("data-asset-chart");
    if (key) openAsset(key);
  }

  document.querySelectorAll("[data-asset-chart]").forEach((el) => {
    el.addEventListener("click", function (e) {
      if (e.target.closest("a,button,input,select,textarea,label")) return;
      onActivate(el);
    });
    el.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onActivate(el);
      }
    });
  });

  document.getElementById("asset-chart-close").addEventListener("click", closeSheet);
  sheet.addEventListener("cancel", function (e) {
    e.preventDefault();
    closeSheet();
  });
  sheet.addEventListener("click", function (e) {
    if (e.target === sheet) closeSheet();
  });

  document.getElementById("asset-chart-ranges").addEventListener("click", function (e) {
    const btn = e.target.closest("[data-adc-range]");
    if (!btn) return;
    state.range = btn.getAttribute("data-adc-range");
    state.hover = null;
    state.scrubbing = false;
    document.querySelectorAll("#asset-chart-ranges [data-adc-range]").forEach((b) => {
      const on = b === btn;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    render();
  });

  document.querySelectorAll("[data-adc-mode]").forEach((btn) => {
    btn.addEventListener("click", function () {
      state.mode = btn.getAttribute("data-adc-mode");
      state.hover = null;
      state.scrubbing = false;
      document.querySelectorAll("[data-adc-mode]").forEach((b) => {
        const on = b === btn;
        b.classList.toggle("on", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
      render();
    });
  });

  function pick(clientX) {
    const hit = canvas._hit;
    if (!hit || !hit.bars || hit.bars.length < 2) return;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const i = Math.round(((x - hit.pad.l) / hit.plotW) * (hit.bars.length - 1));
    state.hover = Math.max(0, Math.min(hit.bars.length - 1, i));
    render();
  }

  function endScrub() {
    state.scrubbing = false;
    state.hover = null;
    render();
  }

  canvas.addEventListener("pointerdown", function (e) {
    // Scrubbing must arm before setPointerCapture: capture can throw on inactive
    // / some touch pointerIds and would abort the handler before hero % switches.
    state.scrubbing = true;
    try {
      canvas.setPointerCapture(e.pointerId);
    } catch (_) {}
    pick(e.clientX);
  });
  canvas.addEventListener("pointermove", function (e) {
    // Drag/scrub (pointer captured) updates hero; fine-pointer hover keeps crosshair only.
    if (state.scrubbing || e.pointerType === "mouse") pick(e.clientX);
  });
  canvas.addEventListener("pointerup", endScrub);
  canvas.addEventListener("pointercancel", endScrub);
  canvas.addEventListener("pointerleave", function () {
    if (window.matchMedia("(pointer:fine)").matches) endScrub();
  });

  window.addEventListener("resize", function () {
    if (state.key) render();
  });

  document.addEventListener("amounts:filled", function () {
    if (state.key) {
      state.payload = loadPayload();
      render();
    }
  });
})(typeof window !== "undefined" ? window : typeof global !== "undefined" ? global : this);
