/* NetCheck — «Картинка»: карточка с результатом теста (PNG 1200×630) для чата или поста. Рисуется здесь же, на canvas,
   сохраняется в «Загрузки». IP-адресов и имени сети на ней нет. */
(function () {
  "use strict";
  const NC = window.NC, R = NC.R;
  const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Helvetica Neue", system-ui, sans-serif';
  const CLAWD = ["..HHHHHHHHHHHH..", "..BBEBBBBBBEBB..", "BBBBEBBBBBBEBBBB", "BBBBBBBBBBBBBBBB", "..BBBBBBBBBBBB..", "..DDDDDDDDDDDD..",
    "...L.L....L.L...", "...L.L....L.L...", "...L.L....L.L..."];
  const COL = { H: "#e8926f", B: "#d97757", E: "#141414", D: "#b85f42", L: "#c4664a" };
  const GRADE = { "A+": "#1e9e4a", A: "#1e9e4a", B: "#6fae2b", C: "#f0a50f", D: "#ee8450", F: "#d93a3c" };

  function draw(res) {
    const S = 2, W = 1200, H = 630;
    const c = document.createElement("canvas");
    c.width = W * S; c.height = H * S;
    const x = c.getContext("2d");
    x.scale(S, S);
    x.fillStyle = "#fff"; x.fillRect(0, 0, W, H);
    [[90, 110, 250], [1130, 250, 210], [470, 640, 180]].forEach(([cx, cy, r]) => {
      const g = x.createLinearGradient(cx - r * .5, cy - r, cx + r * .5, cy + r);
      g.addColorStop(0, "#f3f5f9"); g.addColorStop(1, "#dde3ed");
      x.fillStyle = g; x.beginPath(); x.arc(cx, cy, r, 0, 7); x.fill();
    });
    const box = (bx, by, bw, bh, r) => { x.beginPath(); x.roundRect(bx, by, bw, bh, r); };
    x.save(); x.shadowColor = "rgba(15,23,42,.14)"; x.shadowBlur = 50; x.shadowOffsetY = 18; x.fillStyle = "rgba(255,255,255,.86)"; box(50, 50, 1100, 530, 34); x.fill(); x.restore();
    const text = (s, tx, ty, size, weight, color, align, max) => {
      x.font = weight + " " + size + "px " + FONT; x.fillStyle = color; x.textAlign = align || "left";
      s = String(s);
      while (max && s.length > 2 && x.measureText(s).width > max) s = s.slice(0, -2) + "…";
      x.fillText(s, tx, ty);
      return x.measureText(s).width;
    };
    CLAWD.forEach((row, j) => [...row].forEach((k, i) => { if (COL[k]) { x.fillStyle = COL[k]; x.fillRect(92 + i * 5, 92 + j * 5, 5.2, 5.2); } }));
    text("NetCheck", 192, 128, 34, 700, "#15171c");
    const isp = ((res.network || {}).isp || {}).isp;
    text((res.title || "") + " · " + R.dateText(res.started_at) + (isp ? " · " + isp : ""), 1108, 122, 20, 500, "#5d6470", "right", 640);
    const a = res.analysis || {}, s = a.speed || {}, hs = a.history_summary || {}, base = res.base || {};
    const med = k => ((base[k] || {}).stats || {}).median;
    const cells = [];
    if (s.download != null) cells.push(["Скачивание", R.mbpsNum(s.download), "Мбит/с"], ["Загрузка", R.mbpsNum(s.upload), "Мбит/с"], ["Пинг в покое", R.msNum(s.idle), "мс"]);
    else cells.push(["Роутер", R.msNum(med("gateway")), "мс"], ["Интернет", R.msNum(med("1.1.1.1")), "мс"]);
    if (hs.game_ping != null) cells.push(["Лучший пинг до игр", R.msNum(hs.game_ping), "мс", R.gameName(hs.game_best)]);
    if (s.grade) cells.push(["Bufferbloat", s.grade, "", "пинг под нагрузкой " + R.ms(hs.loaded_ping)]);
    const best = {};
    (a.games || []).forEach(g => { if (g.category === "game" && g.best && g.best.median != null) best[g.name] = g.best.median; });
    const big = cells.slice(0, 3), cw = 1016 / big.length;
    big.forEach(([l, v, u], i) => {
      text(l, 92 + i * cw, 222, 22, 500, "#5d6470");
      const w = text(v, 92 + i * cw, 308, 84, 700, "#15171c");
      text(u, 92 + i * cw + w + 10, 308, 24, 500, "#5d6470");
    });
    x.fillStyle = "rgba(15,23,42,.1)"; x.fillRect(92, 350, 1016, 1);
    let left = 92;
    cells.slice(3).forEach(([l, v, u, sub]) => {
      text(l, left, 396, 20, 500, "#5d6470");
      if (GRADE[v]) {
        x.fillStyle = GRADE[v]; box(left, 412, 66, 52, 14); x.fill();
        text(v, left + 33, 450, 32, 700, v === "C" || v === "D" ? "#1a1300" : "#fff", "center");
      } else { const w = text(v, left, 456, 48, 700, "#15171c"); text(u, left + w + 7, 456, 20, 500, "#5d6470"); }
      text(sub, left, 494, 17, 400, "#5d6470", "left", 270);
      left += 300;
    });
    const games = Object.keys(best).sort((p, q) => best[p] - best[q]).slice(0, 4);
    if (games.length) {
      const gx = Math.max(left, 700);
      games.forEach((g, i) => { text(g, gx, 396 + i * 33, 19, 500, "#15171c", "left", 290); text(R.ms(best[g]), 1108, 396 + i * 33, 19, 600, "#15171c", "right"); });
    }
    text("NetCheck — диагностика сети для игр", 92, 548, 16, 400, "#8b92a0");
    return c;
  }

  NC.sharePicture = async function (res) {
    try {
      const url = draw(res).toDataURL("image/png");
      const r = await NC.api("POST", "/api/export/image", { id: res.id, png: url.slice(url.indexOf(",") + 1) });
      NC.savedToast(r.path);
    } catch (e) { NC.toast("Не удалось сделать картинку: " + e.message, "error"); }
  };
})();
