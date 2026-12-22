/* NetCheck — страницы «История» и «Настройки» (используют общий интерфейс window.NC из app.js). */
(function () {
  "use strict";
  const NC = window.NC;
  const R = NC.R, C = NC.C, h = NC.h, $ = NC.$, state = NC.state, api = NC.api, toast = NC.toast;
  const lsGet = NC.lsGet, lsSet = NC.lsSet, native = NC.native, PROFILES = NC.PROFILES;
  const selectedCount = NC.selectedCount, exportActions = NC.exportActions;

  /* ---------------------------------------------------------------- история */
  async function refreshHistoryQuiet() {
    try { state.history = (await api("GET", "/api/history")).items || []; } catch (e) { /* покажем при открытии */ }
  }
  async function loadHistory() {
    $("history-detail").classList.add("hidden");
    $("history-list").classList.remove("hidden");
    try {
      state.history = (await api("GET", "/api/history")).items || [];
    } catch (e) {
      toast("История недоступна: " + e.message, "error");
    }
    renderHistory();
  }
  function filteredHistory() {
    const days = Number($("histPeriod").value);
    const mode = $("histMode").value;
    const since = days ? Date.now() - days * 86400000 : 0;
    return state.history.filter(x => (!mode || x.mode === mode) && (!since || new Date(x.started_at).getTime() >= since));
  }
  function renderHistory() {
    const items = filteredHistory();
    $("histInfo").textContent = items.length ? "Запусков: " + items.length + ". Результаты хранятся в " + ((state.info && state.info.data_dir) || "") + "/history"
      : "Пока нет сохранённых тестов за этот период.";
    const asc = items.slice().reverse();
    const t = x => new Date(x.started_at).getTime();
    const span = asc.length > 1 ? t(asc[asc.length - 1]) - t(asc[0]) : 0;
    const dfmt = span < 2 * 86400000 ? (x => new Date(x).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }))
      : (x => new Date(x).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }));
    const tfmt = x => new Date(x).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    C.line($("histSpeed"), {
      series: [{ name: "Скачивание", color: "var(--s1)", points: asc.filter(x => x.download != null).map(x => [t(x), x.download]), markers: true },
               { name: "Загрузка", color: "var(--s2)", points: asc.filter(x => x.upload != null).map(x => [t(x), x.upload]), markers: true }],
      height: 180, area: false, xTime: true, xFormat: dfmt, tipX: tfmt, yFormat: v => C.fmtNum(v), tipY: v => R.mbps(v), snap: Infinity,
      emptyText: "Нет тестов скорости за период", ariaLabel: "Скорость по датам, Мбит/с" });
    C.line($("histPing"), {
      series: [{ name: "В покое", color: "var(--s3)", points: asc.filter(x => x.idle_ping != null).map(x => [t(x), x.idle_ping]), markers: true },
               { name: "Под нагрузкой", color: "var(--s2)", points: asc.filter(x => x.loaded_ping != null).map(x => [t(x), x.loaded_ping]), markers: true },
               { name: "Лучший игровой", color: "var(--s1)", points: asc.filter(x => x.game_ping != null).map(x => [t(x), x.game_ping]), markers: true }],
      height: 180, area: false, xTime: true, xFormat: dfmt, tipX: tfmt, yFormat: v => C.fmtNum(v), tipY: v => R.ms(v), snap: Infinity,
      emptyText: "Нет данных о задержке за период", ariaLabel: "Задержка по датам, мс" });
    const byHour = key => {
      const acc = Array.from({ length: 24 }, () => []);
      items.forEach(x => { if (x[key] != null) acc[new Date(x.started_at).getHours()].push(x[key]); });
      return acc.map((a, hr) => ({ label: String(hr), title: hr + ":00–" + hr + ":59",
        value: a.length ? a.reduce((s, v) => s + v, 0) / a.length : null, note: a.length ? "тестов: " + a.length : "" }));
    };
    C.columns($("histHourSpeed"), { bars: byHour("download"), color: "var(--s1)", height: 150, labelEvery: 3,
      tipY: v => R.mbps(v), emptyText: "Нет тестов скорости", ariaLabel: "Средняя скорость по часам" });
    C.columns($("histHourPing"), { bars: byHour("idle_ping"), color: "var(--s3)", height: 150, labelEvery: 3,
      tipY: v => R.ms(v), emptyText: "Нет данных", ariaLabel: "Средний пинг по часам" });
    const box = $("histTable");
    box.textContent = "";
    if (!items.length) { box.appendChild(h("div", "empty", "Здесь появятся результаты после первого теста.")); return; }
    const wrap = h("div", "tbl-wrap");
    const tb = h("table", "t");
    const tr = h("tr");
    [["Дата"], ["Тест"], ["Сеть"], ["Провайдер"], ["↓ Мбит/с", 1], ["↑ Мбит/с", 1], ["Пинг", 1], ["Под нагрузкой", 1], ["BB"], ["Лучший игровой"], [""]]
      .forEach(x => tr.appendChild(h("th", x[1] ? "n" : null, x[0])));
    const thead = h("thead"); thead.appendChild(tr); tb.appendChild(thead);
    const body = h("tbody");
    items.forEach(x => {
      const row = h("tr", "clickable");
      const cells = [R.dateText(x.started_at), { ping: "пинг", speed: "скорость", full: "общий" }[x.mode] || x.mode, x.network || "—", x.isp || "—",
        x.download != null ? C.fmtNum(x.download) : "—", x.upload != null ? C.fmtNum(x.upload) : "—", R.ms(x.idle_ping), R.ms(x.loaded_ping)];
      cells.forEach((v, i) => row.appendChild(h("td", i >= 4 ? "n" : null, v)));
      const g = h("td"); if (x.grade) g.appendChild(R.gradeEl(x.grade, true)); row.appendChild(g);
      row.appendChild(h("td", "small", x.game_best || "—"));
      const del = h("td");
      const db = h("button", "btn link", "Удалить");
      db.type = "button";
      db.addEventListener("click", async ev => {
        ev.stopPropagation();
        if (!confirm("Удалить результат от " + R.dateText(x.started_at) + "?")) return;
        try { await api("DELETE", "/api/history/" + encodeURIComponent(x.id)); await loadHistory(); }
        catch (e) { toast(e.message, "error"); }
      });
      del.appendChild(db);
      row.appendChild(del);
      row.addEventListener("click", () => openHistory(x.id));
      body.appendChild(row);
    });
    tb.appendChild(body); wrap.appendChild(tb); box.appendChild(wrap);
  }
  async function openHistory(id) {
    try {
      const res = await api("GET", "/api/history/" + encodeURIComponent(id));
      $("history-list").classList.add("hidden");
      $("history-detail").classList.remove("hidden");
      R.result($("history-result"), res, { actions: exportActions(res), history: state.history });
      window.scrollTo(0, 0);
    } catch (e) { toast("Не удалось открыть: " + e.message, "error"); }
  }
  $("histBack").addEventListener("click", () => { $("history-detail").classList.add("hidden"); $("history-list").classList.remove("hidden"); });
  $("histPeriod").addEventListener("change", renderHistory);
  $("histMode").addEventListener("change", renderHistory);
  $("histCsv").addEventListener("click", async () => {
    const days = Number($("histPeriod").value);
    const mode = $("histMode").value;
    if (!filteredHistory().length) { toast("За этот период нет тестов — нечего выгружать", null); return; }
    try {
      const r = await api("POST", "/api/export/file", { kind: "history_csv", days: days || null, mode: mode || null });
      NC.savedToast(r.path);
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  });
  $("histClear").addEventListener("click", async () => {
    if (!confirm("Удалить всю историю тестов? Это нельзя отменить.")) return;
    try { const r = await api("POST", "/api/history/clear"); toast("Удалено результатов: " + r.deleted, "ok"); await loadHistory(); }
    catch (e) { toast(e.message, "error"); }
  });

  /* ---------------------------------------------------------------- настройки */
  // изменения копятся и уходят одним запросом: раньше второе изменение за 250 мс затирало первое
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
        state.settings = Object.assign(s, pending || {});   // то, что успели поменять за время запроса, не теряем
        syncNumbers(patch);
        if (say) toast("Настройки сохранены", "ok", 1500);
      } catch (e) { toast("Не удалось сохранить настройки: " + e.message, "error"); }
    });
    return saving;
  }
  const NUMS = { ping_count: "setPingCount", speed_duration: "setDuration", streams: "setStreams", load_targets: "setLoadTargets" };
  function syncNumbers(patch) {   // сервер мог ограничить число допустимыми пределами — показываем, что сохранилось
    Object.keys(NUMS).forEach(k => {
      const el = $(NUMS[k]);
      if (k in patch && document.activeElement !== el) el.value = state.settings[k] == null ? "" : state.settings[k];
    });
  }
  function applyTheme() {
    const t = (state.settings && state.settings.theme) || "auto";
    if (t === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
  }
  function segInit(id, value, onPick) {
    document.querySelectorAll("#" + id + " button").forEach(b => {
      b.setAttribute("aria-selected", String(b.dataset.v === value));
      b.onclick = () => {
        document.querySelectorAll("#" + id + " button").forEach(x => x.setAttribute("aria-selected", String(x === b)));
        NC.thumb($(id));
        onPick(b.dataset.v);
      };
    });
    NC.thumb($(id));
  }
  function numInit(id, key) {
    const el = $(id);
    el.value = state.settings[key] == null ? "" : state.settings[key];
    el.onchange = () => {
      const v = el.value === "" ? null : Number(el.value);
      const p = {}; p[key] = v; saveSettings(p);
    };
  }
  function profileHint(p) {
    const x = PROFILES[p] || PROFILES.standard;
    $("profileHint").textContent = x.name + ": " + x.ping + " пакетов на цель, " + x.dur + " с скачивания и загрузки" +
      (p === "quick" ? ", без дополнительных проверок." : p === "standard" ? ", плюс IPv6 и сравнение DNS." :
        ", плюс IPv6, DNS, MTU пути, traceroute и последовательный режим networkQuality.");
  }
  function renderSettings() {
    const s = state.settings;
    if (!s) return;
    segInit("setProfile", s.profile, v => { saveSettings({ profile: v }); profileHint(v); ["ping", "speed", "full"].forEach(m => lsSet("nc.profile." + m, v)); });
    profileHint(s.profile);
    numInit("setPingCount", "ping_count");
    numInit("setDuration", "speed_duration");
    numInit("setStreams", "streams");
    numInit("setLoadTargets", "load_targets");
    const nq = $("setNQ");
    nq.checked = s.use_network_quality !== false;
    nq.disabled = !(state.info && state.info.network_quality);
    nq.onchange = () => saveSettings({ use_network_quality: nq.checked });
    if (nq.disabled) nq.parentElement.title = "networkQuality есть только в macOS 12 и новее";
    const cmp = $("setCompare");
    cmp.checked = s.compare_servers !== false;
    cmp.onchange = () => saveSettings({ compare_servers: cmp.checked });
    const vid = $("setVideo");
    vid.checked = s.video_test !== false;
    vid.onchange = () => saveSettings({ video_test: vid.checked });
    segInit("setTheme", s.theme || "auto", v => { saveSettings({ theme: v }); applyTheme(); });
    $("selFavOnly").checked = !!s.only_favorites;
    $("selFavOnly").onchange = () => { saveSettings({ only_favorites: $("selFavOnly").checked }); updateSelCount(); };
    renderTree();
    renderAbout();
  }
  function currentSelection() {
    const s = state.settings;
    return new Set(Array.isArray(s.selection) ? s.selection : state.catalog.default_selection);
  }
  function updateSelCount() {
    const c = selectedCount();
    $("selCount").textContent = c ? "выбрано " + c.regions + " регионов в " + c.games + " играх" : "";
  }
  function openGames() {
    try { return new Set(JSON.parse(lsGet("nc.treeOpen", "[]") || "[]")); } catch (e) { return new Set(); }
  }
  function renderTree() {
    const box = $("selTree");
    box.textContent = "";
    const cat = state.catalog;
    if (!cat) { box.appendChild(h("div", "muted", "Список серверов загружается…")); return; }
    const sel = currentSelection();
    const favs = new Set(state.settings.favorites || []);
    const q = ($("selSearch").value || "").trim().toLowerCase();
    const groups = {};
    (cat.groups || []).forEach(g => { groups[g.id] = g.name; });
    const open = openGames();
    const sections = [["game", "Игры"], ["cloud", "Облака (ориентир)"]];
    sections.forEach(([catId, catName]) => {
      const games = cat.games.filter(g => g.category === catId);
      if (!games.length) return;
      box.appendChild(h("h3", null, catName));
      games.forEach(g => {
        const regs = g.regions.filter(r => !q || g.name.toLowerCase().indexOf(q) >= 0 || r.name.toLowerCase().indexOf(q) >= 0);
        if (!regs.length) return;
        const det = h("details", "tree-game");
        if (open.has(g.id) || q) det.open = true;
        det.addEventListener("toggle", () => {
          const o = openGames();
          if (det.open) o.add(g.id); else o.delete(g.id);
          lsSet("nc.treeOpen", JSON.stringify(Array.from(o)));
        });
        const sum = h("summary");
        const cb = h("input");
        cb.type = "checkbox";
        const n = g.regions.filter(r => sel.has(r.key)).length;
        cb.checked = n === g.regions.length;
        cb.indeterminate = n > 0 && n < g.regions.length;
        cb.setAttribute("aria-label", "Все регионы " + g.name);
        cb.addEventListener("click", ev => {
          ev.stopPropagation();
          const s2 = currentSelection();
          g.regions.forEach(r => { if (cb.checked) s2.add(r.key); else s2.delete(r.key); });
          saveSettings({ selection: Array.from(s2) }, true);
          renderTree(); updateSelCount();
        });
        sum.appendChild(cb);
        sum.appendChild(h("b", null, g.name));
        if (g.publisher) sum.appendChild(h("span", "muted small", g.publisher));
        if (g.proxy_only) { const b = R.kindBadge("proxy"); b.textContent = "только ориентиры"; sum.appendChild(b); }
        sum.appendChild(h("span", "cnt", n + " из " + g.regions.length));
        det.appendChild(sum);
        const body = h("div", "tree-body");
        if (g.note) body.appendChild(h("p", "game-note", g.note));
        if (g.dynamic_source) body.appendChild(h("p", "game-note", "Список регионов: " + g.dynamic_source));
        let lastGroup = null;
        regs.forEach(r => {
          if (r.group !== lastGroup) { body.appendChild(h("div", "tree-group", groups[r.group] || r.group)); lastGroup = r.group; }
          const row = h("div", "tree-region");
          const lab = h("label", "check");
          const c2 = h("input");
          c2.type = "checkbox";
          c2.checked = sel.has(r.key);
          c2.addEventListener("change", () => {
            const s2 = currentSelection();
            if (c2.checked) s2.add(r.key); else s2.delete(r.key);
            saveSettings({ selection: Array.from(s2) }, true);
            const n2 = g.regions.filter(x => s2.has(x.key)).length;
            cb.checked = n2 === g.regions.length; cb.indeterminate = n2 > 0 && n2 < g.regions.length;
            sum.querySelector(".cnt").textContent = n2 + " из " + g.regions.length;
            updateSelCount();
          });
          lab.appendChild(c2);
          lab.appendChild(document.createTextNode(r.name));
          row.appendChild(lab);
          const info = h("span", "muted tiny", r.distance_km != null ? "~" + r.distance_km.toLocaleString("ru-RU") + " км" : "");
          row.appendChild(info);
          const badges = h("span");
          const kinds = r.kinds || [];
          const main = ["game", "relay", "proxy", "cloud", "login"].find(k => kinds.indexOf(k) >= 0);
          if (main && main !== "game") { badges.appendChild(R.kindBadge(main)); badges.appendChild(document.createTextNode(" ")); }
          const v = h("span", "tiny " + (r.verified ? "" : "muted"), r.verified ? "✓" : "⚠");
          v.title = r.verified ? "Адрес проверен перед выпуском (DNS + ping/TCP)" : "При проверке не ответил или не проверялся";
          v.style.color = r.verified ? "var(--good-ink)" : "var(--warn-ink)";
          badges.appendChild(v);
          row.appendChild(badges);
          const star = h("button", "star" + (favs.has(r.key) ? " on" : ""), favs.has(r.key) ? "★" : "☆");
          star.type = "button";
          star.title = "Любимый регион";
          star.setAttribute("aria-pressed", String(favs.has(r.key)));
          star.addEventListener("click", () => {
            const f = new Set(state.settings.favorites || []);
            if (f.has(r.key)) f.delete(r.key); else f.add(r.key);
            saveSettings({ favorites: Array.from(f) }, true);
            star.classList.toggle("on", f.has(r.key));
            star.textContent = f.has(r.key) ? "★" : "☆";
            star.setAttribute("aria-pressed", String(f.has(r.key)));
            updateSelCount();
          });
          row.appendChild(star);
          body.appendChild(row);
        });
        det.appendChild(body);
        box.appendChild(det);
      });
    });
    updateSelCount();
  }
  $("selSearch").addEventListener("input", () => renderTree());
  $("selAll").addEventListener("click", () => {
    const all = [];
    state.catalog.games.forEach(g => g.regions.forEach(r => { if (r.group !== "cn") all.push(r.key); }));
    saveSettings({ selection: all }); renderTree();
  });
  $("selDefault").addEventListener("click", () => { saveSettings({ selection: null }); state.settings.selection = null; renderTree(); });
  $("selNone").addEventListener("click", () => { saveSettings({ selection: [] }); renderTree(); });

  async function loadLog() {
    try {
      const r = await api("GET", "/api/log");
      $("logInfo").textContent = "Файл журнала: " + r.log_dir + "/netcheck.log. Здесь — последние предупреждения и ошибки.";
      const list = $("logList");
      list.textContent = "";
      if (!r.items.length) { list.textContent = "Ошибок и предупреждений нет."; return; }
      r.items.slice().reverse().forEach(e => {
        const d = h("div", "lv-" + e.level, new Date(e.time * 1000).toLocaleTimeString("ru-RU") + " " + e.level + " [" + e.where + "] " + e.message);
        list.appendChild(d);
      });
    } catch (e) { $("logList").textContent = "Журнал недоступен: " + e.message; }
  }
  $("logRefresh").addEventListener("click", loadLog);
  $("logReveal").addEventListener("click", () => {
    const p = state.info && state.info.log_dir + "/netcheck.log";
    if (!p) return;
    if (native) native.postMessage({ action: "reveal", path: p });
    else api("POST", "/api/reveal", { path: p }).catch(e => toast(e.message, "error"));
  });
  function renderAbout() {
    const i = state.info || {};
    const a = $("about");
    a.textContent = "";
    const rows = [["Версия", i.version], ["Python", i.python], ["Данные и история", i.data_dir], ["Журнал", i.log_dir],
      ["Отчёты без диалога сохраняются в", i.export_dir], ["Список серверов обновлён", state.catalog && state.catalog.updated],
      ["Apple networkQuality", i.network_quality ? "доступен" : "недоступен на этой системе"]];
    a.appendChild(R.table([{ t: "" }, { t: "" }], rows));
    if (state.catalog && (state.catalog.warnings || []).length) {
      a.appendChild(h("p", "small", "Замечания к списку серверов: " + state.catalog.warnings.join("; "))).style.color = "var(--warn-ink)";
    }
  }

  Object.assign(NC, { loadHistory: loadHistory, renderSettings: renderSettings, loadLog: loadLog, saveSettings: saveSettings, flushSettings: flushSettings,
    refreshHistoryQuiet: refreshHistoryQuiet, applyTheme: applyTheme });
})();
