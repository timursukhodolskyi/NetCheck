/* NetPulse — графики на чистом SVG, без библиотек. Правила в docs/DESIGN.md: линия 2, монотонная кривая без выбросов,
   три линии сетки, подписи шкалы справа, значение под указателем. Подписи ставятся только через textContent. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  let serial = 0;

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
  const known = v => v !== null && v !== undefined && isFinite(v);

  /** Верх шкалы: 1, 2, 4, 6, 8 или 10 × 10ⁿ. Половина тоже остаётся круглым числом. */
  function niceMax(v) {
    if (!(v > 0)) return 1;
    const base = Math.pow(10, Math.floor(Math.log10(v)));
    return ([1, 2, 4, 6, 8, 10].find(s => s * base >= v * 0.9999) || 10) * base;
  }
  function niceStep(range, ticks) {
    const raw = range / Math.max(1, ticks), mag = Math.pow(10, Math.floor(Math.log10(raw || 1))), n = raw / mag;
    return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
  }
  function fmtNum(v) {
    if (!known(v)) return "—";
    if (Math.abs(v) >= 10000) return Math.round(v / 1000) + " тыс.";
    if (Math.abs(v) >= 10) return String(Math.round(v));
    return String(Math.round(v * 10) / 10).replace(".", ",");
  }

  /* ---------------------------------------------------------------- кривая через точки замеров */
  /** Отрезки без пропусков. Точки, между которыми больше gap, не соединяются: замеров там не было. */
  function runs(ts, vs, gap) {
    const out = [];
    let r = null;
    for (let i = 0; i < ts.length; i++) {
      if (!known(vs[i])) { r = null; continue; }
      if (r && ts[i] <= r.t[r.t.length - 1]) continue;
      if (!r || ts[i] - r.t[r.t.length - 1] > gap) { r = { t: [], v: [] }; out.push(r); }
      r.t.push(ts[i]); r.v.push(Number(vs[i]));
    }
    out.forEach(r => { r.m = slopes(r.t, r.v); });
    return out;
  }
  function slopes(t, v) {
    const n = t.length;
    if (n < 2) return [0];
    const w = [], s = [];
    for (let i = 1; i < n; i++) { w.push(Math.max(1e-6, t[i] - t[i - 1])); s.push((v[i] - v[i - 1]) / w[i - 1]); }
    return v.map((_, i) => {
      if (i === 0) return s[0];
      if (i === n - 1) return s[i - 1];
      const a = s[i - 1], b = s[i];
      if (a * b <= 0) return 0;
      const mean = (a * w[i] + b * w[i - 1]) / (w[i - 1] + w[i]);
      return Math.sign(a) * Math.min(2 * Math.abs(a), 2 * Math.abs(b), Math.abs(mean));
    });
  }
  const f1 = n => Math.round(n * 10) / 10;
  function path(list, X, Y, base) {
    let d = "";
    list.forEach(r => {
      const t = r.t, v = r.v, n = t.length;
      const x0 = f1(X(t[0])), y0 = f1(Y(v[0]));
      d += base === undefined ? "M" + x0 + " " + y0 : "M" + x0 + " " + f1(base) + "L" + x0 + " " + y0;
      if (n === 1) d += "L" + (x0 + 0.5) + " " + y0;
      for (let i = 1; i < n; i++) {
        const k = (t[i] - t[i - 1]) / 3;
        d += "C" + f1(X(t[i - 1] + k)) + " " + f1(Y(v[i - 1] + r.m[i - 1] * k)) + " " + f1(X(t[i] - k)) + " " + f1(Y(v[i] - r.m[i] * k)) +
          " " + f1(X(t[i])) + " " + f1(Y(v[i]));
      }
      if (base !== undefined) d += "L" + f1(X(t[n - 1]) + (n === 1 ? 0.5 : 0)) + " " + f1(base) + "Z";
    });
    return d;
  }
  /** Высота кривой в точке x. null там, где замеров не было. */
  function valueAt(list, x) {
    for (const r of list) {
      const n = r.t.length;
      if (x < r.t[0] || x > r.t[n - 1]) continue;
      if (n === 1) return r.v[0];
      let i = 1;
      while (i < n - 1 && r.t[i] < x) i++;
      const w = r.t[i] - r.t[i - 1], f = (x - r.t[i - 1]) / w, g = 1 - f;
      return r.v[i - 1] * (1 + 2 * f) * g * g + r.m[i - 1] * w * f * g * g + r.v[i] * f * f * (3 - 2 * f) - r.m[i] * w * f * f * g;
    }
    return null;
  }

  /* ---------------------------------------------------------------- перерисовка при смене ширины */
  const sizes = typeof ResizeObserver !== "undefined" ? new ResizeObserver(list => {
    list.forEach(e => {
      const c = e.target, w = Math.round(e.contentRect.width);
      // Рисуем в следующем кадре: отрисовка внутри наблюдателя зациклила бы его.
      if (!c.__draw || w <= 0 || w === c.__w) return;
      c.__w = w;
      if (!c.__raf) c.__raf = requestAnimationFrame(() => { c.__raf = 0; if (c.__draw) c.__draw(); });
    });
  }) : null;
  function mount(box, draw) {
    box.__draw = draw;
    box.__w = Math.round(box.clientWidth);
    draw();
    if (sizes && !box.__seen) { box.__seen = true; sizes.observe(box); }
  }

  function legend(series) {
    const lg = h("div", "legend");
    series.forEach(s => {
      const k = h("span", "key"), dot = h("i", s.dashed ? "dash" : null);
      dot.style.background = s.color;
      k.appendChild(dot);
      k.appendChild(document.createTextNode(s.name));
      lg.appendChild(k);
    });
    return lg;
  }
  function tipRow(color, name, value) {
    const r = h("div", "tr");
    if (color) { const i = h("i"); i.style.background = color; r.appendChild(i); }
    if (name) r.appendChild(h("span", null, name));
    r.appendChild(h("b", null, value));
    return r;
  }
  function placeTip(tip, x, width) {
    tip.hidden = false;
    const w = tip.offsetWidth, left = x + 14 + w > width ? x - 14 - w : x + 14;
    tip.style.transform = "translateX(" + Math.round(Math.max(0, Math.min(width - w, left))) + "px)";
  }
  /** Наведение, касание и стрелки. show(x) получает положение в пикселях, step(±1) двигает по точкам. */
  function hover(plot, show, step, hide) {
    const at = e => { const r = plot.getBoundingClientRect(); show(e.clientX - r.left, r.width); };
    plot.addEventListener("pointermove", at);
    plot.addEventListener("pointerdown", at);
    ["pointerleave", "pointercancel", "blur"].forEach(n => plot.addEventListener(n, hide));
    plot.addEventListener("keydown", e => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") { step(e.key === "ArrowRight" ? 1 : -1); e.preventDefault(); e.stopPropagation(); }
      if (e.key === "Escape" && plot.dataset.on) { hide(); e.preventDefault(); e.stopPropagation(); }
    });
  }
  const labelWidth = list => Math.max.apply(null, list.map(s => s.length)) * 6.3 + 10;

  /* ---------------------------------------------------------------- линейный график */
  function line(box, o) {
    box.classList.add("chart");
    mount(box, () => drawLine(box, o));
  }
  function drawLine(box, o) {
    const series = (o.series || []).filter(s => s.points && s.points.some(p => known(p[1])));
    box.textContent = "";
    if (!series.length) { box.appendChild(h("div", "chart-empty", o.emptyText || "Нет данных")); return; }
    const xs = [], ys = [];
    series.forEach(s => s.points.forEach(p => { xs.push(p[0]); if (known(p[1])) ys.push(p[1]); }));
    const xMin = o.xMin !== undefined ? o.xMin : xs.reduce((a, b) => Math.min(a, b));
    let xMax = o.xMax !== undefined ? o.xMax : xs.reduce((a, b) => Math.max(a, b));
    if (!(xMax > xMin)) xMax = xMin + 1;
    const top = o.yMax !== undefined ? o.yMax : niceMax(Math.max(o.yMaxMin || 0, ys.reduce((a, b) => Math.max(a, b)) * 1.02));
    const yf = o.yFormat || fmtNum, marks = [top, top / 2, 0].map(yf);
    const W = Math.max(200, box.clientWidth || 600), H = o.height || 180, R = Math.round(labelWidth(marks)), T = 8, B = 22;
    const iw = W - R, ih = H - T - B, X = x => (x - xMin) / (xMax - xMin) * iw, Y = y => T + ih - Math.min(1.02, Math.max(0, y / top)) * ih;

    if (series.length > 1 || o.legend) box.appendChild(legend(series));
    const plot = h("div", "chart-plot"), svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true" });
    plot.tabIndex = 0;
    plot.setAttribute("role", "img");
    plot.setAttribute("aria-label", (o.ariaLabel || series.map(s => s.name).filter(Boolean).join(", ") || "График") + ". Стрелки влево и вправо показывают значения.");
    [0, 0.5, 1].forEach((k, i) => {
      const y = Math.round(T + ih * k) + 0.5;
      el("line", { class: "grid", x1: 0, x2: iw, y1: y, y2: y }, svg);
      el("text", { x: iw + 8, y: y + 4 }, svg).textContent = marks[i];
    });
    const xf = o.xFormat || fmtNum, n = Math.max(2, Math.floor(iw / 84));
    let last = null, edge = -1;
    (o.xTicks || (o.xTime ? timeTicks(xMin, xMax, n) : null) || ticks(xMin, xMax, n, o.xMinStep)).forEach(v => {
      const x = X(v), text = xf(v);
      if (x < -1 || x > iw + 1 || text === last) return;
      const half = text.length * 3.2, cx = Math.min(iw - half, Math.max(half, x));
      if (cx - half < edge + 6) return;                 // соседние подписи не налезают друг на друга
      last = text; edge = cx + half;
      el("text", { x: f1(cx), y: H - 5, "text-anchor": "middle" }, svg).textContent = text;
    });
    const curves = series.map(s => {
      const pts = s.points.slice().sort((a, b) => a[0] - b[0]);
      return runs(pts.map(p => p[0]), pts.map(p => p[1]), o.gap || Infinity);
    });
    series.forEach((s, i) => {
      if (series.length === 1 && s.area !== false && o.area !== false) {
        const id = "g" + (++serial), g = el("linearGradient", { id: id, gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: T, y2: T + ih }, el("defs", null, svg));
        [["0", 0.34], ["1", 0.03]].forEach(p => { const st = el("stop", { offset: p[0] }, g); st.style.stopColor = s.color; st.style.stopOpacity = p[1]; });
        el("path", { d: path(curves[i], X, Y, T + ih), fill: "url(#" + id + ")", stroke: "none" }, svg);
      }
      const p = el("path", { d: path(curves[i], X, Y), fill: "none", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round",
        "stroke-dasharray": s.dashed ? "2 6" : null }, svg);
      p.style.stroke = s.color;
      if (s.markers || s.points.length < 2) s.points.forEach(q => {
        if (known(q[1])) dot(svg, X(q[0]), Y(q[1]), s.color);
      });
    });
    const xh = el("line", { class: "xhair", y1: T, y2: T + ih, visibility: "hidden" }, svg);
    const dots = series.map(s => { const c = dot(svg, 0, 0, s.color); c.setAttribute("visibility", "hidden"); return c; });
    const tip = h("div", "tip");
    tip.hidden = true;
    plot.appendChild(svg); plot.appendChild(tip);
    box.appendChild(plot);

    const all = Array.from(new Set(xs)).sort((a, b) => a - b), snap = o.snap !== undefined ? o.snap : (xMax - xMin) / 40;
    let cur = -1;
    const show = i => {
      cur = i;
      const xv = all[i], px = X(xv);
      plot.dataset.on = "1";
      xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.setAttribute("visibility", "visible");
      tip.textContent = "";
      tip.appendChild(h("div", "th", (o.tipX || xf)(xv)));
      series.forEach((s, k) => {
        let best = null;
        s.points.forEach(p => { if ((o.gaps || known(p[1])) && (!best || Math.abs(p[0] - xv) < Math.abs(best[0] - xv))) best = p; });
        // gaps: обрыв и перерыв в замерах показываем как есть, а не соседним удачным числом
        const at = best && Math.abs(best[0] - xv) <= (o.gaps ? 2000 : snap), near = at && known(best[1]);
        if (near) { dots[k].setAttribute("cx", X(best[0])); dots[k].setAttribute("cy", Y(best[1])); }
        dots[k].setAttribute("visibility", near ? "visible" : "hidden");
        tip.appendChild(tipRow(s.color, series.length > 1 || o.legend ? s.name : "", near ? (o.tipY || yf)(best[1]) : at && best[2] ? "нет ответа" : "нет данных"));
      });
      placeTip(tip, px, W);
    };
    hover(plot, (x, w) => {
      const xv = xMin + x * (W / w) / iw * (xMax - xMin);
      let k = 0;
      all.forEach((v, i) => { if (Math.abs(v - xv) < Math.abs(all[k] - xv)) k = i; });
      show(k);
    }, d => show(Math.max(0, Math.min(all.length - 1, cur < 0 ? all.length - 1 : cur + d))), () => {
      cur = -1; delete plot.dataset.on; tip.hidden = true;
      xh.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden"));
    });
  }
  function dot(svg, x, y, color) {
    const c = el("circle", { cx: x, cy: y, r: 4.2, "stroke-width": 1.6 }, svg);
    c.style.fill = color; c.style.stroke = "#fff";
    return c;
  }

  // деления времени по «круглым» местным часам и суткам
  function timeTicks(min, max, n) {
    const M = 60000, HR = 60 * M, D = 24 * HR;
    const step = [M, 2 * M, 5 * M, 10 * M, 15 * M, 30 * M, HR, 2 * HR, 3 * HR, 6 * HR, 12 * HR, D, 2 * D, 7 * D, 14 * D, 30 * D, 90 * D, 365 * D].find(s => (max - min) / s <= n) || 365 * D;
    const start = new Date(min), out = [];
    start.setHours(0, 0, 0, 0);
    for (let i = 0; i < 5000 && out.length < 60; i++) {
      let t;
      if (step >= D) { const d = new Date(start); d.setDate(d.getDate() + i * step / D); t = d.getTime(); } else t = start.getTime() + i * step;
      if (t > max) break;
      if (t >= min) out.push(t);
    }
    return out.length > 1 ? out : null;
  }
  function ticks(min, max, n, least) {
    const step = Math.max(niceStep(max - min, n), least || 0), out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + 1e-9 && out.length < 60; v += step) out.push(Math.round(v * 1000) / 1000);
    return out;
  }

  /* ---------------------------------------------------------------- маленькая линия в строке */
  function spark(samples, opts) {
    opts = opts || {};
    const W = opts.w || 90, H = opts.h || 22, svg = el("svg", { class: "spark", viewBox: "0 0 " + W + " " + H, preserveAspectRatio: "none", "aria-hidden": "true" });
    const vals = (samples || []).filter(known);
    if (!samples || !samples.length) return svg;
    const max = vals.length ? Math.max.apply(null, vals) : 1, min = vals.length ? Math.min.apply(null, vals) : 0, span = Math.max(1, max - min), n = samples.length;
    const X = i => (n <= 1 ? W / 2 : 1 + i * (W - 2) / (n - 1)), Y = v => H - 4 - (v - min) / span * (H - 8);
    samples.forEach((v, i) => { if (!known(v)) el("line", { class: "lost", x1: X(i), x2: X(i), y1: H - 5, y2: H }, svg); });
    const p = el("path", { class: "ln", d: path(runs(samples.map((_, i) => i), samples, 1.5), X, Y), "vector-effect": "non-scaling-stroke" }, svg);
    if (opts.color) p.style.stroke = opts.color;
    return svg;
  }

  /* ---------------------------------------------------------------- столбцы */
  function columns(box, o) {
    box.classList.add("chart");
    mount(box, () => drawColumns(box, o));
  }
  function drawColumns(box, o) {
    const bars = o.bars || [];
    box.textContent = "";
    if (!bars.some(b => known(b.value))) { box.appendChild(h("div", "chart-empty", o.emptyText || "Нет данных")); return; }
    const top = niceMax(Math.max.apply(null, bars.map(b => b.value || 0)) * 1.02), yf = o.yFormat || fmtNum, marks = [top, top / 2, 0].map(yf);
    const W = Math.max(200, box.clientWidth || 600), H = o.height || 150, R = Math.round(labelWidth(marks)), T = 8, B = 22, iw = W - R, ih = H - T - B;
    const plot = h("div", "chart-plot"), svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, "aria-hidden": "true" });
    plot.tabIndex = 0;
    plot.setAttribute("role", "img");
    plot.setAttribute("aria-label", (o.ariaLabel || "Столбцы") + ". Стрелки влево и вправо показывают значения.");
    [0, 0.5, 1].forEach((k, i) => {
      const y = Math.round(T + ih * k) + 0.5;
      el("line", { class: "grid", x1: 0, x2: iw, y1: y, y2: y }, svg);
      el("text", { x: iw + 8, y: y + 4 }, svg).textContent = marks[i];
    });
    const slot = iw / bars.length, bw = Math.min(24, Math.max(3, slot - 2)), color = o.color || "var(--s1)";
    const every = o.labelEvery || Math.max(1, Math.ceil(28 / slot)), shapes = [];
    bars.forEach((b, i) => {
      const cx = slot * i + slot / 2;
      if (b.value) {
        const bh = Math.max(2, b.value / top * ih), x = cx - bw / 2, y = T + ih - bh, r = Math.min(4, bw / 2, bh);
        const p = el("path", { d: "M" + f1(x) + " " + (T + ih) + "V" + f1(y + r) + "Q" + f1(x) + " " + f1(y) + " " + f1(x + r) + " " + f1(y) + "H" + f1(x + bw - r) +
          "Q" + f1(x + bw) + " " + f1(y) + " " + f1(x + bw) + " " + f1(y + r) + "V" + (T + ih) + "Z" }, svg);
        p.style.fill = color;
        shapes[i] = p;
      }
      if (i % every === 0) el("text", { x: f1(cx), y: H - 5, "text-anchor": "middle" }, svg).textContent = b.label;
    });
    const tip = h("div", "tip");
    tip.hidden = true;
    plot.appendChild(svg); plot.appendChild(tip);
    box.appendChild(plot);
    let cur = -1;
    const show = i => {
      cur = i;
      const b = bars[i];
      plot.dataset.on = "1";
      shapes.forEach((s, k) => { s.style.opacity = k === i ? "1" : "0.5"; });
      tip.textContent = "";
      tip.appendChild(h("div", "th", b.title || b.label));
      tip.appendChild(tipRow(color, "", known(b.value) ? (o.tipY || yf)(b.value) : "нет данных"));
      if (b.note) tip.appendChild(h("div", "th", b.note));
      placeTip(tip, slot * i + slot / 2, W);
    };
    hover(plot, (x, w) => show(Math.max(0, Math.min(bars.length - 1, Math.floor(x * (W / w) / slot)))),
      d => show(Math.max(0, Math.min(bars.length - 1, cur < 0 ? 0 : cur + d))),
      () => { cur = -1; delete plot.dataset.on; tip.hidden = true; shapes.forEach(s => { s.style.opacity = ""; }); });
  }

  /* ---------------------------------------------------------------- пинг в покое → под нагрузкой */
  function dumbbellScale(rows) {
    let max = 0;
    rows.forEach(r => ["idle", "download", "upload"].forEach(k => { if (r[k] > max) max = r[k]; }));
    if (!(max > 0)) return 1;
    // Сетки здесь нет, поэтому граница ближе к данным, чем у графиков: иначе точки сбивались в левую четверть
    const base = Math.pow(10, Math.floor(Math.log10(max)));
    return ([1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8].find(s => s * base >= max * 1.02) || 10) * base;
  }
  function dumbbell(box, row, max, opts) {
    opts = opts || {};
    mount(box, () => {
      box.textContent = "";
      const W = Math.max(60, box.clientWidth || 300), H = 22, X = v => 7 + v / max * (W - 14);
      const svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": opts.label || "" }, box);
      el("line", { class: "grid", x1: 7, x2: W - 7, y1: 11.5, y2: 11.5 }, svg);
      const vals = [["idle", "var(--s3)"], ["download", "var(--s1)"], ["upload", "var(--s2)"]].filter(k => known(row[k[0]]));
      if (vals.length > 1) {
        const at = vals.map(k => X(row[k[0]])), l = el("line", { x1: Math.min.apply(null, at), x2: Math.max.apply(null, at), y1: 11.5, y2: 11.5, "stroke-width": 2, "stroke-linecap": "round" }, svg);
        l.style.stroke = "var(--axis)";
      }
      vals.forEach(k => {
        const c = dot(svg, X(row[k[0]]), 11.5, k[1]);
        el("title", null, c).textContent = (opts.names || {})[k[0]] + ": " + Math.round(row[k[0]]) + " мс";
      });
    });
  }

  /* ---------------------------------------------------------------- живые графики показателей Mac */
  const RANGES = {
    180: { title: "3 мин", marks: ["3 мин назад", "2 мин", "1 мин", "сейчас"] },
    3600: { title: "1 час", marks: ["час назад", "40 мин", "20 мин", "сейчас"] },
    86400: { title: "Сутки", marks: ["сутки назад", "16 ч", "8 ч", "сейчас"] },
  };
  /* Последние три минуты плывут. Двигаем готовую картинку на один физический пиксель, когда подходит его время:
     глазу это ровное движение, а процессору несколько коротких шагов в секунду вместо шестидесяти кадров. */
  const gliders = new Set();
  let glideTimer = 0, asleep = false;
  function glide() {
    glideTimer = 0;
    if (asleep) return;
    let next = Infinity;
    gliders.forEach(p => { if (p.active && p.speed) { p.step(); next = Math.min(next, p.cadence); } });
    if (next < Infinity) glideTimer = setTimeout(glide, next);
  }
  function wake() { if (!glideTimer && !asleep) glide(); }

  /** Одна или несколько плывущих кривых. source: { t, <показатель>, window, lag, gap, now() }. */
  class Plot {
    constructor(box, series, filled) {
      this.box = box; this.series = series; this.filled = filled; this.active = false; this.speed = 0; this.cadence = 1000;
      this.mover = h("div", "mv");
      this.svg = el("svg", { "aria-hidden": "true" }, this.mover);
      this.parts = series.map(s => {
        const part = {};
        if (filled) {
          const id = "g" + (++serial), g = el("linearGradient", { id: id, gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: 0, y2: 100 }, el("defs", null, this.svg));
          [["0", 0.42], ["1", 0.04]].forEach(p => { const st = el("stop", { offset: p[0] }, g); st.style.stopColor = "rgb(var(--" + s.tone + "))"; st.style.stopOpacity = p[1]; });
          part.gradient = g;
          part.area = el("path", null, this.svg);
          part.area.style.fill = "url(#" + id + ")"; part.area.style.stroke = "none";
        }
        part.line = el("path", null, this.svg);
        part.line.style.stroke = "rgb(var(--" + s.tone + "))";
        return part;
      });
      box.appendChild(this.mover);
      gliders.add(this);
      if (sizes) { box.__draw = () => { if (this.active && this.source) this.draw(this.source, this.top); }; box.__seen = true; sizes.observe(box); }
    }
    draw(source, top) {
      const w = this.box.clientWidth, H = this.box.clientHeight;
      const was = this.source && this.source.window === source.window ? this.top : null;
      this.source = source; this.top = top;
      if (w < 4 || H < 4) return;
      const now = source.now(), speed = w / source.window, ahead = source.lag * speed, inset = 1.5;
      const X = t => w + (t - now + source.lag) * speed, Y = v => H - inset - (H - 2 * inset) * Math.min(1, Math.max(0, v / top));
      if (this.w !== w || this.h !== H || this.ahead !== ahead) {
        this.w = w; this.h = H; this.ahead = ahead;
        const full = Math.ceil(w + ahead) + 2;
        this.svg.setAttribute("width", full); this.svg.setAttribute("height", H); this.svg.setAttribute("viewBox", "0 0 " + full + " " + H);
        this.parts.forEach(p => { if (p.gradient) p.gradient.setAttribute("y2", H); });
      }
      this.series.forEach((s, i) => {
        const list = this.curve(s.key);
        this.parts[i].line.setAttribute("d", path(list, X, Y));
        if (this.filled) this.parts[i].area.setAttribute("d", path(list, X, Y, H));
      });
      // Шкала сменилась: кривая перетекает в новый масштаб.
      if (was && was !== top && window.Look.motion() && this.svg.animate) {
        this.svg.animate([{ transform: "scaleY(" + top / was + ")" }, { transform: "scaleY(1)" }], { duration: 500, easing: "ease-in-out" });
      }
      this.drawn = now;
      this.speed = source.lag ? speed : 0;
      const dpr = window.devicePixelRatio || 1;
      this.cadence = Math.min(1000, Math.max(60, 1000 / (speed * dpr)));
      this.shift = null;
      this.step();
      if (this.speed) wake();
    }
    curve(key) {
      const s = this.source, from = s.now() - s.window - s.lag - 4, t = s.t, v = s[key] || [];
      let i = 0;
      while (i < t.length - 1 && t[i + 1] < from) i++;
      return runs(i ? t.slice(i) : t, i ? v.slice(i) : v, s.gap);
    }
    step() {
      const dpr = window.devicePixelRatio || 1;
      const x = this.speed ? Math.round((this.source.now() - this.drawn) * this.speed * dpr) / dpr : 0;
      if (x === this.shift) return;
      this.shift = x;
      this.mover.style.transform = "translateX(" + -x + "px)";
    }
    remove() { gliders.delete(this); if (sizes) sizes.unobserve(this.box); }
  }

  /** Большой график с сеткой, подписями, выбором периода и значением под указателем. */
  class History {
    constructor(box, o) {
      this.o = o; this.range = 180; this.box = box;
      box.classList.add("hc");
      const top = h("div", "hc-top");
      if (o.series.length > 1) top.appendChild(legend(o.series.map(s => ({ name: s.name, color: "rgb(var(--" + s.tone + "))" }))));
      if (o.title) top.appendChild(h("h2", null, o.title));
      this.seg = h("div", "seg small");
      this.seg.setAttribute("role", "radiogroup");
      this.seg.setAttribute("aria-label", "Период графика");
      Object.keys(RANGES).forEach(k => {
        const b = h("button", null, RANGES[k].title);
        b.type = "button"; b.dataset.v = k;
        b.setAttribute("role", "radio");
        b.addEventListener("click", () => o.onRange(Number(k)));
        this.seg.appendChild(b);
      });
      top.appendChild(this.seg);
      box.appendChild(top);
      const body = h("div", "hc-body");
      this.area = h("div", "hc-plot");
      this.area.tabIndex = 0;
      this.area.setAttribute("role", "img");
      for (let i = 0; i < 3; i++) this.area.appendChild(h("div", "gl"));
      this.plot = new Plot(this.area, o.series, o.series.length === 1);
      this.hv = h("div", "hv");
      this.hv.hidden = true;
      this.line = h("div", "x");
      this.hv.appendChild(this.line);
      this.dots = o.series.map(s => { const d = h("div", "p"); d.style.background = "rgb(var(--" + s.tone + "))"; this.hv.appendChild(d); return d; });
      this.tip = h("div", "tip");
      this.hv.appendChild(this.tip);
      this.area.appendChild(this.hv);
      this.empty = h("div", "none sr");
      this.ys = h("div", "hc-y");
      this.xs = h("div", "hc-x");
      for (let i = 0; i < 3; i++) this.ys.appendChild(h("span"));
      for (let i = 0; i < 4; i++) this.xs.appendChild(h("span"));
      body.appendChild(this.area); body.appendChild(this.ys); body.appendChild(this.xs);
      box.appendChild(body);
      this.at = null;
      hover(this.area, x => { this.at = Math.max(0, x); this.read(); }, d => {
        const w = this.area.clientWidth;
        this.at = Math.max(0, Math.min(w, (this.at === null ? w : this.at) + d * w / 60));
        this.read();
      }, () => { this.at = null; this.hv.hidden = true; delete this.area.dataset.on; clearTimeout(this.timer); });
      this.setRange(180);
    }
    setRange(r) {
      this.range = r;
      this.seg.querySelectorAll("button").forEach(b => b.setAttribute("aria-checked", String(Number(b.dataset.v) === r)));
      RANGES[r].marks.forEach((m, i) => { this.xs.children[i].textContent = m; });
      if (window.NC && NC.thumb) NC.thumb(this.seg);
    }
    draw(source) {
      const o = this.o;
      let peak = 0;
      if (!o.maximum) o.series.forEach(s => (source[s.key] || []).forEach((v, i) => { if (known(v) && source.t[i] >= source.now() - source.window && v > peak) peak = v; }));
      const top = o.maximum || niceMax(Math.max(o.least || 1, peak));
      this.top = top;
      [top, top / 2, 0].forEach((v, i) => { const t = o.format(v); if (this.ys.children[i].textContent !== t) this.ys.children[i].textContent = t; });
      const last = o.series.map(s => { const v = (source[s.key] || []).filter(known); return (s.name ? s.name + " " : "") + (v.length ? o.format(v[v.length - 1]) : "нет данных"); });
      this.area.setAttribute("aria-label", "График за " + ({ 180: "3 минуты", 3600: "час", 86400: "сутки" })[this.range] + ". Сейчас: " + last.join(", ") + ". Стрелки влево и вправо показывают значения.");
      this.plot.draw(source, top);
      if (this.at !== null) this.read();
    }
    read() {
      clearTimeout(this.timer);
      const s = this.plot.source;
      if (this.at === null || !s || !this.plot.active) return;
      const w = this.area.clientWidth, H = this.area.clientHeight, x = Math.min(w, this.at);
      const age = s.lag + (w - x) / w * s.window, when = s.now() - age;
      this.area.dataset.on = "1";
      this.hv.hidden = false;
      this.line.style.left = x + "px";
      this.tip.textContent = "";
      this.tip.appendChild(h("div", "th", new Date(Date.now() - age * 1000).toLocaleTimeString("ru-RU", this.range > 180 ? { hour: "2-digit", minute: "2-digit" } : undefined)));
      this.o.series.forEach((r, i) => {
        const v = valueAt(this.plot.curve(r.key), when);
        this.dots[i].hidden = v === null;
        if (v !== null) { this.dots[i].style.left = x + "px"; this.dots[i].style.top = 1.5 + (H - 3) * (1 - Math.min(1, Math.max(0, v / this.top))) + "px"; }
        this.tip.appendChild(tipRow("rgb(var(--" + r.tone + "))", this.o.series.length > 1 ? r.name : "", v === null ? "нет данных" : this.o.format(v)));
      });
      placeTip(this.tip, x, w);
      this.timer = setTimeout(() => this.read(), s.lag ? 200 : 1000);
    }
    set active(on) { this.plot.active = on; if (!on) { clearTimeout(this.timer); this.at = null; this.hv.hidden = true; } }
  }

  /** Кольцо: доля от 0 до 100. Значение и значок кладут внутрь el. */
  class Ring {
    constructor(tone, px, width) {
      const r = (px - width) / 2, svg = el("svg", { class: "arc", viewBox: "0 0 " + px + " " + px, "aria-hidden": "true", "stroke-width": width });
      this.el = h("div", "ring t-" + tone);
      this.el.style.width = this.el.style.height = px + "px";
      this.len = 2 * Math.PI * r;
      el("circle", { cx: px / 2, cy: px / 2, r: r }, svg);
      this.arc = el("circle", { cx: px / 2, cy: px / 2, r: r }, svg);
      this.arc.style.strokeDasharray = this.len;
      this.el.appendChild(svg);
      this.set(null);
    }
    set(v) {
      const p = known(v) ? Math.min(100, Math.max(0, v)) : 0;
      this.arc.style.strokeDashoffset = (this.len * (1 - p / 100)).toFixed(1);
      this.arc.style.opacity = p > 0 ? "" : "0";
    }
    tone(t) { this.el.className = "ring t-" + t; }
  }

  window.Charts = {
    line: line, spark: spark, columns: columns, dumbbell: dumbbell, dumbbellScale: dumbbellScale, niceMax: niceMax, fmtNum: fmtNum,
    Plot: Plot, History: History, Ring: Ring, RANGES: RANGES,
    curve: { runs: runs, path: path, at: valueAt },
    /** Окно скрыто: графики не движутся и не рисуются. */
    sleep: on => { asleep = on; clearTimeout(glideTimer); glideTimer = 0; if (!on) wake(); },
  };
})();
