/* NetPulse — детали экранов: числа по-русски, сведения, полосы, списки программ. Общие для окна, телефона и панели строки меню.
   Нужны от страницы: NC.h, NC.icon, NC.put, NC.api, NC.awake. */
(function () {
  "use strict";
  const NC = window.NC, h = NC.h, icon = NC.icon, put = NC.put;
  const known = v => typeof v === "number" && isFinite(v);

  /* ---------------------------------------------------------------- числа по-русски */
  const NB = "\u00a0";
  const comma = (v, n) => v.toFixed(n).replace(".", ",");
  const trim = (v, n) => String(Number(v.toFixed(n))).replace(".", ",");
  const group = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, NB);
  function size(v, base, units) {
    if (!known(v)) return "—";
    let i = 0;
    while (v >= base * 0.9995 && i < units.length - 1) { v /= base; i++; }
    return trim(v, i < 2 ? 0 : i === 2 ? 1 : 2) + NB + units[i];
  }
  const BYTES = ["Б", "кБ", "МБ", "ГБ", "ТБ"];
  const F = {
    pct: v => (known(v) ? Math.round(v) + "%" : "—"),
    share: v => (known(v) ? comma(v, 1) + "%" : "—"),
    temp: v => (known(v) ? Math.round(v) + "°" : "—"),
    memory: v => size(v, 1024, BYTES),
    file: v => size(v, 1000, BYTES),
    rate: v => (!known(v) ? "—" : v < 1000 ? "0" + NB + "кБ/с" : size(v, 1000, BYTES) + "/с"),
    watts: v => (known(v) ? (v === 0 ? "0" : v < 9.95 ? comma(v, 1) : Math.round(v)) + NB + "Вт" : "—"),
    freq: v => (!known(v) || v <= 0 ? "—" : v >= 1000 ? comma(v / 1000, 2) + NB + "ГГц" : Math.round(v) + NB + "МГц"),
    count: v => (known(v) ? group(v) : "—"),
    duration: sec => {
      const m = Math.max(1, Math.round(sec / 60)), d = Math.floor(m / 1440), hr = Math.floor(m / 60) % 24, mm = m % 60;
      const parts = d ? [d + NB + "дн", hr ? hr + NB + "ч" : ""] : hr ? [hr + NB + "ч", mm ? mm + NB + "мин" : ""] : [mm + NB + "мин"];
      return parts.filter(Boolean).join(" ");
    },
  };

  /* ---------------------------------------------------------------- детали экранов */
  function card(cls, title) {
    const c = h("div", "card" + (cls ? " " + cls : ""));
    if (title) c.appendChild(h("h2", null, title));
    return c;
  }
  const digits = s => Number(String(s).replace(/\D/g, "")) || 0;
  /** Крупное число: при изменении перекатываются только сменившиеся знаки. */
  class Num {
    constructor(cls) {
      this.el = h("span", "big num" + (cls ? " " + cls : ""));
      this.sr = h("span", "sr");
      this.box = h("span");
      this.box.setAttribute("aria-hidden", "true");
      this.el.appendChild(this.sr); this.el.appendChild(this.box);
      this.text = ""; this.glyphs = [];                 // справа налево
    }
    set(text) {
      if (text === this.text) return;
      const old = this.text, up = digits(text) >= digits(old) ? 1 : -1, move = old && NC.awake() && window.Look.motion() && this.el.animate && this.el.offsetWidth;
      const chars = Array.from(text).reverse();
      this.text = text; this.sr.textContent = text;
      while (this.glyphs.length > chars.length) this.glyphs.pop().g.remove();
      chars.forEach((c, i) => {
        let q = this.glyphs[i];
        if (!q) { q = { g: h("span", "g"), c: null }; this.glyphs.push(q); this.box.insertBefore(q.g, this.box.firstChild); }
        if (q.c === c) return;
        q.g.querySelectorAll(".old").forEach(o => o.remove());
        const was = q.g.firstChild, now = h("i", null, c);
        q.c = c;
        q.g.appendChild(now);
        if (!was) return;
        if (!move) { was.remove(); return; }
        const o = { duration: 450, easing: "cubic-bezier(.3,0,.1,1)" };
        was.className = "old";
        was.animate([{ transform: "none", opacity: 1 }, { transform: "translateY(" + -0.4 * up + "em)", opacity: 0 }], o).onfinish = () => was.remove();
        now.animate([{ transform: "translateY(" + 0.4 * up + "em)", opacity: 0 }, { transform: "none", opacity: 1 }], o);
      });
    }
  }
  /** Число и подпись на одной линии. */
  class Lead {
    constructor(cls) { this.el = h("div", "lead"); this.num = new Num(cls); this.cap = h("span", "cap"); this.el.appendChild(this.num.el); this.el.appendChild(this.cap); }
    set(value, caption) { this.num.set(value); put(this.cap, caption || ""); }
  }
  /** Сведения столбцами: [подпись, значение, пояснение]. Пояснение видно под указателем и по нажатию. */
  class Facts {
    constructor() { this.el = h("div", "facts"); this.all = new Map(); }
    set(list) {
      const seen = new Set();
      list.filter(Boolean).forEach((f, i) => {
        seen.add(f[0]);
        let q = this.all.get(f[0]);
        if (!q) {
          q = { el: h("div", "fact"), v: h("b") };
          q.el.appendChild(h("span", null, f[0])); q.el.appendChild(q.v);
          if (f[2]) {
            q.el.dataset.hint = "1"; q.el.tabIndex = 0; q.el.setAttribute("role", "button"); q.el.setAttribute("aria-expanded", "false");
            const flip = () => { const on = q.hint.hidden; q.hint.hidden = !on; q.el.setAttribute("aria-expanded", String(on)); };
            q.hint = h("small"); q.hint.hidden = true; q.el.appendChild(q.hint);
            q.el.addEventListener("click", flip);
            q.el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { flip(); e.preventDefault(); } });
          }
          this.all.set(f[0], q);
        }
        put(q.v, f[1]);
        if (q.hint && f[2] && q.hint.textContent !== f[2]) { q.hint.textContent = f[2]; q.el.title = f[2]; }
        if (this.el.children[i] !== q.el) this.el.insertBefore(q.el, this.el.children[i] || null);
      });
      this.all.forEach((q, k) => { if (!seen.has(k)) { q.el.remove(); this.all.delete(k); } });
    }
  }
  class Bar {
    constructor(tone, cls) { this.el = h("div", "bar t-" + tone + (cls ? " " + cls : "")); this.i = h("i"); this.el.appendChild(this.i); }
    set(v) { const p = known(v) ? Math.min(100, Math.max(0, v)) : 0, t = "translateX(" + (p > 0 ? Math.max(1.5, p) - 100 : -101).toFixed(1) + "%)"; if (t !== this.t) this.i.style.transform = this.t = t; }
  }
  class Rate {
    constructor(title, ic) { this.el = h("div", "rate"); this.t = h("span"); this.v = h("b"); this.el.appendChild(this.t); this.el.appendChild(this.v); this.head(title, ic); }
    head(title, ic) { if (this.key === title + ic) return; this.key = title + ic; this.t.textContent = ""; this.t.appendChild(icon(ic)); this.t.appendChild(document.createTextNode(title)); }
    set(v) { put(this.v, v); }
  }

  /* ---------------------------------------------------------------- значки программ */
  const icons = new Map(), wanted = new Map();
  let iconT = 0;
  const TOOL = () => icon("gear");
  function appIcon(a) {
    const box = h("span", "ico"), got = icons.get(a.path);
    box.setAttribute("aria-hidden", "true");
    if (got) box.appendChild(picture(got)); else box.appendChild(TOOL());
    if (got === undefined && a.path) {
      if (!wanted.has(a.path)) wanted.set(a.path, { id: a.id, boxes: [] });
      wanted.get(a.path).boxes.push(box);
      if (!iconT) iconT = setTimeout(loadIcons, 60);
    }
    return box;
  }
  function picture(src) { const i = h("img"); i.src = src; i.alt = ""; i.width = i.height = 20; return i; }
  async function loadIcons() {
    iconT = 0;
    const part = Array.from(wanted.entries()).slice(0, 60);
    part.forEach(([p]) => wanted.delete(p));
    if (!part.length) return;
    try {
      const got = (await NC.api("POST", "/api/system/icons", { ids: part.map(([, w]) => w.id) })).icons || {};
      part.forEach(([p, w]) => {
        const src = got[w.id], ok = typeof src === "string" && src.indexOf("data:image/png;base64,") === 0 ? src : null;
        if (icons.size > 600) icons.clear();
        icons.set(p, ok);
        if (ok) w.boxes.forEach(b => { b.textContent = ""; b.appendChild(picture(ok)); });
      });
    } catch (e) { /* без значков: в следующий раз спросим снова */ }
    if (wanted.size && !iconT) iconT = setTimeout(loadIcons, 60);
  }

  /* ---------------------------------------------------------------- список программ внутри раздела */
  // Панель строки меню узкая, но это не телефон: под указателем мыши строки остаются плотными.
  const narrow = document.documentElement.classList.contains("mini") ? { matches: false, addEventListener: () => {} } : window.matchMedia("(max-width: 760px)");
  const KIND = {
    cpu: { tone: "blue", text: a => F.share(a.cpu) }, gpu: { tone: "orange", text: a => F.share(a.gpu) }, memory: { tone: "aqua", text: a => F.memory(a.memory) },
    disk: { tone: "yellow", text: a => F.rate(a.disk) }, network: { tone: "green", text: a => F.rate(a.network) },
  };
  class AppList {
    constructor(kind, title) {
      this.kind = kind; this.rows = new Map();
      this.el = card("", null);
      const head = h("div", "card-head");
      head.appendChild(h("h2", null, title || "Программы"));
      if (kind === "cpu") head.appendChild(h("span", "muted tiny", "100% = одно ядро"));
      this.none = h("p", "none", "Собираю данные…");
      this.box = h("div", "apps");
      this.box.setAttribute("role", "list");
      this.el.appendChild(head); this.el.appendChild(this.none); this.el.appendChild(this.box);
    }
    set(apps, ready) {
      const k = KIND[this.kind], H = narrow.matches ? 36 : 28, move = window.Look.motion() && this.rows.size > 0, seen = new Set(), peak = apps.length ? apps[0][this.kind] : 1;
      this.none.hidden = apps.length > 0;
      put(this.none, ready ? "Сейчас никто" : "Собираю данные…");
      apps.forEach((a, i) => {
        seen.add(a.id);
        let r = this.rows.get(a.id);
        if (r && r.path !== a.path) { r.el.remove(); r = null; }
        const fresh = !r;
        if (fresh) {
          r = { path: a.path, el: h("div", "app"), nm: h("span", "nm"), nt: h("span", "nt"), bar: new Bar(k.tone, "h5"), vl: h("span", "vl") };
          r.el.setAttribute("role", "listitem"); r.el.title = a.path || "";
          [appIcon(a), r.nm, r.nt, r.bar.el, r.vl].forEach(e => r.el.appendChild(e));
          this.box.appendChild(r.el);
          this.rows.set(a.id, r);
        }
        put(r.nm, a.name); put(r.nt, a.note || ""); put(r.vl, k.text(a)); r.bar.set(100 * a[this.kind] / Math.max(peak, 1e-9));
        const at = "translateY(" + i * H + "px)";
        if (r.at !== at) {
          r.el.classList.toggle("move", move && !fresh);
          r.el.style.transform = r.at = at;
          if (fresh && move && r.el.animate) r.el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400 });
        }
        r.el.style.height = H + "px";
      });
      this.rows.forEach((r, id) => { if (!seen.has(id)) { r.el.remove(); this.rows.delete(id); } });
      this.box.style.height = apps.length * H + "px";
    }
  }

  window.Parts = { F: F, NB: NB, comma: comma, known: known, card: card, Num: Num, Lead: Lead, Facts: Facts, Bar: Bar, Rate: Rate, AppList: AppList, appIcon: appIcon, narrow: narrow };
})();
