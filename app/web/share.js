/* NetPulse — «Картинка»: карточка с результатом теста (PNG 1200×630) для чата или поста. Рисуется здесь же, на canvas.
   IP-адресов и имени сети на ней нет. */
(function () {
  "use strict";
  const NC = window.NC, R = NC.R;
  const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Helvetica Neue", system-ui, sans-serif';
  const ROUND = 'ui-rounded, "SF Pro Rounded", ' + FONT;
  const CLAWD = ["..HHHHHHHHHHHH..", "..BBEBBBBBBEBB..", "BBBBEBBBBBBEBBBB", "BBBBBBBBBBBBBBBB", "..BBBBBBBBBBBB..", "..DDDDDDDDDDDD..",
    "...L.L....L.L...", "...L.L....L.L...", "...L.L....L.L..."];
  const COL = { H: "#e8926f", B: "#d97757", E: "#141414", D: "#b85f42", L: "#c4664a" };
  const GRADE = { "A+": "#008a17", A: "#008a17", B: "#4b9a1f", C: "#f2a600", D: "#f47230", F: "#ec4647" }, INK = "#16161a", SOFT = "#5f5f68";

  function draw(res) {
    const S = 2, W = 1200, H = 630;
    const c = document.createElement("canvas");
    c.width = W * S; c.height = H * S;
    const x = c.getContext("2d");
    x.scale(S, S);
    // фон окна: те же переливы, что в приложении
    x.fillStyle = "#f3f3f6"; x.fillRect(0, 0, W, H);
    [[0, 0, 620, "0,122,255"], [1200, 0, 620, "175,82,222"], [0, 630, 560, "48,176,199"], [1200, 630, 640, "88,86,214"]].forEach(([cx, cy, r, c2]) => {
      const g = x.createRadialGradient(cx, cy, 0, cx, cy, r);
      g.addColorStop(0, "rgba(" + c2 + ",.34)"); g.addColorStop(1, "rgba(" + c2 + ",0)");
      x.fillStyle = g; x.fillRect(0, 0, W, H);
    });
    const box = (bx, by, bw, bh, r) => {
      x.beginPath();
      if (x.roundRect) { x.roundRect(bx, by, bw, bh, r); return; }
      x.moveTo(bx + r, by);                              // WebKit до версии 16 не знает roundRect
      x.arcTo(bx + bw, by, bx + bw, by + bh, r); x.arcTo(bx + bw, by + bh, bx, by + bh, r);
      x.arcTo(bx, by + bh, bx, by, r); x.arcTo(bx, by, bx + bw, by, r);
      x.closePath();
    };
    x.save(); x.shadowColor = "rgba(0,0,0,.1)"; x.shadowBlur = 40; x.shadowOffsetY = 12; x.fillStyle = "rgba(255,255,255,.72)"; box(50, 50, 1100, 530, 44); x.fill(); x.restore();
    x.strokeStyle = "rgba(255,255,255,.9)"; x.lineWidth = 1.5; box(50.75, 50.75, 1098.5, 528.5, 43); x.stroke();
    const text = (s, tx, ty, size, weight, color, align, max, face) => {
      x.font = weight + " " + size + "px " + (face || FONT); x.fillStyle = color; x.textAlign = align || "left";
      s = String(s);
      while (max && s.length > 2 && x.measureText(s).width > max) s = s.slice(0, -2) + "…";
      x.fillText(s, tx, ty);
      return x.measureText(s).width;
    };
    CLAWD.forEach((row, j) => [...row].forEach((k, i) => { if (COL[k]) { x.fillStyle = COL[k]; x.fillRect(92 + i * 5, 92 + j * 5, 5.2, 5.2); } }));
    text("NetPulse", 192, 128, 34, 700, INK);
    const isp = ((res.network || {}).isp || {}).isp;
    text((res.title || "") + " · " + R.dateText(res.started_at) + (isp ? " · " + isp : ""), 1108, 122, 20, 500, SOFT, "right", 640);
    const a = res.analysis || {}, s = a.speed || {}, hs = a.history_summary || {}, base = res.base || {};
    const med = k => ((base[k] || {}).stats || {}).median;
    const cells = [];
    if (s.download != null) cells.push(["Скачивание", R.mbpsNum(s.download), "Мбит/с"], ["Отдача", R.mbpsNum(s.upload), "Мбит/с"], ["Пинг в покое", R.msNum(s.idle), "мс"]);
    else cells.push(["Роутер", R.msNum(med("gateway")), "мс"], ["Интернет", R.msNum(med("1.1.1.1")), "мс"]);
    if (hs.game_ping != null) cells.push(["Лучший пинг до игр", R.msNum(hs.game_ping), "мс", R.gameName(hs.game_best)]);
    if (s.grade) cells.push(["Bufferbloat", s.grade, "", "пинг под нагрузкой " + R.ms(hs.loaded_ping)]);
    const best = {};
    (a.games || []).forEach(g => { if (g.category === "game" && g.best && g.best.median != null) best[g.name] = g.best.median; });
    const big = cells.slice(0, 3), cw = 1016 / big.length;
    big.forEach(([l, v, u], i) => {
      text(l, 92 + i * cw, 222, 22, 500, SOFT);
      const w = text(v, 92 + i * cw, 308, 84, 600, INK, "left", 0, ROUND);
      text(u, 92 + i * cw + w + 10, 308, 24, 500, SOFT);
    });
    x.fillStyle = "rgba(0,0,0,.1)"; x.fillRect(92, 350, 1016, 1);
    let left = 92;
    cells.slice(3).forEach(([l, v, u, sub]) => {
      text(l, left, 396, 20, 500, SOFT);
      if (GRADE[v]) {
        x.fillStyle = GRADE[v]; box(left, 412, 66, 52, 14); x.fill();
        text(v, left + 33, 450, 32, 700, v === "C" || v === "D" ? "#1a1300" : "#fff", "center");
      } else { const w = text(v, left, 456, 48, 600, INK, "left", 0, ROUND); text(u, left + w + 7, 456, 20, 500, SOFT); }
      text(sub, left, 494, 17, 400, SOFT, "left", 270);
      left += 300;
    });
    const games = Object.keys(best).sort((p, q) => best[p] - best[q]).slice(0, 4);
    if (games.length) {
      const gx = Math.max(left, 700);
      games.forEach((g, i) => { text(g, gx, 396 + i * 33, 19, 500, INK, "left", 290); text(R.ms(best[g]), 1108, 396 + i * 33, 19, 600, INK, "right"); });
    }
    text("NetPulse: показатели Mac и сеть для игр", 92, 548, 16, 400, SOFT);
    return c;
  }

  NC.sharePicture = async function (res) {
    try {
      const c = draw(res);
      if (NC.state.phone) {                               // с телефона на Mac ничего не записывается: картинка остаётся в телефоне
        const blob = await new Promise(done => c.toBlob(done, "image/png"));
        if (!blob) throw new Error("браузер не отдал картинку");
        NC.saveBlob("NetPulse-" + res.id + ".png", blob);
        return;
      }
      const url = c.toDataURL("image/png");
      NC.savedToast((await NC.api("POST", "/api/export/image", { id: res.id, png: url.slice(url.indexOf(",") + 1) })).path);
    } catch (e) { NC.toast("Не удалось сделать картинку: " + e.message, "error"); }
  };
})();
