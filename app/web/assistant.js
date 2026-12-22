/* NetCheck — «Спросить в Claude»: вопрос + отчёт показанного теста копируются в буфер и открывается claude.ai.
   Работает по обычной подписке Claude, без ключа API. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state, h } = NC;
  const CLAUDE_URL = "https://claude.ai/new";
  const shown = {};   // id контейнера → результат, который в нём показан
  let current = null;

  const origResult = window.Render.result;
  window.Render.result = function (container, res, ctx) {
    if (container && container.id) shown[container.id] = res;
    return origResult.apply(this, arguments);
  };

  function currentResult() {
    const v = state.view;
    if (["ping", "speed", "full"].indexOf(v) >= 0) return $("result-" + v).firstChild ? shown["result-" + v] || null : null;   // новый тест очистил экран — спрашивать не о чем
    if (v === "history" && !$("history-detail").classList.contains("hidden")) return shown["history-result"] || null;
    return null;
  }

  const CHIPS = {
    common: ["Что улучшить в первую очередь?", "Это проблема провайдера или моего Wi-Fi?"],
    ping: ["Почему у меня лагает в играх?", "Какой регион выбрать в игре?"],
    speed: ["Хватит ли скорости для стрима и звонков?", "Что значит мой bufferbloat?"],
    full: ["Почему пинг растёт, когда кто-то качает?", "Какой регион выбрать в игре?"],
  };

  async function ask(q) {
    if (!current) return;
    const btn = $("aiSend");
    btn.disabled = true;
    try {
      const r = await api("POST", "/api/ai/prompt", { result_id: current.id, question: (q || "").trim() });
      await NC.copyText(r.text);
      toast("📋 Вопрос и отчёт скопированы — в Claude нажмите ⌘V и отправьте", "ok", 7000);
      NC.openURL(CLAUDE_URL);
    } catch (e) {
      toast("Не получилось: " + e.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  function render() {
    const res = current;
    $("aiCtx").textContent = res ? "по тесту «" + ({ ping: "Пинг", speed: "Скорость", full: "Общий" }[res.mode] || res.mode) +
      "» от " + NC.R.dateText(res.started_at) : "";
    const chips = $("aiChips");
    chips.textContent = "";
    if (!res) return;
    (CHIPS[res.mode] || []).concat(CHIPS.common).forEach(q => {
      const b = h("button", "chip", q);
      b.type = "button";
      b.addEventListener("click", () => ask(q));
      chips.appendChild(b);
    });
  }

  function open() {
    current = currentResult();
    $("aiPanel").hidden = false;
    document.body.classList.add("ai-open");
    render();
    setTimeout(() => $("aiInput").focus(), 50);
  }
  function close() {
    $("aiPanel").hidden = true;
    document.body.classList.remove("ai-open");
  }

  function init() {
    $("aiFab").addEventListener("click", () => ($("aiPanel").hidden ? open() : close()));
    $("aiClose").addEventListener("click", close);
    $("aiForm").addEventListener("submit", e => { e.preventDefault(); ask($("aiInput").value); });
    $("aiInput").addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask($("aiInput").value); }
      if (e.key === "Escape") { e.stopPropagation(); close(); }
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && !$("aiPanel").hidden) { e.preventDefault(); close(); }
    }, true);
    setInterval(() => {
      const res = currentResult();
      $("aiFab").classList.toggle("hidden", !res);
      if (!$("aiPanel").hidden && res !== current) {
        if (!res) close(); else { current = res; render(); }
      }
    }, 700);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
