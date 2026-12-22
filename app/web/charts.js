/* NetCheck — графики на чистом SVG (без библиотек). Подписи — только через textContent. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    if (attrs) for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function h(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function niceStep(range, ticks) {
    const raw = range / Math.max(1, ticks);
    const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
    const norm = raw / mag;
    const step = norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10;
    return step * mag;
  }
  function niceMax(v, ticks) {
    if (!(v > 0)) return 1;
    const s = niceStep(v, ticks);
    return Math.ceil(v / s) * s;
  }
  function fmtNum(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    if (Math.abs(v) >= 10000) return Math.round(v / 1000) + "K";
    if (Math.abs(v) >= 100) return String(Math.round(v));
    if (Math.abs(v) >= 10) return String(Math.round(v));
    return String(Math.round(v * 10) / 10).replace(".", ",");
  }

  /* Наблюдаем за шириной контейнера и перерисовываем. */
  const resizeObs = typeof ResizeObserver !== "undefined" ? new ResizeObserver(entries => {
    for (const e of entries) {
      const c = e.target;
      const w = Math.round(e.contentRect.width);
      // перерисовка в следующем кадре: синхронная внутри наблюдателя даёт «ResizeObserver loop»
      if (c.__chart && w > 0 && w !== c.__chartW) {
        c.__chartW = w;
        if (!c.__chartRaf) c.__chartRaf = requestAnimationFrame(() => { c.__chartRaf = 0; if (c.__chart) c.__chart(); });
      }
    }
  }) : null;
  function mount(container, render) {
    container.__chart = render;
    container.__chartW = container.clientWidth;
    render();
    if (resizeObs && !container.__observed) { resizeObs.observe(container); container.__observed = true; }
  }

  /* ---------------------------------------------------------------- линейный график */
  function line(container, opts) {
    container.classList.add("chart");
    mount(container, () => renderLine(container, opts));
  }

  function renderLine(container, o) {
    container.textContent = "";
    const series = (o.series || []).filter(s => s.points && s.points.some(p => p[1] !== null && p[1] !== undefined));
    if (!series.length) {
      container.appendChild(h("div", "chart-empty", o.emptyText || "Нет данных"));
      return;
    }
    if (series.length > 1 || o.legend) {
      const lg = h("div", "legend");
      series.forEach(s => {
        const sp = h("span");
        const k = h("span", "key");
        k.style.background = s.color;
        if (s.dashed) k.style.opacity = "0.6";
        sp.appendChild(k);
        sp.appendChild(document.createTextNode(s.name));
        lg.appendChild(sp);
      });
      container.appendChild(lg);
    }
    const W = Math.max(240, container.clientWidth || 600);
    const H = o.height || 180;
    const m = { l: 40, r: 12, t: 8, b: 22 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    let xs = [], ys = [];
    series.forEach(s => s.points.forEach(p => { xs.push(p[0]); if (p[1] !== null && p[1] !== undefined) ys.push(p[1]); }));
    let xMin = o.xMin !== undefined ? o.xMin : Math.min.apply(null, xs);
    let xMax = o.xMax !== undefined ? o.xMax : Math.max.apply(null, xs);
    if (xMax === xMin) { xMax = xMin + 1; }
    const yMin = o.yMin !== undefined ? o.yMin : 0;
    const yMaxRaw = Math.max(o.yMaxMin || 0, Math.max.apply(null, ys));
    const yMax = o.yMax !== undefined ? o.yMax : niceMax(yMaxRaw * 1.05, 4);
    const X = x => m.l + (x - xMin) / (xMax - xMin) * iw;
    const Y = y => m.t + ih - (y - yMin) / (yMax - yMin) * ih;

    const svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, role: "img",
      "aria-label": o.ariaLabel || series.map(s => s.name).join(", ") });
    const g = el("g", { class: "grid" }, svg);
    const ax = el("g", { class: "axis" }, svg);
    const step = niceStep(yMax - yMin, 4);
    for (let v = yMin; v <= yMax + 1e-9; v += step) {
      const y = Math.round(Y(v)) + 0.5;
      el("line", { x1: m.l, x2: W - m.r, y1: y, y2: y }, v === yMin ? ax : g);
      const t = el("text", { x: m.l - 6, y: y + 3.5, "text-anchor": "end" }, svg);
      t.textContent = (o.yFormat || fmtNum)(v);
    }
    // ось X
    const xTicks = o.xTicks || (o.xTime ? timeTicks(xMin, xMax, Math.max(2, Math.floor(iw / 90))) : null) || autoXTicks(xMin, xMax, Math.max(2, Math.floor(iw / 90)), o.xMinStep);
    let lastLabel = null;
    xTicks.forEach(xv => {
      const x = X(xv);
      if (x < m.l - 1 || x > W - m.r + 1) return;
      const label = (o.xFormat || fmtNum)(xv);
      if (label === lastLabel) return;
      lastLabel = label;
      const t = el("text", { x: x, y: H - 6, "text-anchor": "middle" }, svg);
      t.textContent = label;
    });
    // серии
    series.forEach(s => {
      const pts = s.points.slice().sort((a, b) => a[0] - b[0]);
      let d = "", area = "", seg = [];
      const flush = () => {
        if (seg.length) {
          d += "M" + seg.map(p => X(p[0]).toFixed(1) + "," + Y(p[1]).toFixed(1)).join("L");
          if (s.area !== false && seg.length > 1) {
            area += "M" + X(seg[0][0]).toFixed(1) + "," + Y(yMin).toFixed(1) + "L" +
              seg.map(p => X(p[0]).toFixed(1) + "," + Y(p[1]).toFixed(1)).join("L") +
              "L" + X(seg[seg.length - 1][0]).toFixed(1) + "," + Y(yMin).toFixed(1) + "Z";
          }
        }
        seg = [];
      };
      pts.forEach(p => { if (p[1] === null || p[1] === undefined) flush(); else seg.push(p); });
      flush();
      if (area && o.area !== false) el("path", { d: area, fill: s.color, "fill-opacity": 0.10, stroke: "none" }, svg);
      // pathLength=1 — чтобы линия нового результата «прорисовывалась» (см. .fresh .chart path.draw)
      el("path", { class: s.dashed ? null : "draw", pathLength: s.dashed ? null : 1, d: d, fill: "none", stroke: s.color, "stroke-width": 2,
        "stroke-linejoin": "round", "stroke-linecap": "round", "stroke-dasharray": s.dashed ? "5 4" : null }, svg);
      if (s.markers || pts.length <= 1) {
        pts.forEach(p => {
          if (p[1] === null || p[1] === undefined) return;
          el("circle", { cx: X(p[0]), cy: Y(p[1]), r: 4, fill: s.color, stroke: "var(--card)", "stroke-width": 2 }, svg);
        });
      }
    });
    // перекрестие + подсказка
    const xh = el("line", { class: "xhair", y1: m.t, y2: m.t + ih, x1: -10, x2: -10, visibility: "hidden" }, svg);
    const dots = series.map(s => el("circle", { r: 4, fill: s.color, stroke: "var(--card)", "stroke-width": 2, visibility: "hidden" }, svg));
    const hit = el("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent", tabindex: 0,
      "aria-label": "Подробности графика: стрелки влево/вправо" }, svg);
    const tip = h("div", "tip hidden");
    container.style.position = "relative";
    container.appendChild(svg);
    container.appendChild(tip);
    const allX = Array.from(new Set(xs)).sort((a, b) => a - b);
    let cur = -1;
    function show(i) {
      if (i < 0 || i >= allX.length) return;
      cur = i;
      const xv = allX[i];
      const px = X(xv);
      xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.setAttribute("visibility", "visible");
      tip.textContent = "";
      tip.appendChild(h("div", "th", (o.tipX || o.xFormat || fmtNum)(xv)));
      series.forEach((s, si) => {
        let best = null;
        s.points.forEach(p => { if (best === null || Math.abs(p[0] - xv) < Math.abs(best[0] - xv)) best = p; });
        const near = best && Math.abs(best[0] - xv) <= (o.snap !== undefined ? o.snap : (xMax - xMin) / 40);
        if (near && best[1] !== null && best[1] !== undefined) {
          dots[si].setAttribute("cx", X(best[0])); dots[si].setAttribute("cy", Y(best[1]));
          dots[si].setAttribute("visibility", "visible");
        } else dots[si].setAttribute("visibility", "hidden");
        const row = h("div", "tr");
        const k = h("span", "key"); k.style.background = s.color;
        row.appendChild(k);
        row.appendChild(h("span", "tv", near && best[1] !== null && best[1] !== undefined ? (o.tipY || o.yFormat || fmtNum)(best[1]) : "—"));
        row.appendChild(h("span", "muted", s.name));
        tip.appendChild(row);
      });
      tip.classList.remove("hidden");
      const tw = tip.offsetWidth;
      const left = px + 12 + tw > W ? px - tw - 12 : px + 12;
      tip.style.left = Math.max(0, left) + "px";
      tip.style.top = (container.querySelector(".legend") ? 22 : 0) + m.t + "px";
    }
    function hide() {
      xh.setAttribute("visibility", "hidden");
      dots.forEach(d => d.setAttribute("visibility", "hidden"));
      tip.classList.add("hidden");
    }
    hit.addEventListener("pointermove", ev => {
      const r = svg.getBoundingClientRect();
      const x = (ev.clientX - r.left) * (W / r.width);
      const xv = xMin + (x - m.l) / iw * (xMax - xMin);
      let bi = 0;
      allX.forEach((v, i) => { if (Math.abs(v - xv) < Math.abs(allX[bi] - xv)) bi = i; });
      show(bi);
    });
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("blur", hide);
    hit.addEventListener("keydown", ev => {
      if (ev.key === "ArrowRight") { show(Math.min(allX.length - 1, cur + 1)); ev.preventDefault(); }
      if (ev.key === "ArrowLeft") { show(Math.max(0, cur < 0 ? allX.length - 1 : cur - 1)); ev.preventDefault(); }
      if (ev.key === "Escape") { hide(); ev.preventDefault(); }
    });
  }

  // деления времени по «круглым» местным часам и суткам
  function timeTicks(min, max, n) {
    const M = 60000, H = 60 * M, D = 24 * H;
    const step = [M, 2 * M, 5 * M, 10 * M, 15 * M, 30 * M, H, 2 * H, 3 * H, 6 * H, 12 * H, D, 2 * D, 7 * D, 14 * D, 30 * D, 90 * D, 365 * D].find(s => (max - min) / s <= n) || 365 * D;
    const start = new Date(min);
    start.setHours(0, 0, 0, 0);
    const out = [];
    for (let i = 0; out.length < 60; i++) {
      let t;
      if (step >= D) { const d = new Date(start); d.setDate(d.getDate() + i * step / D); t = d.getTime(); } else t = start.getTime() + i * step;
      if (t > max) break;
      if (t >= min) out.push(t);
    }
    return out.length > 1 ? out : null;
  }
  function autoXTicks(min, max, n, minStep) {
    const step = Math.max(niceStep(max - min, n), minStep || 0);
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Math.round(v * 1000) / 1000);
    return out;
  }

  /* ---------------------------------------------------------------- спарклайн */
  function spark(samples, opts) {
    opts = opts || {};
    const W = opts.w || 90, H = opts.h || 22;
    const svg = el("svg", { class: "spark", width: W, height: H, viewBox: "0 0 " + W + " " + H, "aria-hidden": "true" });
    const vals = (samples || []).filter(v => v !== null && v !== undefined);
    if (!samples || !samples.length) return svg;
    const max = Math.max.apply(null, vals.concat([1]));
    const min = Math.min.apply(null, vals.concat([max]));
    const span = Math.max(1, max - min);
    const n = samples.length;
    const X = i => n <= 1 ? W / 2 : 1 + i * (W - 2) / (n - 1);
    const Y = v => H - 3 - (v - min) / span * (H - 6);
    let d = "", pen = false;
    samples.forEach((v, i) => {
      if (v === null || v === undefined) {
        pen = false;
        el("line", { class: "lost", x1: X(i), x2: X(i), y1: H - 4, y2: H }, svg);
        return;
      }
      d += (pen ? "L" : "M") + X(i).toFixed(1) + "," + Y(v).toFixed(1);
      pen = true;
    });
    const p = el("path", { class: "ln", d: d }, svg);
    if (opts.color) p.style.stroke = opts.color;
    return svg;
  }

  /* ---------------------------------------------------------------- столбцы */
  function columns(container, o) {
    container.classList.add("chart");
    mount(container, () => renderColumns(container, o));
  }
  function renderColumns(container, o) {
    container.textContent = "";
    const bars = o.bars || [];
    if (!bars.some(b => b.value !== null && b.value !== undefined)) {
      container.appendChild(h("div", "chart-empty", o.emptyText || "Нет данных"));
      return;
    }
    const W = Math.max(240, container.clientWidth || 600), H = o.height || 150;
    const m = { l: 40, r: 8, t: 8, b: 22 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const max = niceMax(Math.max.apply(null, bars.map(b => b.value || 0)) * 1.05, 4);
    const svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, role: "img", "aria-label": o.ariaLabel || "" });
    const g = el("g", { class: "grid" }, svg), ax = el("g", { class: "axis" }, svg);
    const step = niceStep(max, 4);
    for (let v = 0; v <= max + 1e-9; v += step) {
      const y = Math.round(m.t + ih - v / max * ih) + 0.5;
      el("line", { x1: m.l, x2: W - m.r, y1: y, y2: y }, v === 0 ? ax : g);
      const t = el("text", { x: m.l - 6, y: y + 3.5, "text-anchor": "end" }, svg);
      t.textContent = (o.yFormat || fmtNum)(v);
    }
    const slot = iw / bars.length;
    const bw = Math.min(24, Math.max(3, slot - 2));
    const tip = h("div", "tip hidden");
    bars.forEach((b, i) => {
      const cx = m.l + slot * i + slot / 2;
      if (b.value) {
        const bh = Math.max(1, b.value / max * ih);
        const x = cx - bw / 2, y = m.t + ih - bh, r = Math.min(4, bw / 2, bh);
        const d = "M" + x + "," + (m.t + ih) + "V" + (y + r) + "Q" + x + "," + y + " " + (x + r) + "," + y +
          "H" + (x + bw - r) + "Q" + (x + bw) + "," + y + " " + (x + bw) + "," + (y + r) + "V" + (m.t + ih) + "Z";
        const p = el("path", { d: d, fill: o.color || "var(--s1)" }, svg);
        p.style.opacity = "0.9";
      }
      if (o.labelEvery === undefined || i % o.labelEvery === 0) {
        const t = el("text", { x: cx, y: H - 6, "text-anchor": "middle" }, svg);
        t.textContent = b.label;
      }
      const hit = el("rect", { x: m.l + slot * i, y: m.t, width: slot, height: ih, fill: "transparent", tabindex: 0 }, svg);
      const showTip = () => {
        tip.textContent = "";
        tip.appendChild(h("div", "th", b.title || b.label));
        const r = h("div", "tr");
        const k = h("span", "key"); k.style.background = o.color || "var(--s1)";
        r.appendChild(k);
        r.appendChild(h("span", "tv", b.value === null || b.value === undefined ? "нет данных" : (o.tipY || o.yFormat || fmtNum)(b.value)));
        if (b.note) r.appendChild(h("span", "muted", b.note));
        tip.appendChild(r);
        tip.classList.remove("hidden");
        const tw = tip.offsetWidth;
        tip.style.left = Math.max(0, Math.min(W - tw, cx - tw / 2)) + "px";
        tip.style.top = "0px";
      };
      hit.addEventListener("pointerenter", showTip);
      hit.addEventListener("focus", showTip);
      hit.addEventListener("pointerleave", () => tip.classList.add("hidden"));
      hit.addEventListener("blur", () => tip.classList.add("hidden"));
    });
    container.style.position = "relative";
    container.appendChild(svg);
    container.appendChild(tip);
  }

  /* ---------------------------------------------------------------- пинг в покое → под нагрузкой */
  function dumbbellScale(rows) {
    let max = 0;
    rows.forEach(r => ["idle", "download", "upload"].forEach(k => { if (r[k] > max) max = r[k]; }));
    return niceMax(max * 1.05, 4);
  }
  function dumbbell(container, row, max, opts) {
    mount(container, () => {
      container.textContent = "";
      const w = Math.max(120, container.clientWidth || 300);
      container.appendChild(dumbbellSvg(row, max, Object.assign({}, opts, { w: w })));
    });
  }
  function dumbbellSvg(row, max, opts) {
    opts = opts || {};
    const W = opts.w || 300, H = 22;
    const svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H,
      role: "img", "aria-label": opts.label || "" });
    const X = v => 6 + v / max * (W - 12);
    el("line", { x1: 6, x2: W - 6, y1: H / 2, y2: H / 2, stroke: "var(--grid)", "stroke-width": 1 }, svg);
    const vals = [["idle", "var(--s3)"], ["download", "var(--s1)"], ["upload", "var(--s2)"]].filter(k => row[k[0]] !== null && row[k[0]] !== undefined);
    if (vals.length > 1) {
      const xsv = vals.map(k => X(row[k[0]]));
      el("line", { x1: Math.min.apply(null, xsv), x2: Math.max.apply(null, xsv), y1: H / 2, y2: H / 2,
        stroke: "var(--axis)", "stroke-width": 2, "stroke-linecap": "round" }, svg);
    }
    vals.forEach(k => {
      const c = el("circle", { cx: X(row[k[0]]), cy: H / 2, r: 5, fill: k[1], stroke: "var(--card)", "stroke-width": 2 }, svg);
      const t = el("title", null, c);
      t.textContent = (opts.names || {})[k[0]] + ": " + Math.round(row[k[0]]) + " мс";
    });
    return svg;
  }

  window.Charts = { line: line, spark: spark, columns: columns, dumbbell: dumbbell, dumbbellScale: dumbbellScale,
    niceMax: niceMax, fmtNum: fmtNum };
})();
