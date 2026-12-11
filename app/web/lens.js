/* Liquid Glass 3: один WebGL2-холст рисует фон-сетку и «линзы» под стеклянными элементами —
   у краёв стекла сетка прогибается и чуть расслаивается по цвету, снаружи мягкая тень.
   Идея и формула изгиба (смещение ∝ близость к краю, по нормали) — по мотивам открытой
   библиотеки Liquid Glass UI (github.com/bilalgursen/liquid-glass, MIT). Рисуем только при
   изменениях (прокрутка, размер, DOM, тема); без WebGL2 остаётся CSS-сетка (.bg). */
(function () {
  "use strict";
  const MAX = 40;
  const SEL = "#tabs, #tabs .lens.on, .status-pill, main .card, .ai-fab, .ai-panel:not(.hidden), .toast";
  const cv = document.createElement("canvas");
  cv.id = "lg";
  cv.setAttribute("aria-hidden", "true");
  let gl = null;
  try { gl = cv.getContext("webgl2", { antialias: false, premultipliedAlpha: false, alpha: false }); } catch (e) { gl = null; }
  if (!gl) return; // CSS-вариант
  document.body.insertBefore(cv, document.body.firstChild);
  document.documentElement.classList.add("lg-gl");

  const VS = "#version 300 es\nin vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  const FS = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform float uDpr, uCell, uDark;
uniform vec4 uR[${MAX}]; uniform float uRad[${MAX}]; uniform int uN;
uniform vec3 uBg; uniform vec4 uLine;
out vec4 o;
float sdRR(vec2 p, vec2 b, float r){ vec2 q=abs(p)-b+r; return length(max(q,0.))+min(max(q.x,q.y),0.)-r; }
float grid(vec2 p){
  vec2 g = abs(fract(p/uCell) - 0.5);
  g = (0.5 - g) * uCell;                                   // расстояние до линии, px
  float l = 1.0 - smoothstep(0.0, 0.6 + 0.5/uDpr, min(g.x, g.y));
  vec2 c = (fract(p/(uCell*4.0) + 0.5) - 0.5) * uCell * 4.0;   // узлы-точки как на чертеже
  float node = 1.0 - smoothstep(1.0, 2.2, length(c));
  return max(l, node * 2.2);
}
float fade(vec2 p){
  vec2 u = p / uRes - vec2(0.5, 0.42);
  return mix(0.28, 1.0, 1.0 - smoothstep(0.18, 0.78, length(u * vec2(1.0, 1.25))));
}
float ink(vec2 p){ return clamp(uLine.a * grid(p) * fade(p), 0.0, 1.0); }
void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y * uDpr - gl_FragCoord.y) / uDpr;
  vec2 off = vec2(0.0); float sh = 0.0; float rim = 0.0; float inside = 0.0;
  for (int i = 0; i < ${MAX}; i++) {
    if (i >= uN) break;
    vec4 r = uR[i];
    vec2 hb = r.zw * 0.5, c = r.xy + hb;
    float rad = min(uRad[i], min(hb.x, hb.y));
    float d = sdRR(p - c, hb, rad);
    float ds = sdRR(p - c - vec2(0.0, 12.0), hb + vec2(-4.0, 0.0), rad);
    sh = max(sh, (1.0 - smoothstep(-14.0, 34.0, ds)) * (1.0 - inside));
    if (d < 0.0) {
      float bevel = min(min(hb.x, hb.y), 30.0);
      float k = clamp(1.0 + d / bevel, 0.0, 1.0);          // 1 у края → 0 в глубине
      vec2 e = vec2(0.6, 0.0);
      vec2 n = normalize(vec2(sdRR(p-c+e.xy,hb,rad) - sdRR(p-c-e.xy,hb,rad),
                              sdRR(p-c+e.yx,hb,rad) - sdRR(p-c-e.yx,hb,rad)) + 1e-5);
      off = -n * min(bevel * 0.85, 22.0) * pow(k, 2.6);
      rim = pow(k, 10.0);
      inside = 1.0; sh = 0.0;
    }
  }
  vec3 col;
  if (inside > 0.5) {
    float r = ink(p + off * 1.10), g = ink(p + off), b = ink(p + off * 0.90);  // лёгкая дисперсия у края
    col = vec3(mix(uBg.r, uLine.r, r), mix(uBg.g, uLine.g, g), mix(uBg.b, uLine.b, b));
    col += rim * (uDark > 0.5 ? 0.05 : 0.025);
  } else {
    col = mix(uBg, uLine.rgb, ink(p));
    col *= 1.0 - sh * (uDark > 0.5 ? 0.35 : 0.075);
  }
  o = vec4(col, 1.0);
}`;
  function sh(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  let prog;
  try {
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  } catch (e) {
    cv.remove();
    document.documentElement.classList.remove("lg-gl");
    console.warn("Liquid Glass: WebGL2 недоступен —", e.message);
    return;
  }
  gl.useProgram(prog);
  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const la = gl.getAttribLocation(prog, "a");
  gl.enableVertexAttribArray(la);
  gl.vertexAttribPointer(la, 2, gl.FLOAT, false, 0, 0);
  const U = {};
  ["uRes", "uDpr", "uCell", "uDark", "uR", "uRad", "uN", "uBg", "uLine"].forEach(n => { U[n] = gl.getUniformLocation(prog, n); });
  const rects = new Float32Array(MAX * 4), radii = new Float32Array(MAX);

  function rgb(str) {
    const m = String(str).match(/[\d.]+/g) || [255, 255, 255];
    return [m[0] / 255, m[1] / 255, m[2] / 255, m[3] == null ? 1 : +m[3]];
  }
  let lost = false;
  cv.addEventListener("webglcontextlost", e => { e.preventDefault(); lost = true; document.documentElement.classList.remove("lg-gl"); });
  cv.addEventListener("webglcontextrestored", () => { location.reload(); });

  function draw() {
    pending = false;
    if (lost) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1), W = innerWidth, H = innerHeight;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    }
    gl.viewport(0, 0, cv.width, cv.height);
    const cs = getComputedStyle(document.documentElement);
    const bg = rgb(cs.getPropertyValue("--lg-bg") || "rgb(255,255,255)");
    const line = rgb(cs.getPropertyValue("--lg-line") || "rgba(0,0,0,.08)");
    let n = 0;
    const els = document.querySelectorAll(SEL);
    for (let i = 0; i < els.length && n < MAX; i++) {
      const el = els[i];
      if (!el.offsetParent && getComputedStyle(el).position !== "fixed") continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4 || r.bottom < -40 || r.top > H + 40 || r.right < 0 || r.left > W) continue;
      rects[n * 4] = r.left; rects[n * 4 + 1] = r.top; rects[n * 4 + 2] = r.width; rects[n * 4 + 3] = r.height;
      radii[n] = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
      n++;
    }
    gl.uniform2f(U.uRes, W, H);
    gl.uniform1f(U.uDpr, dpr);
    gl.uniform1f(U.uCell, W < 700 ? 36 : 48);
    gl.uniform1f(U.uDark, (bg[0] + bg[1] + bg[2]) < 1.2 ? 1 : 0);
    gl.uniform3f(U.uBg, bg[0], bg[1], bg[2]);
    gl.uniform4f(U.uLine, line[0], line[1], line[2], line[3]);
    gl.uniform4fv(U.uR, rects);
    gl.uniform1fv(U.uRad, radii);
    gl.uniform1i(U.uN, n);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  let pending = false;
  function req() { if (!pending) { pending = true; requestAnimationFrame(draw); } }
  // во время анимаций (пружины, тосты) — несколько кадров подряд
  let animUntil = 0;
  function animate(ms) {
    animUntil = Math.max(animUntil, performance.now() + (ms || 700));
    (function tick() { draw(); if (performance.now() < animUntil) requestAnimationFrame(tick); })();
  }
  addEventListener("scroll", req, { passive: true });
  addEventListener("resize", req);
  let lastMut = 0;
  new MutationObserver(() => {
    const now = performance.now();
    if (now - lastMut > 90) { lastMut = now; req(); } else setTimeout(req, 100);
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "aria-selected", "style"] });
  document.addEventListener("transitionrun", () => animate(800), true);
  document.addEventListener("animationstart", e => { if (!/pulse|spin|drift|bob|blink/.test(e.animationName)) animate(800); }, true);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", req);
  new MutationObserver(req).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
  window.NCLens = { redraw: req, animate: animate };
  req();
})();
