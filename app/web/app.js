/* NetPulse — каркас интерфейса: связь с программой, разделы, запуск тестов. Один и тот же код работает
   в окне на Mac, в браузере на Mac и на телефоне в той же сети Wi-Fi. */
(function () {
  "use strict";
  const R = window.Render, C = window.Charts, h = R.h;
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  // Ключ доступа приходит в адресе один раз: прячем его из адреса (история, копирование ссылки),
  // но храним в sessionStorage этой вкладки, чтобы страница пережила перезагрузку после обновления.
  const TOKEN = (function () {
    let t = params.get("t") || "";
    try {
      if (t) sessionStorage.setItem("nc.t", t); else t = sessionStorage.getItem("nc.t") || "";
    } catch (e) { /* хранилище недоступно */ }
    if (params.has("t")) try { history.replaceState(null, "", location.pathname + location.hash); } catch (e) { /* нет history */ }
    return t;
  })();
  const native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.netcheck;

  const state = {
    info: null, settings: null, catalog: null, history: [], view: null, phone: false,
    job: null, version: 0, polling: null, lastResult: {}, connected: true, failures: 0, histVersion: null, revoked: false, leaving: false,
  };
  const NC = window.NC = window.NC || {};

  /* ---------------------------------------------------------------- разделы */
  const PAGES = [
    { id: "overview", title: "Обзор", icon: "grid", tone: "violet", tab: "home" },
    { id: "network", title: "Подключение", icon: "globe", tone: "green", tab: "net" },
    { id: "ping", title: "Пинг", icon: "scope", tone: "green", tab: "net" },
    { id: "speed", title: "Скорость", icon: "gauge", tone: "green", tab: "net" },
    { id: "full", title: "Общий тест", icon: "layers", tone: "green", tab: "net" },
    { id: "monitor", title: "Монитор", icon: "pulse", tone: "green", tab: "net" },
    { id: "history", title: "История", icon: "clock", tone: "green", tab: "net" },
    { id: "cpu", title: "Процессор", icon: "cpu", tone: "blue", tab: "mac" },
    { id: "gpu", title: "Видеокарта", icon: "display", tone: "orange", tab: "mac" },
    { id: "memory", title: "Память", icon: "memory", tone: "aqua", tab: "mac" },
    { id: "disk", title: "Накопитель", icon: "drive", tone: "yellow", tab: "mac" },
    { id: "power", title: "Энергия", icon: "bolt", tone: "pink", tab: "mac" },
    { id: "temperature", title: "Температура", icon: "thermo", tone: "red", tab: "mac" },
    { id: "programs", title: "Программы", icon: "apps", tone: "violet", tab: "mac" },
    { id: "settings", title: "Настройки", icon: "gear", tone: "violet", tab: "settings" },
  ];
  const TABS = [{ id: "home", title: "Обзор", icon: "grid", first: "overview" }, { id: "net", title: "Сеть", icon: "globe", first: "network" },
    { id: "mac", title: "Mac", icon: "laptop", first: "cpu" }, { id: "settings", title: "Настройки", icon: "gear", first: "settings" }];
  const page = id => PAGES.find(p => p.id === id);
  const TESTS = ["ping", "speed", "full"];

  function icon(name, cls) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS("http://www.w3.org/2000/svg", "use");
    s.setAttribute("class", "ic" + (cls ? " " + cls : ""));
    s.setAttribute("aria-hidden", "true");
    u.setAttribute("href", "#i-" + name);
    s.appendChild(u);
    return s;
  }

  /* ---------------------------------------------------------------- связь с программой */
  const lost = () => (state.phone ? "нет связи с Mac" : "нет связи с NetPulse");
  /** o: сколько ждать ответа (мс) или { wait, signal }: signal прерывает запрос, который больше не нужен. */
  async function call(method, path, body, type, o) {
    const wait = (typeof o === "number" ? o : o && o.wait) || 25000, off = o && o.signal;
    const headers = { "X-NetPulse": "1" }, opts = { method: method, headers: headers, cache: "no-store" };
    if (TOKEN) headers["X-NetCheck-Token"] = TOKEN;
    if (body !== undefined) { headers["Content-Type"] = type || "application/json"; opts.body = type ? body : JSON.stringify(body); }
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), wait), quit = () => stop.abort();
    opts.signal = stop.signal;
    if (off) off.addEventListener("abort", quit);
    try {
      let resp;
      try { resp = await fetch(path, opts); } catch (e) { if (!off || !off.aborted) setConnected(false); throw new Error(lost()); }
      // Mac отвечает незнакомому телефону пустым «не найдено»: доступ отключён или телефон забыт.
      if (resp.status === 404 && !resp.headers.get("Content-Type")) { revoked(); throw new Error("доступ с этого телефона отключён"); }
      setConnected(true);
      const ct = resp.headers.get("Content-Type") || "";
      let data;
      try { data = ct.indexOf("json") >= 0 ? await resp.json() : await resp.text(); } catch (e) { throw new Error(lost()); }
      if (!resp.ok) { const err = new Error((data && data.error) || "HTTP " + resp.status); err.status = resp.status; throw err; }
      return data;
    } finally { clearTimeout(timer); if (off) off.removeEventListener("abort", quit); }
  }
  const api = (method, path, body, o) => call(method, path, body, null, o);
  const apiRaw = (method, path, body) => call(method, path, body, "application/octet-stream", 120000);

  function banner(text) {
    $("connBanner").textContent = text || "";
    $("connBanner").classList.toggle("hidden", !text);
  }
  function setConnected(ok) {
    if (ok) {
      state.failures = 0;
      if (state.connected) return;
      state.connected = true;
      state.version = 0;
      banner("");
      return;
    }
    if (!awake()) return;                       // спящий телефон сам рвёт соединения: это не потеря связи
    state.failures++;
    if (state.failures < 3 || !state.connected) return;
    state.connected = false;
    banner(state.phone ? "Нет связи с Mac. Проверьте, что телефон в той же сети Wi-Fi, а Mac включён и не спит. Как только связь вернётся, страница продолжит сама."
      : "Нет связи с программой NetPulse. Если вы её закрыли, откройте снова. Если окно открыто, программа могла завершиться с ошибкой: закройте её и откройте снова.");
  }
  /** Mac больше не узнаёт этот телефон: данных не будет, пока его не подключат заново. */
  function revoked() {
    if (state.revoked) return;
    state.revoked = true;
    clearTimeout(state.polling);
    hook("hide");
    document.body.classList.add("shut");
    const box = $("locked");
    box.textContent = "";
    box.appendChild(icon("lock"));
    box.appendChild(h("h2", null, state.leaving ? "Телефон отключён" : "Доступ отключён"));
    box.appendChild(h("p", null, state.leaving ? "Данные Mac на нём больше не видны." : "Mac больше не принимает этот телефон: доступ выключили, телефон забыли или Mac подключился к другой сети."));
    box.appendChild(h("p", "muted small", "Чтобы подключиться заново, на Mac откройте NetPulse → Настройки → Телефон, нажмите «Показать код» и наведите камеру на QR-код."));
    const again = h("button", "btn", "Проверить ещё раз");
    again.type = "button";
    again.addEventListener("click", async () => {
      // Перезагружать вслепую нельзя: отключённому телефону Mac отвечает пустотой, и остался бы белый экран
      let ok = false, text = "Пока закрыто. На Mac нажмите «Показать код»";
      again.disabled = true;
      try { ok = (await fetch("/", { cache: "no-store" })).ok; } catch (e) { text = "Нет связи с Mac. Проверьте, что телефон в той же сети Wi-Fi"; }
      if (ok) location.replace("/"); else { again.disabled = false; toast(text, "error"); }
    });
    box.appendChild(again);
    box.classList.remove("hidden");
  }

  function toast(text, kind, ms) {
    const t = h("div", "toast " + (kind || ""), R.plain(text));
    showToast(t, ms || 5000);
  }
  function showToast(t, ms) {
    $("toasts").appendChild(t);
    while ($("toasts").children.length > 4) $("toasts").firstChild.remove();
    NC.animating(700);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 340); }, ms);
  }
  let reported = 0;
  function reportClientError(message, stack) {
    if (state.revoked || ++reported > 30) return;
    // .catch обязателен: иначе без связи отказ этого же запроса снова попадёт сюда, и так по кругу
    api("POST", "/api/clientlog", { message: String(message).slice(0, 500), stack: String(stack || "").slice(0, 2000) }).catch(() => {});
  }
  window.addEventListener("error", e => {
    if (/ResizeObserver loop/.test(e.message || "")) return;  // безвредное предупреждение браузера, не ошибка
    reportClientError(e.message, e.error && e.error.stack); toast("Ошибка интерфейса: " + e.message, "error");
  });
  window.addEventListener("unhandledrejection", e => {
    const r = e.reason || {};
    if (state.revoked) return;
    reportClientError(r.message || r, r.stack);
    toast(String(r.message || r), "error");
  });
  function lsGet(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* приватный режим */ } }

  /* ---------------------------------------------------------------- видно ли окно: скрытое не опрашивает и не рисует */
  let shown = true, wasAwake = true, beat = 0;
  const awake = () => shown && !document.hidden;
  function visibility() {
    const on = awake();
    if (on === wasAwake) return;
    wasAwake = on;
    document.body.classList.toggle("asleep", !on);
    C.sleep(!on);
    clearTimeout(state.polling);
    clearInterval(beat);
    if (!state.info || state.revoked) return;
    hook(on ? "show" : "hide");
    if (on) { state.failures = 0; poll(true); }
    // Программа без окна закрывается сама, когда вкладку закрыли. Скрытая вкладка раз в минуту напоминает о себе.
    else if (!native && !state.phone) beat = setInterval(() => api("GET", "/api/heartbeat").catch(() => {}), 60000);
  }
  document.addEventListener("visibilitychange", visibility);

  /* ---------------------------------------------------------------- навигация */
  const hooks = {};
  /** Раздел сообщает, что делать при показе и уходе: hooks получают show() и hide(). */
  NC.page = (ids, o) => ids.split(" ").forEach(id => { (hooks[id] = hooks[id] || []).push(o); });
  function hook(name) { (hooks[state.view] || []).forEach(o => { if (o[name]) o[name](state.view); }); }
  const subs = {}, rows = {}, lastIn = {};

  function buildNav() {
    const side = $("sideRows"), bar = $("tabbar");
    PAGES.forEach(p => {
      if (p.id === "network" || p.id === "cpu") side.appendChild(h("div", "side-group", p.id === "cpu" ? "Mac" : "Сеть"));
      if (p.id === "settings") side.appendChild(h("div", "spring"));
      const b = h("button", "side-row tone t-" + p.tone);
      b.type = "button"; b.dataset.view = p.id;
      const ic = icon(p.icon, ["overview", "programs", "settings"].indexOf(p.id) < 0 ? "c" : "");
      b.appendChild(ic);
      b.appendChild(h("span", null, p.title));
      const v = h("span", "v num");
      b.appendChild(v);
      b.addEventListener("click", () => showView(p.id));
      side.appendChild(b);
      rows[p.id] = { row: b, value: v, text: "" };
    });
    side.addEventListener("keydown", e => {
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      const i = PAGES.findIndex(p => p.id === state.view) + (e.key === "ArrowDown" ? 1 : -1);
      if (PAGES[i]) { showView(PAGES[i].id); rows[PAGES[i].id].row.focus(); }
      e.preventDefault();
    });
    TABS.forEach(t => {
      const b = h("button");
      b.type = "button"; b.dataset.tab = t.id;
      b.appendChild(icon(t.icon));
      b.appendChild(h("span", null, t.title));
      b.addEventListener("click", () => showView(lastIn[t.id] || t.first));
      bar.appendChild(b);
    });
  }
  function buildChips() {
    const tab = page(state.view).tab, list = PAGES.filter(p => p.tab === tab), box = $("chips");
    if (box.dataset.tab !== tab) {
      box.dataset.tab = tab;
      box.textContent = "";
      if (list.length > 1) list.forEach(p => {
        const b = h("button", "tone t-" + p.tone, p.title);
        b.type = "button"; b.dataset.view = p.id;
        b.addEventListener("click", () => showView(p.id));
        box.appendChild(b);
      });
      box.classList.toggle("hidden", list.length < 2);
    }
    box.querySelectorAll("button").forEach(b => {
      const on = b.dataset.view === state.view;
      if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
      // видна ли выбранная кнопка: подвинуть только саму ленту, не страницу
      if (on && box.scrollWidth > box.clientWidth) box.scrollTo({ left: b.offsetLeft - (box.clientWidth - b.offsetWidth) / 2, behavior: window.Look.motion() ? "smooth" : "auto" });
    });
  }
  /** Живое значение справа в строке боковой панели. */
  function sideValue(id, text) {
    const r = rows[id];
    if (!r || r.busy || r.text === text) return;
    r.text = text; r.value.textContent = text;
  }
  function markRun(mode, text) {
    TESTS.forEach(id => {
      const r = rows[id], on = id === mode;
      if (on) { r.busy = true; if (r.value.textContent !== text) r.value.textContent = text; } else if (r.busy) { r.busy = false; r.value.textContent = r.text; }
      r.row.classList.toggle("busy", on);
    });
    document.body.classList.toggle("running", !!mode);
    document.querySelectorAll("#chips button, #tabbar button").forEach(b => b.classList.toggle("dot", !!mode && (b.dataset.view === mode || b.dataset.tab === "net")));
  }
  /** Подпись под заголовком раздела. */
  function subtitle(id, text) { subs[id] = text || ""; if (state.view === id) $("pageSub").textContent = subs[id]; }

  // «Капля» под выбранной кнопкой переезжает, а не перескакивает: во всех переключателях.
  function thumb(seg) {
    const b = seg.querySelector('button[aria-selected="true"], button[aria-checked="true"]');
    if (!b || !b.offsetWidth) return;
    let l = seg.querySelector(".thumb");
    if (!l) { l = h("span", "thumb"); l.setAttribute("aria-hidden", "true"); seg.appendChild(l); }
    const first = !l.classList.contains("on");
    if (first) l.style.transition = "none";
    l.style.width = b.offsetWidth + "px";
    l.style.transform = "translateX(" + b.offsetLeft + "px)";
    l.classList.add("on");
    if (first) { void l.offsetWidth; l.style.transition = ""; }
  }
  const thumbs = () => document.querySelectorAll(".view.active .seg").forEach(thumb);
  window.addEventListener("resize", () => requestAnimationFrame(thumbs));
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => requestAnimationFrame(thumbs));

  function showView(v, how) {
    const p = page(v) || PAGES[0], back = how === "back";
    if (p.id === state.view) { if (!back) window.scrollTo({ top: 0, behavior: window.Look.motion() ? "smooth" : "auto" }); return; }
    const first = !state.view;
    if (!first) hook("hide");
    state.view = p.id;
    lastIn[p.tab] = p.id;
    PAGES.forEach(q => { const r = rows[q.id].row; if (q.id === p.id) r.setAttribute("aria-current", "page"); else r.removeAttribute("aria-current"); });
    document.querySelectorAll("#tabbar button").forEach(b => { if (b.dataset.tab === p.tab) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
    document.querySelectorAll(".view").forEach(s => {
      const on = s.id === "view-" + p.id;
      s.classList.toggle("active", on);
      s.classList.toggle("enter", on && !first && window.Look.motion());
    });
    $("pageTitle").textContent = p.title;
    $("pageSub").textContent = subs[p.id] || "";
    document.title = p.title + " — NetPulse";
    window.Look.tint(p.id === "overview" ? null : p.tone);
    buildChips();
    NC.animating(420);
    if (TESTS.indexOf(p.id) >= 0) {
      renderHero(p.id); loadLatest(p.id);
      if (state.job && state.job.state === "running" && state.job.mode === p.id) liveSoon(p.id);
    }
    if (awake()) hook("show");
    window.scrollTo(0, 0);
    thumbs();
    if (window.Clawd) window.Clawd.wake();
    if (NC.layoutToys) NC.layoutToys();
    if (!first) {
      if (NC.remember) NC.remember("last_page", p.id);
      // «Назад» в браузере и на телефоне возвращает в прошлый раздел, а не закрывает страницу
      if (!native && !back) try { history.pushState({ v: p.id }, "", "#" + p.id); } catch (e) { /* нет history */ }
    } else if (!native) try { history.replaceState({ v: p.id }, "", "#" + p.id); } catch (e) { /* нет history */ }
  }
  window.addEventListener("popstate", e => { const v = (e.state && e.state.v) || location.hash.slice(1); if (page(v)) showView(v, "back"); });
  document.addEventListener("animationend", e => { if (e.target.classList && e.target.classList.contains("enter")) e.target.classList.remove("enter"); });

  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key >= "1" && e.key <= "9") { showView(PAGES[Number(e.key) - 1].id); e.preventDefault(); }
    if ((e.metaKey || e.ctrlKey) && e.key === ",") { showView("settings"); e.preventDefault(); }
    // Escape отменяет тест, только если им не закрывают что-то другое: окно выбора, вопрос, поле, подсказку графика
    if (e.key === "Escape" && !e.defaultPrevented && (starting || state.job && state.job.state === "running") &&
        !document.querySelector(".modal-bg, .glass-pop:not([hidden]), .menu") && !/^(INPUT|TEXTAREA|SELECT)$/.test((e.target || {}).tagName || "")) cancelTest();
  });
  // Меню браузера («Перезагрузить», «Назад») в окне программы ни к чему. Для текста и полей оно остаётся.
  if (native) document.addEventListener("contextmenu", e => {
    if (!(e.target.closest && e.target.closest("input, textarea")) && !String(window.getSelection())) e.preventDefault();
  });
  // Окно без заголовка: за верхнюю полосу его перетаскивают, двойной щелчок разворачивает.
  if (native) document.addEventListener("mousedown", e => {
    if (e.button || e.clientY > 52 || (e.target.closest && e.target.closest("button, input, a, select, textarea, .toy, .scene, .tools, .side-row"))) return;
    native.postMessage({ action: e.detail === 2 ? "zoom" : "drag" });
  });

  const latestTried = {};
  async function loadLatest(mode) {
    // при открытии раздела показываем последний результат этого теста из истории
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
    } catch (e) { latestTried[mode] = false; /* истории может не быть: это нормально */ }
  }

  /* ---------------------------------------------------------------- карточка теста */
  const MODES = {
    ping: { title: "Тест пинга", text: "Пинг роутера, интернета и игровых серверов по регионам: медиана, разброс и потери. Видно, где ответил сервер игры, а где только ориентир рядом с ним." },
    speed: { title: "Тест скорости", text: "Скачивание и отдача по секундам, задержка в покое и под нагрузкой с оценкой от A+ до F, сравнение серверов и проверка видео." },
    full: { title: "Общий тест", text: "Пинг игр и скорость вместе: видно, как меняется пинг каждой игры, когда канал занят скачиванием или отдачей." },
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
    const favs = new Set(s.favorites || []), games = new Set();
    let regions = 0;
    cat.games.forEach(g => g.regions.forEach(r => {
      let on = sel.has(r.key);
      if (s.only_favorites && favs.size) on = favs.has(r.key);
      if (on) { regions++; games.add(g.id); }
    }));
    return { regions: regions, games: games.size };
  }
  function estimate(mode, prof) {
    const p = PROFILES[prof] || PROFILES.standard, s = state.settings || {}, cnt = selectedCount();
    const tasks = cnt ? cnt.regions * 1.3 + 3 : 40, pingCount = s.ping_count || p.ping;
    const pingSec = 8 + Math.ceil(tasks / (s.parallel || 16)) * (pingCount * 0.2 + 2), dur = s.speed_duration || p.dur;
    const nq = state.info && state.info.network_quality && s.use_network_quality !== false ? 22 : 0;
    const speedSec = 8 + 4 + dur * 2 + 6 + nq;
    const cmp = (s.compare_servers === false ? 0 : p.compare) + (s.video_test === false ? 0 : p.video);
    const verify = mode === "speed" ? 0 : 4;   // перепроверка потерь: обычно мгновенно, иначе ~5–15 с
    const total = (mode === "ping" ? pingSec + p.route : mode === "speed" ? speedSec + cmp : pingSec + speedSec - 8 + cmp + p.route) + p.extras + verify;
    return total < 90 ? "около " + Math.round(total / 5) * 5 + " с" : "около " + String(Math.round(total / 60 * 2) / 2).replace(".", ",") + " мин";
  }

  // Во время теста карточка строится один раз, дальше меняются только прогресс, строка шага и сами шаги:
  // иначе полоса прыгала бы, а нажатие на «Отмена» могло бы пропасть.
  const STEP = { running: "spin", done: "check", error: "cross", skipped: "minus" };
  function updateRun(box, job) {
    const pc = job.progress || 0, q = s => box.querySelector(s);
    q(".progress > i").style.transform = "translateX(" + (pc * 100 - 100).toFixed(2) + "%)";
    q(".progress").setAttribute("aria-valuenow", String(Math.round(pc * 100)));
    put(q(".run-step"), job.step || "");
    put(q(".run-time"), Math.round(job.elapsed || 0) + " с · " + Math.round(pc * 100) + "%");
    const lis = box.querySelectorAll(".steps li");
    (job.steps || []).forEach((s, i) => {
      const li = lis[i], sig = s.state + "|" + (s.detail || "");
      if (!li || li.dataset.sig === sig) return;
      li.dataset.sig = sig;
      li.className = s.state;
      li.textContent = "";
      const ico = h("span", "ico");
      if (STEP[s.state]) ico.appendChild(icon(STEP[s.state]));
      li.appendChild(ico);
      const t = h("span", null, s.title);
      if (s.detail) t.appendChild(h("small", null, s.detail));
      li.appendChild(t);
    });
    const e = (job.errors || [])[(job.errors || []).length - 1];
    put(q(".run-err"), e ? "Последняя ошибка: " + e.where + ": " + e.message : "");
    if (!phoneSize.matches) q(".steps-box").open = true;   // на широком экране шаги видны всегда
  }
  const put = (e, t) => { if (e.textContent !== t) e.textContent = t; };
  const phoneSize = window.Look.media("(max-width: 760px)");
  function serverLabel() {
    const st = state.settings || {}, srv = st.speed_server || "cloudflare";
    return srv === "cloudflare" ? "Cloudflare" : srv === "ookla:auto" ? "Speedtest, ближайший" : st.speed_server_label || "Speedtest";
  }
  function renderHero(mode) {
    const box = $("hero-" + mode), running = state.job && state.job.state === "running", mine = running && state.job.mode === mode;
    const sig = mine ? state.job.id + "|" + (state.job.steps || []).length : "";
    if (mine && box.dataset.sig === sig && box.querySelector(".run")) { updateRun(box, state.job); return; }
    const focus = document.activeElement && box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    box.dataset.sig = sig;
    box.textContent = "";
    box.appendChild(h("p", "hero-text", MODES[mode].text));
    const opts = h("div", "opts");
    let prof = lsGet("nc.profile." + mode, (state.settings && state.settings.profile) || "standard");
    if (!PROFILES[prof]) prof = "standard";
    const est = h("span", "muted small", estimate(mode, prof));
    if (!mine) {
      const seg = h("div", "seg");
      seg.setAttribute("role", "radiogroup");
      seg.setAttribute("aria-label", "Насколько подробно проверять");
      Object.keys(PROFILES).forEach(k => {
        const b = h("button", null, PROFILES[k].name);
        b.type = "button"; b.dataset.k = k;
        b.setAttribute("role", "radio");
        b.setAttribute("aria-checked", String(k === prof));
        b.disabled = running;
        b.addEventListener("click", () => {
          lsSet("nc.profile." + mode, k);
          prof = k;
          seg.querySelectorAll("button").forEach(x => x.setAttribute("aria-checked", String(x === b)));
          thumb(seg);
          est.textContent = estimate(mode, k);
        });
        seg.appendChild(b);
      });
      opts.appendChild(seg);
      if (mode !== "ping") {
        const chip = h("button", "btn", "Сервер: " + serverLabel());
        chip.type = "button"; chip.dataset.k = "server";
        chip.disabled = running;
        chip.appendChild(icon("down"));
        chip.addEventListener("click", () => NC.openServerPicker(mode));
        opts.appendChild(chip);
      }
      if (mode !== "speed") {
        const cnt = selectedCount(), b = h("button", "btn", cnt ? "Игры: " + cnt.games + ", регионов: " + cnt.regions : "Игры и регионы");
        b.type = "button"; b.dataset.k = "games";
        b.appendChild(icon("right"));
        b.addEventListener("click", () => { showView("settings"); const c = $("setGames"); if (c) c.scrollIntoView({ block: "start" }); });
        opts.appendChild(b);
      }
      box.appendChild(opts);
    }
    const act = h("div", "actions");
    if (mine) {
      const c = h("button", "btn big", "Отмена");
      c.type = "button"; c.dataset.k = "cancel";
      c.addEventListener("click", () => { c.disabled = true; cancelTest().then(ok => { c.disabled = ok; }); });
      act.appendChild(c);
      if (!state.phone) act.appendChild(h("span", "muted small", "или клавиша Esc"));
    } else {
      const b = h("button", "btn primary big", "Начать");
      b.type = "button"; b.dataset.k = "start";
      b.disabled = running;
      b.addEventListener("click", () => { b.disabled = true; startTest(mode, prof).then(ok => { if (!ok) b.disabled = false; }); });
      act.appendChild(b);
      const about = h("span", "act-note");
      about.appendChild(est);
      if (running) about.appendChild(h("span", "muted small", "Сейчас идёт «" + state.job.title + "»"));
      else if (state.lastResult[mode]) about.appendChild(h("span", "muted small", "Последний: " + R.dateText(state.lastResult[mode].started_at)));
      act.appendChild(about);
    }
    box.appendChild(act);
    if (mine) {
      const wrap = h("div", "run"), pr = h("div", "bar progress t-blue");
      pr.setAttribute("role", "progressbar"); pr.setAttribute("aria-label", "Ход теста"); pr.setAttribute("aria-valuemin", "0"); pr.setAttribute("aria-valuemax", "100");
      pr.appendChild(h("i"));
      wrap.appendChild(pr);
      const line = h("div", "run-line");
      line.appendChild(h("span", "run-step"));
      line.appendChild(h("span", "run-time num"));
      wrap.appendChild(line);
      const all = h("details", "steps-box"), ul = h("ul", "steps");
      all.appendChild(h("summary", null, "Все шаги"));
      (state.job.steps || []).forEach(() => ul.appendChild(h("li")));
      all.appendChild(ul);
      wrap.appendChild(all);
      wrap.appendChild(h("div", "run-err tiny"));
      box.appendChild(wrap);
      updateRun(box, state.job);
    }
    if (focus) { const f = box.querySelector('[data-k="' + (focus === "start" && mine ? "cancel" : focus === "cancel" && !mine ? "start" : focus) + '"]'); if (f) f.focus({ preventScroll: true }); }
    if (state.view === mode) box.querySelectorAll(".seg").forEach(thumb);
  }

  /* ---------------------------------------------------------------- запуск, отмена, опрос */
  let starting = null;   // тест запущен, но страница ещё не получила ни одного ответа о нём
  function startTest(mode, profile) {
    const run = begin(mode, profile);
    starting = run;
    run.then(ok => (ok ? poll(true) : null)).then(() => { if (starting === run) starting = null; });
    return run;
  }
  async function begin(mode, profile) {
    try {
      if (NC.flushSettings) await NC.flushSettings();   // настройка, изменённая только что, должна попасть в тест
      await api("POST", "/api/start", { mode: mode, settings: { profile: profile } });
      state.version = 0;
      $("result-" + mode).textContent = "";
      return true;
    } catch (e) {
      toast("Не удалось начать: " + e.message, "error");
      return false;
    }
  }
  async function cancelTest() {
    try {
      if (starting && !(await starting)) return false;   // Esc сразу после «Начать»: запрос на запуск ещё в пути
      await api("POST", "/api/cancel");
      toast("Отменяю…", null, 2000);
      return true;
    } catch (e) { toast("Не удалось отменить: " + e.message, "error"); return false; }
  }

  // Живые графики и десятки целей рисуются тяжелее всего: только видимый раздел, не чаще двух раз в секунду
  // и в паузе между анимациями.
  let liveT = 0, liveAt = 0;
  function liveSoon(mode) {
    if (liveT) return;
    const wait = Math.max(0, 450 - (performance.now() - liveAt));
    liveT = setTimeout(() => NC.calm(() => {
      liveT = 0; liveAt = performance.now();
      if (awake() && state.job && state.job.mode === mode && state.view === mode && state.job.state === "running") R.live($("live-" + mode), state.job);
    }), wait);
  }
  function schedule(ms) {
    clearTimeout(state.polling);
    if (awake() && !state.revoked) state.polling = setTimeout(() => poll(false), ms);
  }
  async function poll(force) {
    try { await pollOnce(force); } catch (e) {   // ошибка отрисовки не должна останавливать опрос навсегда
      reportClientError("опрос: " + e.message, e.stack);
      schedule(2000);
    }
  }
  let asking = 0;
  async function pollOnce(force) {
    const me = ++asking;
    let snap;
    try { snap = await api("GET", "/api/status?v=" + (force ? 0 : state.version)); } catch (e) { if (me === asking) schedule(2000); return; }
    if (me !== asking) return;                 // за это время ушёл более новый вопрос: старый ответ не нужен
    if (snap.app_version && state.info && state.info.version && snap.app_version !== state.info.version && !(state.job && state.job.state === "running")) {
      toast("NetPulse обновился до " + snap.app_version, "ok", 4000);
      setTimeout(() => location.reload(), 800);
      return;
    }
    if (!snap.unchanged) {
      if (snap.state === "idle") { state.job = null; markRun(null); } else {
        const prev = state.job, mode = snap.mode;
        state.job = snap;
        state.version = snap.version;
        if (snap.state === "running") {
          markRun(mode, Math.round((snap.progress || 0) * 100) + "%");
          if (state.view === mode) { renderHero(mode); liveSoon(mode); }
          if (!prev || prev.id !== snap.id) { $("result-" + mode).textContent = ""; if (TESTS.indexOf(state.view) >= 0) renderHero(state.view); }
        } else {
          markRun(null);
          $("live-" + mode).textContent = "";
          if (snap.result && (!prev || prev.state === "running" || !state.lastResult[mode] || state.lastResult[mode].id !== snap.result.id)) {
            showResult(mode, snap.result);
            if (prev && prev.state === "running") finished(snap);
          }
          TESTS.forEach(m => renderHero(m));
        }
      }
    }
    if (snap.history !== undefined && snap.history !== state.histVersion) {
      const first = state.histVersion === null;
      state.histVersion = snap.history;
      if (!first) NC.historyChanged();
    }
    const running = state.job && state.job.state === "running";
    // С телефона спрашиваем реже: ответы идут по тому же Wi-Fi, который сейчас измеряется.
    schedule(running ? (state.phone ? 1000 : 400) : 4000);
  }
  function finished(snap) {
    const a = (snap.result || {}).analysis || {}, cut = a.link && a.link !== "server";     // интернета не было или он пропал
    if (snap.state === "done" && cut) toast(a.headline, "error", 8000);
    else if (snap.state === "done") toast("«" + snap.title + "» завершён за " + Math.round(snap.elapsed) + " с", "ok");
    else if (snap.state === "cancelled") toast((snap.result || {}).slept ? "Mac спал, тест остановлен. Запустите его ещё раз" : "Тест отменён", null, (snap.result || {}).slept ? 8000 : undefined);
    else toast("Тест завершился с ошибкой: подробности в отчёте" + (state.phone ? "" : " и журнале"), "error", 8000);
    if (snap.state === "done" && !cut && window.Clawd) window.Clawd.party(3200);
  }

  /* ---------------------------------------------------------------- отчёт: копировать, сохранить */
  function button(text, ic, fn, cls) {
    const b = h("button", "btn" + (cls ? " " + cls : ""));
    b.type = "button";
    if (ic) b.appendChild(icon(ic));
    b.appendChild(h("span", null, text));
    b.addEventListener("click", () => fn(b));
    return b;
  }
  function exportActions(res) {
    const row = h("div", "btn-row");
    row.appendChild(button("Копировать", "copy", () => copyReport(res)));
    row.appendChild(button("Текст", "doc", () => saveReport(res, "txt")));
    row.appendChild(button("JSON", "doc", () => saveReport(res, "json")));
    if (NC.sharePicture && res.analysis && !R.offline(res)) {
      const pic = button("Картинка", "image", () => NC.sharePicture(res));
      pic.title = "Карточка с результатом для чата, без IP-адресов";
      row.appendChild(pic);
    }
    return row;
  }
  function showResult(mode, res) {
    state.lastResult[mode] = res;
    R.result($("result-" + mode), res, { actions: exportActions(res), history: state.history });
    NC.refreshHistoryQuiet();
  }
  const reportText = (res, fmt) => api("GET", "/api/report/" + encodeURIComponent(res.id) + "." + fmt);
  async function copyReport(res) {
    try { await copyText(await reportText(res, "txt"), "Отчёт скопирован"); } catch (e) { toast("Не удалось скопировать: " + e.message, "error"); }
  }
  /** Копирует текст. Если браузер не дал (так бывает на телефоне), показывает его для копирования вручную. */
  async function copyText(text, done) {
    let ok = false;
    if (native) { native.postMessage({ action: "copy", text: text }); ok = true; } else {
      try { await navigator.clipboard.writeText(text); ok = true; } catch (e) { ok = oldCopy(text); }
    }
    if (ok) { if (done) toast(done, "ok", 2500); return true; }
    sheet("Скопируйте текст", box => {
      const ta = h("textarea");
      ta.value = text; ta.rows = 10; ta.readOnly = true;
      box.appendChild(ta);
      const row = h("div", "btn-row"), b = button("Скопировать", "copy", () => { if (oldCopy(text)) { close(); toast(done || "Скопировано", "ok", 2500); } else { ta.focus(); ta.select(); } }, "primary");
      row.appendChild(b);
      box.appendChild(row);
      const close = () => NC.closeSheet();
    });
    return false;
  }
  function oldCopy(text) {
    const ta = h("textarea");
    ta.value = text; ta.readOnly = true;
    ta.style.cssText = "position:fixed;left:0;top:0;opacity:0;font-size:16px";
    document.body.appendChild(ta);
    ta.select(); ta.setSelectionRange(0, text.length);
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { /* не разрешено */ }
    ta.remove();
    return ok;
  }
  function openURL(url) { if (native) native.postMessage({ action: "openURL", url: url }); else window.open(url, "_blank", "noopener"); }
  /** Сохраняет файл средствами браузера: на телефоне и там, где Mac ничего писать не должен. */
  function saveBlob(name, blob) {
    const a = h("a"), url = URL.createObjectURL(blob);
    a.href = url; a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  async function saveReport(res, fmt) {
    try {
      if (native || state.phone) {
        const content = fmt === "txt" ? await reportText(res, "txt") : JSON.stringify(await reportText(res, "json"), null, 1), name = "NetPulse-" + res.id + "." + fmt;
        if (native) native.postMessage({ action: "save", filename: name, content: content, kind: fmt });   // ответ придёт в NetCheckNative.onSaved
        else saveBlob(name, new Blob([content], { type: fmt === "txt" ? "text/plain;charset=utf-8" : "application/json" }));
        return;
      }
      savedToast((await api("POST", "/api/export", { id: res.id, format: fmt })).path);
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  }
  /** Путь для чтения: домашняя папка показывается как «~», чтобы имя пользователя не попадало на снимки экрана. */
  const place = path => String(path || "").replace(/\/Users\/[^/\s]+(?=\/|$)/g, "~");
  function savedToast(path) {
    const t = h("div", "toast ok"), a = h("button", "btn link", "Показать в Finder");
    t.appendChild(h("span", null, "Сохранено: " + String(path).split("/").pop()));
    a.type = "button";
    a.addEventListener("click", () => {
      if (native) native.postMessage({ action: "reveal", path: path });
      else api("POST", "/api/reveal", { path: path }).catch(err => toast(err.message, "error"));
    });
    t.appendChild(a);
    showToast(t, 9000);
  }

  /* ---------------------------------------------------------------- лист поверх страницы */
  let sheetEl = null, sheetFrom = null;
  function sheet(title, build, onClose) {
    closeSheet();
    sheetFrom = document.activeElement;
    const bg = h("div", "modal-bg"), box = h("div", "modal pop");
    box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", title);
    const head = h("div", "modal-head"), x = h("button", "round");
    x.type = "button"; x.setAttribute("aria-label", "Закрыть");
    x.appendChild(icon("cross"));
    x.addEventListener("click", closeSheet);
    head.appendChild(h("h2", null, title)); head.appendChild(x);
    box.appendChild(head);
    const body = h("div", "modal-body");
    box.appendChild(body);
    bg.appendChild(box);
    bg.addEventListener("pointerdown", e => { if (e.target === bg) closeSheet(); });
    bg.addEventListener("keydown", e => {
      if (e.key === "Escape") { closeSheet(); e.preventDefault(); e.stopPropagation(); }
      if (e.key !== "Tab") return;                     // клавиша Tab не уводит за пределы листа
      const f = [...box.querySelectorAll("button, input, select, textarea, a[href], [tabindex='0']")].filter(q => !q.disabled && q.offsetWidth), a = f[0], z = f[f.length - 1];
      if (e.shiftKey && document.activeElement === a) { z.focus(); e.preventDefault(); } else if (!e.shiftKey && document.activeElement === z) { a.focus(); e.preventDefault(); }
    });
    document.body.appendChild(bg);
    document.body.classList.add("sheet-open");
    sheetEl = { bg: bg, onClose: onClose };
    build(body, box);
    const first = body.querySelector("[autofocus]") || x;
    first.focus({ preventScroll: true });
    return body;
  }
  function closeSheet() {
    if (!sheetEl) return;
    const s = sheetEl;
    sheetEl = null;
    document.body.classList.remove("sheet-open");
    s.bg.classList.add("out");
    setTimeout(() => s.bg.remove(), window.Look.motion() ? 220 : 0);
    if (s.onClose) s.onClose();
    if (sheetFrom && sheetFrom.isConnected) sheetFrom.focus({ preventScroll: true });
  }
  /** Вопрос перед необратимым действием. */
  function ask(title, text, yes, danger) {
    return new Promise(done => {
      let answer = false;
      sheet(title, box => {
        box.appendChild(h("p", null, text));
        const row = h("div", "btn-row end"), no = button("Отмена", null, closeSheet);
        no.setAttribute("autofocus", "");
        row.appendChild(no);
        row.appendChild(button(yes, null, () => { answer = true; closeSheet(); }, danger ? "danger" : "primary"));
        box.appendChild(row);
      }, () => done(answer));
    });
  }

  // Тяжёлую работу откладываем, пока идёт анимация (смена раздела, всплывающее сообщение, летящие Клоды),
  // но не дольше 300 мс; затем выполняем в свободное время браузера.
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

  // Верхняя кромка размывает то, что под неё ушло, — но только когда туда действительно что-то ушло.
  const edge = () => document.documentElement.classList.toggle("scrolled", window.scrollY > 6);
  window.addEventListener("scroll", edge, { passive: true });

  // Вызовы из окна на Mac.
  window.NetCheckNative = {
    onSaved: r => {
      if (r && r.ok) savedToast(r.path);
      else if (r && r.cancelled) { /* окно сохранения закрыли */ } else toast("Не удалось сохранить: " + ((r && r.error) || "ошибка"), "error");
    },
    visible: on => { shown = !!on; visibility(); },
    go: id => showView(typeof id === "number" ? (PAGES[id] || PAGES[0]).id : id),
    saving: on => window.Look.saving(on),
    solid: on => window.Look.solidMac(on),
    fullscreen: on => document.documentElement.classList.toggle("full", !!on),
  };

  Object.assign(NC, { R: R, C: C, h: h, $: $, state: state, api: api, apiRaw: apiRaw, copyText: copyText, openURL: openURL, toast: toast, lsGet: lsGet, lsSet: lsSet,
    native: native, PROFILES: PROFILES, PAGES: PAGES, selectedCount: selectedCount, renderHero: renderHero, showView: showView, thumb: thumb, icon: icon, button: button,
    exportActions: exportActions, place: place, savedToast: savedToast, saveBlob: saveBlob, sideValue: sideValue, subtitle: subtitle, awake: awake, serverLabel: serverLabel, revoked: revoked,
    sheet: sheet, closeSheet: closeSheet, ask: ask, banner: banner, put: put });

  /* ---------------------------------------------------------------- старт */
  async function init() {
    if (!rows.overview) buildNav();
    try {
      state.info = await api("GET", "/api/info");
    } catch (e) {
      if (state.revoked) return;
      if (e.status === 401 || e.status === 403) { banner("Страница открыта без ключа доступа. Запустите NetPulse: программа откроет окно сама."); return; }
      banner("Не удалось связаться с программой: " + e.message);
      setTimeout(init, 3000);
      return;
    }
    banner("");
    state.phone = !!state.info.phone;
    state.settings = state.info.settings;
    document.documentElement.classList.add(state.phone ? "phone" : "mac");
    NC.applyLook();
    const hash = location.hash.slice(1), last = state.phone || !native ? lsGet("nc.view", "") : "";
    if (native && hash) try { history.replaceState(null, "", location.pathname); } catch (e) { /* нет history */ }   // раздел из панели нужен один раз
    showView(page(hash) ? hash : page(last) ? last : state.settings.last_page || "overview");
    NC.refreshHistoryQuiet();
    poll(true);
    try {
      state.catalog = await api("GET", "/api/catalog");
      if (TESTS.indexOf(state.view) >= 0) renderHero(state.view);
      if (state.view === "settings") NC.renderSettings();
    } catch (e) { toast("Не удалось загрузить список серверов: " + e.message, "error"); }
    if (native) native.postMessage({ action: "ready", pages: PAGES.map(p => [p.id, p.title]) });
    else if (!state.phone) window.addEventListener("pagehide", () => {
      // браузер на Mac: программа узнаёт, что вкладку закрыли (если страница перезагружается, она увидит новые запросы)
      try { navigator.sendBeacon("/api/bye?token=" + encodeURIComponent(TOKEN), ""); } catch (e) { /* нет sendBeacon */ }
    });
  }
  // остальные файлы подключаются после этого: стартуем, когда загружены все
  document.addEventListener("DOMContentLoaded", init);
})();
