/* NetPulse — Клоды: большие занимаются делом в карточках проверок, маленькие гуляют по верхней кромке карточки.
   Клик: падает (гравитация, отскок, катится), можно схватить и бросить, упавшего пнуть, двойной клик разбивает.
   Клик по Клоду в «О программе»: дождь из Клодов. Через несколько секунд всё возвращается на места.
   Выключаются в настройках; на экранах показателей их нет. */
(function () {
  "use strict";
  const NC = window.NC, Look = window.Look, Clawd = window.Clawd;
  const layer = document.createElement("div");
  layer.className = "fun";
  layer.setAttribute("aria-hidden", "true");
  const toys = [];   // {el, body:null|{…}, key}
  const bodies = [];
  let raf = 0;

  const U = 2;                 // пикселей экрана на пиксель маленького Клода
  const SIZE = 18 * U;
  function makeToy(range) {
    const el = document.createElement("div");
    el.className = "toy claude";
    el.style.width = el.style.height = SIZE + "px";
    Clawd.small(el, U, range || 0);
    el.addEventListener("pointerdown", grab);
    el.addEventListener("dblclick", e => { e.preventDefault(); destroy(el); });
    el.title = "Нажать: уронить. Потянуть: бросить. Дважды: разбить";
    return el;
  }

  /* ---------------- места */
  const CELL = 62;             // столько места нужно одному, чтобы было где ходить и не толкаться
  const on = () => !document.body.classList.contains("no-clawds");
  /** Маленькие: между заголовком раздела и круглыми кнопками, ногами на верхней кромке первой карточки. */
  function zones() {
    const view = document.querySelector(".view.active"), slot = view && view.querySelector(".scene");
    if (!on() || !slot || view.id === "view-settings") return [];
    const box = q => document.querySelector(q).getBoundingClientRect();
    const head = box(".head"), a = box("#pageTitle"), sub = box("#pageSub"), tools = box(".tools"), l = Math.max(a.right, sub.right) + 24, r = Math.min(tools.left, head.right) - 16, w = r - l;
    if (w < SIZE + 8) return [];
    const n = Math.max(1, Math.min(4, Math.floor(w / 130)));
    return [{ id: "head", x: l, w: w, floor: head.bottom + window.scrollY, n: n }];
  }
  /** Большой: в своём месте карточки, во всю его ширину. */
  const pals = new Map();
  function placePals() {
    document.querySelectorAll(".view.active .scene").forEach(slot => {
      const u = Math.max(2, Math.min(7, Math.floor(Math.min(slot.clientWidth / Clawd.W, (slot.clientHeight || 999) / Clawd.H)))), had = pals.get(slot);
      if (!slot.clientWidth || had && had.u === u) return;
      slot.title = slot.title || "Погладить Клода";
      pals.set(slot, { u: u, pal: Clawd.big(slot, u, slot.dataset.scene) });
    });
  }

  // Раскладка без пересоздания: Клод того же места остаётся тем же элементом, меняется только положение.
  function layout() {
    placePals();
    const want = new Map();
    zones().forEach(z => {
      const cell = z.w / z.n;
      for (let i = 0; i < z.n; i++) {
        const range = Math.max(0, Math.round(cell - SIZE - 4));
        want.set(z.id + ":" + i + "/" + z.n + ":" + range, { x: Math.round(z.x + i * cell + (range ? 2 : (cell - SIZE) / 2)), y: Math.round(z.floor - SIZE), range: range });
      }
    });
    for (let i = toys.length - 1; i >= 0; i--) {
      const t = toys[i];
      if (t.body) continue;
      const w = want.get(t.key);
      if (!w) { t.el.remove(); toys.splice(i, 1); continue; }
      t.el.style.left = w.x + "px"; t.el.style.top = w.y + "px";
      want.delete(t.key);
    }
    want.forEach((w, key) => {
      if (toys.some(t => t.key === key && t.body)) return;   // этот сейчас летает
      const el = makeToy(w.range);
      el.style.left = w.x + "px"; el.style.top = w.y + "px";
      layer.appendChild(el);
      if (Look.motion() && el.animate) el.animate([{ opacity: 0, scale: "0.5" }, { opacity: 1, scale: "1" }], { duration: 420, easing: "cubic-bezier(.3, 1.3, .5, 1)" });
      toys.push({ el: el, body: null, key: key });
    });
    Clawd.wake();
  }

  /* ---------------- физика */
  function toBody(el, vx, vy) {
    const r = el.getBoundingClientRect();
    el.style.transition = "none"; el.style.translate = "none";   // шёл — остановился там, где его схватили (r уже это место)
    el.style.zIndex = 45;
    el.style.position = "fixed";
    el.style.left = "0px"; el.style.top = "0px";
    const b = { el: el, x: r.left, y: r.top, s: r.width, vx: vx, vy: vy, rot: 0, vr: (Math.random() - 0.5) * 600, floorT: 0, held: false };
    bodies.push(b);
    const t = toys.find(t => t.el === el);
    if (t) t.body = b;
    el.classList.add("falling");
    loop();
    return b;
  }

  function step(dt) {
    NC.animating(120);   // пока Клоды летят — тяжёлая отрисовка подождёт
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

  /* ---------------- разрушение: Клод разлетается пиксельными кусками */
  const SMASH_V = 1900;   // px/с — сильный бросок об пол или стену
  // g — геометрия летящей игрушки {x, y, s, rot}: её рамка повёрнута, поэтому берём реальные размеры
  function shatter(el, vx, vy, g) {
    if (!el || el.dataset.dead) return;
    el.dataset.dead = "1";
    const bb = el.getBoundingClientRect();
    const r = g ? { left: g.x, top: g.y, width: g.s, height: g.s } : bb;
    if (!Look.motion() || !r.width) { el.style.visibility = "hidden"; return; }
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const pieces = [];                 // 4×3 пиксельных куска
    for (let i = 0; i < 4; i++) for (let j = 0; j < 3; j++) {
      pieces.push({ clip: "inset(" + (j * 33.3) + "% " + (100 - (i + 1) * 25) + "% " + (100 - (j + 1) * 33.4) + "% " + (i * 25) + "%)",
        ax: (i + 0.5) / 4 - 0.5, ay: (j + 0.5) / 3 - 0.5 });
    }
    const art = el.querySelector("canvas");
    pieces.forEach(pc => {
      const s = el.cloneNode(true);
      s.removeAttribute("title");
      s.classList.remove("falling");
      const cp = s.querySelector("canvas");
      if (art && cp) cp.getContext("2d").drawImage(art, 0, 0);   // копия элемента холст не копирует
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
      loop();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  /* ---------------- дождь из Клодов */
  function rain() {
    const n = 18, W = window.innerWidth;
    for (let i = 0; i < n; i++) {
      setTimeout(() => {
        const size = SIZE;
        const el = makeToy(0);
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
  function relayoutSoon() { clearTimeout(relayT); relayT = setTimeout(() => { if (NC.awake()) layout(); }, 200); }

  document.body.appendChild(layer);
  window.addEventListener("pointerdown", doubleTap, true);
  window.addEventListener("resize", relayoutSoon);
  NC.$("aboutScene").addEventListener("click", () => { if (on()) rain(); });
  // Подпись под заголовком появилась или место в карточке изменилось: пересчитать.
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(relayoutSoon);
    [".head > div", ".tools"].forEach(q => ro.observe(document.querySelector(q)));
    document.querySelectorAll(".scene").forEach(e => ro.observe(e));
  }
  NC.layoutToys = layout;
})();
