/* NetPulse — раздел «Монитор»: фоновый пинг, график по времени, «когда лагает» по часам, скачки, отчёт провайдеру. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state, h, R, C } = NC;
  // Порядок тонов подобран так, чтобы соседние линии различались и при нарушении цветового зрения.
  const COLORS = ["blue", "orange", "aqua", "yellow", "pink", "green", "violet", "red"].map(t => "rgb(var(--" + t + "))");
  let hours = 24, timer = null, data = null, hidden = new Set();

  function fmtTime(t) {
    const d = new Date(t);
    return hours > 30 ? d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }) + " " +
      d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  }
  // «нет ответа» и время, когда программа была закрыта, дают разрыв линии, а не прямую через пустоту
  function withGaps(pts) {
    const out = [], step = Math.max(300, 3 * ((data && data.interval) || 60)) * (hours > 30 ? 2.5 : 1);
    pts.forEach((p, i) => {
      if (i && p[0] - pts[i - 1][0] > step) out.push([(p[0] + pts[i - 1][0]) * 500, null]);
      out.push([p[0] * 1000, p[1], true]);        // true: настоящий замер, пусть и без ответа
    });
    return out;
  }
  const base = k => k.indexOf("base:") === 0;
  const order = keys => keys.sort((a, b) => (base(a) ? 0 : 1) - (base(b) ? 0 : 1) || (b === "base:gateway") - (a === "base:gateway") || a.localeCompare(b));

  async function load() {
    const want = hours;
    try {
      const d = await api("GET", "/api/monitor?hours=" + want);
      if (want !== hours) return;   // период уже переключили: это ответ на старый запрос
      data = d;
    } catch (e) {
      $("monState").textContent = "Нет данных: " + e.message;
      return;
    }
    if (NC.awake() && state.view === "monitor") NC.calm(render);
  }

  /** Сегодня хватает времени, для прошлых дней нужна и дата. */
  function when(t) {
    const d = new Date(t), today = d.toDateString() === new Date().toDateString();
    return today ? d.toLocaleTimeString("ru-RU") : d.toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  }
  function heading(keys) {
    const box = $("monState"), on = data.enabled, games = keys.filter(k => !base(k)).map(k => (data.last || {})[k]).filter(v => v && v.ms != null);
    box.textContent = "";
    const net = (data.last || {})["base:1.1.1.1"], best = games.reduce((a, b) => (!a || b.ms < a.ms ? b : a), null) || (net && net.ms != null ? net : null);
    if (on && best) { const v = h("span", "big b44 num", R.msNum(best.ms)); box.appendChild(v); }
    const note = h("span", "act-note");
    note.appendChild(h("span", on ? "" : "muted", !on ? "Слежение выключено" : best ? "мс, " + (data.labels[keys.find(k => (data.last || {})[k] === best)] || best.label) : (data.last_tick ? "Серверы не ответили" : data.trouble ? "Замеров нет" : "Первый замер будет через минуту")));
    if (data.last_tick) note.appendChild(h("span", "muted small", "Последний замер: " + when(data.last_tick * 1000)));
    if (on && data.trouble) note.appendChild(h("span", "warn-t small", "Замеры не записываются: " + data.trouble));
    box.appendChild(note);
    if (on) box.appendChild(NC.button("Измерить сейчас", null, async b => {
      b.disabled = true;
      try { await api("POST", "/api/monitor/refresh"); setTimeout(load, 2500); toast("Измеряю пинг…", null, 2000); } catch (e) { toast(e.message, "error"); }
      setTimeout(() => { b.disabled = false; }, 3000);
    }));
  }

  function render() {
    const s = state.settings || {};
    $("monOn").checked = s.monitor_enabled !== false;
    $("monAlerts").checked = s.monitor_alerts !== false;
    $("monMenubar").checked = s.keep_in_menubar !== false;
    if (document.activeElement !== $("monInterval")) $("monInterval").value = String(s.monitor_interval || 60);
    document.querySelectorAll("#monHours button").forEach(b => b.setAttribute("aria-checked", String(Number(b.dataset.v) === hours)));
    NC.thumb($("monHours"));
    if (!data) return;
    const labels = data.labels = data.labels || {}, keys = order(Object.keys(Object.assign({}, data.series, data.last)));
    const color = k => COLORS[keys.indexOf(k) % COLORS.length];
    heading(keys);
    // плитки: последнее значение и обычное (медиана за период); нажатие прячет линию на графике
    const tiles = $("monTiles"), focus = document.activeElement && tiles.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    tiles.textContent = "";
    keys.forEach(k => {
      const last = (data.last || {})[k] || {}, pts = (data.series[k] || []).map(p => p[1]).filter(v => v != null).sort((a, b) => a - b);
      const usual = pts.length ? pts[Math.floor(pts.length / 2)] : null, t = h("button", "card mon-tile"), off = hidden.has(k);
      t.type = "button"; t.dataset.k = k;
      t.setAttribute("aria-pressed", String(!off));
      t.title = off ? "Показать на графике" : "Убрать с графика";
      const name = h("span", "nm"), dot = h("i", "kdot");
      dot.style.background = color(k);
      name.appendChild(dot); name.appendChild(document.createTextNode(labels[k] || last.label || k));
      t.appendChild(name);
      const lead = h("span", "lead");
      lead.appendChild(h("span", "big b32 num", last.ms != null ? R.msNum(last.ms) : "—"));
      lead.appendChild(h("span", "cap", last.ms != null ? "мс" : last.at || last.loss ? "нет ответа" : ""));
      t.appendChild(lead);
      t.appendChild(h("span", "muted tiny", [usual != null ? "обычно " + R.ms(usual) : "", last.loss ? "потери " + R.pct(last.loss) : ""].filter(Boolean).join(", ") || " "));
      if (usual != null && last.ms != null && last.ms > usual * 1.8 && last.ms - usual > 25) t.classList.add("alarm");
      t.addEventListener("click", () => { if (!hidden.delete(k)) hidden.add(k); render(); });
      tiles.appendChild(t);
      if (focus === k) t.focus({ preventScroll: true });
    });
    tiles.hidden = !keys.length;
    // график по времени
    const shown = keys.filter(k => !hidden.has(k));
    C.line($("monChart"), { series: shown.map(k => ({ name: labels[k] || k, color: color(k), points: withGaps(data.series[k] || []), area: false })), height: 230, xTime: true, legend: true,
      xFormat: fmtTime, tipX: x => new Date(x).toLocaleString("ru-RU"), yFormat: v => C.fmtNum(v), tipY: v => R.ms(v), snap: 0, gaps: true,
      emptyText: keys.length && !shown.length ? "Все линии убраны. Нажмите на плитку выше, чтобы вернуть." : data.enabled ? "График появится после первых замеров, пока NetPulse открыт." : "Слежение выключено. Включите его выше, и появится график." });
    $("monRange").textContent = { 6: "Миллисекунды, последние 6 часов", 24: "Миллисекунды, последние сутки", 72: "Миллисекунды, 3 дня, средние по 5 минут", 168: "Миллисекунды, 7 дней, средние по 5 минут" }[hours] || "";
    hourly(labels);
    alerts();
  }
  function hourly(labels) {
    const sel = $("monHourKey"), prev = sel.value, all = data.hourly || {}, keys = Object.keys(all), sig = keys.map(k => labels[k] || k).join("|");
    if (sel.dataset.sig !== sig) {                      // список под рукой у человека не пересоздаём без нужды
      sel.dataset.sig = sig;
      sel.textContent = "";
      keys.forEach(k => { const o = h("option", null, labels[k] || k); o.value = k; sel.appendChild(o); });
      const hk = all[prev] ? prev : keys.find(k => !base(k)) || keys[0];
      if (hk) sel.value = hk;
    }
    sel.classList.toggle("hidden", !keys.length);
    const vals = all[sel.value] || [], good = vals.filter(v => v != null), avg = good.length ? good.reduce((a, b) => a + b, 0) / good.length : null;
    C.columns($("monHourly"), { bars: vals.map((v, hr) => ({ label: String(hr), title: hr + ":00–" + hr + ":59", value: v,
      note: v != null && avg != null && v > avg * 1.3 ? "хуже обычного" : "" })), color: "var(--s1)", height: 170, labelEvery: 3,
      tipY: v => R.ms(v), emptyText: "Нужна хотя бы пара часов замеров", ariaLabel: "Средний пинг по часам" });
  }
  function alerts() {
    const al = $("monAlertsList");
    al.textContent = "";
    if (!(data.alerts || []).length) al.appendChild(h("p", "muted small", "За последние 30 дней скачков не было. Уведомление придёт, если пинг вырастет в 1,8 раза и хотя бы на 25 мс " +
      "или появятся потери от 10% (минимум 2 пакета), но не чаще раза в 15 минут на цель."));
    (data.alerts || []).forEach(a => {
      const row = h("div", "mon-alert");
      row.appendChild(h("span", "muted num", new Date(a.t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })));
      row.appendChild(h("span", null, R.plain(a.text)));
      al.appendChild(row);
    });
  }
  const save = patch => { NC.saveSettings(patch, true); NC.flushSettings().then(() => { render(); if ("monitor_enabled" in patch) setTimeout(load, 400); }); };

  /* ---------------------------------------------------------------- отчёт для провайдера */
  let provText = "";
  const VERDICT = {
    ok: "Скачков за период не было.",
    beyond_home: "Скачки возникают дальше роутера: это довод для провайдера.",
    home: "Скачки в основном дома (тормозил и роутер): провайдер, скорее всего, ни при чём.",
    mixed: "Скачки и дома, и дальше роутера.",
    no_data: "Фоновых замеров за период нет: включите монитор и оставьте NetPulse открытым.",
  };
  async function provBuild() {
    const btn = $("provShow"), want = hours;
    btn.disabled = true;
    try {
      const r = await api("GET", "/api/provider_report?hours=" + want);
      if (want !== hours) return;
      provText = r.text || "";
      const pre = $("provText"), s = r.summary || {};
      pre.textContent = provText;
      pre.classList.remove("hidden");
      $("provSummary").textContent = (VERDICT[s.verdict] || "") + (s.samples ? " Замеров: " + s.samples + ", скачков: " + s.incidents + "." : "");
      $("provCopy").disabled = $("provSave").disabled = !provText;
    } catch (e) {
      toast("Не удалось составить отчёт: " + e.message, "error");
    } finally { btn.disabled = false; }
  }
  $("provShow").addEventListener("click", provBuild);
  $("provCopy").addEventListener("click", async () => {
    try { await NC.copyText(provText, "Отчёт скопирован: вставьте его в чат поддержки или письмо"); } catch (e) { toast("Не удалось скопировать: " + e.message, "error"); }
  });
  $("provSave").addEventListener("click", async () => {
    try {
      if (state.phone) { NC.saveBlob("NetPulse-отчёт-провайдеру.txt", new Blob([provText], { type: "text/plain;charset=utf-8" })); return; }
      NC.savedToast((await api("POST", "/api/export/file", { kind: "provider", hours: hours })).path);
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  });
  $("monOn").addEventListener("change", e => save({ monitor_enabled: e.target.checked }));
  $("monAlerts").addEventListener("change", e => save({ monitor_alerts: e.target.checked }));
  $("monMenubar").addEventListener("change", e => save({ keep_in_menubar: e.target.checked }));
  $("monInterval").addEventListener("change", e => save({ monitor_interval: Number(e.target.value) }));
  $("monHourKey").addEventListener("change", () => { if (data) hourly(data.labels || {}); });
  document.querySelectorAll("#monHours button").forEach(b => b.addEventListener("click", () => {
    hours = Number(b.dataset.v);
    document.querySelectorAll("#monHours button").forEach(x => x.setAttribute("aria-checked", String(x === b)));
    NC.thumb($("monHours"));
    load();
    if (provText) provBuild();
  }));

  NC.page("monitor", {
    show: () => { render(); load(); clearInterval(timer); timer = setInterval(load, 30000); },
    hide: () => { clearInterval(timer); timer = null; },
  });
})();
