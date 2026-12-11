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
  const HELD = ["🎮", "🏓", "☕", "📡", "🍪", "⚡", "🧡", "🎯"];
  const GRID = ["..HHHHHHHHHHHH..", "..BBEBBBBBBEBB..", "BBBBEBBBBBBEBBBB", "BBBBBBBBBBBBBBBB",
                "..BBBBBBBBBBBB..", "..DDDDDDDDDDDD..", "...L.L....L.L...", "...L.L....L.L...", "...L.L....L.L..."];
  const COL = { H: "#e8926f", B: "#d97757", E: "#141414", D: "#b85f42", L: "#c4664a" };
  const NS = "http://www.w3.org/2000/svg";
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pick = a => a[Math.floor(Math.random() * a.length)];
  // одно место — одна и та же игрушка, пока окно открыто: при смене вкладки ничего не «перемешивается»
  const slots = new Map();
  function slotSpec(key) {
    let sp = slots.get(key);
    if (!sp) {
      const r = Math.random();
      sp = r < 0.35 ? { kind: "claude", held: Math.random() < 0.7 ? pick(HELD) : null } : { kind: "emoji", e: pick(EMOJI) };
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
    spec = spec || (kind === "claude" ? { held: Math.random() < 0.7 ? pick(HELD) : null } : { e: pick(EMOJI) });
    const el = document.createElement("div");
    el.className = "toy " + kind;
    el.style.width = el.style.height = size + "px";
    if (kind === "claude") {
      el.appendChild(claude());
      if (spec.held) { const e = document.createElement("span"); e.className = "held"; e.textContent = spec.held; el.appendChild(e); }
    } else {
      const e = document.createElement("span");
      e.className = "e";
      e.dataset.l = spec.e[0]; e.dataset.d = spec.e[1];
      e.style.fontSize = Math.round(size * 0.56) + "px";
      el.appendChild(e);
    }
    el.style.animationDelay = spec.delay || (-Math.random() * 4).toFixed(2) + "s";
    el.addEventListener("pointerdown", grab);
    el.addEventListener("dblclick", e => { e.preventDefault(); destroy(el); });
    el.title = "Клик — уронить, тянуть — бросить, двойной клик — разбить";
    return el;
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
        const size = sp.kind === "claude" ? Math.round(z.size * 1.25) : z.size;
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
    // анимации покачивания/появления держат свой transform — снимаем их, иначе физика «прыгает» вбок
    el.classList.remove("idle", "pop", "appear");
    el.style.animation = "none";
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
        if (b.vy > SMASH_V && !b.gone) { b.y = floor; smash(b); continue; }   // брошен об пол — вдребезги
        b.y = floor;
        b.vy = Math.abs(b.vy) > 160 ? -b.vy * 0.45 : 0;
        b.vx *= 0.86;
        b.vr = b.vx / (b.s / 2) * 57.3;  // катится
      }
      if ((b.x < 0 || b.x > W - b.s) && Math.abs(b.vx) > SMASH_V && !b.gone) {   // и об стену тоже
        b.x = Math.max(0, Math.min(W - b.s, b.x)); smash(b); continue;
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
      if ((b.floorT > (b.rain ? 4 : 7) || b.age > (b.rain ? 9 : 14)) && !b.gone && !b.held) smash(b);
    }
  }

  function restore(b) {
    const i = bodies.indexOf(b);
    if (i >= 0) bodies.splice(i, 1);
    const t = toys.find(t => t.body === b);
    b.el.remove();
    if (t) { // на старое место — новая игрушка с «поп», чуть погодя
      const idx = toys.indexOf(t);
      toys.splice(idx, 1);
      setTimeout(relayoutSoon, 900);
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

  /* ---------------- разрушение: эмодзи разлетается осколками, Клод — пиксельными кусками */
  const SMASH_V = 1900;   // px/с — сильный бросок об пол или стену
  // g — геометрия летящей игрушки {x, y, s, rot}: её рамка повёрнута, поэтому берём реальные размеры
  function shatter(el, vx, vy, g) {
    if (!el || el.dataset.dead) return;
    el.dataset.dead = "1";
    const bb = el.getBoundingClientRect();
    const r = g ? { left: g.x, top: g.y, width: g.s, height: g.s } : bb;
    if (reduce || !r.width) { el.style.visibility = "hidden"; return; }
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const pixel = el.classList.contains("claude");
    const pieces = [];
    if (pixel) {                       // 4×3 пиксельных куска
      for (let i = 0; i < 4; i++) for (let j = 0; j < 3; j++) {
        pieces.push({ clip: "inset(" + (j * 33.3) + "% " + (100 - (i + 1) * 25) + "% " + (100 - (j + 1) * 33.4) + "% " + (i * 25) + "%)",
          ax: (i + 0.5) / 4 - 0.5, ay: (j + 0.5) / 3 - 0.5 });
      }
    } else {                           // 7 треугольных осколков от центра, как треснувшее стекло
      let a = Math.random() * Math.PI * 2;
      const P = ang => (50 + 75 * Math.cos(ang)).toFixed(1) + "% " + (50 + 75 * Math.sin(ang)).toFixed(1) + "%";
      for (let i = 0; i < 7; i++) {
        const step = (Math.PI * 2 / 7) * (0.7 + Math.random() * 0.6), mid = a + step / 2;
        pieces.push({ clip: "polygon(50% 50%, " + P(a) + ", " + P(mid) + ", " + P(a + step) + ")",
          ax: Math.cos(mid) * 0.5, ay: Math.sin(mid) * 0.5 });
        a += step;
      }
    }
    pieces.forEach(pc => {
      const s = el.cloneNode(true);
      s.removeAttribute("title");
      s.classList.remove("idle", "appear", "falling", "dizzy", "vanish");
      s.classList.add("shard");
      s.style.cssText = "position:fixed;left:" + r.left + "px;top:" + r.top + "px;width:" + r.width + "px;height:" + r.height +
        "px;z-index:47;animation-delay:0s;clip-path:" + pc.clip + ";-webkit-clip-path:" + pc.clip;
      s.style.setProperty("--r0", ((g && g.rot) || 0).toFixed(1) + "deg");
      const sp = 70 + Math.random() * 90;
      const tx = pc.ax * sp * 2 + (vx || 0) * 0.04, ty = pc.ay * sp * 2 + (vy || 0) * 0.02;
      s.style.setProperty("--tx", tx.toFixed(1) + "px");
      s.style.setProperty("--ty1", (ty - 50 - Math.random() * 40).toFixed(1) + "px");   // сначала вверх…
      s.style.setProperty("--ty2", (ty + 90 + Math.random() * 60).toFixed(1) + "px");   // …потом падает
      s.style.setProperty("--rot", ((Math.random() - 0.5) * 540).toFixed(0) + "deg");
      layer.appendChild(s);
      setTimeout(() => s.remove(), 950);
    });
    const poof = document.createElement("i");   // «хлопок»: кольцо и пыль
    poof.className = "poof";
    poof.style.left = cx + "px"; poof.style.top = cy + "px";
    poof.style.setProperty("--s", Math.round(r.width * 1.9) + "px");
    layer.appendChild(poof);
    setTimeout(() => poof.remove(), 700);
    for (let i = 0; i < 8; i++) {
      const d = document.createElement("i");
      d.className = "dust";
      const ang = Math.random() * Math.PI * 2, dist = r.width * (0.6 + Math.random() * 0.9);
      d.style.left = cx + "px"; d.style.top = cy + "px";
      d.style.setProperty("--dx", (Math.cos(ang) * dist).toFixed(1) + "px");
      d.style.setProperty("--dy", (Math.sin(ang) * dist).toFixed(1) + "px");
      layer.appendChild(d);
      setTimeout(() => d.remove(), 800);
    }
    el.style.visibility = "hidden";
  }
  // разбить игрушку: осколки, а на её место через секунду вырастает новая
  function smash(b) {
    b.gone = true;
    shatter(b.el, b.vx, b.vy, { x: b.x, y: b.y, s: b.s, rot: b.rot });
    setTimeout(() => restore(b), 60);
  }
  function destroy(el) {
    const b = bodies.find(x => x.el === el);
    if (b) { if (!b.gone) smash(b); return; }
    const t = toys.find(x => x.el === el);
    shatter(el, 0, 0);
    if (t) { toys.splice(toys.indexOf(t), 1); setTimeout(() => el.remove(), 60); setTimeout(relayoutSoon, 900); }
  }

  /* ---------------- мышь: клик — уронить/пнуть, тянуть — бросить */
  // двойное нажатие: после первого клика игрушка подпрыгивает и уходит из-под курсора, поэтому второе
  // нажатие засчитываем рядом с местом первого (и по самой игрушке, где бы она ни была)
  let lastTap = null;
  function doubleTap(e) {
    const lt = lastTap;
    if (!lt || performance.now() - lt.t > 420) return;
    const hit = e.target && e.target.closest && e.target.closest(".toy");
    if (hit !== lt.el && Math.hypot(e.clientX - lt.x, e.clientY - lt.y) > 90) return;
    lastTap = null;
    e.preventDefault();
    e.stopPropagation();
    destroy(lt.el);
  }
  function grab(e) {
    e.preventDefault();
    const el = e.currentTarget;
    lastTap = { el: el, t: performance.now(), x: e.clientX, y: e.clientY };
    let b = bodies.find(b => b.el === el);
    const fresh = !b;
    if (!b) b = toBody(el, (Math.random() - 0.5) * 40, -320);   // тап — подпрыгивает и падает почти вертикально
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
        const kind = Math.random() < 0.3 ? "claude" : "emoji";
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
    window.addEventListener("pointerdown", doubleTap, true);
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
