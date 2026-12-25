/* NetPulse — внешний вид: тема, прозрачность, фон окна, плавность.
   Подключается первым, до отрисовки: страница сразу появляется в нужной теме. */
(function () {
  "use strict";
  const root = document.documentElement;
  const bridge = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.netcheck;
  /** Условие экрана или системы. Читаем один объект, слушаем другой: если в Chrome прочитать matches раньше события «change»,
      это событие не придёт, и страница останется наполовину в старой теме или вёрстке. */
  function media(q) {
    if (!window.matchMedia) return { matches: false, listen: () => {} };
    const now = window.matchMedia(q), news = window.matchMedia(q);
    return { get matches() { return now.matches; }, listen: fn => { if (news.addEventListener) news.addEventListener("change", fn); else if (news.addListener) news.addListener(fn); } };
  }
  const sysDark = media("(prefers-color-scheme: dark)"), sysStill = media("(prefers-reduced-motion: reduce)"),
    sysSolid = media("(prefers-reduced-transparency: reduce)");

  // Тона разделов: светлая и тёмная тема.
  const TONES = {
    blue: ["37 125 224", "51 140 237"], orange: ["244 114 48", "231 102 36"], aqua: ["0 184 148", "0 168 136"], yellow: ["242 166 0", "210 142 5"],
    green: ["0 138 23", "10 172 35"], pink: ["238 127 172", "226 77 139"], red: ["236 70 71", "235 98 99"], violet: ["106 76 226", "152 135 239"],
  };
  // Цвет окна под стеклом.
  const WIN = ["243 243 246", "30 30 33"];

  const look = { theme: "auto", transparency: 0.75, animated: true };
  let powerSave = false, solidMac = false, tone = null, front = 0, resizeT = 0, told = "";
  // На Mac вид приходит вместе со страницей (адрес у неё каждый раз новый), телефон помнит свой сам.
  try { Object.assign(look, clean(JSON.parse(root.dataset.look || localStorage.getItem("np.look") || "{}"))); } catch (e) { /* хранилище недоступно */ }

  // Хранилище может изменить кто угодно: берём только понятные значения.
  function clean(o) {
    const out = {};
    if (!o || typeof o !== "object") return out;
    if (["auto", "light", "dark"].indexOf(o.theme) >= 0) out.theme = o.theme;
    if (typeof o.transparency === "number" && isFinite(o.transparency)) out.transparency = Math.min(1, Math.max(0, o.transparency));
    if (typeof o.animated === "boolean") out.animated = o.animated;
    return out;
  }

  const isDark = () => (look.theme === "auto" ? sysDark.matches : look.theme === "dark");
  const solid = () => solidMac || sysSolid.matches;
  const glass = () => (solid() ? 0 : look.transparency);
  const motion = () => look.animated && !sysStill.matches && !powerSave;

  function apply() {
    const dark = isDark(), t = glass(), k = dark ? 0.35 + 0.45 * t : 0.8;
    root.dataset.theme = dark ? "dark" : "light";
    root.classList.toggle("native", !!bridge);
    root.classList.toggle("calm", !motion());
    root.classList.toggle("solid", solid());
    const set = (n, v) => root.style.setProperty(n, String(v));
    Object.keys(TONES).forEach(n => set("--" + n, TONES[n][dark ? 1 : 0]));
    set("--win", WIN[dark ? 1 : 0]);
    set("--veil", (1 - t).toFixed(3));                       // краска окна поверх размытого рабочего стола
    set("--fill", (dark ? 0.42 + 0.46 * (1 - t) : 0.6 + 0.34 * (1 - t)).toFixed(3));
    set("--sheen", (k * (dark ? 0.24 : 0.7)).toFixed(3));    // блеск сверху
    set("--inner", (k * 0.45).toFixed(3));                   // внутренний блик
    [1, dark ? 0.45 : 0.6, dark ? 0.3 : 0.5, 0.8].forEach((m, i) => set("--rim" + i, (k * m).toFixed(3)));
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = dark ? "#1e1e21" : "#f3f3f6";
    // Окно на Mac само размывает рабочий стол под страницей: ему нужны тема и прозрачность.
    if (bridge && told !== look.theme + t) { told = look.theme + t; bridge.postMessage({ action: "look", theme: look.theme, transparency: t }); }
    repaint();
  }

  /* ---------------------------------------------------------------- фон: сетка переливов 3 × 3 и две волны */
  const rgb = s => s.split(" ").map(Number);
  function mesh(dark) {
    const own = tone && TONES[tone] ? rgb(TONES[tone][dark ? 1 : 0]) : null;
    const c = (r, g, b, a) => [own ? own[0] : r, own ? own[1] : g, own ? own[2] : b, a];
    return [c(0, 122, 255, 1), c(88, 86, 214, 0.8), c(175, 82, 222, 1),
      c(50, 173, 230, 0.5), [0, 0, 0, 0], c(175, 82, 222, 0.7),
      c(48, 176, 199, 0.9), c(0, 122, 255, 0.4), c(88, 86, 214, 1)];
  }
  function paint(canvas) {
    // Плавным переливам хватает четверти размера: памяти уходит в 16 раз меньше.
    const w = Math.max(48, Math.ceil(window.innerWidth / 4)), h = Math.max(48, Math.ceil(window.innerHeight / 4));
    const dark = isDark(), strength = (dark ? 0.42 : 0.3) - (bridge ? 0.16 * glass() : 0), C = mesh(dark);
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(w, h), d = img.data, ease = v => v * v * (3 - 2 * v);
    let i = 0;
    for (let y = 0; y < h; y++) {
      const fy = (y + 0.5) / h, xm = fy < 0.5 ? 0.5 + 0.1 * fy : 0.65 - 0.2 * fy;
      for (let x = 0; x < w; x++, i += 4) {
        const fx = (x + 0.5) / w, ym = 0.45 + 0.1 * fx, right = fx >= xm, low = fy >= ym;
        const s = ease(right ? (fx - xm) / (1 - xm) : fx / xm), t = ease(low ? (fy - ym) / (1 - ym) : fy / ym);
        const o = (low ? 3 : 0) + (right ? 1 : 0), a = C[o], b = C[o + 1], c = C[o + 3], e = C[o + 4];
        const wa = (1 - s) * (1 - t) * a[3], wb = s * (1 - t) * b[3], wc = (1 - s) * t * c[3], we = s * t * e[3], sum = wa + wb + wc + we;
        if (sum <= 0) continue;
        d[i] = (a[0] * wa + b[0] * wb + c[0] * wc + e[0] * we) / sum;
        d[i + 1] = (a[1] * wa + b[1] * wb + c[1] * wc + e[1] * we) / sum;
        d[i + 2] = (a[2] * wa + b[2] * wb + c[2] * wc + e[2] * we) / sum;
        d[i + 3] = 255 * sum * strength;
      }
    }
    ctx.putImageData(img, 0, 0);
    wave(ctx, w, h, 0.4, 0, dark ? 0.1 : 0.45);
    wave(ctx, w, h, 2.6, -0.22 * h, dark ? 0.07 : 0.35);
  }
  function wave(ctx, w, h, phase, shift, alpha) {
    const g = ctx.createLinearGradient(0, shift, 0, h + shift);
    g.addColorStop(0, "rgba(255,255,255," + alpha + ")");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let i = 0; i <= 80; i++) ctx.lineTo(w * i / 80, h / 2 + Math.sin(i / 80 * Math.PI * 2.2 + phase) * h * 0.16 + shift);
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fill();
  }
  const layers = () => document.querySelectorAll(".backdrop canvas");
  function repaint() { const l = layers(); if (l.length) paint(l[front]); }
  /** Перекрасить окно в тон раздела: новый слой проступает поверх старого. */
  function tint(name) {
    if (name === tone) return;
    tone = name;
    const l = layers();
    if (l.length < 2) return;
    front = 1 - front;
    paint(l[front]);
    l[front].classList.add("on");
    l[1 - front].classList.remove("on");
  }
  window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(repaint, 120); });
  [sysDark, sysStill, sysSolid].forEach(m => m.listen(changed));

  const listeners = [];
  function changed() { apply(); listeners.forEach(fn => fn()); }

  window.Look = {
    TONES: TONES,
    media: media,
    /** Новые значения: тема, прозрачность, анимация. Лишнее и непонятное отбрасывается. */
    set: o => { Object.assign(look, clean(o)); try { localStorage.setItem("np.look", JSON.stringify(look)); } catch (e) { /* приватный режим */ } changed(); },
    get: () => Object.assign({}, look),
    tint: tint,
    motion: motion,
    dark: isDark,
    solid: solid,
    still: () => sysStill.matches || powerSave,
    /** macOS бережёт заряд: анимация выключается сама. */
    saving: on => { if (powerSave !== !!on) { powerSave = !!on; changed(); } },
    /** Включено «Уменьшить прозрачность»: сам WebKit странице об этом не говорит. */
    solidMac: on => { if (solidMac !== !!on) { solidMac = !!on; changed(); } },
    onChange: fn => listeners.push(fn),
  };
  apply();
  document.addEventListener("DOMContentLoaded", () => { const l = layers(); if (l.length) { paint(l[front]); l[front].classList.add("on"); } });
})();
