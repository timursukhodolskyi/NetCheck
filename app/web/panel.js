/* NetPulse — панель под значком в строке меню: кольца, сведения, пинг, самые занятые программы.
   Открывается окном на Mac (Window.swift). Пока панель закрыта, ничего не опрашивает. */
(function () {
  "use strict";
  const params = new URLSearchParams(location.search);
  const TOKEN = (function () {
    let t = params.get("t") || "";
    try { if (t) sessionStorage.setItem("nc.t", t); else t = sessionStorage.getItem("nc.t") || ""; } catch (e) { /* хранилище недоступно */ }
    if (params.has("t")) try { history.replaceState(null, "", location.pathname); } catch (e) { /* нет history */ }
    return t;
  })();
  const native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.netcheck;
  const tell = msg => { if (native) native.postMessage(msg); };
  let shown = true, turn = 0, abort = null, monT = 0;
  const awake = () => shown && !document.hidden;

  function h(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function icon(name) {
    const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), u = document.createElementNS(NS, "use");
    s.setAttribute("class", "ic"); s.setAttribute("aria-hidden", "true");
    u.setAttribute("href", "#i-" + name);
    s.appendChild(u);
    return s;
  }
  const put = (e, t) => { if (e.textContent !== t) e.textContent = t; };
  async function api(method, path, body, o) {
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), (o && o.wait) || 15000), off = o && o.signal, quit = () => stop.abort();
    if (off) off.addEventListener("abort", quit);
    try {
      const r = await fetch(path, { method: method, cache: "no-store", signal: stop.signal, headers: { "X-NetCheck-Token": TOKEN, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body) });
      const data = await r.json();
      if (!r.ok) throw new Error((data && data.error) || "HTTP " + r.status);
      return data;
    } finally { clearTimeout(timer); if (off) off.removeEventListener("abort", quit); }
  }
  // Общие детали экранов (parts.js) берут отсюда то же, что в большом окне дает app.js.
  window.NC = { h: h, icon: icon, put: put, api: api, awake: awake, state: {} };

  const open = page => tell({ action: "open", page: page });
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const el = {};

  function build() {
    const { F, card, AppList } = window.Parts, C = window.Charts, root = document.getElementById("panel");
    // кольца
    const rings = h("div", "rings");
    el.rings = [["cpu", "Процессор", "blue"], ["gpu", "Видеокарта", "orange"], ["memory", "Память", "aqua"], ["disk", "Накопитель", "yellow"]].map(([key, title, tone]) => {
      const b = h("button"), r = new C.Ring(tone, 60, 7), v = h("b", null, "—");
      b.type = "button";
      r.el.appendChild(v); b.appendChild(r.el); b.appendChild(h("span", null, title));
      b.addEventListener("click", () => open(key));
      rings.appendChild(b);
      return { key: key, ring: r, v: v };
    });
    // сведения
    const facts = card("lines");
    el.lines = {};
    [["network", "Сеть", "globe", "green"], ["disk", "Накопитель", "drive", "yellow"], ["power", "Энергия", "bolt", "pink"], ["temperature", "Температура", "thermo", "red"]].forEach(([key, title, ic, tone]) => {
      const b = h("button", "line"), i = h("span", "c t-" + tone), v = h("span", "v num", "—");
      b.type = "button";
      i.appendChild(icon(ic));
      b.appendChild(i); b.appendChild(h("span", null, title)); b.appendChild(v);
      b.addEventListener("click", () => open(key));
      facts.appendChild(b);
      el.lines[key] = v;
    });
    // пинг
    const ping = card("lines"), head = h("div", "card-head"), go = h("button", "btn", "Быстрый тест"), row = h("label", "line"), sw = h("input", "sw");
    go.type = "button"; sw.type = "checkbox"; sw.disabled = true;
    head.appendChild(h("h2", null, "Пинг")); head.appendChild(go);
    el.targets = h("div"); el.quick = go; el.watch = sw;
    row.appendChild(h("span", null, "Следить за пингом")); row.appendChild(sw);
    ping.appendChild(head); ping.appendChild(el.targets); ping.appendChild(row);
    go.addEventListener("click", async () => {
      go.disabled = true;
      try { await api("POST", "/api/start", { mode: "ping", settings: { profile: "quick" } }); open("ping"); } catch (e) { say(e.message); }
      go.disabled = false;
    });
    sw.addEventListener("change", async () => {
      sw.disabled = true;
      try { await api("POST", "/api/settings", { monitor_enabled: sw.checked }); tell({ action: "menubar" }); } catch (e) { say("Не получилось: " + e.message); }
      monitor();
    });
    // программы и кнопки
    el.apps = new AppList("cpu", "Нагружают процессор");
    el.note = h("p", "notice"); el.note.setAttribute("role", "status"); el.note.hidden = true;
    const foot = h("div", "foot"), main = h("button", "btn primary", "Открыть NetPulse"), round = (title, ic, fn) => {
      const b = h("button", "round");
      b.type = "button"; b.title = title; b.setAttribute("aria-label", title);
      b.appendChild(icon(ic));
      b.addEventListener("click", fn);
      return b;
    };
    main.type = "button";
    main.addEventListener("click", () => open(null));
    foot.appendChild(main); foot.appendChild(h("span", "grow"));
    foot.appendChild(round("Настройки", "gear", () => open("settings")));
    foot.appendChild(round("Завершить NetPulse", "power", () => tell({ action: "quit" })));
    el.mac = [rings, facts, el.apps.el];
    [el.note, rings, facts, ping, el.apps.el, foot].forEach(x => root.appendChild(x));
    el.F = F;
  }
  function say(text) { put(el.note, text); el.note.hidden = !text; }

  /* ---------------------------------------------------------------- показатели */
  const viewer = "panel-" + Math.random().toString(36).slice(2, 10);
  let problem = "";
  async function run() {
    const mine = turn;
    let seq = 0, apps = -1, fails = 0;
    while (mine === turn) {
      abort = new AbortController();
      try {
        const r = await api("GET", "/api/system/now?viewer=" + viewer + "&page=panel&since=" + seq + "&wait=10&apps=" + apps, undefined, { wait: 20000, signal: abort.signal });
        if (mine !== turn) return;
        fails = 0;
        el.mac.forEach(e => { e.hidden = r.available === false; });
        if (r.apps_seq !== undefined) apps = r.apps_seq;
        if (r.now) numbers(r.now);
        if (r.apps) el.apps.set(r.apps, r.rated !== false);
        const text = r.available !== false && r.error ? "Датчики не отвечают: " + r.error : r.testing ? "Идёт проверка сети: показатели обновляются раз в 10 секунд." : "";
        if (text !== problem) { problem = text; say(text); }
        el.quick.disabled = !!r.testing;
        put(el.quick, r.testing ? "Идёт тест" : "Быстрый тест");
        if (r.available === false) { await sleep(15000); continue; }
        if (r.seq) seq = r.seq; else await sleep(r.error ? 1500 : 250);
      } catch (e) {
        if (mine !== turn) return;
        if (++fails === 3) { problem = "Нет связи с NetPulse."; say(problem); }
        await sleep(Math.min(5000, 700 * fails));
      }
    }
  }
  function numbers(s) {
    const F = el.F;
    el.rings.forEach(q => { q.ring.set(s[q.key]); put(q.v, F.pct(s[q.key])); });
    put(el.lines.network, "↓ " + F.rate(s.net_down) + "   ↑ " + F.rate(s.net_up));
    put(el.lines.disk, s.disk_free === undefined ? "—" : "Свободно " + F.file(s.disk_free));
    put(el.lines.power, [s.battery ? F.pct(s.battery.percent) : "", F.watts(s.watts)].filter(x => x && x !== "—").join(", ") || "—");
    put(el.lines.temperature, F.temp(s.t_cpu));
  }

  /* ---------------------------------------------------------------- пинг */
  const TONE = { ok: "good", high: "warn", loss: "warn", none: "bad" };
  async function monitor() {
    clearTimeout(monT);
    if (!awake()) return;
    const mine = turn;
    try {
      const m = await api("GET", "/api/monitor/now");
      el.watch.checked = !!m.enabled; el.watch.disabled = false;
      el.targets.textContent = "";
      const list = m.enabled ? m.targets || [] : [];
      list.slice(0, 5).forEach(t => {
        const r = h("div", "line"), v = h("span", "v num status " + (TONE[t.state] || ""));
        r.appendChild(h("span", "nm", t.label));
        v.textContent = t.ms === null ? "нет ответа" : Math.round(t.ms) + "\u00a0мс" + (t.loss ? ", потери " + Math.round(t.loss) + "%" : "");
        r.appendChild(v);
        el.targets.appendChild(r);
      });
      if (!list.length) el.targets.appendChild(h("p", "none", m.enabled ? "Первый замер будет через минуту" : "Слежение выключено"));
    } catch (e) { el.watch.disabled = true; }
    if (mine === turn && awake()) monT = setTimeout(monitor, 15000);
  }

  function restart() {
    turn++;
    if (abort) abort.abort();
    clearTimeout(monT);
    if (awake()) { run(); monitor(); } else api("POST", "/api/system/leave?viewer=" + viewer).catch(() => {});
  }
  window.NetCheckNative = {
    visible: on => { if (shown === !!on) return; shown = !!on; restart(); },
    saving: on => window.Look.saving(on),
    solid: on => window.Look.solidMac(on),
  };
  document.addEventListener("visibilitychange", restart);
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { tell({ action: "close" }); e.preventDefault(); }
    if (e.metaKey && e.key === ",") { open("settings"); e.preventDefault(); }
  });
  document.addEventListener("DOMContentLoaded", () => {
    build();
    const root = document.getElementById("panel");
    let last = 0;
    const size = () => { const v = Math.ceil(root.getBoundingClientRect().height); if (v && v !== last) { last = v; tell({ action: "size", height: v }); } };
    new ResizeObserver(size).observe(root);
    size();
    restart();
  });
})();
