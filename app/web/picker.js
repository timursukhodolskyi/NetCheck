/* NetCheck — выбор сервера для теста скорости: Cloudflare или любой сервер Speedtest (Ookla), как «Сменить сервер» на speedtest.net. */
(function () {
  "use strict";
  const NC = window.NC;
  const { h, api, toast, state } = NC;

  const flag = cc => /^[A-Z]{2}$/.test(cc || "") ? String.fromCodePoint(...[...cc].map(c => 127397 + c.charCodeAt(0))) : "🌐";
  const pingCls = v => v == null ? "bad" : v < 25 ? "good" : v < 60 ? "warn" : "bad";

  function close(bg) {
    bg.classList.add("out");
    setTimeout(() => bg.remove(), 180);
    document.removeEventListener("keydown", bg._esc);
  }

  async function choose(bg, mode, id, label) {
    try {
      state.settings = await api("POST", "/api/settings", { speed_server: id, speed_server_label: label });
      toast("Сервер для скорости: " + (label || "Cloudflare"), "ok", 2200);
    } catch (e) {
      toast("Не удалось сохранить: " + e.message, "error");
    }
    close(bg);
    NC.renderHero(mode);
  }

  function row(list, bg, mode, o) {
    const cur = (state.settings || {}).speed_server || "cloudflare";
    const b = h("button", "srv-row" + (cur === o.id ? " on" : ""));
    b.type = "button";
    b.appendChild(h("span", "srv-ico", o.ico));
    const t = h("span", "srv-main");
    t.appendChild(h("b", null, o.title));
    t.appendChild(h("small", null, o.sub));
    b.appendChild(t);
    const p = h("span", "srv-ping " + (o.ping === undefined ? "" : pingCls(o.ping)), o.ping === undefined ? "" : o.ping == null ? "нет ответа" : Math.round(o.ping) + " мс");
    b.appendChild(p);
    b.addEventListener("click", () => choose(bg, mode, o.id, o.label));
    list.appendChild(b);
    return b;
  }

  async function load(list, bg, mode, search, refresh) {
    list.querySelectorAll(".srv-row.o, .srv-msg").forEach(x => x.remove());
    const msg = h("div", "srv-msg muted small", "📡 Ищу серверы Speedtest и пингую каждый…");
    list.appendChild(msg);
    let r;
    try {
      r = await api("GET", "/api/speed_servers?search=" + encodeURIComponent(search || "") + (refresh ? "&refresh=1" : ""));
    } catch (e) {
      msg.textContent = "⚠️ " + e.message;
      return;
    }
    msg.remove();
    if (r.error && !(r.servers || []).length) {
      list.appendChild(h("div", "srv-msg small", "⚠️ " + r.error + ". Проверьте интернет или выберите Cloudflare.")).style.color = "var(--bad-ink)";
      return;
    }
    if (!(r.servers || []).length) {
      list.appendChild(h("div", "srv-msg muted small", "Ничего не найдено" + (search ? " по запросу «" + search + "»" : "")));
      return;
    }
    if (r.source === "stale") list.appendChild(h("div", "srv-msg muted tiny", "Список из кэша — speedtest.net сейчас не ответил."));
    r.servers.forEach(s => {
      const label = [s.sponsor, s.name].filter(Boolean).join(" · ");
      const dist = s.distance != null ? Math.round(s.distance) + " км" : (s.home_km != null ? s.home_km + " км" : "");
      row(list, bg, mode, { id: "ookla:" + s.id, ico: flag(s.cc), title: s.sponsor || s.host, label: label,
        sub: [s.name, s.country, dist].filter(Boolean).join(" · "), ping: s.ping_ms }).classList.add("o");
    });
  }

  NC.openServerPicker = function (mode) {
    const bg = h("div", "modal-bg");
    const m = h("div", "modal card");
    m.setAttribute("role", "dialog");
    m.setAttribute("aria-label", "Выбор сервера");
    const head = h("div", "card-head");
    head.appendChild(h("h2", null, "🛰️ Сервер для теста скорости"));
    const x = h("button", "btn", "✕");
    x.type = "button";
    x.addEventListener("click", () => close(bg));
    head.appendChild(x);
    m.appendChild(head);
    m.appendChild(h("p", "muted small", "Как на speedtest.net: ближайшие серверы Speedtest by Ookla с пингом до каждого — " +
      "можно выбрать сервер своего провайдера или другого города. Cloudflare — сеть anycast, ближайший узел выбирается сам."));
    const bar = h("div", "toolbar-row");
    const q = h("input");
    q.type = "search";
    q.placeholder = "🔎 Город или провайдер (например, Kyiv, Budapest, Kyivstar)";
    const go = h("button", "btn", "Найти");
    go.type = "button";
    const rf = h("button", "btn", "🔄");
    rf.type = "button";
    rf.title = "Обновить список и пинг";
    bar.appendChild(q); bar.appendChild(go); bar.appendChild(rf);
    m.appendChild(bar);
    const list = h("div", "srv-list");
    row(list, bg, mode, { id: "cloudflare", ico: "☁️", title: "Cloudflare", label: "", sub: "по умолчанию · ближайший узел anycast, самый стабильный" });
    row(list, bg, mode, { id: "ookla:auto", ico: "⚡", title: "Speedtest · автоматически", label: "авто",
      sub: "самый быстрый из 10 ближайших серверов — как кнопка GO на speedtest.net" });
    m.appendChild(list);
    bg.appendChild(m);
    bg.addEventListener("click", e => { if (e.target === bg) close(bg); });
    bg._esc = e => { if (e.key === "Escape") { e.stopPropagation(); close(bg); } };
    document.addEventListener("keydown", bg._esc);
    document.body.appendChild(bg);
    const run = refresh => load(list, bg, mode, q.value.trim(), refresh);
    go.addEventListener("click", () => run(false));
    rf.addEventListener("click", () => run(true));
    q.addEventListener("keydown", e => { if (e.key === "Enter") run(false); });
    run(false);
    q.focus();
  };
})();
