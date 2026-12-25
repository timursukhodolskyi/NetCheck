/* NetPulse — пиксельный Клод: одна «кукла» на все размеры. Рисуется прямоугольниками на маленьком canvas, поза задаётся
   числами (ножки, лапки, глаза, наклон взгляда), поэтому он ходит, машет, прыгает, спит и занимается делом, а не просто висит.
   Кадры меняются ~9 раз в секунду (как и положено пикселям), перемещения — transform/translate, их ведёт видеокарта. */
(function () {
  "use strict";
  const C = { H: "#e8926f", B: "#d97757", D: "#b85f42", L: "#c4664a", E: "#141414" };
  const dark = () => window.Look.dark();

  /* p: {y — подскок, sit 0..2, l:[4] подняты ли ножки, a:[левая, правая] 0 вниз / 1 вверх / 2 вперёд, e — глаза, lx, ly — взгляд} */
  function body(x, ox, oy, p) {
    const R = (c, a, b, w, h) => { x.fillStyle = c; x.fillRect(ox + a, oy + b, w, h); };
    const sit = p.sit || 0, y = (p.y || 0) + sit, l = p.l || [0, 0, 0, 0], a = p.a || [0, 0];
    [3, 5, 10, 12].forEach((c, i) => R(C.L, c, y + 6, 1, Math.max(0, 3 - sit - l[i])));
    R(C.B, 2, y, 12, 6); R(C.H, 2, y, 12, 1); R(C.D, 2, y + 5, 12, 1);
    [0, 14].forEach((c, i) => {
      if (a[i] === 1) { R(C.B, c, y - 1, 2, 3); R(C.H, c, y - 1, 2, 1); } else if (a[i] === 2) R(C.D, i ? 11 : 3, y + 4, 2, 2); else R(C.B, c, y + 2, 2, 2);
    });
    const lx = p.lx || 0, ly = p.ly || 0;
    [4, 11].forEach(c => {
      const e = p.e || "open", ex = c + lx, ey = y + 1 + ly;
      if (e === "open") R(C.E, ex, ey, 1, 2);
      else if (e === "wide") { R("#fff", ex - .5, ey - .5, 2, 3); R(C.E, ex, ey, 1, 2); }
      else if (e === "blink") R(C.E, ex - .5, ey + 1, 2, .5);
      else if (e === "happy") { R(C.E, ex - 1, ey + 1, 1, 1); R(C.E, ex, ey, 1, 1); R(C.E, ex + 1, ey + 1, 1, 1); }
      else if (e === "dizzy") [[-1, 0], [1, 0], [0, 1], [-1, 2], [1, 2]].forEach(q => R(C.E, ex + q[0], ey + q[1], 1, 1));
    });
  }

  function sprite(w, h, u) {
    const c = document.createElement("canvas"), k = Math.max(1, Math.round(window.devicePixelRatio || 1));
    c.width = w * u * k; c.height = h * u * k;
    c.style.width = w * u + "px"; c.style.height = h * u + "px";
    const x = c.getContext("2d");
    x.setTransform(u * k, 0, 0, u * k, 0, 0);
    return { el: c, x: x, w: w, h: h };
  }

  /* ---------------------------------------------------------------- мышь: Клоды смотрят на курсор и засыпают без него */
  const mouse = { x: -1e4, y: -1e4, t: performance.now() };
  addEventListener("pointermove", e => { mouse.x = e.clientX; mouse.y = e.clientY; mouse.t = performance.now(); }, { passive: true });
  ["keydown", "scroll", "pointerdown"].forEach(n => addEventListener(n, () => { mouse.t = performance.now(); }, { passive: true, capture: true }));
  const RUN = [[1, 0, 0, 1], [0, 0, 0, 0], [0, 1, 1, 0], [0, 0, 0, 0]];

  /* ================================================================ маленький Клод: ходит, оглядывается, машет, прыгает, спит */
  function small(el, u, range) {
    const s = sprite(18, 13, u);
    el.appendChild(s.el);
    const me = { el: el, s: s, dead: false, x: 0, act: "look", until: 0, from: 0, dir: 1, n: Math.floor(Math.random() * 40), sig: "" };
    const pick = now => {
      const r = Math.random(), lazy = now - mouse.t > 45000;
      me.from = now;
      if (lazy) { me.act = "sleep"; me.until = now + 6000; return; }
      if (r < .5 && range > 8) {
        let to = Math.round(Math.random() * range);
        if (Math.abs(to - me.x) < 10) to = me.x > range / 2 ? 0 : range;
        const ms = Math.abs(to - me.x) / 20 * 1000;
        me.dir = to > me.x ? 1 : -1; me.x = to; me.act = "walk"; me.until = now + ms;
        el.style.transition = "translate " + Math.round(ms) + "ms linear";
        el.style.translate = to + "px 0";
      } else if (r < .72) { me.act = "look"; me.until = now + 1500 + Math.random() * 2500; }
      else if (r < .82) { me.act = "wave"; me.until = now + 1700; }
      else if (r < .92) { me.act = "hop"; me.until = now + 900; }
      else { me.act = "sit"; me.until = now + 3500; }
    };
    me.tick = function (now) {
      me.n++;
      const p = { e: me.n % 31 < 2 ? "blink" : "open", y: 0 };
      if (el.classList.contains("falling")) { p.e = "dizzy"; p.a = [1, 1]; p.l = RUN[me.n % 4]; }
      else if (now < partyUntil) { p.e = "happy"; p.a = [1, 1]; p.y = me.n % 4 < 2 ? -2 : 0; }
      else {
        if (now > me.until || (me.act === "sleep" && now - mouse.t < 1000)) pick(now);
        if (me.act === "walk") { p.l = RUN[me.n % 4]; p.y = me.n % 2 ? -1 : 0; p.lx = me.dir; }
        else if (me.act === "look") p.lx = [0, 1, 1, 0, -1, -1][Math.floor((now - me.from) / 550) % 6];
        else if (me.act === "wave") { p.a = [0, me.n % 4 < 2 ? 1 : 0]; p.e = "happy"; }
        else if (me.act === "hop") { p.y = [0, -2, -3, -2, 0, 0, -1, 0][Math.floor((now - me.from) / 110) % 8]; p.a = p.y ? [1, 1] : [0, 0]; }
        else { p.sit = 2; if (me.act === "sleep") { p.e = "blink"; p.sit = me.n % 16 < 8 ? 2 : 2.5; } }
        if (me.act === "look" || me.act === "sit") {   // курсор рядом — смотрит на него
          const b = near(el, 170);
          if (b) { p.lx = b[0]; p.ly = b[1]; }
        }
      }
      const sig = JSON.stringify(p) + (me.act === "sleep" ? me.n % 24 >> 3 : "");
      if (sig === me.sig) return;
      me.sig = sig;
      s.x.clearRect(0, 0, s.w, s.h);
      body(s.x, 1, 4, p);
      if (me.act === "sleep") zzz(s.x, 14, 3, me.n);
    };
    return add(me);
  }
  function near(el, dist) {
    if (mouse.x < -999) return null;
    const r = el.getBoundingClientRect(), dx = mouse.x - (r.left + r.width / 2), dy = mouse.y - (r.top + r.height / 2);
    return Math.hypot(dx, dy) < dist ? [Math.abs(dx) < 14 ? 0 : Math.sign(dx), dy < -20 ? -.5 : dy > 20 ? .5 : 0] : null;
  }
  function zzz(x, a, b, n) {
    x.fillStyle = "#8b92a0";
    const k = (n % 24) >> 3;
    for (let i = 0; i <= k; i++) { const q = 1 + i * .5; x.fillRect(a + i * 1.6, b - i * 1.5, q, .4); x.fillRect(a + i * 1.6 + q / 2 - .2, b - i * 1.5 + .4, .4, .4); x.fillRect(a + i * 1.6, b - i * 1.5 + .8, q, .4); }
  }

  /* ================================================================ большой Клод: у каждой вкладки своё занятие, во время теста работает */
  const W = 44, H = 19;
  const SCENE = {
    // отбивает мячик от стенки
    ping: function (x, me, p) {
      const t = me.n % 16, k = t < 8 ? t / 8 : (16 - t) / 8, bx = 21 + k * 17, by = 9 - Math.sin(k * Math.PI) * 6;
      p.a = [0, 0]; p.lx = 1; p.ly = by < 6 ? -.5 : 0; p.y = t < 2 ? -1 : 0;
      me.draw(p);
      const s = t < 2 || t > 14 ? 1 : 0;
      x.fillStyle = "#8a5a3c"; x.fillRect(17 + s, 10 - s * 2 + p.y, 1, 3);
      x.fillStyle = "#d93a3c"; x.fillRect(16 + s, 6 - s * 2 + p.y, 3, 4);
      x.fillStyle = ink(.16); x.fillRect(40, 4, 1.5, 12);
      if (t === 8) { x.fillStyle = "#f0a50f"; x.fillRect(38.5, by - 1.5, 1, 1); x.fillRect(38.5, by + 1.5, 1, 1); }
      x.fillStyle = "#f0a50f"; x.fillRect(bx, by, 1.6, 1.6);
    },
    // бежит, ветер в лицо
    speed: function (x, me, p) {
      const f = me.n % 4;
      p.l = RUN[f]; p.y = f % 2 ? -1 : 0; p.a = f < 2 ? [1, 0] : [0, 1]; p.lx = 1; p.e = p.e === "blink" ? "blink" : "open";
      for (let i = 0; i < 6; i++) {
        const q = 44 - ((me.n * (2.6 + i % 3) + i * 17) % 60);
        x.fillStyle = i % 3 ? ink(.18) : "#257de0"; x.fillRect(q, 3 + i * 2.4, 4 + i % 3 * 2, .7);
      }
      me.ox = 15; me.draw(p); me.ox = 1;
      x.fillStyle = ink(.22);
      for (let i = 0; i < 3; i++) { const a = (me.n + i * 2) % 6; x.fillRect(16 - a * 1.8, 16.5 - a * .5, 1.4 - a * .15, 1.4 - a * .15); }
    },
    // играет: геймпад мигает, над головой очки
    full: function (x, me, p) {
      const win = me.n % 56 > 46;
      p.a = win ? [1, 1] : [2, 2]; p.e = win ? "happy" : p.e; p.ly = win ? 0 : .5; p.y = win ? (me.n % 4 < 2 ? -2 : 0) : 0; p.lx = win ? 0 : [0, 0, .5, .5, 0, -.5][(me.n >> 2) % 6];
      me.draw(p);
      if (!win) {
        x.fillStyle = dark() ? "#4a5263" : "#2b2f3a"; x.fillRect(4, 12, 10, 3.5); x.fillRect(3, 13, 12, 2);
        x.fillStyle = me.n % 3 ? "#5fce86" : "#fff"; x.fillRect(11, 13, 1, 1); x.fillStyle = me.n % 5 > 2 ? "#ff8182" : "#fff"; x.fillRect(12.6, 13.6, 1, 1);
        x.fillStyle = "#c9cfda"; x.fillRect(5, 13.3, 2.4, .8); x.fillRect(5.8, 12.5, .8, 2.4);
      }
      // экран с маленькой игрой
      x.fillStyle = dark() ? "#4a5263" : "#1b1e26"; x.fillRect(24, 3, 19, 12); x.fillRect(31, 15, 5, 1); x.fillRect(29, 16, 9, 1);
      x.fillStyle = "#101217"; x.fillRect(25, 4, 17, 10);
      const g = me.n % 17; x.fillStyle = "#4b95f5"; x.fillRect(25, 13, 17, 1);
      const obs = 41 - g; x.fillStyle = "#ec6a2c"; if (obs > 25) x.fillRect(obs, 11.4, 1.4, 1.6);
      const j = Math.max(0, 3.6 - Math.abs(obs - 28.5)); x.fillStyle = "#d97757"; x.fillRect(27.5, 11 - j, 2.4, 2);
      if (win) { x.fillStyle = "#f0c33f"; [[27, 6], [33, 5], [38, 7], [30, 9], [36, 10]].forEach((q, i) => { if ((me.n + i) % 3) x.fillRect(q[0], q[1], 1, 1); }); }
    },
    // следит за графиком пинга
    monitor: function (x, me, p) {
      p.lx = .5 + (me.n >> 3) % 2 * .5; p.a = [0, me.n % 40 < 8 ? 1 : 0];
      const alarm = me.n % 60 > 52;
      if (alarm) { p.e = "wide"; p.y = me.n % 2 ? -1 : 0; }
      me.draw(p);
      x.fillStyle = dark() ? "#4a5263" : "#1b1e26"; x.fillRect(22, 2, 21, 13); x.fillRect(30, 15, 5, 1); x.fillRect(28, 16, 9, 1);
      x.fillStyle = "#101217"; x.fillRect(23, 3, 19, 11);
      for (let i = 0; i < 19; i++) {
        const t = me.n + i, v = (t % 60 > 52 && i > 9 ? 4 : 0) + Math.sin(t * .9) * .8 + Math.sin(t * .37) * .8;
        x.fillStyle = v > 3 ? "#ff8182" : "#5fce86"; x.fillRect(23 + i, 10 - v, 1, 1);
      }
    },
  };
  function ink(a) { return dark() ? "rgba(255,255,255," + a + ")" : "rgba(0,0,0," + a + ")"; }

  function big(el, u, scene) {
    const s = sprite(W, H, u), x = s.x;
    el.textContent = "";
    el.appendChild(s.el);
    const me = { el: el, s: s, n: Math.floor(Math.random() * 16), scene: scene, ox: 1, hopUntil: 0, greet: performance.now() + 1100 };
    me.draw = p => { x.fillStyle = ink(.10); x.fillRect(me.ox + 2, 16.4, 12, .8); body(x, me.ox, 7, p); };   // тень на полу и сам Клод
    me.set = name => { if (me.scene !== name) { me.scene = name; me.greet = performance.now() + 900; } };
    me.poke = () => { me.hopUntil = performance.now() + 1300; };
    me.tick = function (now) {
      me.n++;
      const job = window.NC && NC.state && NC.state.job, run = job && job.state === "running";
      const ph = run && job.live && job.live.current ? job.live.current.phase : null;
      const p = { e: me.n % 33 < 2 ? "blink" : "open", y: 0 };
      x.clearRect(0, 0, W, H);
      const lazy = !run && now - mouse.t > 45000;
      if (now < partyUntil || now < me.hopUntil) {         // тест закончен или погладили
        me.ox = 14;
        p.e = "happy"; p.a = [1, 1]; p.y = [0, -2, -4, -5, -4, -2, 0, 0][me.n % 8];
        me.draw(p); me.ox = 1;
        if (now < partyUntil) confetti(x, me.n);
      } else if (now < me.greet) { p.a = [0, me.n % 4 < 2 ? 1 : 0]; p.e = "happy"; me.draw(p); }   // здоровается, когда открыли вкладку
      else if (lazy) { p.e = "blink"; p.sit = me.n % 18 < 9 ? 2 : 2.5; me.draw(p); zzz(x, 16, 7, me.n); }
      else {
        const name = run ? (["download", "upload", "video", "compare", "nq"].indexOf(ph) >= 0 ? "speed" : "ping") : me.scene;
        (SCENE[name] || SCENE.ping)(x, me, p);
      }
    };
    el.onclick = me.poke;
    return add(me);
  }
  const CONF = ["#257de0", "#ec6a2c", "#0c9f82", "#f0c33f", "#8d5bea"];
  function confetti(x, n) { for (let i = 0; i < 18; i++) { x.fillStyle = CONF[i % 5]; x.fillRect((i * 7.3 + Math.sin(n * .3 + i) * 2) % W, (i * 5.1 + n * (.7 + i % 3 * .25)) % H, 1.1, 1.1); } }

  /* ================================================================ один таймер на всех. Он идёт, только пока Клода есть кому показать:
     окно видно, раздел с Клодом открыт, анимация включена. */
  const all = new Set();
  let partyUntil = 0, timer = 0;
  const awake = () => !document.hidden && (!window.NC || !NC.awake || NC.awake());
  const seen = m => m.s.el.isConnected && m.el.getClientRects().length > 0;
  function frame() {
    timer = 0;
    if (!awake()) return;
    const now = performance.now();
    let any = false;
    all.forEach(m => {
      if (!m.s.el.isConnected) { all.delete(m); return; }
      if (m.on) { any = true; m.tick(now); }
    });
    if (any && window.Look.motion()) timer = setTimeout(frame, 110);   // без анимации: один кадр, и всё
  }
  /** Разделы переключились или окно снова видно: проверить, кого показывать, и продолжить. */
  function wake() {
    all.forEach(m => { m.on = seen(m); });
    if (!timer) timer = setTimeout(frame, 0);
  }
  function add(m) {
    m.on = true;
    all.add(m);
    if (!timer) timer = setTimeout(frame, 0);
    return m;
  }
  window.Look.onChange(wake);
  document.addEventListener("visibilitychange", wake);
  window.Clawd = { small: small, big: big, wake: wake, party: ms => { partyUntil = performance.now() + (ms || 2600); wake(); }, W: W, H: H };
})();
