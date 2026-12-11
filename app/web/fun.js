/* NetCheck — игрушки: эмодзи и мини-Клоды в пустых местах окна.
   Клик — падает (гравитация, отскок, катится), можно схватить и бросить, упавшего — пнуть.
   Клик по Клоду в шапке — дождь из эмодзи. Через несколько секунд всё возвращается на места. */
(function () {
  "use strict";
  // пары по теме: [светлый, тёмный] — по-настоящему светлые и по-настоящему тёмные эмодзи;
  // какой показать, решает CSS (attr) — при смене темы игрушки меняются сами, без JS
  const EMOJI = [["🤍", "🖤"], ["🕊️", "🐦‍⬛"], ["☁️", "🌑"], ["🐻‍❄️", "🐈‍⬛"], ["🦢", "🦇"], ["⚪", "⚫"], ["🌕", "🌚"],
    ["🐑", "🕷️"], ["🧊", "🎱"], ["🦷", "♠️"], ["🍙", "🍘"], ["💭", "🕶️"], ["❄️", "🎩"], ["🐇", "🦍"], ["🥛", "☕"],
    ["🏐", "🏴"], ["🌼", "🥀"], ["🐚", "🪨"], ["🦄", "🐃"], ["🧻", "📷"]];
  // NFT-подарки (коллекционные, свои): модель, узор-символ, фон и номер; у каждого светлый и тёмный вариант
  const NFT = [
    { n: "Пушистый призрак", m: ["👻", "👻"], sym: "✦" }, { n: "Ночной кот", m: ["🐈", "🐈‍⬛"], sym: "★" },
    { n: "Лунная сова", m: ["🦉", "🦉"], sym: "☾" }, { n: "Хрустальный шар", m: ["🔮", "🎱"], sym: "◆" },
    { n: "Ворон", m: ["🕊️", "🐦‍⬛"], sym: "✧" }, { n: "Сердце", m: ["🤍", "🖤"], sym: "♥" },
    { n: "Цилиндр", m: ["🎩", "🎩"], sym: "♠" }, { n: "Медведь", m: ["🐻‍❄️", "🐻"], sym: "❄" },
    { n: "Летучая мышь", m: ["🦢", "🦇"], sym: "✶" }, { n: "Кольцо", m: ["💍", "💍"], sym: "◇" },
    { n: "Корона", m: ["👑", "👑"], sym: "✦" }, { n: "Ракета", m: ["🚀", "🚀"], sym: "✷" }];
  const NFT_BG = [  // [светлый1, светлый2, тёмный1, тёмный2]
    ["#ffffff", "#e6e6ee", "#2e2e3a", "#0b0b10"], ["#f7f0e2", "#dfcfb2", "#3e2f1d", "#120c05"],
    ["#eef3ff", "#c9d6f3", "#1c2848", "#070b18"], ["#f5effc", "#d7c8f0", "#35203f", "#100813"],
    ["#ecfaf3", "#c3e6d4", "#173a31", "#06120e"], ["#fff0f0", "#f0caca", "#3f1b22", "#12060a"]];
  const HELD = ["🎮", "🏓", "☕", "📡", "🍪", "⚡", "🧡", "🎯"];
  const GRID = ["..HHHHHHHHHHHH..", "..BBEBBBBBBEBB..", "BBBBEBBBBBBEBBBB", "BBBBBBBBBBBBBBBB",
                "..BBBBBBBBBBBB..", "..DDDDDDDDDDDD..", "...L.L....L.L...", "...L.L....L.L...", "...L.L....L.L..."];
  const COL = { H: "#e8926f", B: "#d97757", E: "#141414", D: "#b85f42", L: "#c4664a" };
  const NS = "http://www.w3.org/2000/svg";
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pick = a => a[Math.floor(Math.random() * a.length)];
  // подарки в стиле Telegram: свои, нарисованные CSS — цветная карточка, блик, искры, при клике открываются
  const GIFTS = [["🎁", "#7ab8ff", "#3d6dff"], ["🧸", "#ffb878", "#e0703a"], ["💝", "#ff9cbc", "#e5486f"], ["🌹", "#ff8a8a", "#c62f45"],
    ["🎂", "#ffd977", "#f08a3a"], ["💎", "#8ef2ff", "#2a8df4"], ["🚀", "#bba6ff", "#6a4cf0"], ["🍾", "#a6edb0", "#2fa86a"],
    ["🏆", "#ffe492", "#e2a21c"], ["💍", "#eadcff", "#9a7bd8"], ["🌷", "#ffb3d9", "#d9488f"], ["⭐", "#fff1a1", "#f0b21c"]];
  // одно место — одна и та же игрушка, пока окно открыто: при смене вкладки ничего не «перемешивается»
  const slots = new Map();
  function slotSpec(key) {
    let sp = slots.get(key);
    if (!sp) {
      const r = Math.random();
      sp = r < 0.24 ? { kind: "claude", held: Math.random() < 0.7 ? pick(HELD) : null }
        : r < 0.42 ? { kind: "gift", gift: pick(GIFTS) }
        : r < 0.62 ? { kind: "nft", nft: pick(NFT), bg: pick(NFT_BG), num: 1 + Math.floor(Math.random() * 9999) }
        : { kind: "emoji", e: pick(EMOJI) };
      sp.delay = (-Math.random() * 4).toFixed(2) + "s";
      slots.set(key, sp);
    }
    return sp;
  }

  function claude() {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 16 9");
    s.setAttribute("shape-rendering", "crispEdges");
    GRID.forEach((row, y) => [...row].forEach((c, x) => {
      if (c === ".") return;
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", x); r.setAttribute("y", y); r.setAttribute("width", 1); r.setAttribute("height", 1);
      r.setAttribute("fill", COL[c]);
      if (c === "E") r.setAttribute("class", "eye");
      if (c === "L") r.setAttribute("class", "leg " + (x < 8 ? "l1" : "l2"));
      s.appendChild(r);
    }));
    return s;
  }

  const layer = document.createElement("div");
  layer.className = "fun";
  layer.setAttribute("aria-hidden", "true");
  const toys = [];   // {el, home:{x,y}|null, body:null|{...}}
  const bodies = [];
  let raf = 0;

  function makeToy(kind, size, spec) {
    spec = spec || (kind === "gift" ? { gift: pick(GIFTS) } : kind === "claude" ? { held: Math.random() < 0.7 ? pick(HELD) : null }
      : kind === "nft" ? { nft: pick(NFT), bg: pick(NFT_BG), num: 1 + Math.floor(Math.random() * 9999) } : { e: pick(EMOJI) });
    const el = document.createElement("div");
    el.className = "toy " + kind;
    el.style.width = el.style.height = size + "px";
    if (kind === "claude") {
      el.appendChild(claude());
      if (spec.held) { const e = document.createElement("span"); e.className = "held"; e.textContent = spec.held; el.appendChild(e); }
    } else if (kind === "gift") {
      const g = spec.gift;
      el.style.setProperty("--g1", g[1]); el.style.setProperty("--g2", g[2]);
      const add = (cls, txt) => { const x = document.createElement("span"); x.className = cls; if (txt) x.textContent = txt; el.appendChild(x); return x; };
      add("g-card"); add("g-shine");
      add("g-e", g[0]).style.fontSize = Math.round(size * 0.52) + "px";
      for (let i = 0; i < 3; i++) add("g-spark s" + i);
    } else if (kind === "nft") {
      const n = spec.nft, bg = spec.bg;
      ["--bl1", "--bl2", "--bd1", "--bd2"].forEach((k, i) => el.style.setProperty(k, bg[i]));
      el.title = n.n + " #" + spec.num;
      const add = (cls, txt) => { const x = document.createElement("span"); x.className = cls; if (txt) x.textContent = txt; el.appendChild(x); return x; };
      add("n-card");
      const pat = add("n-pat");
      for (let i = 0; i < 6; i++) { const x = document.createElement("i"); x.textContent = n.sym; pat.appendChild(x); }
      const m = add("n-m");
      m.dataset.l = n.m[0]; m.dataset.d = n.m[1];
      m.style.fontSize = Math.round(size * 0.5) + "px";
      add("n-holo");
      add("n-num", "#" + spec.num);
    } else {
      const e = document.createElement("span");
      e.className = "e";
      e.dataset.l = spec.e[0]; e.dataset.d = spec.e[1];
      e.style.fontSize = Math.round(size * 0.56) + "px";
      el.appendChild(e);
    }
    el.style.animationDelay = spec.delay || (-Math.random() * 4).toFixed(2) + "s";
    el.addEventListener("pointerdown", grab);
    return el;
  }

  // конфетти при открытии подарка
  function burst(el) {
    const r = el.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const g1 = el.style.getPropertyValue("--g1") || "#ffd977", g2 = el.style.getPropertyValue("--g2") || "#f08a3a";
    for (let i = 0; i < 14; i++) {
      const c = document.createElement("i");
      c.className = "confetti";
      const a = Math.random() * Math.PI * 2, d = 40 + Math.random() * 60;
      c.style.left = cx + "px"; c.style.top = cy + "px";
      c.style.setProperty("--dx", Math.cos(a) * d + "px"); c.style.setProperty("--dy", Math.sin(a) * d - 30 + "px");
      c.style.setProperty("--r", (Math.random() * 720 - 360) + "deg");
      c.style.background = [g1, g2, "#fff", "#ffd54a"][i % 4];
      layer.appendChild(c);
      setTimeout(() => c.remove(), 900);
    }
    el.classList.add("opened");
  }

  /* ---------------- места: щели в шапке, пустая середина карточки теста, поля по бокам */
  function zones() {
    const z = [];
    const vw = window.innerWidth;
    const brand = document.querySelector(".brand"), tabs = document.getElementById("tabs"), pill = document.getElementById("statusPill");
    if (brand && tabs && pill) {
      const a = brand.getBoundingClientRect(), b = tabs.getBoundingClientRect(), c = pill.getBoundingClientRect();
      if (b.left - a.right > 70) z.push({ id: "h1", x: a.right + 12, y: a.top + 2, w: b.left - a.right - 24, h: a.height - 4, n: 3, size: 24, fixed: true, z: 26 });
      if (c.left - b.right > 70) z.push({ id: "h2", x: b.right + 12, y: b.top - 2, w: c.left - b.right - 24, h: b.height + 4, n: 3, size: 24, fixed: true, z: 26 });
    }
    const hero = document.querySelector(".view.active .hero");
    if (hero && !hero.querySelector(".progress")) {
      const r = hero.getBoundingClientRect(), p = hero.querySelector("p"), act = hero.querySelector(".actions");
      if (p && act) {
        let left = p.getBoundingClientRect().left + Math.min(p.scrollWidth, p.getBoundingClientRect().width);
        hero.querySelectorAll(".opts > *").forEach(x => { left = Math.max(left, x.getBoundingClientRect().right); });
        left += 24;
        const right = act.getBoundingClientRect().left - 24;
        if (right - left > 90) z.push({ id: "hero-" + (hero.id || "x"), x: left, y: r.top + window.scrollY + 14, w: right - left, h: Math.max(40, r.height - 40), n: Math.min(6, Math.floor((right - left) / 80)), size: 30, scroll: true, z: 15 });
      }
    }
    const main = document.querySelector("main");
    if (main) {
      const m = main.getBoundingClientRect();
      const g = Math.min(m.left, vw - m.right);
      if (g > 64) {
        const n = Math.max(2, Math.min(7, Math.floor(window.innerHeight / 140)));
        z.push({ id: "sl", x: 8, y: 90, w: g - 16, h: window.innerHeight - 140, n: n, size: Math.min(46, g - 20), fixed: true, z: 5 });
        z.push({ id: "sr", x: vw - g + 8, y: 90, w: g - 16, h: window.innerHeight - 140, n: n, size: Math.min(46, g - 20), fixed: true, z: 5 });
      }
    }
    return z;
  }

  // раскладка без пересоздания: игрушка того же места остаётся тем же элементом (не мигает,
  // анимация не начинается заново), меняется только позиция; новые места получают свою игрушку
  function layout() {
    const want = new Map();
    zones().forEach(z => {
      for (let i = 0; i < z.n; i++) {
        const key = z.id + ":" + i + "/" + z.n;
        const sp = slotSpec(key);
        const size = sp.kind === "claude" ? Math.round(z.size * 1.25) : sp.kind === "gift" || sp.kind === "nft" ? Math.round(z.size * 1.15) : z.size;
        const fx = z.w > z.h ? (i + 0.5) / z.n : 0.5 + ((sp.jx == null ? (sp.jx = Math.random() - 0.5) : sp.jx)) * 0.5;
        const fy = z.w > z.h ? 0.5 + ((sp.jy == null ? (sp.jy = Math.random() - 0.5) : sp.jy)) * 0.4 : (i + 0.5) / z.n;
        const x = z.x + fx * z.w - size / 2, y = z.y + fy * z.h - size / 2;
        want.set(key, { sp: sp, size: size, x: Math.round(x), y: Math.round(z.fixed || z.scroll ? y : y + window.scrollY), z: z });
      }
    });
    for (let i = toys.length - 1; i >= 0; i--) {
      const t = toys[i];
      if (t.body) continue;
      const w = want.get(t.key);
      if (!w || w.size !== t.size) { t.el.remove(); toys.splice(i, 1); continue; }
      t.el.style.left = w.x + "px"; t.el.style.top = w.y + "px";
      want.delete(t.key);
    }
    want.forEach((w, key) => {
      if (toys.some(t => t.key === key && t.body)) return;   // эта игрушка сейчас летает
      const el = makeToy(w.sp.kind, w.size, w.sp);
      el.style.position = w.z.fixed ? "fixed" : "absolute";
      el.style.left = w.x + "px"; el.style.top = w.y + "px";
      el.style.zIndex = w.z.z;
      if (!reduce) el.classList.add("idle");
      el.classList.add("appear");
      layer.appendChild(el);
      toys.push({ el: el, body: null, key: key, size: w.size });
    });
  }

  /* ---------------- физика */
  function toBody(el, vx, vy) {
    const r = el.getBoundingClientRect();
    el.classList.remove("idle", "pop");
    el.style.zIndex = 45;
    el.style.position = "fixed";
    el.style.left = "0px"; el.style.top = "0px";
    const b = { el: el, x: r.left, y: r.top, s: r.width, vx: vx, vy: vy, rot: 0, vr: (Math.random() - 0.5) * 600, floorT: 0, held: false };
    bodies.push(b);
    const t = toys.find(t => t.el === el);
    if (t) t.body = b;
    el.classList.add("falling");
    if (el.classList.contains("claude")) el.classList.add("dizzy");
    loop();
    return b;
  }

  function step(dt) {
    const W = window.innerWidth, H = window.innerHeight;
    for (const b of bodies) {
      if (b.held) continue;
      b.vy += 2200 * dt;
      b.x += b.vx * dt; b.y += b.vy * dt;
      const floor = H - b.s - 2;
      if (b.y > floor) {
        b.y = floor;
        b.vy = Math.abs(b.vy) > 160 ? -b.vy * 0.45 : 0;
        b.vx *= 0.86;
        b.vr = b.vx / (b.s / 2) * 57.3;  // катится
      }
      if (b.x < 0) { b.x = 0; b.vx = Math.abs(b.vx) * 0.6; }
      if (b.x > W - b.s) { b.x = W - b.s; b.vx = -Math.abs(b.vx) * 0.6; }
      if (b.y < -200) b.vy = Math.abs(b.vy) * 0.3;
      b.rot += b.vr * dt;
      b.age = (b.age || 0) + dt;
      if (Math.abs(b.vy) < 90 && Math.abs(b.vx) < 40) { b.vx *= 0.9; b.vr *= 0.9; b.floorT += dt; } else if (Math.abs(b.vy) > 300) b.floorT = 0;
    }
    // столкновения: упавшие складываются в кучку
    for (let i = 0; i < bodies.length; i++) for (let j = i + 1; j < bodies.length; j++) {
      const a = bodies[i], c = bodies[j];
      if (a.held || c.held) continue;
      const dx = (c.x + c.s / 2) - (a.x + a.s / 2), dy = (c.y + c.s / 2) - (a.y + a.s / 2);
      const min = (a.s + c.s) * 0.42, d = Math.hypot(dx, dy);
      if (d > 0 && d < min) {
        const nx = dx / d, ny = dy / d, push = (min - d) / 2;
        a.x -= nx * push; a.y -= ny * push; c.x += nx * push; c.y += ny * push;
        const rv = (c.vx - a.vx) * nx + (c.vy - a.vy) * ny;
        if (rv < 0) { const k = -rv * 0.8; a.vx -= k * nx; a.vy -= k * ny; c.vx += k * nx; c.vy += k * ny; }
      }
    }
    for (let i = bodies.length - 1; i >= 0; i--) {
      const b = bodies[i];
      b.el.style.transform = "translate(" + b.x.toFixed(1) + "px," + b.y.toFixed(1) + "px) rotate(" + b.rot.toFixed(1) + "deg)";
      if ((b.floorT > (b.rain ? 4 : 7) || b.age > (b.rain ? 9 : 14)) && !b.gone && !b.held) {
        b.gone = true;
        b.el.classList.add("vanish");
        setTimeout(() => restore(b), 450);
      }
    }
  }

  function restore(b) {
    const i = bodies.indexOf(b);
    if (i >= 0) bodies.splice(i, 1);
    const t = toys.find(t => t.body === b);
    b.el.remove();
    if (t) { // на старое место — новая игрушка с «поп»
      const idx = toys.indexOf(t);
      toys.splice(idx, 1);
      relayoutSoon();
    }
  }

  let last = 0;
  function loop() {
    if (raf) return;
    last = performance.now();
    const tick = now => {
      // реальное время (кадры могут быть редкими), шагами не больше 20 мс — чтобы ничего не «пролетало» сквозь пол
      let left = Math.min(0.25, (now - last) / 1000);
      last = now;
      while (left > 0) { const d = Math.min(0.02, left); step(d); left -= d; }
      raf = bodies.length ? requestAnimationFrame(tick) : 0;
    };
    raf = requestAnimationFrame(tick);
  }

  /* ---------------- мышь: клик — уронить/пнуть, тянуть — бросить */
  function grab(e) {
    e.preventDefault();
    const el = e.currentTarget;
    let b = bodies.find(b => b.el === el);
    const fresh = !b;
    if (!b && el.classList.contains("gift") && !el.classList.contains("opened")) burst(el);
    if (!b) b = toBody(el, (Math.random() - 0.5) * 220, -260);
    const sx = e.clientX, sy = e.clientY, ox = e.clientX - b.x, oy = e.clientY - b.y;
    let moved = false, hist = [];
    const move = ev => {
      if (!moved && Math.hypot(ev.clientX - sx, ev.clientY - sy) < 5) return;
      moved = true;
      b.held = true;
      b.x = ev.clientX - ox; b.y = ev.clientY - oy;
      hist.push([performance.now(), ev.clientX, ev.clientY]);
      if (hist.length > 5) hist.shift();
      b.el.style.transform = "translate(" + b.x + "px," + b.y + "px) rotate(" + b.rot + "deg)";
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (moved && hist.length > 1) {      // бросок
        const [t0, x0, y0] = hist[0], [t1, x1, y1] = hist[hist.length - 1];
        const dt = Math.max(0.016, (t1 - t0) / 1000);
        b.vx = Math.max(-2500, Math.min(2500, (x1 - x0) / dt));
        b.vy = Math.max(-2500, Math.min(2500, (y1 - y0) / dt));
        b.vr = b.vx * 0.6;
      } else if (!fresh) {                  // пинок упавшего
        b.vx = (Math.random() - 0.5) * 900; b.vy = -900 - Math.random() * 500; b.vr = (Math.random() - 0.5) * 1400;
      }
      b.held = false; b.floorT = 0; b.age = 0; b.gone = false;
      b.el.classList.remove("vanish");
      loop();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  /* ---------------- дождь из эмодзи по клику на Клода в шапке */
  function rain() {
    const n = 18, W = window.innerWidth;
    for (let i = 0; i < n; i++) {
      setTimeout(() => {
        const r = Math.random(), kind = r < 0.22 ? "claude" : r < 0.45 ? "gift" : r < 0.68 ? "nft" : "emoji";
        const size = kind === "claude" ? 40 : 32 + Math.round(Math.random() * 10);
        const el = makeToy(kind, size);
        el.style.position = "fixed";
        el.style.left = (Math.random() * (W - size)) + "px";
        el.style.top = (-size - 10) + "px";
        layer.appendChild(el);
        const b = toBody(el, (Math.random() - 0.5) * 300, Math.random() * 200);
        b.rain = true;
      }, i * 70);
    }
  }

  let relayT = 0;
  function relayoutSoon() { clearTimeout(relayT); relayT = setTimeout(layout, 300); }

  function init() {
    document.body.appendChild(layer);
    const coder = document.querySelector(".brand .coder");
    if (coder) {
      coder.style.cursor = "pointer";
      coder.setAttribute("title", "Нажми на меня 🧡");
      coder.addEventListener("click", () => { coder.classList.remove("jump"); void coder.offsetWidth; coder.classList.add("jump"); rain(); });
    }
    // боковые пиксельные маскоты тоже падают
    document.querySelectorAll(".mascot").forEach(m => {
      m.style.pointerEvents = "auto";
      m.style.cursor = "pointer";
      m.addEventListener("click", () => { m.classList.remove("tumble"); void m.offsetWidth; m.classList.add("tumble"); });
    });
    window.addEventListener("resize", relayoutSoon);
    document.getElementById("tabs").addEventListener("click", relayoutSoon);
    // карточка теста перерисовывается — пересчитать места, когда её размер меняется
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(relayoutSoon);
      document.querySelectorAll(".hero").forEach(x => ro.observe(x));
    }
    setTimeout(layout, 600);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  window.NC && (window.NC.funRain = rain);
})();
