/* NetPulse — отчёт о тесте и живой ход теста. Все данные вставляются только через textContent. */
(function () {
  "use strict";
  const C = window.Charts;

  /* ---------------------------------------------------------------- утилиты */
  // «15 мс», «95 Мбит/с» и «Wi-Fi» не разрываются на конце строки: неразрывный пробел и невидимый соединитель слов
  const glue = t => (typeof t !== "string" || !/\d |\/с|Wi-F/.test(t) ? t : t.replace(/(бит|Б)\/с(?![а-яё])/g, "$1/\u2060с").replace(/Wi-Fi/g, "Wi-\u2060Fi")
    .replace(/(\d) (мс|Мбит|[кМГ]?Б|[МГ]Гц|дБм?|км|Вт|с|мин|ч)(?![а-яёА-ЯЁ])/g, "$1\u00a0$2"));
  function h(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = glue(text);
    return e;
  }
  /** 1 поток, 2 потока, 5 потоков */
  const plural = (n, one, few, many) => n + " " + (n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many);
  function add(parent, child) { if (child) parent.appendChild(child); return child; }
  function dot(color) { const i = h("i", "kdot"); i.style.background = color; return i; }
  const onPhone = () => document.documentElement.classList.contains("phone");
  function ms(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return (v >= 10 ? Math.round(v) : (Math.round(v * 10) / 10).toString().replace(".", ",")) + "\u00a0мс";
  }
  function msNum(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return v >= 10 ? String(Math.round(v)) : (Math.round(v * 10) / 10).toString().replace(".", ",");
  }
  function mbps(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return (v >= 100 ? Math.round(v) : (Math.round(v * 10) / 10).toString().replace(".", ",")) + "\u00a0Мбит/с";
  }
  function mbpsNum(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return v >= 100 ? String(Math.round(v)) : (Math.round(v * 10) / 10).toString().replace(".", ",");
  }
  /** Сила сигнала: минус, а не дефис. Диапазон Wi-Fi: «2,4 ГГц». */
  const dbm = v => (v === null || v === undefined ? "—" : String(v).replace("-", "\u2212") + " дБм");
  const ghz = v => (v ? String(v).replace(".", ",") + " ГГц" : "—");
  function pct(v) { return v === null || v === undefined ? "—" : String(v).replace(".", ",") + "%"; }
  function bytes(n) {
    if (!n) return "—";
    if (n >= 1e9) return (n / 1e9).toFixed(2).replace(".", ",") + " ГБ";
    return Math.round(n / 1e6) + " МБ";
  }
  // ячейка потерь с пометкой перепроверки: «0 % ✓» и подсказка, сколько было в общем замере
  function lossMark(el, rc) {
    if (rc && (rc.verdict === "artifact" || rc.verdict === "confirmed")) {
      add(el, h("span", "rc " + rc.verdict, rc.verdict === "artifact" ? " ✓" : " !"));
      el.title = rc.verdict === "artifact"
        ? "В общем замере было " + pct(rc.loss_first) + ", при перепроверке поодиночке (до 40 пакетов) не повторились: ограничение частоты ping или случайность"
        : "Подтвердилось при перепроверке поодиночке (в общем замере " + pct(rc.loss_first) + ")";
    }
    return el;
  }
  function lossCell(st, rc) { return lossMark(h("td", "n loss" + (st && !st.loss && !rc ? " zero" : ""), st ? pct(st.loss) : "—"), rc); }
  /** На телефоне длинное свёрнуто под заголовок, на широком экране открыто всегда. */
  const phone = window.matchMedia("(max-width: 760px)");
  function fold(title) {
    const d = h("details", "fold");
    d.open = !phone.matches;
    add(d, h("summary", null, title));
    return d;
  }

  function dateText(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return iso;
    return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  const KIND = { game: "игровой", relay: "ретранслятор", login: "вход/лобби", proxy: "ориентир", cloud: "облако" };
  const KIND_HINT = {
    game: "Сервер игры или официальный ping-узел игры",
    relay: "Ретранслятор Valve: через него идёт игровой трафик",
    login: "Сервер входа или лобби — не сервер матча",
    proxy: "Ориентир: дата-центр в том же городе, не сервер игры",
    cloud: "Облачный регион",
  };
  const METHOD = { icmp: "ICMP", tcp: "TCP", http: "HTTP", mc: "MC-ping" };
  function kindBadge(kind) {
    const b = h("span", "badge " + (kind || ""), KIND[kind] || kind || "?");
    b.title = KIND_HINT[kind] || "";
    return b;
  }
  function statusChip(level, text) { return h("span", "status " + (level || ""), text); }
  // программа присылает некоторые тексты с эмодзи в начале (для уведомлений и отчётов): в интерфейсе их нет
  function plain(t) { return typeof t === "string" ? t.replace(/^(?:\p{Extended_Pictographic}|\uFE0F|\u200D)+\s*/u, "") : t; }
  function card(title, extraHead) {
    const c = h("section", "card");
    if (title || extraHead) {
      const hd = add(c, h("div", "card-head"));
      if (title) add(hd, h("h2", null, title));
      if (extraHead) add(hd, extraHead);
    }
    return c;
  }
  function tile(label, value, unit, sub, key) {
    const t = h("div", "tile");
    const l = add(t, h("div", "lbl"));
    if (key) add(l, dot(key));
    l.appendChild(document.createTextNode(label));
    const v = add(t, h("div", "val", value));
    if (unit && value !== "—") add(v, h("small", null, unit));
    if (sub) add(t, h("div", "sub", sub));
    return t;
  }
  /** Интернета не было: мерить было нечего, и карточки скорости с одними прочерками ничего не скажут. */
  const offline = res => /^(network|internet)$/.test((res.analysis || {}).link || "");
  function gradeEl(g, small) {
    const e = h("span", "grade " + (small ? "sm " : "") + "g-" + (g || "").replace("+", "p"), g || "—");
    e.title = "Оценка bufferbloat: рост задержки под нагрузкой";
    return e;
  }
  function table(headers, rows, opts) {
    const wrap = h("div", "tbl-wrap");
    const t = add(wrap, h("table", "t" + (headers.length > 2 ? " rows" : "")));   // на телефоне строка широкой таблицы становится карточкой
    const thead = add(t, h("thead"));
    const tr = add(thead, h("tr"));
    headers.forEach(hd => {
      const th = add(tr, h("th", hd.n ? "n" : null, hd.t));
      if (hd.title) th.title = hd.title;
    });
    const tb = add(t, h("tbody"));
    rows.forEach(r => {
      const row = add(tb, h("tr"));
      r.forEach((cell, i) => {
        const td = add(row, h("td", headers[i] && headers[i].n ? "n" : null));
        if (i && headers[i] && headers[i].t) td.dataset.t = headers[i].t;
        if (cell instanceof Node) td.appendChild(cell); else td.textContent = cell === null || cell === undefined ? "—" : glue(String(cell));
      });
    });
    if (opts && opts.caption) wrap.insertBefore(h("div", "muted small", opts.caption), t);
    return wrap;
  }
  function statsLine(st) {
    if (!st || !st.recv) return "нет ответа";
    return "медиана " + ms(st.median) + " · мин " + ms(st.min) + " · p95 " + ms(st.p95) + " · макс " + ms(st.max) +
      " · джиттер " + ms(st.jitter) + " · потери " + pct(st.loss);
  }

  function gameName(s) { return (s || "").replace(/ — [\d,]+ мс$/, ""); }   // «Польша, Варшава — 15 мс»: число уже есть крупно

  /* ---------------------------------------------------------------- сводка */
  function summaryCard(res, actions) {
    const a = res.analysis || {};
    const c = card(null);
    const hd = add(c, h("div", "card-head"));
    const left = add(hd, h("div"));
    add(left, h("div", "headline", a.headline || (res.cancelled ? "Тест отменён" : "Результат")));
    add(left, h("div", "muted small", (res.title || "") + " · " + dateText(res.started_at) + (res.duration_s ? " · " + Math.round(res.duration_s) + " с" : "") + " · профиль «" + ({ quick: "быстрый", standard: "стандартный", detailed: "подробный" }[res.profile] || res.profile) + "»"));
    if (actions) add(hd, actions);
    if (res.cancelled) add(c, h("div", "banner", res.slept ? "Mac спал во время теста, поэтому он остановлен. Показано то, что успело измериться до сна. В историю результат не сохранён: запустите тест ещё раз." : "Тест отменён: показано то, что успело измериться. В историю он не сохранён."));
    const tiles = add(c, h("div", "tiles"));
    const s = a.speed || {};
    const cf = (res.speed || {}).cloudflare;
    if (cf && !offline(res)) {
      const peak = d => s[d] == null ? "не измерено" : "пик " + mbps(((cf[d] || {}).mbps || {}).peak);
      add(tiles, tile("Скачивание", mbpsNum(s.download), "Мбит/с", peak("download"), "var(--s1)"));
      add(tiles, tile("Отдача", mbpsNum(s.upload), "Мбит/с", peak("upload"), "var(--s2)"));
      add(tiles, tile("Задержка в покое", msNum(s.idle), "мс", (((cf || {}).server || {}).provider === "ookla" ? "до сервера Speedtest" : "до Cloudflare (HTTP)")));
      const loaded = Math.max(s.loaded_download || 0, s.loaded_upload || 0) || null;
      add(tiles, tile("Под нагрузкой", msNum(loaded), "мс", "↓ " + ms(s.loaded_download) + ", ↑ " + ms(s.loaded_upload)));
      const g = tile("Bufferbloat", "", null, "RPM ≈ " + (s.rpm || "—"));
      g.querySelector(".val").appendChild(gradeEl(s.grade));
      add(tiles, g);
    }
    const base = res.base || {};
    const gw = base.gateway && base.gateway.stats;
    if ((!cf || offline(res)) && (base["1.1.1.1"] || gw)) {
      add(tiles, tile("Роутер", gw && gw.recv ? msNum(gw.median) : "—", gw && gw.recv ? "мс" : null,
        gw && gw.recv ? "джиттер " + ms(gw.jitter) + ", потери " + pct(gw.loss) : "не отвечает на ping"));
      const cfs = base["1.1.1.1"] && base["1.1.1.1"].stats;
      add(tiles, tile("Интернет (1.1.1.1)", cfs && cfs.recv ? msNum(cfs.median) : "—", cfs && cfs.recv ? "мс" : null,
        cfs && cfs.recv ? "джиттер " + ms(cfs.jitter) + ", потери " + pct(cfs.loss) : "нет ответа"));
    }
    const hs = a.history_summary || {};
    if (hs.game_ping !== null && hs.game_ping !== undefined) {
      add(tiles, tile("Лучший игровой пинг", msNum(hs.game_ping), "мс", gameName(hs.game_best)));
    }
    return c;
  }

  function conclusionsCard(res) {
    const list = (res.analysis || {}).conclusions || [];
    if (!list.length) return null;
    const c = card("Выводы и советы");
    const main = list.filter(x => x.level === "bad" || x.level === "warn"), rest = list.filter(x => x.level !== "bad" && x.level !== "warn");
    const ul = add(c, h("ul", "concl"));
    const item = (ul, x) => {
      const li = add(ul, h("li", x.level));
      add(li, h("div", "t", x.title));
      if (x.text) add(li, h("div", "x", x.text));
      if (x.advice) {
        const a = add(li, h("div", "a"));
        add(a, h("b", null, "Что сделать: "));
        a.appendChild(document.createTextNode(glue(x.advice)));
      }
    };
    // сначала то, что требует внимания; остальное — под катом, чтобы не искать важное среди «всё в порядке»
    main.forEach(x => item(ul, x));
    if (!main.length) item(ul, { level: "good", title: "Проблем не найдено", text: "Все проверки в норме. Подробности — ниже." });
    if (rest.length) {
      const det = add(c, h("details", "more"));
      const good = rest.filter(x => x.level === "good").length;
      add(det, h("summary", null, "Что в порядке и справка: " + rest.length + (good ? " (в норме " + good + ")" : "")));
      const rl = add(det, h("ul", "concl rest"));
      rest.forEach(x => item(rl, x));
    }
    return c;
  }

  /* ---------------------------------------------------------------- пинг под нагрузкой */
  function underLoadCard(res) {
    const rows = (res.analysis || {}).under_load || [];
    if (!rows.length) return null;
    const c = card("Пинг игр во время скачивания и отдачи");
    add(c, h("p", "muted small", "Пока сервер замера качал и отдавал данные на полной скорости, эти серверы пинговались параллельно. " +
      "Так видно, что будет с игрой, когда дома кто-то смотрит видео, качает обновление или отправляет файлы."));
    const legend = add(c, h("div", "legend"));
    [["В покое", "var(--s3)"], ["При скачивании", "var(--s1)"], ["При отдаче", "var(--s2)"]].forEach(p => {
      const k = add(legend, h("span", "key"));
      const i = add(k, h("i")); i.style.background = p[1];
      k.appendChild(document.createTextNode(p[0]));
    });
    const max = C.dumbbellScale(rows);
    rows.forEach(r => {
      const row = add(c, h("div", "db-row"));
      const l = add(row, h("div", "lbl"));
      add(l, h("b", null, r.game));
      if (r.estimate) { l.appendChild(document.createTextNode(" ")); add(l, kindBadge("proxy")); }
      l.appendChild(document.createTextNode(" "));
      add(l, h("small", null, r.region));                    // на Mac — второй строкой: рядом с пометкой длинное название не помещалось
      l.title = r.game + " — " + r.region + (r.method ? " (" + (METHOD[r.method] || r.method) + ")" : "");
      const chartCell = add(row, h("div"));
      C.dumbbell(chartCell, r, max, { names: { idle: "в покое", download: "при скачивании", upload: "при отдаче" },
        label: r.game + " " + r.region });
      const v = add(row, h("div", "vals"));
      add(v, h("b", null, ms(r.idle)));
      v.appendChild(document.createTextNode(" → " + ms(r.download) + " / " + ms(r.upload) + " "));
      if (r.grade) add(v, gradeEl(r.grade, true));
    });
    add(c, h("div", "muted tiny", "Шкала: 0–" + max + " мс. Буква: оценка роста пинга (A+ < 5 мс, A < 30, B < 60, C < 200, D < 400, F ≥ 400)."));
    // табличное представление
    const det = add(c, h("details"));
    add(det, h("summary", "muted small", "Таблица"));
    add(det, table([{ t: "Игра" }, { t: "Регион" }, { t: "Метод" }, { t: "Покой", n: 1 }, { t: "Скачивание", n: 1 },
      { t: "Отдача", n: 1 }, { t: "Рост", n: 1 }, { t: "Потери (↓ / ↑)", n: 1 }],
      rows.map(r => [r.game, r.region + (r.estimate ? " (ориентир)" : ""), METHOD[r.method] || r.method, ms(r.idle), ms(r.download),
        ms(r.upload), r.increase === null ? "—" : "+" + ms(r.increase), pct(r.loss_download) + " / " + pct(r.loss_upload)])));
    return c;
  }

  /* ---------------------------------------------------------------- игры */
  function gamesCard(res, ctx) {
    const games = (res.analysis || {}).games || [];
    const plan = res.plan || {};
    if (!games.length) return null;
    const meas = (res.measurements || {}).idle || {};
    const planById = {};
    (plan.games || []).forEach(g => { planById[g.id] = g; });
    const c = card("Пинг до игровых серверов", h("span", "muted small", phone.matches ? "Нажмите на игру: все регионы" : "Нажмите на строку: подробности"));
    games.forEach(g => {
      const pg = planById[g.id] || {};
      // На телефоне игры свёрнуты: видно лучший регион и его пинг, остальные открываются касанием
      const box = add(c, h("details", "game")), hd = add(box, h("summary", "game-head"));
      box.open = !phone.matches;
      add(hd, h("span", "name", g.name));
      if (pg.publisher) add(hd, h("span", "muted small pub", pg.publisher));
      if (g.proxy_only) { const b = add(hd, kindBadge("proxy")); b.textContent = "только ориентиры"; }
      const top = g.best && g.regions.find(r => r.key === g.best.key), best = add(hd, h("span", "best", g.best ? "" : "нет ответа"));
      if (g.best) {
        add(best, h("span", "wide", "Лучший: "));
        best.appendChild(document.createTextNode(g.best.name));
        add(best, h("span", "wide", ", " + ms(g.best.median)));
        add(hd, h("b", "best-ms num", ms(g.best.median)));
        if (top) add(hd, statusChip("best-st " + (top.level || ""), top.verdict));
      }
      if (pg.note) add(box, h("p", "game-note", pg.note));
      if (pg.dynamic_source) add(box, h("p", "game-note", "Список ретрансляторов: " + pg.dynamic_source));
      const regById = {};
      (pg.regions || []).forEach(r => { regById[r.key] = r; });
      const wrap = add(box, h("div", "tbl-wrap"));
      const t = add(wrap, h("table", "t games"));
      const tr = add(add(t, h("thead")), h("tr"));
      [["Регион"], ["Медиана", 1], ["Мин–макс", 1, 1], ["p95", 1, 1], ["Джиттер", 1, 1], ["Потери", 1], ["Замеры", 0, 1], ["Оценка"]]
        .forEach(x => add(tr, h("th", (x[1] ? "n" : "") + (x[2] ? " wo" : ""), x[0])));
      const tb = add(t, h("tbody"));
      g.regions.forEach(r => {
        const row = add(tb, h("tr", "region-row clickable"));
        const st = r.primary ? r.primary.stats : null;
        const cell = add(row, h("td", "region")), name = add(cell, h("div", "rg")), under = add(cell, h("div", "rg-sub"));
        const chev = add(name, h("span", "chev", "›"));
        chev.setAttribute("aria-hidden", "true");
        name.appendChild(document.createTextNode((r.favorite ? "★ " : "") + r.name));
        if (r.kind) add(under, kindBadge(r.kind));
        if (r.primary) add(under, h("span", null, METHOD[r.primary.method] || r.primary.method));
        if (r.primary && r.primary.ip) add(under, h("span", "num wide-only", r.primary.ip));
        const med = add(row, h("td", "n med"));
        add(med, h("span", "ms-big" + (st && st.recv ? "" : " none"), st && st.recv ? msNum(st.median) : "—"));
        add(row, h("td", "n wo", st && st.recv ? msNum(st.min) + "–" + msNum(st.max) : "—"));
        [st && st.p95, st && st.jitter].forEach(v => add(row, h("td", "n wo", st && st.recv ? msNum(v) : "—")));
        add(row, lossCell(st, r.primary && r.primary.recheck));
        const sp = add(row, h("td", "wo"));
        if (r.primary && meas[r.primary.key]) sp.appendChild(C.spark(meas[r.primary.key].samples, { w: 70, h: 20 }));
        add(add(row, h("td", "st")), statusChip(r.level, r.verdict));
        // подробности
        const drow = h("tr", "details-row hidden");
        const dtd = add(drow, h("td"));
        dtd.colSpan = 8;
        tb.appendChild(drow);
        let built = false;
        opens(row, () => {
          if (!built) { buildRegionDetails(dtd, regById[r.key] || {}, r, meas, ctx); built = true; }
          const on = drow.classList.toggle("hidden");
          row.classList.toggle("open", !on);
          row.setAttribute("aria-expanded", String(!on));
        });
        row.setAttribute("aria-expanded", "false");
      });
    });
    add(c, h("p", "muted tiny", "Медиана: основной показатель. p95: граница худших 5% замеров. Джиттер: средний скачок между соседними ответами. " +
      "ICMP: обычный ping. TCP: время рукопожатия до порта сервиса. MC-ping: обмен с самим сервером Minecraft. " +
      "«Ориентир»: дата-центр в том же городе, когда адреса серверов игры не публикуются."));
    return c;
  }

  /** Строка таблицы, которую открывают мышью, касанием или с клавиатуры. */
  function opens(row, fn) {
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.addEventListener("click", fn);
    row.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target === row) { fn(e); e.preventDefault(); } });
  }

  function buildRegionDetails(td, region, summary, meas, ctx) {
    if (summary.primary && summary.primary.stats) add(td, h("div", "small only-narrow", statsLine(summary.primary.stats)));
    if (region.note) add(td, h("div", "small muted", region.note));
    (region.variants || []).forEach(v => {
      const box = add(td, h("div", "variant"));
      const hd = add(box, h("div", "v-head"));
      add(hd, kindBadge(v.kind));
      add(hd, h("b", null, v.label || v.host));
      add(hd, h("span", "v-host", v.host));
      if (v.note) add(box, h("div", "small muted", v.note));
      const chk = v.check;
      if (chk) {
        const parts = [];
        if (chk.dns) parts.push("DNS: " + (chk.dns === "ok" || chk.dns === "ip" ? "ок" : chk.dns));
        if (chk.owner) parts.push("сеть " + chk.owner);
        Object.keys(chk).forEach(k => {
          if (k === "icmp" || /^tcp\d+$/.test(k)) {
            const label = k === "icmp" ? "ICMP" : "TCP " + k.slice(3);
            const msv = chk[k + "_ms"];
            parts.push(label + ": " + (chk[k] === "ok" ? (msv ? ms(msv) : "ок") : chk[k] === "no-reply" ? "не ответил" : chk[k]));
          }
        });
        if (chk.city_check) parts.push("город: " + chk.city_check.replace(/(\d)\.(\d)/g, "$1,$2"));
        add(box, h("div", "tiny muted", "Проверка " + (chk.date || "") + (chk.probe ? " с пробы " + chk.probe : "") + ": " + parts.join(" · ")));
      } else {
        add(box, h("div", "tiny muted", "Адрес не проверялся заранее (добавлен вручную или загружен автоматически)."));
      }
      const grid = add(box, h("div", "v-methods"));
      (v.tasks || []).forEach(k => {
        const r = meas[k];
        const m = add(grid, h("div", "mstat"));
        const top = add(m, h("div"));
        add(top, h("b", null, (METHOD[(r && r.method) || k.split(":")[0]] || k.split(":")[0]) + (r && r.port ? " :" + r.port : "") + " "));
        top.appendChild(document.createTextNode(r && r.ip ? r.ip + " " : ""));
        if (r && r.samples) top.appendChild(C.spark(r.samples, { w: 120, h: 20 }));
        add(m, h("div", "muted", r ? statsLine(r.stats) : "не измерялся"));
        if (r && r.error) add(m, h("div", "tiny bad-t", "Ошибка: " + r.error));
        if (r && r.note) add(m, h("div", "tiny muted", r.note));
      });
    });
    // история региона
    const hist = (ctx && ctx.history) || [];
    const pts = hist.slice().reverse().filter(x => x.games && x.games[summary.key] !== undefined)
      .map(x => [new Date(x.started_at).getTime(), x.games[summary.key]]);
    if (pts.length >= 2) {
      const hc = add(td, h("div"));
      add(hc, h("div", "small muted", "История медианы по прошлым тестам"));
      const ch = add(hc, h("div"));
      C.line(ch, { series: [{ name: summary.name, color: "var(--s1)", points: pts, markers: true }], height: 110,
        xFormat: x => new Date(x).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }),
        tipX: x => new Date(x).toLocaleString("ru-RU"), yFormat: v => Math.round(v) + "", tipY: v => ms(v),
        snap: Infinity });
    }
  }

  /* ---------------------------------------------------------------- скорость */
  function speedCard(res) {
    const cf = (res.speed || {}).cloudflare;
    if (!cf || offline(res)) return null;
    const a = (res.analysis || {}).speed || {};
    const srv = cf.server || {};
    const isO = srv.provider === "ookla";
    const sub = isO ? [srv.sponsor, srv.name, srv.cc].filter(Boolean).join(" · ") + (srv.ping_ms != null ? " · пинг " + ms(srv.ping_ms) : "")
      : (srv.colo ? "сервер замера: " + srv.colo + (srv.city ? " (" + srv.city + ")" : "") : "");
    const c = card("Скорость: " + (isO ? "Speedtest" : "Cloudflare"), h("span", "muted small", sub));
    if (cf.fallback) add(c, h("p", "small warn-t", "Сервер Speedtest не ответил (" + cf.fallback + "): замер сделан через Cloudflare."));
    const g2 = add(c, h("div", "grid2"));
    [["download", "Скачивание", "var(--s1)"], ["upload", "Отдача", "var(--s2)"]].forEach(([d, title, col]) => {
      const x = cf[d] || {};
      const m = x.mbps || {};
      const box = add(g2, h("div"));
      const hh = add(box, h("h3"));
      add(hh, dot(col));
      hh.appendChild(document.createTextNode(title));
      add(add(box, fold("Все показатели")), table([{ t: "Показатель" }, { t: "Значение", n: 1 }], [
        ["Среднее (после разгона)", mbps(m.mean)], ["Пик (за секунду)", mbps(m.peak)], ["Медиана по секундам", mbps(m.median)],
        ["p95 по секундам", mbps(m.p95)], ["Худшие 5% секунд (p5)", mbps(m.p5)],
        ["Стабильность", m.stability === null || m.stability === undefined ? "—" : m.stability + "%"],
        ["Потоков / длительность", (x.streams || "—") + " / " + (x.duration ? Math.round(x.duration) + " с" : "—")],
        ["Передано", bytes(x.bytes)], ["Время до первого байта", ms(x.ttfb_ms)],
        ["Задержка под нагрузкой (HTTP)", ms((x.latency || {}).median)],
        ["Задержка глазами сервера (TCP)", ms((x.server_rtt || {}).median)],
        ["Пинг роутера под нагрузкой", ms((x.gateway || {}).median)],
        ["Потери ICMP до 1.1.1.1", pct(x.icmp_loss)],
      ]));
      if ((x.errors || []).length) add(box, h("div", "small bad-t", "Ошибки: " + x.errors.join("; ")));
    });
    // график скорости
    add(c, h("h3", null, "Скорость во времени"));
    const sc = add(c, h("div"));
    const sd = ((cf.download || {}).series || []), su = ((cf.upload || {}).series || []);
    C.line(sc, { series: [{ name: "Скачивание", color: "var(--s1)", points: sd }, { name: "Отдача", color: "var(--s2)", points: su }],
      height: 190, xFormat: x => Math.round(x) + " с", xMinStep: 1, tipX: x => (Math.round(x * 10) / 10).toString().replace(".", ",") + " с от начала этапа",
      yFormat: v => C.fmtNum(v), tipY: v => mbps(v), ariaLabel: "Скорость скачивания и отдачи по времени, Мбит/с" });
    const det = add(c, h("details"));
    add(det, h("summary", "muted small", "Таблица: скорость по секундам"));
    const n = Math.max(((cf.download || {}).per_second || []).length, ((cf.upload || {}).per_second || []).length);
    const rows = [];
    for (let i = 0; i < n; i++) rows.push([(i + 1) + "-я с", mbps(((cf.download || {}).per_second || [])[i]), mbps(((cf.upload || {}).per_second || [])[i])]);
    add(det, table([{ t: "Секунда после разгона" }, { t: "Скачивание", n: 1 }, { t: "Отдача", n: 1 }], rows));
    // задержка
    add(c, h("h3", null, "Задержка до " + (isO ? "сервера Speedtest" : "Cloudflare") + ": в покое и под нагрузкой"));
    const lc = add(c, h("div"));
    const idleS = ((cf.latency || {}).idle || {});
    const latSeries = [];
    ["download", "upload"].forEach(d => {
      const x = cf[d] || {};
      const pts = (x.latency_times || []).map((t, i) => [t, (x.latency_samples || [])[i]]);
      latSeries.push({ name: d === "download" ? "При скачивании" : "При отдаче", color: d === "download" ? "var(--s1)" : "var(--s2)", points: pts, area: false });
    });
    if (idleS.median !== null && idleS.median !== undefined) {
      const span = Math.max.apply(null, latSeries.map(s => s.points.length ? s.points[s.points.length - 1][0] : 1).concat([1]));
      latSeries.unshift({ name: "В покое (медиана)", color: "var(--s3)", points: [[0, idleS.median], [span, idleS.median]], area: false, dashed: true });
    }
    C.line(lc, { series: latSeries, height: 170, area: false, xFormat: x => Math.round(x) + " с", xMinStep: 1,
      tipX: x => (Math.round(x * 10) / 10).toString().replace(".", ",") + " с от начала этапа", yFormat: v => C.fmtNum(v),
      tipY: v => ms(v), ariaLabel: "Задержка в миллисекундах" });
    const bb = add(c, h("div", "btn-row bb"));
    add(bb, h("span", "muted", "Bufferbloat:"));
    add(bb, gradeEl(a.grade));
    add(bb, h("span", "small", "скачивание " + (a.grade_download || "—") + " (+" + ms(a.increase_download) + "), отдача " +
      (a.grade_upload || "—") + " (+" + ms(a.increase_upload) + "). RPM ≈ " + (a.rpm || "—") + ": столько обменов в минуту выдерживает сеть под нагрузкой"));
    return c;
  }

  function appleCard(res) {
    const ap = (res.speed || {}).apple;
    if (!ap) return null;
    const c = card("Скорость: Apple networkQuality");
    if (!ap.available || (ap.dl_mbps === null && ap.ul_mbps === null) || ap.dl_mbps === undefined) {
      add(c, h("p", "muted", ap.reason || ap.error || "Замер не выполнялся."));
      return c;
    }
    const tiles = add(c, h("div", "tiles"));
    add(tiles, tile("Скачивание", mbpsNum(ap.dl_mbps), "Мбит/с", ap.dl_flows ? plural(ap.dl_flows, "поток", "потока", "потоков") : "", "var(--s1)"));
    add(tiles, tile("Отдача", mbpsNum(ap.ul_mbps), "Мбит/с", ap.ul_flows ? plural(ap.ul_flows, "поток", "потока", "потоков") : "", "var(--s2)"));
    add(tiles, tile("Responsiveness", ap.rpm ? String(ap.rpm) : "—", "RPM", ap.rating ? "оценка Apple: " + ap.rating : "чем больше, тем лучше"));
    add(tiles, tile("Задержка в покое", msNum(ap.base_rtt_ms || ap.idle_latency_ms), "мс", "базовый RTT"));
    add(tiles, tile("Под нагрузкой", msNum(ap.loaded_latency_ms), "мс", (ap.dl_rpm || ap.ul_rpm) ? "RPM ↓ " + (ap.dl_rpm || "—") + ", ↑ " + (ap.ul_rpm || "—") : ""));
    add(c, h("p", "muted small", "Сервер: " + (ap.endpoint || "—") + " · интерфейс: " + (ap.interface || "—") + " · " +
      (ap.sequential ? "последовательный режим" : "параллельный режим") + " · " + (ap.duration ? Math.round(ap.duration) + " с" : "")));
    return c;
  }

  function capabilitiesCard(res) {
    const a = res.analysis || {};
    if (!a.capabilities) return null;
    const c = card("Что потянет интернет");
    const icons = { ok: ["good", "да"], warn: ["warn", "с оговорками"], bad: ["bad", "нет"], skip: ["", "не проверялось"] };
    const caps = add(c, table([{ t: "Задача" }, { t: "Вердикт" }, { t: "Почему" }, { t: "Нужно" }],
      a.capabilities.map(x => { const i = icons[x.verdict] || icons.skip; return [x.activity, statusChip(i[0], i[1]), x.reason, x.need]; })));
    caps.querySelector("table").classList.add("caps");
    caps.querySelectorAll("tbody tr").forEach((r, i) => r.classList.toggle("fine", a.capabilities[i].verdict === "ok"));
    const tr = a.transfer || {};
    if (tr.download) {
      add(c, h("h3", null, "Сколько будет скачиваться"));
      add(c, h("p", "muted small", "По устойчивой скорости (медиана по секундам) минус ~10% на служебный трафик ≈ " +
        (tr.mb_per_s_down !== null && tr.mb_per_s_down !== undefined ? String(tr.mb_per_s_down).replace(".", ",") + " МБ/с" : "—") +
        ". Steam и Epic показывают скорость в мегабайтах в секунду: 100 Мбит/с ≈ 11 МБ/с."));
      const g2 = add(c, h("div", "grid2"));
      add(g2, table([{ t: "Скачать" }, { t: "Время", n: 1 }], tr.download.map(r => [r.item, r.text])));
      add(g2, table([{ t: "Отправить" }, { t: "Время", n: 1 }], (tr.upload || []).map(r => [r.item, r.text])));
    }
    return c;
  }

  /* ---------------------------------------------------------------- сеть и прочее */
  function networkCard(res) {
    const net = res.network || {};
    if ((res.analysis || {}).link === "network") return null;
    const c = card("Подключение");
    const g2 = add(c, h("div", "grid2"));
    const iface = net.interface || {}, isp = net.isp || {}, w = net.wifi || {}, route = net.route || {};
    const rows = [
      ["Система", (net.os || {}).os],
      ["Подключение", (iface.port || ({ wifi: "Wi-Fi", ethernet: "Ethernet" }[iface.type]) || "—") + (iface.name ? " (" + iface.name + ")" : "")],
      ["Локальный IP", (iface.ipv4 || []).join(", ") || "—"],
      ["Роутер", route.gateway || "—"],
      ["MTU интерфейса", iface.mtu],
      ["DNS-серверы", ((net.dns || {}).servers || []).join(", ") || "—"],
      ["Провайдер", (isp.isp || "—") + (isp.asn ? " · AS" + isp.asn : "")],
      ["Внешний IP", isp.ip || "—"],
      ["Город (по IP)", [isp.city, isp.region, isp.country].filter(Boolean).join(", ") || "—"],
      ["Ближайший узел Cloudflare", isp.colo ? isp.colo + (isp.colo_city ? " — " + isp.colo_city : "") : "—"],
    ];
    const v6 = (res.extras || {}).ipv6;
    if (v6) rows.push(["IPv6", v6.available ? "есть" + (v6.ip ? " · " + v6.ip : "") : "нет"]);
    const mtu = (res.extras || {}).mtu;
    if (mtu) rows.push(["MTU пути до 1.1.1.1", mtu.mtu || mtu.error]);
    add(g2, table([{ t: "Параметр" }, { t: "Значение" }], rows));
    if (w.available && w.connected) {
      const wr = [
        ["Сеть (SSID)", w.redacted ? "скрыто macOS (нужен доступ к геолокации)" : (w.ssid || "—")],
        ["Канал", (w.channel || "—") + (w.band ? " · " + ghz(w.band) : "") + (w.width ? " · " + w.width + " МГц" : "")],
        ["Стандарт", w.phy || "—"],
        ["Сигнал (RSSI)", dbm(w.rssi)],
        ["Шум", dbm(w.noise)],
        ["Сигнал/шум", w.snr !== null && w.snr !== undefined ? w.snr + " дБ" : "—"],
        ["Скорость связи", w.tx_rate ? mbps(w.tx_rate) : "—"],
        ["Защита", w.security || "—"],
        ["Соседних сетей", (w.neighbors || []).length],
      ];
      const box = add(g2, h("div"));
      add(box, table([{ t: "Wi-Fi" }, { t: "" }], wr));
      if ((w.neighbors || []).length) {
        const det = add(box, h("details"));
        add(det, h("summary", "muted small", "Соседние сети по каналам"));
        const nb = w.neighbors.slice().sort((a, b) => (b.rssi || -100) - (a.rssi || -100));
        add(det, table([{ t: "Сеть" }, { t: "Канал", n: 1 }, { t: "Диапазон" }, { t: "Сигнал", n: 1 }],
          nb.map(n => [n.redacted ? "скрыто" : (n.ssid || "—"), n.channel, ghz(n.band), dbm(n.rssi)])));
      }
    } else if (iface.type === "wifi" && w.error) {
      add(g2, h("p", "muted", "Wi-Fi: " + w.error));
    }
    const base = res.base || {};
    const brows = [];
    [["gateway", "Роутер"], ["1.1.1.1", "Cloudflare 1.1.1.1"], ["8.8.8.8", "Google 8.8.8.8"]].forEach(([k, n]) => {
      const r = base[k];
      if (!r) return;
      const sp = C.spark(r.samples, { w: 90, h: 18 });
      const st = r.stats || {};
      brows.push([n, r.ip || r.host, st.recv ? ms(st.median) : "нет ответа", ms(st.min), ms(st.p95), ms(st.jitter),
        lossMark(h("span", null, pct(st.loss)), r.recheck), sp]);
    });
    const dns = base.dns && base.dns.stats;
    if (dns && dns.sent) {
      brows.push(["DNS (системный)", plural((base.dns.names || []).length, "имя", "имени", "имён"), dns.recv ? ms(dns.median) : "нет ответа",
        ms(dns.min), ms(dns.p95), "—", pct(dns.loss), h("span", "muted tiny", "время поиска адреса")]);
    }
    if (brows.length) {
      add(c, h("h3", null, "Базовая сеть: роутер, интернет, DNS"));
      add(c, table([{ t: "Узел" }, { t: "IP" }, { t: "Медиана", n: 1 }, { t: "Мин", n: 1 }, { t: "p95", n: 1 }, { t: "Джиттер", n: 1 }, { t: "Потери", n: 1 }, { t: "Замеры" }], brows));
    }
    return c;
  }

  function extrasCard(res) {
    const ex = res.extras || {};
    if (!ex.dns && !ex.traceroute) return null;
    const c = card("Дополнительные проверки");
    if (ex.dns && ex.dns.resolvers) {
      add(c, h("h3", null, "DNS: системный против публичных"));
      const rows = (ex.dns.order || Object.keys(ex.dns.resolvers)).map(ip => {
        const r = ex.dns.resolvers[ip] || {};
        return [r.label || ip, ms((r.warm || {}).median), ms((r.cold || {}).median), r.failures || 0,
          r.nxdomain_hijack ? statusChip("bad", "подменяет") : statusChip("good", "нет")];
      });
      add(c, table([{ t: "Резолвер" }, { t: "Из кеша", n: 1, title: "Медиана для популярных имён" },
        { t: "Без кеша", n: 1, title: "Медиана для несуществующих имён — запрос идёт дальше по цепочке" },
        { t: "Ошибок", n: 1 }, { t: "Подмена NXDOMAIN" }], rows));
      add(c, h("p", "muted tiny", "Через системный механизм macOS (с его кешем): медиана " + ms(((ex.dns.getaddrinfo || {}).median)) + "."));
    }
    const tr = ex.traceroute;
    if (tr && tr.hops) {
      add(c, h("h3", null, "Маршрут до " + tr.target));
      const an = tr.analysis || {};
      const rows = tr.hops.map(hh => {
        const med = hh.rtts.length ? hh.rtts.slice().sort((a, b) => a - b)[Math.floor(hh.rtts.length / 2)] : null;
        const bar = h("span");
        if (med !== null) {
          const b = add(bar, h("i", "hop"));
          b.style.width = Math.max(3, Math.min(120, med / Math.max(1, an.final_ms || 100) * 110)) + "px";
        }
        return [hh.hop, (hh.ips || []).join(", ") || "*", med === null ? "нет ответа" : ms(med), pct(hh.loss), bar];
      });
      add(c, table([{ t: "№", n: 1 }, { t: "Узел" }, { t: "Задержка", n: 1 }, { t: "Без ответа", n: 1 }, { t: "" }], rows));
      if (an.biggest_jump) add(c, h("p", "muted small", "Самый большой прирост задержки на узле " + an.biggest_jump.hop +
        " (+" + ms(an.biggest_jump.jump) + "). Узлы, которые не отвечают, обычно просто не пропускают служебные пакеты."));
    }
    return c;
  }

  function comparisonCard(res) {
    const cmp = (res.analysis || {}).comparison;
    if (!cmp || !cmp.metrics || !cmp.metrics.length) return null;
    const c = card("Сравнение с прошлыми запусками", h("span", "muted small", cmp.count > 1 ? "среднее за последние " + plural(Math.min(5, cmp.count), "тест", "теста", "тестов") : "раньше был один тест"));
    add(c, table([{ t: "Показатель" }, { t: "Сейчас", n: 1 }, { t: "Прошлый раз", n: 1 }, { t: "В среднем", n: 1 }, { t: "Разница", n: 1 }],
      cmp.metrics.map(m => {
        const f = m.unit === "мс" ? ms : mbps;
        const d = m.same ? h("span", "status ok", "без изменений") :
          h("span", "status " + (m.better ? "good" : "warn"), (m.delta > 0 ? "+" : "") + (m.unit === "мс" ? ms(m.delta) : mbps(m.delta)) +
          (m.pct !== null ? " (" + (m.pct > 0 ? "+" : "") + m.pct + "%)" : ""));
        return [m.label, f(m.current), f(m.last), f(m.average), d];
      })));
    return c;
  }

  function errorsCard(res) {
    const errs = res.errors || [];
    if (!errs.length || offline(res)) return null;      // без интернета это один и тот же обрыв, названный по-разному
    const c = card("Ошибки при замерах", onPhone() ? null : h("span", "muted small", "Полный журнал: Настройки → Журнал"));
    const ul = add(c, h("ul", "errors-list"));
    errs.slice(0, 30).forEach(e => add(ul, h("li", null, (e.where ? e.where + ": " : "") + (e.message || ""))));
    return c;
  }

  /* ---------------------------------------------------------------- маршрут до игр */
  const SEG = { home: ["Дом", "var(--s3)"], isp: ["Провайдер", "var(--s1)"], transit: ["Магистраль", "var(--s2)"], dest: ["Сеть игры", "var(--s4)"] };
  function routesCard(res) {
    const rs = (res.routes || []).filter(r => r.analysis || r.error);
    if (!rs.length) return null;
    const c = card("Маршрут до игровых серверов", h("span", "muted small", "Где набирается задержка"));
    rs.forEach(r => {
      const box = add(c, h("div", "route"));
      const hd = add(box, h("div", "route-head"));
      add(hd, h("b", null, r.label));
      add(hd, h("span", "muted small", (r.ip || r.host) + (r.analysis && r.analysis.total ? " · " + ms(r.analysis.total) : "")));
      if (r.error) { add(box, h("div", "small muted", "Не удалось: " + r.error)); return; }
      const a = r.analysis, total = a.total || 0;
      // полоса: вклад каждого участка в общую задержку
      const bar = add(box, h("div", "segbar"));
      Object.keys(SEG).forEach(k => {
        const v = (a.segments || {})[k] || 0;
        if (!total || v < 0.05 * total && v < 2) return;
        const part = add(bar, h("span", null, SEG[k][0] + " " + Math.round(v)));
        part.style.flex = String(Math.max(v, total * 0.06));
        part.style.background = SEG[k][1];
        part.title = SEG[k][0] + ": " + ms(v);
      });
      if (a.verdict) {
        add(box, h("p", "small", a.verdict.title + ". " + a.verdict.text));
        if (a.verdict.jump) add(box, h("p", "tiny muted", a.verdict.jump));
      }
      const det = add(box, h("details"));
      add(det, h("summary", "small", "Все узлы (" + (a.rows || []).length + ")"));
      add(det, table([{ t: "№" }, { t: "Адрес" }, { t: "Чей" }, { t: "Мин.", n: 1 }, { t: "Прирост", n: 1 }],
        (a.rows || []).map(x => [String(x.hop), x.ip || "*", ((SEG[x.cls] || [""])[0]) + (x.owner ? " · " + x.owner : ""),
          ms(x.min) + (x.slow ? " *" : ""), x.added != null && x.added >= 1 ? "+" + ms(x.added) : "—"])));
    });
    add(c, h("p", "tiny muted", "Промежуточные роутеры часто отвечают на служебные пакеты медленно, это не задержка пути. " +
      "Поэтому вклад участка считается по минимальному времени до всех следующих узлов. Звёздочка: узел ответил медленнее, чем следующие за ним."));
    return c;
  }

  /* ---------------------------------------------------------------- сравнение серверов */
  function compareCard(res) {
    const cm = (res.speed || {}).compare;
    if (!cm || !(cm.rows || []).length) return null;
    const c = card("Сравнение серверов", h("span", "muted small", cm.spread != null ? "разброс скачивания " + cm.spread + "%" : ""));
    const max = Math.max.apply(null, cm.rows.map(r => r.down || 0).concat([1]));
    const list = add(c, h("div", "cmp"));
    cm.rows.forEach(r => {
      const row = add(list, h("div", "cmp-row" + (cm.best === r.id ? " best" : "")));
      const nm = add(row, h("div", "cmp-name"));
      const nb = add(nm, h("b", null, r.name));
      if (cm.best === r.id) { nb.appendChild(document.createTextNode(" ")); add(nb, h("span", "badge game", "лучший")); }
      add(nm, h("small", null, r.error ? "недоступен: " + r.error : (r.sub || (r.kind === "mirror" ? "только скачивание" : ""))));
      const barw = add(row, h("div", "cmp-bar"));
      const b = add(barw, h("span"));
      b.style.width = (r.down ? Math.max(2, r.down / max * 100) : 0) + "%";
      add(row, h("div", "cmp-val num", r.down ? "↓ " + mbps(r.down) : "—"));
      add(row, h("div", "cmp-val num muted", r.up != null ? "↑ " + mbps(r.up) : ""));
      add(row, h("div", "cmp-val num muted", r.ping != null ? ms(r.ping) : ""));
    });
    const mu = cm.multi;
    if (mu && (mu.servers || []).length) {
      add(c, h("h3", null, "Одновременно с " + plural(mu.servers.length, "сервера", "серверов", "серверов") + ": " + mbps(mu.total) +
        (mu.gain != null ? " (" + (mu.gain >= 0 ? "+" : "") + mu.gain + "% к лучшему)" : "")));
      const ml = add(c, h("div", "cmp"));
      const mx = Math.max(mu.total || 0, 1);
      mu.servers.forEach(s => {
        const row = add(ml, h("div", "cmp-row"));
        const nm = add(row, h("div", "cmp-name"));
        add(nm, h("b", null, s.name));
        add(nm, h("small", null, "отдельно " + mbps(s.alone)));
        const b = add(add(row, h("div", "cmp-bar")), h("span"));
        b.style.width = (s.down ? Math.max(2, s.down / mx * 100) : 0) + "%";
        add(row, h("div", "cmp-val num", s.down ? "↓ " + mbps(s.down) : "—"));
      });
      add(c, h("p", "small", mu.verdict === "line"
        ? "Вместе серверы дали столько же, сколько лучший по одному: это предел вашей линии (тариф, роутер или Wi-Fi)."
        : mu.verdict === "servers"
          ? "Линия шире, чем отдаёт один сервер: обычный тест её недооценивает. Многопоточные загрузки (Steam, торренты) получат больше."
          : "Не удалось сравнить."));
    }
    add(c, h("p", "tiny muted", "Короткие замеры по " + ((cm.duration || {}).down || 5) + " с к каждому серверу одной и той же линией. " +
      "Дата-центры Hetzner, OVH, Leaseweb и Linode отдают только файл для скачивания."));
    return c;
  }

  /* ---------------------------------------------------------------- тест видео */
  function videoCard(res) {
    const v = (res.speed || {}).video;
    if (!v) return null;
    const c = card("Тест видео", h("span", "muted small", v.best ? "стабильно до " + v.best : (v.error ? "" : "ниже 480p")));
    if (v.error && !v.tiers) { add(c, h("p", "small", "Не удалось: " + v.error)); return c; }
    const top = add(c, h("div", "tiles"));
    add(top, tile("Лучшее качество", v.best || "< 480p", ""));
    add(top, tile("Одно соединение", mbpsNum(v.mbps), "Мбит/с"));
    add(top, tile("Провалы до", mbpsNum(v.min_mbps), "Мбит/с"));
    const st = (v.tiers || []).find(t => t.q === (v.best || "480p")) || {};
    add(top, tile("Старт видео", st.startup_s != null ? st.startup_s.toFixed(1).replace(".", ",") : "—", "с"));
    add(c, table([{ t: "Качество" }, { t: "Нужно", n: 1 }, { t: "Старт", n: 1 }, { t: "Подвисания", n: 1 }, { t: "" }],
      (v.tiers || []).map(t => [t.q, String(t.mbps).replace(".", ",") + " Мбит/с", t.startup_s != null ? t.startup_s.toFixed(1).replace(".", ",") + " с" : "—",
        t.stalls == null ? "—" : t.stalls ? t.stalls + " (" + t.stall_s + " с)" : "нет", statusChip(t.ok ? "good" : "bad", t.ok ? "потянет" : "нет")])));
    add(c, h("p", "tiny muted", "Как плеер YouTube/Netflix: одно соединение к CDN Cloudflare, видео качается по частям, замер " +
      v.duration + " с. «Старт»: время до первых 2 с видео в этом качестве (с подключением). Качество засчитано, если " +
      "не было подвисаний и скорость с запасом 25% выше битрейта."));
    return c;
  }

  /* ---------------------------------------------------------------- Wi-Fi */
  function wifiCard(res) {
    const w = (res.analysis || {}).wifi;
    if (!w) return null;
    const c = card("Wi-Fi", h("span", "muted small", w.ssid ? w.ssid : ""));
    const top = add(c, h("div", "wifi-top"));
    const q = add(top, h("div", "wifi-q"));
    const ring = new C.Ring(w.quality >= 60 ? "green" : w.quality >= 40 ? "yellow" : "red", 84, 9);
    ring.set(w.quality || 0);
    add(q, ring.el);
    add(ring.el, h("b", null, w.quality != null ? String(w.quality) : "—"));
    add(q, h("div", "small", "Сигнал " + (w.label || "—")));
    add(top, table([{ t: "" }, { t: "", n: 1 }], [
      ["Уровень (RSSI)", dbm(w.rssi)], ["Шум", dbm(w.noise)],
      ["Сигнал/шум", w.snr != null ? w.snr + " дБ" : "—"],
      ["Канал", w.channel ? w.channel + " · " + ghz(w.band) + (w.width ? " · " + w.width + " МГц" : "") : "—"],
      ["Скорость связи", w.tx_rate ? mbps(w.tx_rate) : "—"], ["Стандарт", w.phy || "—"]]));
    ["5", "2.4"].forEach(b => {
      const occ = (w.occupancy || {})[b] || [];
      if (!occ.length || !occ.some(o => o.n || o.mine)) return;
      add(c, h("h3", null, ghz(b) + ": соседи по каналам" + ((w.recommend || {})[b] ? " · лучший сейчас: " + w.recommend[b] : "")));
      const ch = add(c, h("div", "chan"));
      const mx = Math.max.apply(null, occ.map(o => o.load).concat([1]));
      occ.forEach(o => {
        const col = add(ch, h("div", "chan-col" + (o.mine ? " mine" : "") + ((w.recommend || {})[b] === o.ch ? " rec" : "")));
        const bar = add(col, h("span"));
        bar.style.height = Math.max(3, o.load / mx * 100) + "%";
        bar.title = "канал " + o.ch + ": сетей " + o.n + (o.strong ? " (сильных " + o.strong + ")" : "") + (o.dfs ? " · DFS" : "");
        add(col, h("small", null, String(o.ch)));
      });
    });
    if ((w.tips || []).length) {
      const ul = add(c, h("ul", "tips"));
      w.tips.forEach(t => add(ul, h("li", null, t.replace(/(\d)\.(\d)(?=[\s,.]|$)/g, "$1,$2"))));
    }
    return c;
  }

  /* ---------------------------------------------------------------- подробный разбор */
  function explainCard(res) {
    const ex = (res.analysis || {}).explain || [];
    if (!ex.length) return null;
    const c = card("Подробный разбор", h("span", "muted small", "Что значит каждое число"));
    const grid = add(add(c, fold("Показать разбор")), h("div", "explain"));
    ex.forEach(sec => {
      const col = add(grid, h("div", "ex-sec")), title = plain(sec.title);   // в отчётах старых версий перед названием стоял смайлик
      add(col, h("h3", null, title));
      sec.items.forEach(it => {
        const row = add(col, h("div", "ex-item " + (it.level || "info")));
        const hd = add(row, h("div", "ex-head"));
        add(hd, h("span", null, it.name));
        add(hd, h("b", "num", it.value));
        add(row, h("p", null, it.text));
      });
    });
    return c;
  }

  function result(container, res, ctx) {
    container.textContent = "";
    if (!res) return;
    // карточки выпрыгивают только при новом результате, а не при каждом переключении вкладки
    container.classList.add("fresh");
    clearTimeout(container._freshT);
    container._freshT = setTimeout(() => container.classList.remove("fresh"), 1200);
    ctx = ctx || {};
    container.classList.add("rgrid");
    const W = el => { if (el) el.classList.add("wide"); return el; };
    add(container, W(summaryCard(res, ctx.actions)));
    add(container, conclusionsCard(res));
    add(container, W(underLoadCard(res)));
    add(container, W(gamesCard(res, ctx)));
    add(container, W(routesCard(res)));
    add(container, W(speedCard(res)));
    add(container, W(videoCard(res)));
    add(container, W(compareCard(res)));
    add(container, appleCard(res));
    add(container, wifiCard(res));
    add(container, capabilitiesCard(res));
    add(container, networkCard(res));
    add(container, W(explainCard(res)));
    add(container, extrasCard(res));
    add(container, W(comparisonCard(res)));
    add(container, errorsCard(res));
    countUp(container);
  }

  // цифры в плитках набегают до значения (один общий цикл кадров на весь результат)
  const still = () => !window.Look || !window.Look.motion() || document.hidden;   // скрытому окну кадры не положены: число осталось бы нулём
  function countUp(root) {
    if (still()) return;
    const items = [];
    root.querySelectorAll(".tile .val").forEach(v => {
      const n = v.firstChild;
      if (!n || n.nodeType !== 3 || !/^\d+(,\d+)?$/.test(n.data)) return;
      items.push({ n: n, text: n.data, to: Number(n.data.replace(",", ".")), dec: (n.data.split(",")[1] || "").length });
    });
    if (!items.length) return;
    let t0 = 0;
    const tick = t => {
      t0 = t0 || t;
      const k = Math.min(1, (t - t0) / 800), e = 1 - Math.pow(1 - k, 3);
      items.forEach(i => { i.n.data = k < 1 ? (i.to * e).toFixed(i.dec).replace(".", ",") : i.text; });
      if (k < 1 && root.isConnected && !document.hidden) requestAnimationFrame(tick);
      else items.forEach(i => { i.n.data = i.text; });
    };
    requestAnimationFrame(tick);
  }

  /* ---------------------------------------------------------------- живой прогресс */
  const PHASE = { idle: "Задержка в покое", download: "Скачивание", upload: "Отдача", nq: "Замер Apple networkQuality",
    compare: "Сравнение серверов", video: "Тест видео", verify: "Перепроверка потерь" };
  // Блок строится один раз на тест, дальше обновляются только изменившиеся места — ничего не мигает и не прыгает
  function live(container, snap) {
    const L = snap && snap.live;
    if (!L) { container.textContent = ""; return; }
    let st = container._live;
    if (!st || st.id !== snap.id || !container.contains(st.root)) {
      container.textContent = "";
      st = container._live = { id: snap.id, root: add(container, h("div", "stack")), rows: new Map() };
    }
    const cur = L.current || {}, phase = cur.phase, speeds = L.speed || [], lat = L.latency || [];
    if (snap.mode !== "ping" && (speeds.length || lat.length)) {
      if (!st.now) {
        const c = card(null), lead = add(c, h("div", "lead now"));
        st.root.insertBefore(c, st.root.firstChild);
        st.num = add(lead, h("span", "big b48 num", "—"));
        st.unit = add(lead, h("span", "cap"));
        st.cap = add(lead, h("span", "cap phase"));
        const g = add(c, h("div", "grid2 now-charts")), left = add(g, h("div")), right = add(g, h("div"));
        add(left, h("h3", null, "Скорость, Мбит/с"));
        st.speedBox = add(left, h("div"));
        add(right, h("h3", null, "Задержка до сервера замера, мс"));
        st.latBox = add(right, h("div"));
        st.now = c;
      }
      const fast = ["download", "upload", "compare", "video"].indexOf(phase) >= 0;
      const put = (e, t) => { if (e.textContent !== t) e.textContent = t; };
      put(st.num, fast ? mbpsNum(cur.mbps || 0) : phase === "idle" && cur.ping != null ? msNum(cur.ping) : "—");
      put(st.unit, fast ? "Мбит/с" : phase === "idle" && cur.ping != null ? "мс" : "");
      put(st.cap, (PHASE[phase] || "Идёт тест") + (cur.ping && (phase === "download" || phase === "upload") ? ", пинг " + ms(cur.ping) : ""));
      const sg = speeds.length + ":" + (speeds.length ? speeds[speeds.length - 1].t : "");
      if (st.sg !== sg) {
        st.sg = sg;
        const pts = d => speeds.filter(p => p.dir === d).map(p => [p.t, p.mbps]);
        C.line(st.speedBox, { series: [{ name: "Скачивание", color: "var(--s1)", points: pts("download") }, { name: "Отдача", color: "var(--s2)", points: pts("upload") }],
          height: 150, legend: true, xMin: 0, xMax: (snap.profile || {}).speed_duration || undefined, xFormat: x => Math.round(x) + " с", xMinStep: 1,
          yFormat: v => C.fmtNum(v), tipY: v => mbps(v), emptyText: "График появится, когда начнётся передача данных" });
      }
      const lg = lat.length + ":" + (lat.length ? lat[lat.length - 1].t : "");
      if (st.lg !== lg) {
        st.lg = lg;
        C.line(st.latBox, { series: [["idle", "В покое", "var(--s3)"], ["download", "При скачивании", "var(--s1)"], ["upload", "При отдаче", "var(--s2)"]]
          .map(([k, n, col]) => ({ name: n, color: col, points: lat.filter(p => p.phase === k).map(p => [p.t, p.ms]), area: false })),
          height: 150, legend: true, area: false, xFormat: x => Math.round(x) + " с", xMinStep: 1, yFormat: v => C.fmtNum(v), tipY: v => ms(v) });
      }
    }
    const tg = L.targets || {}, keys = Object.keys(tg);
    if (!keys.length) return;
    if (!st.targets) {
      st.count = h("span", "muted small");
      st.targets = add(st.root, card(" ", st.count));
      st.title = st.targets.querySelector("h2");
      st.grid = add(st.targets, h("div", "live-targets"));
    }
    const loaded = phase === "download" || phase === "upload";
    st.title.textContent = loaded ? (snap.mode === "full" ? "Пинг игр под нагрузкой" : "Пинг роутера и интернета под нагрузкой") + " · " + PHASE[phase].toLowerCase()
      : "Пинг по ходу теста";
    st.count.textContent = plural(keys.length, "цель", "цели", "целей");
    if (keys.length !== st.rows.size) {
      keys.sort((a, b) => (tg[a].label || a).localeCompare(tg[b].label || b, "ru"));
      keys.forEach(k => {
        let r = st.rows.get(k);
        if (!r) {
          const row = h("div", "lt"), nm = add(row, h("div", "nm")), full = tg[k].label || k, cut = full.indexOf(" · ");
          if (cut > 0) { add(nm, h("span", "g", full.slice(0, cut))); add(nm, h("span", null, full.slice(cut + 3))); } else nm.textContent = full;
          nm.title = (tg[k].label || "") + " — " + k.replace(/^base:/, "");
          r = { row: row, spark: add(row, h("div")), val: add(row, h("div", "v", "…")), sig: "" };
          st.rows.set(k, r);
        }
        st.grid.appendChild(r.row);
      });
    }
    keys.forEach(k => {
      const sm = tg[k].samples || [], r = st.rows.get(k), sig = tg[k].phase + sm.length + ":" + sm.slice(-3).join();
      if (r.sig === sig) return;
      r.sig = sig;
      r.spark.replaceChildren(C.spark(sm, { w: 70, h: 18 }));
      const vals = sm.filter(v => v != null);
      r.val.textContent = vals.length ? msNum(vals[vals.length - 1]) : sm.length ? "нет" : "…";
      r.val.classList.toggle("lost", !vals.length && sm.length > 0);
    });
  }

  window.Render = { offline: offline, plain: plain, plural: plural, gameName: gameName, result: result, live: live, ms: ms, mbps: mbps, dateText: dateText, h: h, table: table,
    opens: opens, kindBadge: kindBadge, statusChip: statusChip, gradeEl: gradeEl, card: card, tile: tile, msNum: msNum, mbpsNum: mbpsNum, pct: pct, dbm: dbm, ghz: ghz };
})();
