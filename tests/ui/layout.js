/* Проверка вёрстки открытого экрана. Выполняется внутри страницы, возвращает список замечаний:
   прокрутка вбок, обрезанный и наложившийся текст, рисунок шире своего места, мелкие цели для пальца. */
module.exports = function layout(touch) {
  const bad = [], seen = new Set(), W = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > W + 1) bad.push("страница шире окна: " + document.documentElement.scrollWidth + " > " + W);
  const name = e => (e.id ? "#" + e.id : e.tagName.toLowerCase() + (typeof e.className === "string" && e.className ? "." + e.className.trim().split(/\s+/).join(".") : ""))
    + " «" + (e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 40) + "»";
  const say = (what, e) => { const line = what + ": " + name(e); if (!seen.has(line)) { seen.add(line); bad.push(line); } };
  const shown = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.opacity !== "0"; };
  const scrolls = e => { for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX) && p.scrollWidth > p.clientWidth + 1) return true; return false; };
  const text = e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
  const skip = ".fun, .backdrop, svg, .edge, script, .scene, .sr";

  document.querySelectorAll("body *").forEach(e => {
    if (e.closest(skip) || !shown(e)) return;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e), own = text(e);
    if ((r.right > W + 1 || r.left < -1) && s.position !== "fixed" && !scrolls(e) && (e.textContent.trim() || e.matches("button, input, img"))) say("за краем", e);
    if (own && s.overflowX === "hidden" && s.textOverflow !== "ellipsis" && e.scrollWidth > e.clientWidth + 1) say("текст обрезан", e);
    if (own && s.overflowX === "visible" && s.display !== "inline" && e.clientWidth && e.scrollWidth > e.clientWidth + 2
        && r.left + e.scrollWidth > e.parentElement.getBoundingClientRect().right + 2) say("текст вылезает", e);
    if (own && s.overflowY === "hidden" && s.webkitLineClamp === "none" && e.scrollHeight > e.clientHeight + 3) say("текст обрезан снизу", e);
    if (own && parseFloat(s.fontSize) < 9.9) say("мелкий текст " + s.fontSize, e);
    if (touch && e.matches("button, a[href], input:not([type=hidden]), select, textarea, summary, [role=button]")) {
      const q = (e.closest("label") || e.closest(".hit") || e).getBoundingClientRect();
      if (q.height < 43.5 || q.width < 43.5) say("мелкая цель " + Math.round(q.width) + "×" + Math.round(q.height), e);
    }
  });
  document.querySelectorAll("main svg, main canvas").forEach(e => {
    if (e.closest(".fun, .scene, button, summary, .mv, .hc, .lc") || !shown(e)) return;
    const place = e.parentElement.getBoundingClientRect().width, own = e.getBoundingClientRect().width;
    if (own > place + 2) say("рисунок шире места " + Math.round(own) + " > " + Math.round(place), e.parentElement);
  });

  // Видимая часть каждого куска текста: обрезанное многоточием не считается наложившимся
  const parts = [...document.querySelectorAll("main *, .modal *, .tools *")]
    .filter(e => text(e) && !e.closest(skip) && !e.closest(".old") && shown(e) && !(e.closest("details:not([open])") && !e.closest("summary")))
    .map(e => {
      const range = document.createRange(); range.selectNodeContents(e);
      let boxes = [...range.getClientRects()].map(r => ({ l: r.left, r: r.right, t: r.top, b: r.bottom }));
      for (let p = e; p && p !== document.body; p = p.parentElement) {
        const s = getComputedStyle(p);
        if (s.overflowX === "visible" && s.overflowY === "visible") continue;
        const k = p.getBoundingClientRect();
        boxes = boxes.map(q => ({ l: Math.max(q.l, k.left), r: Math.min(q.r, k.right), t: Math.max(q.t, k.top), b: Math.min(q.b, k.bottom) }));
      }
      return { e: e, boxes: boxes.filter(q => q.r - q.l > 1 && q.b - q.t > 1), layer: e.closest(".modal") ? 2 : e.closest(".tools") ? 1 : 0 };
    });
  parts.forEach((a, i) => parts.slice(i + 1).forEach(b => {
    if (a.layer !== b.layer || a.e.contains(b.e) || b.e.contains(a.e)) return;
    if (a.boxes.some(p => b.boxes.some(q => Math.min(p.r, q.r) - Math.max(p.l, q.l) > 2 && Math.min(p.b, q.b) - Math.max(p.t, q.t) > 4))) say("текст поверх текста «" + b.e.textContent.trim().slice(0, 30) + "»", a.e);
  }));
  return bad;
};
