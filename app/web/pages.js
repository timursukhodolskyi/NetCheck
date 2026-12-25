/* NetPulse — разделы «История» и «Настройки», сохранение настроек. */
(function () {
  "use strict";
  const NC = window.NC;
  const R = NC.R, C = NC.C, h = NC.h, $ = NC.$, state = NC.state, api = NC.api, toast = NC.toast;
  const lsGet = NC.lsGet, lsSet = NC.lsSet, native = NC.native, PROFILES = NC.PROFILES;

  /* ---------------------------------------------------------------- история */
  async function refreshHistoryQuiet() {
    try {
      state.history = (await api("GET", "/api/history")).items || [];
      if (NC.system) NC.system.network();
    } catch (e) { /* скажем, когда откроют историю */ }
  }
  async function loadHistory() {
    try {
      state.history = (await api("GET", "/api/history")).items || [];
    } catch (e) {
      toast("История недоступна: " + e.message, "error");
    }
    renderHistory();
  }
  /** Список на Mac изменился: тест закончился, результат удалили, в том числе с другого устройства. */
  function historyChanged() {
    if (state.view === "history" && NC.awake()) loadHistory(); else refreshHistoryQuiet();
  }
  function filteredHistory() {
    const days = Number($("histPeriod").value);
    const mode = $("histMode").value;
    const since = days ? Date.now() - days * 86400000 : 0;
    return state.history.filter(x => (!mode || x.mode === mode) && (!since || new Date(x.started_at).getTime() >= since));
  }
  function renderHistory() {
    const items = filteredHistory();
    $("histInfo").textContent = items.length ? "Запусков: " + items.length + "." + (state.phone ? " Результаты хранятся на Mac." : " Результаты хранятся в папке " + NC.place(state.info && state.info.data_dir) + "/history")
      : state.history.length ? "За этот период тестов нет." : "Здесь появятся результаты после первого теста.";
    const asc = items.slice().reverse();
    const t = x => new Date(x.started_at).getTime();
    const span = asc.length > 1 ? t(asc[asc.length - 1]) - t(asc[0]) : 0;
    const dfmt = span < 2 * 86400000 ? (x => new Date(x).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }))
      : (x => new Date(x).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }));
    const tfmt = x => new Date(x).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    const row = (name, color, key) => ({ name: name, color: color, points: asc.filter(x => x[key] != null).map(x => [t(x), x[key]]), markers: true });
    C.line($("histSpeed"), {
      series: [row("Скачивание", "var(--s1)", "download"), row("Отдача", "var(--s2)", "upload")],
      height: 190, area: false, xTime: true, xFormat: dfmt, tipX: tfmt, yFormat: v => C.fmtNum(v), tipY: v => R.mbps(v), snap: Infinity,
      emptyText: "Нет тестов скорости за период", ariaLabel: "Скорость по датам, Мбит/с" });
    C.line($("histPing"), {
      series: [row("В покое", "var(--s3)", "idle_ping"), row("Под нагрузкой", "var(--s2)", "loaded_ping"), row("Лучший игровой", "var(--s1)", "game_ping")],
      height: 190, area: false, xTime: true, xFormat: dfmt, tipX: tfmt, yFormat: v => C.fmtNum(v), tipY: v => R.ms(v), snap: Infinity,
      emptyText: "Нет данных о задержке за период", ariaLabel: "Задержка по датам, мс" });
    const byHour = key => {
      const acc = Array.from({ length: 24 }, () => []);
      items.forEach(x => { if (x[key] != null) acc[new Date(x.started_at).getHours()].push(x[key]); });
      return acc.map((a, hr) => ({ label: String(hr), title: hr + ":00–" + hr + ":59",
        value: a.length ? a.reduce((s, v) => s + v, 0) / a.length : null, note: a.length ? "тестов: " + a.length : "" }));
    };
    C.columns($("histHourSpeed"), { bars: byHour("download"), color: "var(--s1)", height: 150, labelEvery: 3,
      tipY: v => R.mbps(v), emptyText: "Нет тестов скорости", ariaLabel: "Средняя скорость по часам" });
    C.columns($("histHourPing"), { bars: byHour("idle_ping"), color: "var(--s4)", height: 150, labelEvery: 3,
      tipY: v => R.ms(v), emptyText: "Нет данных", ariaLabel: "Средний пинг по часам" });
    table(items);
  }
  const MODE = { ping: "Пинг", speed: "Скорость", full: "Общий" };
  const LINK = { network: "нет сети", internet: "нет интернета", lost: "обрыв" };
  function table(items) {
    const box = $("histTable");
    box.textContent = "";
    if (!items.length) { box.appendChild(h("p", "none", "Пока пусто.")); return; }
    const wrap = h("div", "tbl-wrap"), tb = h("table", "t rows hist"), tr = h("tr"), body = h("tbody"), thead = h("thead");
    const HEAD = [["Дата"], ["Тест"], ["Сеть"], ["Провайдер"], ["Скачивание", 1], ["Отдача", 1], ["Пинг", 1], ["Под нагрузкой", 1], ["Оценка"], ["Лучший игровой"], [""]];
    HEAD.forEach(x => tr.appendChild(h("th", x[1] ? "n" : null, x[0])));
    thead.appendChild(tr); tb.appendChild(thead);
    items.forEach(x => {
      const row = h("tr", "clickable");
      const cells = [R.dateText(x.started_at), MODE[x.mode] || x.mode, x.network || "—", x.isp || "—",
        x.download != null ? C.fmtNum(x.download) : "—", x.upload != null ? C.fmtNum(x.upload) : "—", R.ms(x.idle_ping), R.ms(x.loaded_ping)];
      cells.forEach((v, i) => row.appendChild(h("td", (i >= 4 ? "n" : "") + (v === "—" ? " nil" : ""), v)));
      if (LINK[x.link]) row.children[1].append(" ", h("span", "badge bad", LINK[x.link]));
      const g = h("td", x.grade ? null : "nil"); if (x.grade) g.appendChild(R.gradeEl(x.grade, true)); row.appendChild(g);
      row.appendChild(h("td", x.game_best ? null : "nil", x.game_best || "—"));
      row.querySelectorAll("td").forEach((td, i) => { if (i) td.dataset.t = HEAD[i][0]; });
      const del = h("td", "act");
      if (!state.phone) {                              // с телефона историю Mac удалить нельзя
        const db = NC.button("Удалить", null, async () => {
          if (!await NC.ask("Удалить результат?", "Тест от " + R.dateText(x.started_at) + " исчезнет из истории.", "Удалить", true)) return;
          try { await api("DELETE", "/api/history/" + encodeURIComponent(x.id)); await loadHistory(); } catch (e) { toast(e.message, "error"); }
        }, "link danger");
        db.setAttribute("aria-label", "Удалить тест от " + R.dateText(x.started_at));
        db.addEventListener("click", ev => ev.stopPropagation());
        del.appendChild(db);
      }
      row.appendChild(del);
      R.opens(row, () => openHistory(x.id));
      row.setAttribute("aria-label", (MODE[x.mode] || x.mode) + ", " + R.dateText(x.started_at) + ": открыть отчёт");
      body.appendChild(row);
    });
    tb.appendChild(body); wrap.appendChild(tb); box.appendChild(wrap);
  }
  function list() {
    $("history-detail").classList.add("hidden");
    $("history-list").classList.remove("hidden");
    $("history-result").textContent = "";
    if (NC.changed) NC.changed();
  }
  let from = 0;
  async function openHistory(id) {
    try {
      const res = await api("GET", "/api/history/" + encodeURIComponent(id));
      from = window.scrollY;
      $("history-list").classList.add("hidden");
      $("history-detail").classList.remove("hidden");
      R.result($("history-result"), res, { actions: NC.exportActions(res), history: state.history });
      window.scrollTo(0, 0);
      $("histBack").focus({ preventScroll: true });
    } catch (e) { toast("Не удалось открыть: " + e.message, "error"); }
  }
  $("histBack").addEventListener("click", () => { list(); renderHistory(); window.scrollTo(0, from); });
  $("histPeriod").addEventListener("change", renderHistory);
  $("histMode").addEventListener("change", renderHistory);
  $("histCsv").addEventListener("click", async () => {
    const days = Number($("histPeriod").value), mode = $("histMode").value;
    if (!filteredHistory().length) { toast("За этот период нет тестов: сохранять нечего", null); return; }
    try {
      if (state.phone) {
        const text = await api("GET", "/api/history.csv?days=" + days + "&mode=" + encodeURIComponent(mode));
        NC.saveBlob("NetPulse-история.csv", new Blob([text], { type: "text/csv;charset=utf-8" }));
        return;
      }
      NC.savedToast((await api("POST", "/api/export/file", { kind: "history_csv", days: days || null, mode: mode || null })).path);
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  });
  $("histClear").addEventListener("click", async () => {
    if (!await NC.ask("Очистить историю?", "Все сохранённые результаты тестов будут удалены. Вернуть их нельзя.", "Удалить всё", true)) return;
    try { const r = await api("POST", "/api/history/clear"); toast("Удалено результатов: " + r.deleted, "ok"); await loadHistory(); } catch (e) { toast(e.message, "error"); }
  });
  NC.page("history", { show: () => { list(); loadHistory(); } });

  /* ---------------------------------------------------------------- сохранение настроек */
  // Изменения копятся и уходят одним запросом: иначе второе изменение за 250 мс затирало бы первое.
  let saveTimer = null, pending = null, loud = false, saving = Promise.resolve();
  function saveSettings(patch, quiet) {
    Object.assign(state.settings, patch);
    pending = Object.assign(pending || {}, patch);
    loud = loud || !quiet;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flushSettings, 250);
  }
  function flushSettings() {
    clearTimeout(saveTimer);
    if (!pending) return saving;
    const patch = pending, say = loud;
    pending = null; loud = false;
    saving = saving.then(async () => {
      try {
        const s = await api("POST", "/api/settings", patch);
        state.settings = Object.assign(s, pending || {}, own());   // то, что успели поменять за время запроса, не теряем
        if (native && Object.keys(patch).some(k => /^(mb_|sys_interval|keep_in_menubar|monitor_)/.test(k))) native.postMessage({ action: "menubar" });
        syncNumbers(patch);
        if (say) toast("Настройки сохранены", "ok", 1500);
      } catch (e) { toast("Не удалось сохранить настройки: " + e.message, "error"); }
    });
    return saving;
  }
  const NUMS = { ping_count: "setPingCount", speed_duration: "setDuration", streams: "setStreams", load_targets: "setLoadTargets" };
  function syncNumbers(patch) {   // программа могла ограничить число допустимыми пределами: показываем, что сохранилось
    Object.keys(NUMS).forEach(k => {
      const el = $(NUMS[k]);
      // поле, в котором человек уже набирает другое число, не трогаем
      if (k in patch && (document.activeElement !== el || Number(el.value) === Number(patch[k]))) el.value = state.settings[k] == null ? "" : state.settings[k];
    });
  }

  /* Вид у каждого телефона свой: он хранится в самом телефоне и не меняет окно на Mac. */
  const LOOKS = ["theme", "transparency", "animated", "clawds", "last_page", "chart_range"];
  function own() {
    const o = {};
    if (!state.phone) return o;
    try { const v = JSON.parse(lsGet("np.phone", "{}")); LOOKS.forEach(k => { if (v && k in v) o[k] = v[k]; }); } catch (e) { /* испорченная запись */ }
    return o;
  }
  function saveLook(patch) {
    Object.assign(state.settings, patch);
    if (state.phone) lsSet("np.phone", JSON.stringify(Object.assign(own(), patch)));
    else saveSettings(patch, true);
    if ("theme" in patch || "transparency" in patch || "animated" in patch) window.Look.set(patch);
  }
  /** Запомнить, где остановились: раздел, период графика. */
  NC.remember = (key, value) => {
    if (!state.settings || state.settings[key] === value) return;
    if (key === "last_page" && !native) lsSet("nc.view", value);
    saveLook({ [key]: value });
  };
  function applyLook() {
    const s = Object.assign(state.settings, own());
    window.Look.set({ theme: s.theme || "auto", transparency: typeof s.transparency === "number" ? s.transparency : 0.75, animated: s.animated !== false });
    if (NC.system) NC.system.setRange(s.chart_range);
    document.body.classList.toggle("no-clawds", s.clawds === false);
  }

  /* ---------------------------------------------------------------- прозрачность: ползунок в шапке и в настройках */
  const pairs = [["glassRange", "glassVal"], ["glassRange2", "glassVal2"]];
  function showGlass() {
    const v = Math.round(100 * (state.settings && typeof state.settings.transparency === "number" ? state.settings.transparency : 0.75)), solid = window.Look.solid();
    pairs.forEach(([r, t]) => { const e = $(r); e.value = String(v); e.style.setProperty("--p", v + "%"); e.disabled = solid; $(t).textContent = v + "%"; });
    document.querySelectorAll("[data-solid]").forEach(e => e.classList.toggle("hidden", !solid));
    $("stillNote").classList.toggle("hidden", !window.Look.still());
  }
  let glassRaf = 0;
  pairs.forEach(([r]) => $(r).addEventListener("input", e => {
    const v = Math.max(0, Math.min(100, Number(e.target.value))) / 100;
    if (!state.settings) return;
    state.settings.transparency = v;
    showGlass();
    if (!glassRaf) glassRaf = requestAnimationFrame(() => { glassRaf = 0; saveLook({ transparency: state.settings.transparency }); });
  }));
  const pop = $("glassPop"), opener = $("glassOpen");
  function popOver(on) { pop.hidden = !on; opener.setAttribute("aria-expanded", String(on)); if (on) { showGlass(); $("glassRange2").focus({ preventScroll: true }); } }
  opener.addEventListener("click", () => popOver(pop.hidden));
  document.addEventListener("pointerdown", e => { if (!pop.hidden && !pop.contains(e.target) && !opener.contains(e.target)) popOver(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !pop.hidden) { popOver(false); opener.focus(); e.preventDefault(); } }, true);
  window.Look.onChange(showGlass);

  /* ---------------------------------------------------------------- настройки */
  function segInit(id, value, onPick) {
    const bs = $(id).querySelectorAll("button");
    bs.forEach(b => {
      b.setAttribute("aria-checked", String(b.dataset.v === value));
      b.onclick = () => {
        bs.forEach(x => x.setAttribute("aria-checked", String(x === b)));
        NC.thumb($(id));
        onPick(b.dataset.v);
      };
    });
    NC.thumb($(id));
  }
  function numInit(id, key) {
    const el = $(id);
    if (document.activeElement !== el) el.value = state.settings[key] == null ? "" : state.settings[key];
    el.onchange = () => {
      const v = el.value === "" ? null : Number(el.value);
      if (v !== null && !isFinite(v)) return;
      const p = {}; p[key] = v; saveSettings(p);
    };
  }
  function flag(id, key, look) {
    const e = $(id);
    e.checked = state.settings[key] !== false && state.settings[key] !== undefined;
    e.onchange = () => { const p = {}; p[key] = e.checked; if (look) saveLook(p); else saveSettings(p, true); if (key === "clawds") { document.body.classList.toggle("no-clawds", !e.checked); if (NC.layoutToys) NC.layoutToys(); } };
    return e;
  }
  function profileHint(p) {
    const x = PROFILES[p] || PROFILES.standard;
    $("profileHint").textContent = x.ping + " пакетов на цель, по " + x.dur + " с на скачивание и отдачу" +
      (p === "quick" ? ", без дополнительных проверок" : p === "standard" ? ", плюс IPv6 и сравнение DNS" : ", плюс IPv6, DNS, MTU пути, маршрут и отдельные замеры Apple");
  }
  function renderSettings() {
    const s = state.settings;
    if (!s) return;
    segInit("setTheme", s.theme || "auto", v => saveLook({ theme: v }));
    showGlass();
    flag("setAnimated", "animated", true);
    flag("setClawds", "clawds", true);
    segInit("setProfile", s.profile, v => { saveSettings({ profile: v }); profileHint(v); ["ping", "speed", "full"].forEach(m => lsSet("nc.profile." + m, v)); });
    profileHint(s.profile);
    numInit("setPingCount", "ping_count");
    numInit("setDuration", "speed_duration");
    numInit("setStreams", "streams");
    numInit("setLoadTargets", "load_targets");
    const nq = flag("setNQ", "use_network_quality");
    nq.disabled = !(state.info && state.info.network_quality);
    nq.closest(".row").classList.toggle("off", nq.disabled);
    flag("setCompare", "compare_servers");
    flag("setVideo", "video_test");
    $("selFavOnly").checked = !!s.only_favorites;
    $("selFavOnly").onchange = () => { saveSettings({ only_favorites: $("selFavOnly").checked }, true); updateSelCount(); };
    if (!state.phone) macSettings(s);
    renderTree();
    renderAbout();
    if (NC.renderPhone) NC.renderPhone();
  }
  /** То, что есть только на самом Mac: работа программы и строка меню. */
  function macSettings(s) {
    const every = $("setInterval");
    every.value = String(s.sys_interval || 2);
    every.onchange = () => { saveSettings({ sys_interval: Number(every.value) }, true); flushSettings().then(() => { if (NC.system) NC.system.restart(); }); };
    flag("setBackground", "sys_background");
    const bar = flag("setMenubar", "keep_in_menubar"), subs = document.querySelectorAll("[data-mb]");
    const lock = () => subs.forEach(e => { e.disabled = !bar.checked; e.closest(".row").classList.toggle("off", !bar.checked); });
    subs.forEach(e => { e.checked = !!s[e.dataset.mb]; e.onchange = () => saveSettings({ [e.dataset.mb]: e.checked }, true); });
    const save = bar.onchange;
    bar.onchange = () => { save(); lock(); };
    lock();
    const hint = ((state.info && state.info.imported) || {}).pulse_menubar || [], left = hint.filter(k => !s[k]);
    const NAMES = { mb_cpu: "процессор", mb_gpu: "видеокарта", mb_memory: "память", mb_temp: "температура чипа", mb_power: "расход энергии", mb_network: "скорость сети" };
    $("pulseMenubar").classList.toggle("hidden", !left.length);
    $("pulseMenubarText").textContent = "В «Пульсе» в строке меню были: " + left.map(k => NAMES[k] || k).join(", ");
    $("pulseMenubarOn").onclick = () => { const p = {}; left.forEach(k => { p[k] = true; }); saveSettings(p, true); macSettings(state.settings); };
    loginItem();
  }
  const LOGIN_FAIL = "Не получилось изменить автозапуск. Перенесите NetPulse в папку «Программы» и попробуйте снова.";
  async function loginItem() {
    const e = $("setLogin"), row = e.closest(".row");
    const show = r => {
      e.checked = !!r.enabled; e.disabled = !r.available;
      row.classList.toggle("off", !r.available);
      $("loginNote").textContent = r.available ? "Без окна: программа ждёт в строке меню" : r.reason || "";
    };
    try { show(await api("GET", "/api/autostart")); } catch (err) { e.disabled = true; return; }
    e.onchange = async () => {
      const want = e.checked;
      e.disabled = true;
      try { const r = await api("POST", "/api/autostart", { enabled: want }); show(r); if (r.enabled !== want) toast(LOGIN_FAIL, "error", 8000); } catch (err) { e.checked = !want; e.disabled = false; toast(LOGIN_FAIL, "error", 8000); }
    };
  }

  /* ---------------------------------------------------------------- игры и регионы */
  function currentSelection() {
    const s = state.settings;
    return new Set(Array.isArray(s.selection) ? s.selection : state.catalog.default_selection);
  }
  function updateSelCount() {
    const c = NC.selectedCount();
    $("selCount").textContent = c ? "Игр: " + c.games + ", регионов: " + c.regions : "";
  }
  function openGames() {
    try { return new Set(JSON.parse(lsGet("nc.treeOpen", "[]") || "[]")); } catch (e) { return new Set(); }
  }
  function star(on) { const s = NC.icon("star"); s.classList.toggle("fill", on); return s; }
  function renderTree() {
    const box = $("selTree");
    box.textContent = "";
    const cat = state.catalog;
    if (!cat) { box.appendChild(h("p", "none", "Список серверов загружается…")); return; }
    const sel = currentSelection(), favs = new Set(state.settings.favorites || []), q = ($("selSearch").value || "").trim().toLowerCase(), groups = {}, open = openGames();
    let found = 0;
    (cat.groups || []).forEach(g => { groups[g.id] = g.name; });
    [["game", "Игры"], ["cloud", "Облака (ориентир)"]].forEach(([catId, catName]) => {
      const games = cat.games.filter(g => g.category === catId);
      const part = h("div");
      games.forEach(g => {
        const regs = g.regions.filter(r => !q || g.name.toLowerCase().indexOf(q) >= 0 || r.name.toLowerCase().indexOf(q) >= 0);
        if (!regs.length) return;
        found++;
        part.appendChild(gameBlock(g, regs, sel, favs, groups, open.has(g.id) || !!q));
      });
      if (part.firstChild) { box.appendChild(h("h3", null, catName)); box.appendChild(part); }
    });
    if (!found) box.appendChild(h("p", "none", "Ничего не нашлось"));
    updateSelCount();
  }
  function gameBlock(g, regs, sel, favs, groups, opened) {
    const det = h("details", "tree-game");
    det.open = opened;
    det.addEventListener("toggle", () => {
      if ($("selSearch").value.trim()) return;           // поиск раскрывает сам: это не выбор человека
      const o = openGames();
      if (det.open) o.add(g.id); else o.delete(g.id);
      lsSet("nc.treeOpen", JSON.stringify(Array.from(o)));
    });
    const sum = h("summary"), cb = h("input"), cnt = h("span", "cnt num");
    const mark = s => {
      const n = g.regions.filter(r => s.has(r.key)).length;
      cb.checked = n === g.regions.length; cb.indeterminate = n > 0 && n < g.regions.length;
      cnt.textContent = n + " из " + g.regions.length;
    };
    cb.type = "checkbox";
    cb.setAttribute("aria-label", "Все регионы " + g.name);
    // Флажок стоит внутри раскрывающейся строки: нажатие рядом с ним отмечает игру, а не раскрывает её
    const hit = h("span", "hit");
    hit.appendChild(cb);
    hit.addEventListener("click", ev => { ev.stopPropagation(); if (ev.target !== cb) { ev.preventDefault(); cb.click(); } });
    cb.addEventListener("change", () => {
      const s2 = currentSelection();
      g.regions.forEach(r => { if (cb.checked) s2.add(r.key); else s2.delete(r.key); });
      saveSettings({ selection: Array.from(s2) }, true);
      mark(s2);
      det.querySelectorAll(".tree-region input").forEach(i => { i.checked = s2.has(i.dataset.key); });
      updateSelCount();
    });
    sum.appendChild(hit);
    sum.appendChild(h("b", null, g.name));
    if (g.publisher) sum.appendChild(h("span", "muted small pub", g.publisher));
    if (g.proxy_only) { const b = R.kindBadge("proxy"); b.textContent = "только ориентиры"; sum.appendChild(b); sum.className = "two"; }
    sum.appendChild(cnt);
    det.appendChild(sum);
    mark(sel);
    const body = h("div", "tree-body");
    if (g.note) body.appendChild(h("p", "game-note", g.note));
    if (g.dynamic_source) body.appendChild(h("p", "game-note", "Список регионов: " + g.dynamic_source));
    let lastGroup = null;
    regs.forEach(r => {
      if (r.group !== lastGroup) { body.appendChild(h("div", "tree-group", groups[r.group] || r.group)); lastGroup = r.group; }
      const row = h("div", "tree-region"), lab = h("label", "check"), c2 = h("input");
      c2.type = "checkbox"; c2.dataset.key = r.key;
      c2.checked = sel.has(r.key);
      c2.addEventListener("change", () => {
        const s2 = currentSelection();
        if (c2.checked) s2.add(r.key); else s2.delete(r.key);
        saveSettings({ selection: Array.from(s2) }, true);
        mark(s2);
        updateSelCount();
      });
      lab.appendChild(c2);
      lab.appendChild(h("span", null, r.name));
      row.appendChild(lab);
      const info = h("span", "about-r");
      if (r.distance_km != null) info.appendChild(h("span", "muted tiny num", r.distance_km.toLocaleString("ru-RU") + " км"));
      const kinds = r.kinds || [], main = ["game", "relay", "proxy", "cloud", "login"].find(k => kinds.indexOf(k) >= 0);
      if (main && main !== "game") info.appendChild(R.kindBadge(main));
      const v = h("span", "ok-ic " + (r.verified ? "good-t" : "warn-t"));
      v.appendChild(NC.icon(r.verified ? "check" : "warn"));
      v.title = r.verified ? "Адрес проверен перед выпуском (DNS и ping/TCP)" : "При проверке не ответил или не проверялся";
      v.setAttribute("role", "img"); v.setAttribute("aria-label", v.title);
      info.appendChild(v);
      row.appendChild(info);
      const st = h("button", "star");
      st.type = "button";
      st.setAttribute("aria-label", "Любимый регион: " + g.name + ", " + r.name);
      const paint = on => { st.textContent = ""; st.appendChild(star(on)); st.classList.toggle("on", on); st.setAttribute("aria-pressed", String(on)); };
      paint(favs.has(r.key));
      st.addEventListener("click", () => {
        const f = new Set(state.settings.favorites || []), on = !f.has(r.key);
        if (on) f.add(r.key); else f.delete(r.key);
        saveSettings({ favorites: Array.from(f) }, true);
        paint(on);
        updateSelCount();
      });
      row.appendChild(st);
      body.appendChild(row);
    });
    det.appendChild(body);
    return det;
  }
  $("selSearch").addEventListener("input", () => renderTree());
  $("selAll").addEventListener("click", () => {
    if (!state.catalog) return;
    const all = [];
    state.catalog.games.forEach(g => g.regions.forEach(r => { if (r.group !== "cn") all.push(r.key); }));
    saveSettings({ selection: all }, true); renderTree();
  });
  $("selDefault").addEventListener("click", () => { saveSettings({ selection: null }, true); renderTree(); });
  $("selNone").addEventListener("click", () => { saveSettings({ selection: [] }, true); renderTree(); });

  /* ---------------------------------------------------------------- журнал, о программе */
  const LEVEL = { WARNING: "предупреждение", ERROR: "ошибка", CRITICAL: "сбой" };
  async function loadLog() {
    if (state.phone) return;
    try {
      const r = await api("GET", "/api/log"), list = $("logList");
      $("logInfo").textContent = "Последние предупреждения и ошибки. Полный журнал: " + NC.place(r.log_dir) + "/netpulse.log";
      list.textContent = "";
      if (!r.items.length) { list.appendChild(h("p", "none", "Ошибок и предупреждений нет.")); return; }
      r.items.slice().reverse().forEach(e => list.appendChild(h("div", "lv-" + e.level, new Date(e.time * 1000).toLocaleTimeString("ru-RU") + "  " + (LEVEL[e.level] || e.level) + ", " + e.where + ": " + NC.place(e.message))));
    } catch (e) { $("logList").textContent = "Журнал недоступен: " + e.message; }
  }
  $("logRefresh").addEventListener("click", loadLog);
  $("logReveal").addEventListener("click", () => {
    const p = state.info && state.info.log_dir + "/netpulse.log";
    if (!p) return;
    if (native) native.postMessage({ action: "reveal", path: p });
    else api("POST", "/api/reveal", { path: p }).catch(e => toast(e.message, "error"));
  });
  function renderAbout() {
    const i = state.info || {}, a = $("about"), im = i.imported;
    a.textContent = "";
    a.appendChild(h("p", "about-t", "NetPulse " + (i.version || "")));
    a.appendChild(h("p", "muted small", "Показатели Mac и проверка сети для игр в одном окне: объединяет «Пульс» и NetCheck."));
    const f = NC.system ? new NC.system.Facts() : null;
    if (f) {
      f.set(state.phone ? [["Список серверов обновлён", (state.catalog && state.catalog.updated) || "—"], ["Где идут замеры", "На Mac"]]
        : [["Список серверов обновлён", (state.catalog && state.catalog.updated) || "—"], ["Python", i.python || "—"], ["Датчики Mac", i.sensors ? "Подключены" : "Недоступны"],
          ["Замер Apple networkQuality", i.network_quality ? "Доступен" : "Недоступен"], ["Данные и история", NC.place(i.data_dir) || "—"], ["Отчёты сохраняются в", NC.place(i.export_dir) || "—"]]);
      a.appendChild(f.el);
    }
    if (im && !state.phone) {
      const got = [im.results ? "результатов тестов: " + im.results : "", im.days ? "дней монитора: " + im.days : "", im.settings ? "настройки" : "", im.pulse ? "вид из «Пульса»" : ""].filter(Boolean);
      if (got.length) a.appendChild(h("p", "note", "Перенесено из прежних программ: " + got.join(", ") + ". Сами они и их данные не тронуты."));
    }
    if (!state.phone) a.appendChild(h("p", "note", "Показатели Mac читает отдельная маленькая программа. Она ничего не меняет в работе Mac и при запуске запирает себя: не может выходить в интернет, писать файлы и запускать другие программы."));
    if (state.catalog && (state.catalog.warnings || []).length) a.appendChild(h("p", "note warn-t", "Замечания к списку серверов: " + state.catalog.warnings.join("; ")));
  }
  NC.page("settings", { show: () => { renderSettings(); loadLog(); if (NC.renderUpdate) NC.renderUpdate(); }, hide: () => { flushSettings(); if (NC.closePhone) NC.closePhone(); } });

  Object.assign(NC, { loadHistory: loadHistory, historyChanged: historyChanged, renderSettings: renderSettings, loadLog: loadLog, saveSettings: saveSettings, flushSettings: flushSettings,
    refreshHistoryQuiet: refreshHistoryQuiet, applyLook: applyLook });
})();
