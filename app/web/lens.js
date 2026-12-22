/* Фон и стекло. Один WebGL2-холст рисует белый лист с мягкими кругами и стекло под карточками:
   внутри — матовое, у кромки фон преломляется, снаружи — двухслойная тень. Формула изгиба — по мотивам
   Liquid Glass UI (github.com/bilalgursen/liquid-glass, MIT).

   Плавность. Прокрутку страницы macOS выполняет в отдельном потоке. Холст, закреплённый в окне, при этом
   всегда отставал бы от карточек на кадр. Поэтому холст лежит В СТРАНИЦЕ и едет вместе с ней: он вдвое выше
   окна, и во время прокрутки не перерисовывается совсем — только когда запас по высоте подходит к концу.
   Остальные причины нарисовать кадр: изменилась раскладка карточек, размер окна или тема.
   Шапка, тосты и панели — обычный CSS (backdrop-filter). Без WebGL2 остаётся CSS-фон (.bg). */
(function () {
  "use strict";
  const MAX = 32;
  const root = document.documentElement;
  window.NCLens = { refresh: function () {} };
  const cv = document.createElement("canvas");
  let gl = null;
  try {
    gl = cv.getContext("webgl2", { antialias: false, alpha: false, depth: false, stencil: false,
      preserveDrawingBuffer: false, powerPreference: "low-power" });
  } catch (e) { gl = null; }
  if (!gl) return;

  const VS = "#version 300 es\nin vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  const FS = `#version 300 es
precision highp float;
uniform vec2 uSize; uniform float uDpr, uDark, uTop;
uniform vec4 uR[${MAX}]; uniform float uRad[${MAX}]; uniform int uN;
uniform vec3 uBg, uInk, uFrost;
out vec4 o;
float sdRR(vec2 p, vec2 b, float r){ vec2 q=abs(p)-b+r; return length(max(q,0.))+min(max(q.x,q.y),0.)-r; }
vec2 nRR(vec2 p, vec2 b, float r){
  vec2 q = abs(p) - b + r; vec2 s = sign(p + 1e-6);
  if (q.x > 0.0 && q.y > 0.0) return s * normalize(q);
  return q.x > q.y ? vec2(s.x, 0.0) : vec2(0.0, s.y);
}
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
// круги: x и радиус — в долях ширины, y — в пикселях внутри повторяющейся полосы. soft — размытие края, px
const float TILE = 1500.0;
vec3 scene(vec2 p, float soft){
  float W = uSize.x, S = min(W, 1300.0);
  vec4 B[5] = vec4[5](vec4(0.07, 150.0, 0.235, 1.0), vec4(0.93, 420.0, 0.20, 0.85), vec4(0.34, 800.0, 0.17, 0.75),
                      vec4(0.80, 1080.0, 0.26, 1.0), vec4(0.55, 300.0, 0.095, 0.7));
  vec3 col = uBg;
  for (int i = 0; i < 5; i++) {
    vec2 c = vec2(B[i].x * W, B[i].y);
    c.y += TILE * floor((p.y - c.y) / TILE + 0.5);
    float r = B[i].z * S;
    vec2 d = (p - c) / r;
    float a = 1.0 - smoothstep(r - soft, r + soft, length(p - c));
    float shade = 0.30 + 0.70 * clamp(0.5 - 0.62 * dot(d, vec2(-0.5, -0.86)), 0.0, 1.0);   // свет сверху-слева
    col = mix(col, uInk, a * shade * B[i].w);
  }
  return col;
}
void main(){
  vec2 p = vec2(gl_FragCoord.x, uSize.y * uDpr - gl_FragCoord.y) / uDpr + vec2(0.0, uTop);
  vec2 off = vec2(0.0), nrm = vec2(0.0);
  float sa = 0.0, sc = 0.0, k = 0.0, inside = 0.0;
  for (int i = 0; i < ${MAX}; i++) {
    if (i >= uN) break;
    vec4 r = uR[i];
    if (p.x < r.x - 50.0 || p.x > r.x + r.z + 50.0 || p.y < r.y - 40.0 || p.y > r.y + r.w + 70.0) continue;
    vec2 hb = r.zw * 0.5, c = r.xy + hb;
    float rad = min(uRad[i], min(hb.x, hb.y));
    float d = sdRR(p - c, hb, rad);
    if (d < 0.0) {
      k = clamp(1.0 + d / 18.0, 0.0, 1.0);
      nrm = nRR(p - c, hb, rad);
      off = -nrm * 20.0 * k * k;
      inside = 1.0; sa = 0.0; sc = 0.0;
    } else if (inside < 0.5) {
      sa = max(sa, 1.0 - smoothstep(-26.0, 46.0, sdRR(p - c - vec2(0.0, 14.0), hb - vec2(8.0, 2.0), rad)));
      sc = max(sc, 1.0 - smoothstep(-1.0, 7.0, sdRR(p - c - vec2(0.0, 2.0), hb - 1.0, rad)));
    }
  }
  bool dark = uDark > 0.5;
  vec3 col;
  if (inside > 0.5) {
    float soft = mix(70.0, 8.0, k * k);
    col = vec3(scene(p + off * 1.15, soft).r, scene(p + off, soft).g, scene(p + off * 0.85, soft).b);
    col = mix(col, uFrost, (dark ? 0.55 : 0.60) - 0.30 * k * k);
    float lit = max(0.0, dot(nrm, normalize(vec2(-0.5, -1.0))));
    col += pow(k, 10.0) * (dark ? 0.05 + 0.10 * lit : 0.10 * lit);
  } else {
    col = scene(p, 7.0) * (1.0 - sa * (dark ? 0.42 : 0.060) - sc * (dark ? 0.30 : 0.050));
  }
  o = vec4(col + (hash(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
}`;
  let prog;
  try {
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  } catch (e) {
    console.warn("Стекло: WebGL2 недоступен —", e.message);
    return;
  }
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const la = gl.getAttribLocation(prog, "a");
  gl.enableVertexAttribArray(la);
  gl.vertexAttribPointer(la, 2, gl.FLOAT, false, 0, 0);
  const U = {};
  ["uSize", "uDpr", "uDark", "uTop", "uR", "uRad", "uN", "uBg", "uInk", "uFrost"].forEach(n => { U[n] = gl.getUniformLocation(prog, n); });
  const rects = new Float32Array(MAX * 4), radii = new Float32Array(MAX);

  // обёртка высотой во всю страницу и с overflow: hidden — холст не удлиняет прокрутку
  const box = document.createElement("div");
  box.id = "lg";
  box.setAttribute("aria-hidden", "true");
  box.appendChild(cv);
  document.body.insertBefore(box, document.body.firstChild);
  root.classList.add("lg-gl");

  let cards = [], theme = null, lost = false, sig = "", queued = false, top = 0, height = 0;

  function readTheme() {
    const cs = getComputedStyle(root);
    const v = (name, d) => { const m = (cs.getPropertyValue(name).match(/[\d.]+/g) || d).slice(0, 3); return m.map(x => x / 255); };
    theme = { bg: v("--bg", [255, 255, 255]), ink: v("--bg-ink", [225, 230, 238]), frost: v("--bg-frost", [255, 255, 255]) };
    theme.key = [theme.bg, theme.ink, theme.frost].join();
  }
  function measure() {
    const sy = window.scrollY;
    cards = Array.from(document.querySelectorAll("main .view.active .card")).map(el => {
      const b = el.getBoundingClientRect();
      return { x: b.left, y: b.top + sy, w: b.width, h: b.height, r: 20 };
    }).filter(c => c.w > 4 && c.h > 4);
  }
  function place() {   // где лежит холст: окно по центру, запас по пол-экрана сверху и снизу
    const H = innerHeight, doc = Math.max(document.body.offsetHeight, H);
    height = Math.min(doc, H * 2);
    top = Math.max(0, Math.min(doc - height, window.scrollY - (height - H) / 2));
  }
  function draw() {
    queued = false;
    if (lost || document.hidden) return;
    if (!theme) readTheme();
    const W = root.clientWidth;
    let dpr = Math.min(2, window.devicePixelRatio || 1);
    dpr = Math.min(dpr, Math.sqrt(7e6 / (W * height)));   // большие экраны: не больше ~7 Мп
    const cw = Math.round(W * dpr), ch = Math.round(height * dpr);
    let n = 0;
    for (const c of cards) {
      if (n >= MAX) break;
      if (c.y + c.h < top - 60 || c.y > top + height + 60) continue;
      rects.set([c.x, c.y, c.w, c.h], n * 4);
      radii[n++] = c.r;
    }
    let s = cw + "x" + ch + "@" + Math.round(top) + theme.key + "n" + n;
    for (let i = 0; i < n * 4; i++) s += "," + Math.round(rects[i] * 2);
    if (s === sig) return;   // на холсте уже этот кадр
    sig = s;
    if (cv.width !== cw || cv.height !== ch) { cv.width = cw; cv.height = ch; cv.style.width = W + "px"; cv.style.height = height + "px"; }
    cv.style.transform = "translateY(" + top + "px)";
    gl.viewport(0, 0, cw, ch);
    gl.uniform2f(U.uSize, W, height);
    gl.uniform1f(U.uDpr, dpr);
    gl.uniform1f(U.uTop, top);
    gl.uniform1f(U.uDark, theme.bg[0] < 0.4 ? 1 : 0);
    gl.uniform3fv(U.uBg, theme.bg);
    gl.uniform3fv(U.uInk, theme.ink);
    gl.uniform3fv(U.uFrost, theme.frost);
    gl.uniform4fv(U.uR, rects);
    gl.uniform1fv(U.uRad, radii);
    gl.uniform1i(U.uN, n);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  function queue() { if (!queued) { queued = true; requestAnimationFrame(draw); } }
  function refresh() { measure(); place(); queue(); }

  let timer = 0, last = 0;
  function soon() {   // раскладка меняется часто (живой тест) — перечитываем её не чаще 8 раз в секунду
    if (timer) return;
    timer = setTimeout(() => { timer = 0; last = performance.now(); refresh(); }, Math.max(0, 120 - (performance.now() - last)));
  }
  addEventListener("scroll", () => {
    const H = innerHeight, sy = window.scrollY, spare = (height - H) * 0.2;
    const doc = document.body.offsetHeight;
    if ((sy - top < spare && top > 0) || (top + height - (sy + H) < spare && top + height < doc - 1)) { place(); queue(); }
  }, { passive: true });
  addEventListener("resize", refresh);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { theme = null; queue(); });
  new MutationObserver(() => { theme = null; queue(); }).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  if (window.ResizeObserver) {   // любая карточка изменила размер → изменилась высота раздела или самой карточки
    const ro = new ResizeObserver(soon);
    const main = document.querySelector("main");
    ro.observe(main);
    const watched = new WeakSet();
    const watch = () => { main.querySelectorAll(".card").forEach(c => { if (!watched.has(c)) { watched.add(c); ro.observe(c); } }); soon(); };
    new MutationObserver(watch).observe(main, { childList: true, subtree: true });
    watch();
  }
  cv.addEventListener("webglcontextlost", e => { e.preventDefault(); lost = true; root.classList.remove("lg-gl"); });
  cv.addEventListener("webglcontextrestored", () => location.reload());
  window.NCLens = { refresh: refresh };
  refresh();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(refresh);
})();
