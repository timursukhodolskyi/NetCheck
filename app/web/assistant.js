/* NetPulse — «Спросить в Claude»: вопрос и отчёт показанного теста копируются в буфер, открывается claude.ai.
   Работает по обычной подписке Claude, без ключа API. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state, h } = NC;
  const CLAUDE_URL = "https://claude.ai/new";
  const shown = {};   // раздел → результат, который в нём показан

  const origResult = window.Render.result;
  window.Render.result = function (container, res) {
    if (container && container.id) shown[container.id] = res;
    const out = origResult.apply(this, arguments);
    refresh();
    return out;
  };
  /** Отчёт, который сейчас на экране. Новый тест очищает экран: тогда спрашивать не о чем. */
  function current() {
    const v = state.view, id = ["ping", "speed", "full"].indexOf(v) >= 0 ? "result-" + v : v === "history" && !$("history-detail").classList.contains("hidden") ? "history-result" : null;
    return id && $(id).firstChild ? shown[id] || null : null;
  }
  function refresh() { $("aiOpen").classList.toggle("hidden", !current()); }
  // Отчёт появляется и исчезает не только вместе с разделом: следим за самими местами, где он лежит.
  if (window.MutationObserver) {
    const mo = new MutationObserver(refresh);
    ["result-ping", "result-speed", "result-full", "history-result"].forEach(id => mo.observe($(id), { childList: true }));
  }
  NC.changed = refresh;
  NC.page(NC.PAGES.map(p => p.id).join(" "), { show: refresh });

  const CHIPS = {
    common: ["Что улучшить в первую очередь?", "Это проблема провайдера или моего Wi-Fi?"],
    ping: ["Почему у меня лагает в играх?", "Какой регион выбрать в игре?"],
    speed: ["Хватит ли скорости для стрима и звонков?", "Что значит мой bufferbloat?"],
    full: ["Почему пинг растёт, когда кто-то качает?", "Какой регион выбрать в игре?"],
  };
  async function ask(res, question, btn) {
    btn.disabled = true;
    try {
      const r = await api("POST", "/api/ai/prompt", { result_id: res.id, question: (question || "").trim() });
      const ok = await NC.copyText(r.text, "Вопрос и отчёт скопированы. В Claude вставьте их и отправьте");
      if (ok) { NC.closeSheet(); NC.openURL(CLAUDE_URL); }
    } catch (e) {
      toast("Не получилось: " + e.message, "error");
    } finally { btn.disabled = false; }
  }
  $("aiOpen").addEventListener("click", () => {
    const res = current();
    if (!res) { refresh(); return; }
    NC.sheet("Спросить в Claude", box => {
      box.appendChild(h("p", "muted small", "Вопрос и отчёт теста «" + ({ ping: "Пинг", speed: "Скорость", full: "Общий" }[res.mode] || res.mode) + "» от " + NC.R.dateText(res.started_at) +
        " скопируются, и откроется claude.ai: вставьте текст и отправьте. Работает по обычной подписке. IP-адреса из текста убираются, провайдер и город остаются."));
      const form = h("form", "stack ai-form"), chips = h("div", "ai-chips"), t = h("textarea"), send = NC.button("Скопировать и открыть Claude", "chat", () => ask(res, t.value, send), "primary");
      (CHIPS[res.mode] || []).concat(CHIPS.common).forEach(q => chips.appendChild(NC.button(q, null, b => ask(res, q, b))));
      t.rows = 3; t.maxLength = 2000; t.placeholder = "Свой вопрос. Можно оставить пустым"; t.setAttribute("aria-label", "Свой вопрос");
      t.addEventListener("keydown", e => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); ask(res, t.value, send); } });
      form.addEventListener("submit", e => { e.preventDefault(); });
      [chips, t, send].forEach(e => form.appendChild(e));
      box.appendChild(form);
    });
  });
})();
