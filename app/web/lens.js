/* Liquid Glass 3: один WebGL2-холст рисует фон (лист с сеткой-чертежом и мягкие цветные
   пятна) и «линзы» под стеклянными элементами: у края стекла фон преломляется, расслаивается
   по цвету, по кромке бежит блик, снаружи мягкая тень. Формула изгиба (смещение ∝ близость
   к краю, по нормали) — по мотивам Liquid Glass UI (github.com/bilalgursen/liquid-glass, MIT).

   Производительность: геометрия элементов кэшируется в координатах документа; при прокрутке
   кадр рисуется без чтения DOM. Раскладка читается только при изменении DOM/размеров (не чаще
   ~8 раз в секунду) и покадрово — лишь во время явных анимаций (вкладки, тосты, смена раздела).
   Невидимое окно не рисуется. Без WebGL2 остаётся CSS-сетка (.bg). */
(function () {
  "use strict";
  const MAX = 32;
  const SEL = "#tabs, #tabs .lens.on, .brand, .status-pill, main .view.active .card, .ai-fab, .ai-panel:not(.hidden), .toast";
  const cv = document.createElement("canvas");
  cv.id = "lg";
  cv.setAttribute("aria-hidden", "true");
  let gl = null;
  try {
    gl = cv.getContext("webgl2", { antialias: false, alpha: false, depth: false, stencil: false,
      premultipliedAlpha: false, preserveDrawingBuffer: true, powerPreference: "low-power" });
  } catch (e) { gl = null; }
  if (!gl) return; // CSS-вариант
  document.body.insertBefore(cv, document.body.firstChild);
  const root = document.documentElement;
  root.classList.add("lg-gl");

  const VS = "#version 300 es\nin vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  const FS = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform float uDpr, uCell, uDark, uScroll;
uniform vec4 uR[${MAX}]; uniform float uRad[${MAX}]; uniform int uN;
uniform vec3 uBg; uniform vec4 uLine;
out vec4 o;
float sdRR(vec2 p, vec2 b, float r){ vec2 q=abs(p)-b+r; return length(max(q,0.))+min(max(q.x,q.y),0.)-r; }
// нормаль скруглённого прямоугольника аналитически (без 4 лишних SDF)
vec2 nRR(vec2 p, vec2 b, float r){
  vec2 q = abs(p) - b + r; vec2 s = sign(p + 1e-6);
  if (q.x > 0.0 && q.y > 0.0) return s * normalize(q);
  return q.x > q.y ? vec2(s.x, 0.0) : vec2(0.0, s.y);
}
float grid(vec2 p){
  vec2 g = (0.5 - abs(fract(p/uCell) - 0.5)) * uCell;
  float l = 1.0 - smoothstep(0.0, 0.6 + 0.5/uDpr, min(g.x, g.y));
  vec2 c = (fract(p/(uCell*4.0) + 0.5) - 0.5) * uCell * 4.0;
  return max(l, (1.0 - smoothstep(1.0, 2.2, length(c))) * 2.2);
}
float fade(vec2 p){
  vec2 u = p / uRes - vec2(0.5, 0.42);
  return mix(0.3, 1.0, 1.0 - smoothstep(0.18, 0.8, length(u * vec2(1.0, 1.25))));
}
// мягкие цветные пятна — их и видно, как стекло их гнёт; слегка уплывают при прокрутке
vec3 blobs(vec2 p){
  vec2 q = p + vec2(0.0, uScroll * 0.25);
  float w = max(uRes.x, 700.0);
  vec3 c = vec3(0.0);
  c += vec3(0.36, 0.62, 1.00) * exp(-dot(q - vec2(0.12*w, 0.18*uRes.y), q - vec2(0.12*w, 0.18*uRes.y)) / (0.10*w*w));
  c += vec3(1.00, 0.60, 0.42) * exp(-dot(q - vec2(0.92*w, 0.55*uRes.y), q - vec2(0.92*w, 0.55*uRes.y)) / (0.09*w*w));
  c += vec3(0.42, 0.90, 0.74) * exp(-dot(q - vec2(0.45*w, 1.05*uRes.y), q - vec2(0.45*w, 1.05*uRes.y)) / (0.11*w*w));
  return c;
}
vec3 scene(vec2 p){
  vec3 b = blobs(p);
  vec3 base = uDark > 0.5 ? uBg + b * 0.16 : mix(uBg, uBg * (0.82 + 0.18 * b / max(max(b.r, max(b.g, b.b)), 0.001)), min(1.0, length(b)) * 0.55);
  return mix(base, uLine.rgb, clamp(uLine.a * grid(p) * fade(p), 0.0, 1.0));
}
void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y * uDpr - gl_FragCoord.y) / uDpr;
  vec2 off = vec2(0.0), nrm = vec2(0.0);
  float sh = 0.0, k = 0.0, inside = 0.0, depth = 0.0;
  for (int i = 0; i < ${MAX}; i++) {
    if (i >= uN) break;
    vec4 r = uR[i];
    // дальше 48 px от прямоугольника ни тень, ни стекло не нужны
    if (p.x < r.x - 48.0 || p.x > r.x + r.z + 48.0 || p.y < r.y - 40.0 || p.y > r.y + r.w + 60.0) continue;
    vec2 hb = r.zw * 0.5, c = r.xy + hb;
    float rad = min(uRad[i], min(hb.x, hb.y));
    float d = sdRR(p - c, hb, rad);
    if (d < 0.0) {
      float bevel = min(min(hb.x, hb.y), 34.0);
      k = clamp(1.0 + d / bevel, 0.0, 1.0);
      nrm = nRR(p - c, hb, rad);
      off = -nrm * min(bevel * 0.95, 26.0) * pow(k, 2.2);
      depth = clamp(-d / max(hb.y, 1.0), 0.0, 1.0);
      inside = 1.0; sh = 0.0;
    } else if (inside < 0.5) {
      float ds = sdRR(p - c - vec2(0.0, 14.0), hb + vec2(-6.0, -2.0), rad);
      sh = max(sh, 1.0 - smoothstep(-18.0, 38.0, ds));
    }
  }
  vec3 col;
  if (inside > 0.5) {
    // преломление с дисперсией: красный гнётся чуть сильнее синего
    col = vec3(scene(p + off * 1.14).r, scene(p + off).g, scene(p + off * 0.86).b);
    // матовость: стекло чуть светлее/темнее фона, сильнее к центру
    col = uDark > 0.5 ? col + 0.025 + 0.02 * (1.0 - depth) : mix(col, vec3(1.0), 0.10 + 0.08 * depth);
    // блик по кромке: свет сверху-слева
    float spec = pow(k, 7.0) * max(0.0, dot(nrm, normalize(vec2(-0.55, -1.0))));
    float back = pow(k, 9.0) * max(0.0, dot(nrm, normalize(vec2(0.5, 1.0))));
    col += spec * (uDark > 0.5 ? 0.22 : 0.35) + back * 0.08;
  } else {
    col = scene(p) * (1.0 - sh * (uDark > 0.5 ? 0.38 : 0.085));
  }
  o = vec4(col, 1.0);
}`;
  function shader(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  let prog;
  try {
    prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  } catch (e) {
    cv.remove();
    root.classList.remove("lg-gl");
    console.warn("Liquid Glass: WebGL2 недоступен —", e.message);
    return;
  }
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const la = gl.getAttribLocation(prog, "a");
  gl.enableVertexAttribArray(la);
  gl.vertexAttribPointer(la, 2, gl.FLOAT, false, 0, 0);
  const U = {};
  ["uRes", "uDpr", "uCell", "uDark", "uScroll", "uR", "uRad", "uN", "uBg", "uLine"].forEach(n => { U[n] = gl.getUniformLocation(prog, n); });
  const rects = new Float32Array(MAX * 4), radii = new Float32Array(MAX);

  // ---------------------------------------------------------------- состояние
  let items = [];          // [{el, fixed, r, x, y, w, h}] — y в координатах документа (для fixed — окна)
  let theme = null;
  let lost = false;
  const rgb = s => { const m = String(s).match(/[\d.]+/g) || [255, 255, 255]; return [m[0] / 255, m[1] / 255, m[2] / 255, m[3] == null ? 1 : +m[3]]; };

  function readTheme() {
    const cs = getComputedStyle(root);
    theme = { bg: rgb(cs.getPropertyValue("--lg-bg") || "rgb(255,255,255)"), line: rgb(cs.getPropertyValue("--lg-line") || "rgba(0,0,0,.08)") };
  }
  function isFixed(el) {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const p = getComputedStyle(e).position;
      if (p === "fixed" || p === "sticky") return true;
    }
    return false;
  }
  // полный пересбор списка (DOM изменился) — дорогой, не чаще ~8 раз/с
  function collect() {
    const els = document.querySelectorAll(SEL);
    const old = new Map(items.map(it => [it.el, it]));
    const next = [];
    for (let i = 0; i < els.length && next.length < MAX * 2; i++) {
      const el = els[i];
      const o = old.get(el);
      next.push(o || { el: el, fixed: isFixed(el), r: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0 });
    }
    items = next;
    measure();
  }
  // чтение геометрии без запросов стилей: один проход getBoundingClientRect
  function measure() {
    const sy = window.scrollY;
    for (const it of items) {
      const b = it.el.getBoundingClientRect();
      it.x = b.left; it.w = b.width; it.h = b.height;
      it.y = it.fixed ? b.top : b.top + sy;
    }
  }

  // clip — область перерисовки в CSS-пикселях окна {x,y,w,h}; без неё — весь кадр
  function draw(clip) {
    if (!clip) pending = false;
    if (lost || document.hidden) return;
    const W = innerWidth, H = innerHeight;
    let dpr = Math.min(2, window.devicePixelRatio || 1);
    if (W * H * dpr * dpr > 5.2e6) dpr = Math.sqrt(5.2e6 / (W * H));   // большие экраны: держим ~5 Мп
    const cw = Math.round(W * dpr), ch = Math.round(H * dpr);
    if (cv.width !== cw || cv.height !== ch) { cv.width = cw; cv.height = ch; clip = null; }
    gl.viewport(0, 0, cw, ch);
    if (clip) {
      gl.enable(gl.SCISSOR_TEST);
      const x0 = Math.max(0, Math.floor(clip.x * dpr)), y1 = Math.min(ch, Math.ceil((clip.y + clip.h) * dpr));
      const x1 = Math.min(cw, Math.ceil((clip.x + clip.w) * dpr)), y0 = Math.max(0, Math.floor(clip.y * dpr));
      if (x1 <= x0 || y1 <= y0) { gl.disable(gl.SCISSOR_TEST); return; }
      gl.scissor(x0, ch - y1, x1 - x0, y1 - y0);
    } else gl.disable(gl.SCISSOR_TEST);
    if (!theme) readTheme();
    const sy = window.scrollY;
    let n = 0;
    for (const it of items) {
      if (n >= MAX) break;
      const top = it.fixed ? it.y : it.y - sy;
      if (it.w < 4 || it.h < 4 || top + it.h < -60 || top > H + 60) continue;
      rects[n * 4] = it.x; rects[n * 4 + 1] = top; rects[n * 4 + 2] = it.w; rects[n * 4 + 3] = it.h;
      radii[n] = it.r;
      n++;
    }
    // тот же кадр, что уже на холсте, — GPU не трогаем
    let sig = cw + "x" + ch + ":" + n + ":" + Math.round(sy * 4) + ":" + theme.bg.join() + theme.line.join();
    for (let i = 0; i < n * 4; i++) sig += "," + Math.round(rects[i] * 2);
    for (let i = 0; i < n; i++) sig += ";" + radii[i];
    if (!clip && sig === lastSig) return;
    lastSig = clip ? "" : sig;
    gl.uniform2f(U.uRes, W, H);
    gl.uniform1f(U.uDpr, dpr);
    gl.uniform1f(U.uCell, W < 700 ? 36 : 48);
    gl.uniform1f(U.uDark, (theme.bg[0] + theme.bg[1] + theme.bg[2]) < 1.2 ? 1 : 0);
    gl.uniform1f(U.uScroll, sy);
    gl.uniform3f(U.uBg, theme.bg[0], theme.bg[1], theme.bg[2]);
    gl.uniform4f(U.uLine, theme.line[0], theme.line[1], theme.line[2], theme.line[3]);
    gl.uniform4fv(U.uR, rects);
    gl.uniform1fv(U.uRad, radii);
    gl.uniform1i(U.uN, n);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  let pending = false, lastSig = "";
  function req() { if (!pending) { pending = true; requestAnimationFrame(() => draw(null)); } }

  // покадровое слежение во время анимаций. scope — элемент, который двигается (капля вкладок,
  // тосты): каждый кадр меряем только его элементы и перерисовываем только его область
  // (+ поля под тень), остальной холст не трогаем. Без scope — один кадр после раскладки.
  const anims = new Map();   // scope → until
  let animRaf = 0, lastClip = null;
  function animate(ms, scope) {
    if (!scope) { requestAnimationFrame(() => { measure(); req(); }); return; }
    anims.set(scope, Math.max(anims.get(scope) || 0, performance.now() + (ms || 700)));
    if (animRaf) return;
    const tick = () => {
      const now = performance.now();
      let box = null;
      const sy = window.scrollY;
      anims.forEach((until, el) => {
        if (now > until || !el.isConnected) { anims.delete(el); return; }
        const b = el.getBoundingClientRect();
        for (const it of items) {
          if (el === it.el || el.contains(it.el)) {
            const r = it.el.getBoundingClientRect();
            it.x = r.left; it.w = r.width; it.h = r.height; it.y = it.fixed ? r.top : r.top + sy;
          }
        }
        const pad = 70;
        const c = { x: b.left - pad, y: b.top - pad, w: b.width + pad * 2, h: b.height + pad * 2 };
        box = box ? union(box, c) : c;
      });
      if (box) draw(lastClip ? union(box, lastClip) : box);
      lastClip = box;
      animRaf = anims.size ? requestAnimationFrame(tick) : 0;
      if (!animRaf) { lastClip = null; measure(); req(); }
    };
    animRaf = requestAnimationFrame(tick);
  }
  function union(a, b) {
    const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
    return { x: x, y: y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
  }

  let collectTimer = 0, lastCollect = 0;
  function scheduleCollect() {
    if (collectTimer) return;
    const wait = Math.max(0, 120 - (performance.now() - lastCollect));
    collectTimer = setTimeout(() => {
      collectTimer = 0; lastCollect = performance.now();
      collect(); req();
    }, wait);
  }

  cv.addEventListener("webglcontextlost", e => { e.preventDefault(); lost = true; root.classList.remove("lg-gl"); });
  cv.addEventListener("webglcontextrestored", () => location.reload());
  addEventListener("scroll", req, { passive: true });
  addEventListener("resize", () => { measure(); req(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { measure(); req(); } });
  // DOM: только добавление/удаление узлов и смена классов у разделов/карточек; игрушки (.toy) не считаются
  const mo = new MutationObserver(list => {
    for (const m of list) {
      const t = m.target;
      if (t.closest && t.closest(".toy, .chart, svg, #lg")) continue;
      if (m.type === "attributes" && !(t.classList && (t.classList.contains("view") || t.classList.contains("toast") ||
          t.classList.contains("ai-panel") || t.classList.contains("lens")))) continue;
      scheduleCollect();
      return;
    }
  });
  mo.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "hidden"] });
  // размеры карточек меняются и без мутаций (шрифты, графики)
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => scheduleCollect());
    ro.observe(document.querySelector("main") || document.body);
  }
  const themeChanged = () => { theme = null; req(); };
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", themeChanged);
  new MutationObserver(themeChanged).observe(root, { attributes: true, attributeFilter: ["data-theme"] });

  window.NCLens = { redraw: req, animate: animate, refresh: () => { collect(); req(); } };
  collect();
  req();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { measure(); req(); });
})();
