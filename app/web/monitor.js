/* NetCheck — вкладка «Монитор»: фоновый пинг, график по времени, «когда лагает» по часам, скачки. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state, h, R, C } = NC;
  const COLORS = ["var(--s3)", "var(--s1)", "var(--s2)", "var(--s4)", "#d6528f", "#2a9db5", "#b98a12", "#7a879c"];
  let hours = 24, timer = null, data = null;

  function fmtTime(t) {
    const d = new Date(t);
    return hours > 30 ? d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }) + " " +
      d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  }
  // «нет ответа» и время, когда NetCheck был закрыт, — разрыв линии, а не прямая через пустоту
  function withGaps(pts) {
    const out = [], step = Math.max(300, 3 * ((data && data.interval) || 60)) * (hours > 30 ? 2.5 : 1);
    pts.forEach((p, i) => {
      if (i && p[0] - pts[i - 1][0] > step) out.push([(p[0] + pts[i - 1][0]) * 500, null]);
      out.push([p[0] * 1000, p[1]]);
    });
    return out;
  }
  function order(keys) {
    return keys.sort((a, b) => (a.startsWith("base:") ? 0 : 1) - (b.startsWith("base:") ? 0 : 1) || (b === "base:gateway") - (a === "base:gateway") || a.localeCompare(b));
  }

  async function load() {
    const want = hours;
    try {
      const d = await api("GET", "/api/monitor?hours=" + want);
      if (want !== hours) return;   // период уже переключили — это ответ на старый запрос
      data = d;
    } catch (e) {
      $("monInfo").textContent = "Нет данных: " + e.message;
      return;
    }
    render();
  }

  function render() {
    const s = state.settings || {};
    $("monOn").checked = s.monitor_enabled !== false;
    $("monAlerts").checked = s.monitor_alerts !== false;
    $("monMenubar").checked = s.keep_in_menubar !== false;
    $("monInterval").value = String(s.monitor_interval || 60);
    document.querySelectorAll("#monHours button").forEach(b => b.setAttribute("aria-selected", String(Number(b.dataset.v) === hours)));
    NC.thumb($("monHours"));
    if (!data) return;
    const labels = data.labels || {};
    const keys = order(Object.keys(Object.assign({}, data.series, data.last)));
    $("monInfo").textContent = !data.enabled ? "мониторинг выключен" :
      data.last_tick ? "последний замер " + new Date(data.last_tick * 1000).toLocaleTimeString("ru-RU") : "первый замер — через минуту после запуска";
    // плитки: последнее значение + обычное (медиана за период)
    const tiles = $("monTiles");
    tiles.textContent = "";
    keys.forEach((k, i) => {
      const last = (data.last || {})[k] || {};
      const pts = (data.series[k] || []).map(p => p[1]).filter(v => v != null).sort((a, b) => a - b);
      const usual = pts.length ? pts[Math.floor(pts.length / 2)] : null;
      const t = R.tile(labels[k] || last.label || k, last.ms != null ? R.msNum(last.ms) : "—", "мс",
        (usual != null ? "обычно " + R.ms(usual) : "") + (last.loss ? " · потери " + R.pct(last.loss) : ""), COLORS[i % COLORS.length]);
      if (usual != null && last.ms != null && last.ms > usual * 1.8 && last.ms - usual > 25) t.classList.add("alarm");
      tiles.appendChild(t);
    });
    if (!keys.length) tiles.appendChild(h("div", "empty", "Пока нет замеров. Первый будет примерно через минуту после запуска NetCheck."));
    // график по времени
    const series = keys.map((k, i) => ({ name: labels[k] || k, color: COLORS[i % COLORS.length],
      points: withGaps(data.series[k] || []), area: false }));
    C.line($("monChart"), { series: series, height: 220, xTime: true, xFormat: fmtTime, tipX: x => new Date(x).toLocaleString("ru-RU"),
      yFormat: v => Math.round(v) + "", tipY: v => R.ms(v), snap: Infinity,
      emptyText: "График появится после первых замеров (раз в минуту, пока NetCheck открыт)" });
    $("monRange").textContent = { 6: "последние 6 часов", 24: "последние сутки", 72: "3 дня (средние по 5 минут)", 168: "7 дней (средние по 5 минут)" }[hours] || "";
    // по часам суток
    const sel = $("monHourKey");
    const prev = sel.value;
    sel.textContent = "";
    Object.keys(data.hourly || {}).forEach(k => {
      const o = h("option", null, labels[k] || k);
      o.value = k;
      sel.appendChild(o);
    });
    const hk = (data.hourly || {})[prev] ? prev : (Object.keys(data.hourly || {}).find(k => !k.startsWith("base:")) || Object.keys(data.hourly || {})[0]);
    if (hk) sel.value = hk;
    const vals = (data.hourly || {})[hk] || [];
    const good = vals.filter(v => v != null);
    const avg = good.length ? good.reduce((a, b) => a + b, 0) / good.length : null;
    C.columns($("monHourly"), { bars: vals.map((v, hr) => ({ label: String(hr), title: hr + ":00–" + hr + ":59", value: v,
      note: v != null && avg != null && v > avg * 1.3 ? "хуже обычного" : "" })), color: "var(--s2)", height: 170, labelEvery: 3,
      tipY: v => R.ms(v), emptyText: "Нужна хотя бы пара часов замеров", ariaLabel: "Средний пинг по часам" });
    // скачки
    const al = $("monAlertsList");
    al.textContent = "";
    if (!(data.alerts || []).length) al.appendChild(h("p", "muted small", "Скачков не было. Уведомление придёт, если пинг вырастет в 1,8 раза (и хотя бы на 25 мс) " +
      "или появятся потери от 10% (минимум 2 пакета) — не чаще раза в 15 минут на цель."));
    (data.alerts || []).forEach(a => {
      const row = h("div", "mon-alert");
      row.appendChild(h("span", "muted small num", new Date(a.t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })));
      row.appendChild(h("span", null, a.text));
      al.appendChild(row);
    });
  }

  async function save(patch) {
    try {
      state.settings = await api("POST", "/api/settings", patch);
      render();
    } catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
  }

  /* ---------------------------------------------------------------- отчёт для провайдера */
  let provText = "";
  const VERDICT = {
    ok: "Скачков за период не было.",
    beyond_home: "Скачки возникают дальше роутера — это аргумент для провайдера.",
    home: "Скачки в основном дома (тормозил и роутер) — провайдер, скорее всего, ни при чём.",
    mixed: "Скачки и дома, и дальше роутера.",
    no_data: "Фоновых замеров за период нет — включите монитор и оставьте NetCheck открытым.",
  };
  async function provBuild() {
    const btn = $("provShow");
    btn.disabled = true;
    const want = hours;
    try {
      const r = await api("GET", "/api/provider_report?hours=" + want);
      if (want !== hours) return;
      provText = r.text || "";
      const pre = $("provText");
      pre.textContent = provText;
      pre.classList.remove("hidden");
      const s = r.summary || {};
      $("provSummary").textContent = (VERDICT[s.verdict] || "") + (s.samples ? " Замеров: " + s.samples + ", скачков: " + s.incidents + "." : "");
      $("provCopy").disabled = $("provSave").disabled = !provText;
    } catch (e) {
      toast("Не удалось составить отчёт: " + e.message, "error");
    } finally { btn.disabled = false; }
  }

  function init() {
    $("provShow").addEventListener("click", provBuild);
    $("provCopy").addEventListener("click", async () => {
      try { await NC.copyText(provText); toast("Отчёт скопирован — вставьте его в чат поддержки или письмо", "ok", 3000); }
      catch (e) { toast("Не удалось скопировать: " + e.message, "error"); }
    });
    $("provSave").addEventListener("click", async () => {
      try { const r = await api("POST", "/api/export/file", { kind: "provider", hours: hours }); NC.savedToast(r.path); }
      catch (e) { toast("Не удалось сохранить: " + e.message, "error"); }
    });
    $("monOn").addEventListener("change", e => save({ monitor_enabled: e.target.checked }));
    $("monAlerts").addEventListener("change", e => save({ monitor_alerts: e.target.checked }));
    $("monMenubar").addEventListener("change", e => save({ keep_in_menubar: e.target.checked }));
    $("monInterval").addEventListener("change", e => save({ monitor_interval: Number(e.target.value) }));
    $("monHourKey").addEventListener("change", render);
    document.querySelectorAll("#monHours button").forEach(b => b.addEventListener("click", () => {
      hours = Number(b.dataset.v); load();
      if (provText) provBuild();
    }));
  }
  NC.loadMonitor = function () {
    load();
    clearInterval(timer);
    timer = setInterval(() => { if (state.view === "monitor" && !document.hidden) load(); else clearInterval(timer); }, 30000);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
