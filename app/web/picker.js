/* NetPulse — сервер для теста скорости: Cloudflare или любой сервер Speedtest (Ookla), как «Сменить сервер» на speedtest.net. */
(function () {
  "use strict";
  const NC = window.NC;
  const { h, api, toast, state } = NC;
  const pingCls = v => (v == null ? "bad" : v < 25 ? "good" : v < 60 ? "warn" : "bad");
  let asked = 0;

  async function choose(mode, id, label) {
    NC.closeSheet();
    NC.saveSettings({ speed_server: id, speed_server_label: label }, true);
    NC.renderHero(mode);
    await NC.flushSettings();
    if ((state.settings.speed_server || "cloudflare") !== id) toast("Сервер не изменился", "error");
    NC.renderHero(mode);
  }
  function row(list, mode, o) {
    const cur = (state.settings || {}).speed_server || "cloudflare", on = cur === o.id;
    const b = h("button", "srv-row" + (on ? " on" : "") + (o.found ? " o" : "")), ico = h("span", "srv-ico"), t = h("span", "srv-main");
    b.type = "button";
    b.setAttribute("aria-pressed", String(on));
    if (o.icon) ico.appendChild(NC.icon(o.icon)); else ico.textContent = o.cc || "";
    ico.setAttribute("aria-hidden", "true");
    t.appendChild(h("b", null, o.title));
    t.appendChild(h("small", null, o.sub));
    b.appendChild(ico); b.appendChild(t);
    b.appendChild(h("span", "srv-ping num " + (o.ping === undefined ? "" : pingCls(o.ping)), o.ping === undefined ? "" : o.ping == null ? "нет ответа" : Math.round(o.ping) + " мс"));
    if (on) b.appendChild(NC.icon("check", "on-ic"));
    b.addEventListener("click", () => choose(mode, o.id, o.label));
    list.appendChild(b);
  }
  async function load(list, mode, search, refresh) {
    const mine = ++asked;
    list.querySelectorAll(".srv-row.o, .srv-msg").forEach(x => x.remove());
    const say = (text, cls) => { const m = h("p", "srv-msg small " + (cls || "muted"), text); list.appendChild(m); return m; };
    const wait = say("Ищу серверы Speedtest и измеряю пинг до каждого…");
    let r;
    try {
      r = await api("GET", "/api/speed_servers?search=" + encodeURIComponent(search || "") + (refresh ? "&refresh=1" : ""), undefined, 45000);
    } catch (e) {
      if (mine === asked) { wait.className = "srv-msg small bad-t"; wait.textContent = "Не получилось: " + e.message; }
      return;
    }
    if (mine !== asked || !list.isConnected) return;     // пока искали, спросили другое или закрыли окно
    wait.remove();
    if (!(r.servers || []).length) {
      if (r.error) say(r.error + ". Проверьте интернет или выберите Cloudflare.", "bad-t");
      else say("Ничего не нашлось" + (search ? " по запросу «" + search + "»" : ""));
      return;
    }
    if (r.source === "stale") say("Показан сохранённый список: speedtest.net сейчас не ответил.");
    r.servers.forEach(s => {
      const far = s.distance != null ? Math.round(s.distance) : s.home_km;
      row(list, mode, { id: "ookla:" + s.id, cc: s.cc || "", title: s.sponsor || s.host, label: [s.sponsor, s.name].filter(Boolean).join(" · "), found: true,
        sub: [s.name, s.country, far != null ? far + " км" : ""].filter(Boolean).join(", "), ping: s.ping_ms });
    });
  }

  NC.openServerPicker = function (mode) {
    NC.sheet("Сервер для теста скорости", box => {
      box.appendChild(h("p", "muted small", "Ближайшие серверы Speedtest by Ookla с пингом до каждого: можно выбрать своего провайдера или другой город. Cloudflare сам выбирает ближайший узел."));
      const bar = h("form", "find-row"), q = h("input"), list = h("div", "srv-list");
      q.type = "search"; q.placeholder = "Город или провайдер"; q.setAttribute("aria-label", "Город или провайдер"); q.maxLength = 60; q.autocomplete = "off";
      const go = h("button", "btn", "Найти"), again = NC.button("Обновить", null, () => load(list, mode, q.value.trim(), true));
      go.type = "submit";
      bar.appendChild(q); bar.appendChild(go); bar.appendChild(again);
      bar.addEventListener("submit", e => { e.preventDefault(); load(list, mode, q.value.trim(), false); });
      box.appendChild(bar);
      row(list, mode, { id: "cloudflare", icon: "globe", title: "Cloudflare", label: "", sub: "По умолчанию: ближайший узел, самый стабильный" });
      row(list, mode, { id: "ookla:auto", icon: "bolt", title: "Speedtest, автоматически", label: "ближайший", sub: "Самый быстрый из 10 ближайших серверов" });
      box.appendChild(list);
      load(list, mode, "", false);
    }, () => { asked++; });
  };
})();
