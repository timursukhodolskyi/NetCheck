/* NetCheck — логика интерфейса. */
(function () {
  "use strict";
  const R = window.Render, C = window.Charts, h = R.h;
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  // ключ доступа приходит в адресе один раз: прячем его из адреса (история, копирование ссылки),
  // но храним в sessionStorage этой вкладки — чтобы страница пережила перезагрузку после обновления
  const TOKEN = (function () {
    let t = params.get("t") || "";
    try {
      if (t) sessionStorage.setItem("nc.t", t); else t = sessionStorage.getItem("nc.t") || "";
    } catch (e) { /* хранилище недоступно */ }
    if (params.has("t")) try { history.replaceState(null, "", location.pathname); } catch (e) { /* нет history */ }
    return t;
  })();
  const native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.netcheck;

  const state = {
    info: null, settings: null, catalog: null, history: [], view: "ping",
    job: null, version: 0, polling: null, lastResult: {}, connected: true, failures: 0,
  };

  /* ---------------------------------------------------------------- связь с сервером */
  async function api(method, path, body) {
    const opts = { method: method, headers: { "X-NetCheck-Token": TOKEN }, cache: "no-store" };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let resp;
    try {
      resp = await fetch(path, opts);
    } catch (e) {
      setConnected(false);
      throw new Error("нет связи с NetCheck");
    }
    setConnected(true);
    const ct = resp.headers.get("Content-Type") || "";
    const data = ct.indexOf("json") >= 0 ? await resp.json() : await resp.text();
    if (!resp.ok) throw new Error((data && data.error) || ("HTTP " + resp.status));
    return data;
  }
  async function apiRaw(method, path, body) {
    let resp;
    try {
      resp = await fetch(path, { method: method, headers: { "X-NetCheck-Token": TOKEN, "Content-Type": "application/octet-stream" },
        body: body, cache: "no-store" });
    } catch (e) { throw new Error("нет связи с NetCheck"); }
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
    return data;
  }
  function setConnected(ok) {
    if (ok) {
      state.failures = 0;
      if (!state.connected) {
        state.connected = true;
        state.version = 0;
        $("connBanner").classList.add("hidden");
        if (!(state.job && state.job.state === "running")) setStatus("", "Готово");
      }
      return;
    }
    state.failures++;
    if (state.failures >= 3 && state.connected) {
      state.connected = false;
      const b = $("connBanner");
      b.textContent = "Нет связи с локальным сервером NetCheck. Если вы закрыли приложение — откройте его снова. " +
        "Если окно открыто, сервер мог завершиться с ошибкой: отчёт об ошибке лежит на Рабочем столе.";
      b.classList.remove("hidden");
      setStatus("error", "Нет связи");
    }
  }
  function toast(text, kind, ms) {
    const t = h("div", "toast " + (kind || ""), R.plain(text));
    $("toasts").appendChild(t);
    while ($("toasts").children.length > 4) $("toasts").firstChild.remove();
    if (window.NC && NC.animating) NC.animating(700);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 340); }, ms || 5000);
  }
  function reportClientError(message, stack) {
    // .catch обязателен: иначе без связи отказ этого же запроса снова попадёт сюда — и так по кругу
    api("POST", "/api/clientlog", { message: String(message).slice(0, 500), stack: String(stack || "").slice(0, 2000) }).catch(() => {});
  }
  window.addEventListener("error", e => {
    if (/ResizeObserver loop/.test(e.message || "")) return;  // безвредное предупреждение браузера, не ошибка
    reportClientError(e.message, e.error && e.error.stack); toast("Ошибка интерфейса: " + e.message, "error"); });
  window.addEventListener("unhandledrejection", e => {
    const r = e.reason || {};
    reportClientError(r.message || r, r.stack);
    toast(String(r.message || r), "error");
  });
  function lsGet(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* приватный режим */ } }

  function setStatus(kind, text) {
    const p = $("statusPill");
    p.className = "status-pill " + (kind || "");
    $("statusText").textContent = text;
  }

  /* ---------------------------------------------------------------- вкладки */
  const VIEWS = ["ping", "speed", "full", "monitor", "history", "settings"];
  // «капля» под выбранной кнопкой: переезжает, а не перескакивает — и во вкладках, и во всех переключателях
  function thumb(seg) {
    const b = seg.querySelector('button[aria-selected="true"]');
    if (!b || !b.offsetWidth) return;
    let l = seg.querySelector(".lens");
    if (!l) { l = h("span", "lens"); l.setAttribute("aria-hidden", "true"); seg.appendChild(l); }
    const first = !l.classList.contains("on");
    if (first) l.style.transition = "none";
    l.style.width = b.offsetWidth + "px";
    l.style.transform = "translateX(" + b.offsetLeft + "px)";
    l.classList.add("on");
    if (first) { void l.offsetWidth; l.style.transition = ""; }
  }
  function thumbs() { document.querySelectorAll("#tabs, .view.active .seg").forEach(thumb); }
  window.addEventListener("resize", () => requestAnimationFrame(thumbs));
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => requestAnimationFrame(thumbs));
  function showView(v) {
    if (VIEWS.indexOf(v) < 0) v = "ping";
    state.view = v;
    document.querySelectorAll("#tabs button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.view === v)));
    document.querySelectorAll(".view").forEach(s => s.classList.toggle("active", s.id === "view-" + v));
    lsSet("nc.view", v);
    NC.animating(500);
    if (v === "history") NC.loadHistory();
    if (v === "settings") { NC.renderSettings(); NC.loadLog(); }
    if (v === "monitor" && NC.loadMonitor) NC.loadMonitor();
    if (["ping", "speed", "full"].indexOf(v) >= 0) {
      renderHero(v); loadLatest(v);
      if (state.job && state.job.state === "running" && state.job.mode === v) liveSoon(v);
    }
    window.scrollTo(0, 0);
    thumbs();
    if (window.NCLens) NCLens.refresh();
  }
  const latestTried = {};
  async function loadLatest(mode) {
    // при открытии приложения показываем последний результат этого режима из истории
    if (state.lastResult[mode] || latestTried[mode] || (state.job && state.job.mode === mode)) return;
    latestTried[mode] = true;
    try {
      if (!state.history.length) state.history = (await api("GET", "/api/history")).items || [];
      const item = state.history.find(x => x.mode === mode);
      if (!item || state.lastResult[mode]) return;
      const res = await api("GET", "/api/history/" + encodeURIComponent(item.id));
      if (state.lastResult[mode] || (state.job && state.job.mode === mode && state.job.state === "running")) return;
      state.lastResult[mode] = res;
      R.result($("result-" + mode), res, { actions: exportActions(res), history: state.history });
      if (state.view === mode) renderHero(mode);
    } catch (e) { /* истории может не быть — это нормально */ }
  }
  document.querySelectorAll("#tabs button").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.key >= "1" && e.key <= "6") {
      showView(VIEWS[Number(e.key) - 1]);
      e.preventDefault();
    }
    // Escape отменяет тест, только если им не закрывают что-то другое: окно выбора, ассистента, поле, подсказку графика
    if (e.key === "Escape" && !e.defaultPrevented && state.job && state.job.state === "running" &&
        !document.querySelector(".modal-bg, .ai-panel:not([hidden])") && !/^(INPUT|TEXTAREA|SELECT)$/.test((e.target || {}).tagName || "")) cancelTest();
  });

  /* ---------------------------------------------------------------- шапка теста */
  const MODES = {
    ping: { title: "Тест пинга", text: "Пинг роутера, интернета (1.1.1.1, 8.8.8.8) и игровых серверов по регионам. Для каждой цели — два метода, " +
      "где это возможно: ICMP и TCP-рукопожатие. Показываем медиану, разброс, потери и честно отмечаем, где сервер игры, а где ориентир." },
    speed: { title: "Тест скорости", text: "Скачивание и загрузка через Cloudflare или любой сервер Speedtest (несколько потоков, скорость по секундам), задержка в покое и " +
      "под нагрузкой, оценка bufferbloat A+…F, потери под нагрузкой и независимый замер Apple networkQuality." },
    full: { title: "Общий тест", text: "Пинг игр, затем скорость — и во время скачивания и загрузки параллельно пингуются ваши игровые серверы. " +
      "Видно, как меняется пинг каждой игры, когда канал загружен: «Fortnite Франкфурт: в покое 35 мс, при скачивании 180 мс»." },
  };
  const PROFILES = {
    quick: { name: "Быстрый", ping: 10, dur: 8, extras: 0, compare: 0, route: 0, video: 0 },
    standard: { name: "Стандартный", ping: 30, dur: 15, extras: 6, compare: 95, route: 35, video: 12 },
    detailed: { name: "Подробный", ping: 60, dur: 25, extras: 40, compare: 125, route: 45, video: 17 },
  };

  function selectedCount() {
    const cat = state.catalog;
    if (!cat) return null;
    const s = state.settings || {};
    const sel = Array.isArray(s.selection) ? new Set(s.selection) : new Set(cat.default_selection);
    const favs = new Set(s.favorites || []);
    let regions = 0, games = new Set();
    cat.games.forEach(g => g.regions.forEach(r => {
      let on = sel.has(r.key);
      if (s.only_favorites && favs.size) on = favs.has(r.key);
      if (on) { regions++; games.add(g.id); }
    }));
    return { regions: regions, games: games.size };
  }

  function estimate(mode, prof) {
    const p = PROFILES[prof] || PROFILES.standard;
    const s = state.settings || {};
    const cnt = selectedCount();
    const tasks = cnt ? cnt.regions * 1.3 + 3 : 40;
    const pingCount = s.ping_count || p.ping;
    const pingSec = 8 + Math.ceil(tasks / (s.parallel || 16)) * (pingCount * 0.2 + 2);
    const dur = s.speed_duration || p.dur;
    const nq = state.info && state.info.network_quality && s.use_network_quality !== false ? 22 : 0;
    const speedSec = 8 + 4 + dur * 2 + 6 + nq;
    const cmp = (s.compare_servers === false ? 0 : p.compare) + (s.video_test === false ? 0 : p.video);
    const verify = mode === "speed" ? 0 : 4;   // перепроверка потерь: обычно мгновенно, иначе ~5–15 с
    const total = (mode === "ping" ? pingSec + p.route : mode === "speed" ? speedSec + cmp : pingSec + speedSec - 8 + cmp + p.route) + p.extras + verify;
    return total < 90 ? "≈ " + Math.round(total / 5) * 5 + " с" : "≈ " + String(Math.round(total / 60 * 2) / 2).replace(".", ",") + " мин";
  }

  // Во время теста карточка строится один раз, дальше меняются только прогресс, строка шага и сами шаги.
  // (Раньше она пересобиралась на каждый ответ сервера: полоса прыгала, а нажатие на «Отмена» могло пропасть.)
  const ICO = { pending: "○", running: "●", done: "✓", error: "✕", skipped: "–" };
  function updateRun(box, job) {
    const pc = job.progress || 0, q = s => box.querySelector(s);
    q(".progress > div").style.transform = "scaleX(" + pc.toFixed(4) + ")";
    q(".run-step").textContent = job.step || "";
    q(".run-time").textContent = Math.round(job.elapsed || 0) + " с · " + Math.round(pc * 100) + "%";
    const lis = box.querySelectorAll(".steps li");
    (job.steps || []).forEach((s, i) => {
      const li = lis[i], sig = s.state + "|" + (s.detail || "");
      if (!li || li.dataset.sig === sig) return;
      li.dataset.sig = sig;
      li.className = s.state;
      li.firstChild.textContent = ICO[s.state] || "○";
      li.lastChild.textContent = s.title;
      if (s.detail) li.lastChild.appendChild(h("span", "det", " — " + s.detail));
      li.title = s.title + (s.detail ? " — " + s.detail : "");
    });
    const e = (job.errors || [])[(job.errors || []).length - 1];
    q(".run-err").textContent = e ? "Последняя ошибка: " + e.where + ": " + e.message : "";
  }
  function renderHero(mode) {
    const box = $("hero-" + mode);
    const running = state.job && state.job.state === "running";
    const mine = running && state.job.mode === mode;
    const sig = mine ? state.job.id + "|" + (state.job.steps || []).length : "";
    if (mine && box.dataset.sig === sig && box.querySelector(".run")) { updateRun(box, state.job); return; }
    box.dataset.sig = sig;
    box.textContent = "";
    const left = h("div");
    left.appendChild(h("h1", null, MODES[mode].title));
    left.appendChild(h("p", null, MODES[mode].text));
    const opts = h("div", "opts");
    let prof = lsGet("nc.profile." + mode, (state.settings && state.settings.profile) || "standard");
    const seg = h("div", "seg small");
    seg.setAttribute("role", "radiogroup");
    seg.setAttribute("aria-label", "Профиль теста");
    Object.keys(PROFILES).forEach(k => {
      const b = h("button", null, PROFILES[k].name);
      b.type = "button";
      b.setAttribute("aria-selected", String(k === prof));
      b.disabled = running;
      b.addEventListener("click", () => {
        lsSet("nc.profile." + mode, k);
        prof = k;
        seg.querySelectorAll("button").forEach(x => x.setAttribute("aria-selected", String(x === b)));
        thumb(seg);
        est.textContent = "длительность " + estimate(mode, k);
      });
      seg.appendChild(b);
    });
    opts.appendChild(seg);
    const est = h("span", "muted small num", "длительность " + estimate(mode, prof));
    opts.appendChild(est);
    if (mode !== "ping") {
      const st = state.settings || {};
      const srv = st.speed_server || "cloudflare";
      const lbl = "Сервер: " + (srv === "cloudflare" ? "Cloudflare" : srv === "ookla:auto" ? "Speedtest · авто" : st.speed_server_label || "Speedtest");
      const chip = h("button", "chip", lbl + " ▾");
      chip.type = "button";
      chip.title = "Сервер для замера скорости";
      chip.disabled = running;
      chip.addEventListener("click", () => NC.openServerPicker && NC.openServerPicker(mode));
      opts.appendChild(chip);
    }
    if (mode !== "speed") {
      const cnt = selectedCount();
      const sp = h("span", "muted small");
      sp.appendChild(document.createTextNode(cnt ? "выбрано " + cnt.regions + " регионов в " + cnt.games + " играх · " : ""));
      const a = h("a", null, "изменить");
      a.href = "#";
      a.addEventListener("click", e => { e.preventDefault(); showView("settings"); });
      sp.appendChild(a);
      opts.appendChild(sp);
    }
    left.appendChild(opts);
    box.appendChild(left);
    const act = h("div", "actions");
    if (mine) {
      const c = h("button", "btn big", "Отмена");
      c.type = "button";
      c.addEventListener("click", cancelTest);
      act.appendChild(c);
      act.appendChild(h("span", "muted small", "или клавиша Esc"));
    } else {
      const b = h("button", "btn primary big", "Начать");
      b.type = "button";
      b.disabled = running;
      b.addEventListener("click", () => startTest(mode, prof));
      act.appendChild(b);
      if (running) act.appendChild(h("span", "muted small", "Сейчас идёт «" + state.job.title + "»"));
      else if (state.lastResult[mode]) act.appendChild(h("span", "muted small", "Последний: " + R.dateText(state.lastResult[mode].started_at)));
    }
    box.appendChild(act);
    if (mine) {
      const wrap = h("div", "run");
      const pr = h("div", "progress");
      const bar = h("div");
      bar.style.transform = "scaleX(" + (state.job.progress || 0).toFixed(4) + ")";
      pr.appendChild(bar);
      wrap.appendChild(pr);
      const line = h("div", "run-line");
      line.appendChild(h("span", "run-step"));
      line.appendChild(h("span", "run-time num"));
      wrap.appendChild(line);
      const ul = h("ul", "steps");
      (state.job.steps || []).forEach(() => {
        const li = h("li");
        li.appendChild(h("span", "ico"));
        li.appendChild(h("span"));
        ul.appendChild(li);
      });
      wrap.appendChild(ul);
      wrap.appendChild(h("div", "run-err tiny")).style.color = "var(--bad-ink)";
      box.appendChild(wrap);
      updateRun(box, state.job);
    }
    thumb(seg);
  }

  /* ---------------------------------------------------------------- запуск/отмена/опрос */
  async function startTest(mode, profile) {
    try {
      if (NC.flushSettings) await NC.flushSettings();   // настройка, изменённая только что, должна попасть в тест
      const r = await api("POST", "/api/start", { mode: mode, settings: { profile: profile } });
      state.version = 0;
      $("result-" + mode).textContent = "";
      toast("Тест запущен", "ok", 2000);
      poll(true);
      return r;
    } catch (e) {
      toast("Не удалось начать: " + e.message, "error");
    }
  }
  async function cancelTest() {
    try {
      await api("POST", "/api/cancel");
      toast("Отменяю…", null, 2000);
    } catch (e) { toast("Не удалось отменить: " + e.message, "error"); }
  }

  // «Сейчас» (графики, десятки целей) — самая тяжёлая отрисовка. Рисуем только видимую вкладку,
  // не чаще двух раз в секунду и в паузе между анимациями: кадры анимаций важнее свежести графика.
  let liveT = 0, liveAt = 0;
  function liveSoon(mode) {
    if (liveT) return;
    const wait = Math.max(0, 450 - (performance.now() - liveAt));
    liveT = setTimeout(() => NC.calm(() => {
      liveT = 0; liveAt = performance.now();
      if (state.job && state.job.mode === mode && state.view === mode && state.job.state === "running") R.live($("live-" + mode), state.job);
    }), wait);
  }
  function schedule(ms) {
    clearTimeout(state.polling);
    state.polling = setTimeout(() => poll(false), ms);
  }
  async function poll(force) {
    try { await pollOnce(force); } catch (e) {   // ошибка отрисовки не должна останавливать опрос навсегда
      reportClientError("опрос: " + e.message, e.stack);
      schedule(2000);
    }
  }
  async function pollOnce(force) {
    let snap;
    try {
      snap = await api("GET", "/api/status?v=" + (force ? 0 : state.version));
    } catch (e) {
      schedule(2000);
      return;
    }
    if (snap.app_version && state.info && state.info.version && snap.app_version !== state.info.version &&
        !(state.job && state.job.state === "running")) {
      toast("✨ NetCheck обновился до " + snap.app_version, "ok", 4000);
      setTimeout(() => location.reload(), 800);
      return;
    }
    document.body.classList.toggle("running", !!(snap.state === "running" || (snap.unchanged && state.job && state.job.state === "running")));
    if (!snap.unchanged) {
      if (snap.state === "idle") {
        state.job = null;
      } else {
        const prev = state.job;
        state.job = snap;
        state.version = snap.version;
        const mode = snap.mode;
        if (snap.state === "running") {
          setStatus("running", snap.title + " · " + Math.round((snap.progress || 0) * 100) + "%");
          markTab(mode, true);
          if (state.view === mode) { renderHero(mode); liveSoon(mode); }
        } else {
          markTab(mode, false);
          $("live-" + mode).textContent = "";
          if (snap.result && (!prev || prev.state === "running" || !state.lastResult[mode] || state.lastResult[mode].id !== snap.result.id)) {
            showResult(mode, snap.result);
            if (prev && prev.state === "running") finishedToast(snap);
          }
          setStatus(snap.state === "error" ? "error" : "", snap.state === "done" ? "Готово" : snap.state === "cancelled" ? "Отменено" : "Ошибка теста");
          renderHero(mode);
        }
      }
    }
    const running = state.job && state.job.state === "running";
    schedule(running ? 400 : 4000);
  }
  function finishedToast(snap) {
    if (snap.state === "done") toast("«" + snap.title + "» завершён за " + Math.round(snap.elapsed) + " с", "ok");
    else if (snap.state === "cancelled") toast("Тест отменён", null);
    else toast("Тест завершился с ошибкой — подробности в отчёте и журнале", "error", 8000);
  }
  function markTab(mode, on) {
    const b = document.querySelector('#tabs button[data-view="' + mode + '"]');
    const dot = b.querySelector(".badge-run");
    if (on && !dot) b.appendChild(h("span", "badge-run"));
    if (!on && dot) dot.remove();
  }

  function exportActions(res) {
    const row = h("div", "btn-row");
    const copy = h("button", "btn", "Копировать");
    copy.type = "button";
    copy.addEventListener("click", () => copyReport(res));
    const txt = h("button", "btn", "Текст");
    txt.type = "button";
    txt.addEventListener("click", () => saveReport(res, "txt"));
    const js = h("button", "btn", "JSON");
    js.type = "button";
    js.addEventListener("click", () => saveReport(res, "json"));
    row.appendChild(copy); row.appendChild(txt); row.appendChild(js);
    if (NC.sharePicture && res.analysis) {
      const pic = h("button", "btn", "Картинка");
      pic.type = "button";
      pic.title = "Карточка с результатом для чата или поста — без IP-адресов";
      pic.addEventListener("click", () => NC.sharePicture(res));
      row.appendChild(pic);
    }
    return row;
  }
  function showResult(mode, res) {
    state.lastResult[mode] = res;
    R.result($("result-" + mode), res, { actions: exportActions(res), history: state.history });
    NC.refreshHistoryQuiet();
  }

  /* ---------------------------------------------------------------- экспорт */
  async function reportText(res, fmt) {
    return await api("GET", "/api/report/" + encodeURIComponent(res.id) + "." + fmt);
  }
  async function copyReport(res) {
    try {
      await copyText(await reportText(res, "txt"));
      toast("Отчёт скопирован", "ok", 2500);
    } catch (e) { toast("Не удалось скопировать: " + e.message, "error"); }
  }
  async function copyText(text) {
    if (native) { native.postMessage({ action: "copy", text: text }); return; }
    try {
        await navigator.clipboard.writeText(text);
      } catch (e) {
        const ta = h("textarea");
        ta.value = text;
        ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
  }
  function openURL(url) {
    if (native) native.postMessage({ action: "openURL", url: url }); else window.open(url, "_blank", "noopener");
  }
  async function saveReport(res, fmt) {
    try {
      if (native) {
        const content = fmt === "txt" ? await reportText(res, "txt") : JSON.stringify(await reportText(res, "json"), null, 1);
        native.postMessage({ action: "save", filename: "NetCheck-" + res.id + "." + fmt, content: content, kind: fmt });
        return; // ответ придёт в NetCheckNative.onSaved
      }
      const r = await api("POST", "/api/export", { id: res.id, format: fmt });
      savedToast(r.path);
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  }
  function savedToast(path) {
    const t = h("div", "toast ok");
    t.appendChild(document.createTextNode("Сохранено: " + path + " "));
    const a = h("a", null, "Показать в Finder");
    a.href = "#";
    a.addEventListener("click", e => {
      e.preventDefault();
      if (native) native.postMessage({ action: "reveal", path: path });
      else api("POST", "/api/reveal", { path: path }).catch(err => toast(err.message, "error"));
    });
    t.appendChild(a);
    $("toasts").appendChild(t);
    setTimeout(() => t.remove(), 9000);
  }
  window.NetCheckNative = {
    onSaved: function (r) {
      if (r && r.ok) savedToast(r.path);
      else if (r && r.cancelled) { /* пользователь закрыл диалог */ }
      else toast("Не удалось сохранить: " + ((r && r.error) || "ошибка"), "error");
    },
  };

  /* ---------------------------------------------------------------- общий интерфейс для pages.js */
  const NC = window.NC = window.NC || {};
  // приоритет анимациям: тяжёлую работу откладываем, пока идёт анимация (переключение вкладки, тост,
  // падающие Клоды), но не дольше 300 мс; затем выполняем в свободное время браузера
  let animUntil = 0;
  NC.animating = ms => { animUntil = Math.max(animUntil, performance.now() + (ms || 500)); };
  NC.calm = fn => {
    const t0 = performance.now();
    const go = () => {
      if (performance.now() < animUntil && performance.now() - t0 < 300) return setTimeout(go, 50);
      if (window.requestIdleCallback) requestIdleCallback(fn, { timeout: 150 }); else requestAnimationFrame(fn);
    };
    go();
  };
  Object.assign(NC, { R: R, C: C, h: h, $: $, state: state, api: api, apiRaw: apiRaw, copyText: copyText, openURL: openURL, toast: toast, lsGet: lsGet, lsSet: lsSet,
    native: native, PROFILES: PROFILES, selectedCount: selectedCount, renderHero: renderHero, showView: showView, thumb: thumb,
    exportActions: exportActions, savedToast: savedToast });

  /* ---------------------------------------------------------------- старт */
  async function init() {
    if (!TOKEN) {
      $("connBanner").textContent = "Страница открыта без ключа доступа. Запустите NetCheck.app — он откроет окно сам.";
      $("connBanner").classList.remove("hidden");
      setStatus("error", "Нет ключа");
      return;
    }
    try {
      state.info = await api("GET", "/api/info");
      state.settings = state.info.settings;
      $("ver").textContent = "v" + state.info.version;
      NC.applyTheme();
      setStatus("", "Готово");
    } catch (e) {
      setStatus("error", "Нет связи");
      $("connBanner").textContent = "Не удалось связаться с локальным сервером: " + e.message;
      $("connBanner").classList.remove("hidden");
      setTimeout(init, 3000);
      return;
    }
    const v = lsGet("nc.view", "ping");
    showView(v);
    NC.refreshHistoryQuiet();
    poll(true);
    try {
      state.catalog = await api("GET", "/api/catalog");
      if (["ping", "full"].indexOf(state.view) >= 0) renderHero(state.view);
      if (state.view === "settings") NC.renderSettings();
    } catch (e) { toast("Не удалось загрузить список серверов: " + e.message, "error"); }
    if (native) native.postMessage({ action: "ready" });
    else window.addEventListener("pagehide", () => {
      // браузер: сообщаем серверу, что вкладка закрыта (если страница перезагружается — сервер увидит новые запросы)
      try { navigator.sendBeacon("/api/bye?token=" + encodeURIComponent(TOKEN), ""); } catch (e) { /* нет sendBeacon */ }
    });
  }
  // pages.js подключается после этого файла — стартуем, когда загружены все скрипты
  document.addEventListener("DOMContentLoaded", init);
})();
