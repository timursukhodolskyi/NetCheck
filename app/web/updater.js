/* NetCheck — установка обновления .ncupdate прямо из окна: перетащить файл или выбрать. Без перезапуска окна. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state, h } = NC;
  let busy = false;

  async function install(file) {
    if (busy || !file) return;
    if (!/\.ncupdate$/i.test(file.name)) { toast("Это не файл обновления NetCheck (нужен .ncupdate)", "error"); return; }
    if (state.job && state.job.state === "running") { toast("Дождитесь окончания теста — потом обновим", "error"); return; }
    busy = true;
    const from = (state.info || {}).version;
    toast("📦 Проверяю подпись и устанавливаю " + file.name + "…", null, 4000);
    try {
      const r = await NC.apiRaw("POST", "/api/update", await file.arrayBuffer());
      toast("✨ Обновляю " + from + " → " + r.version + "…", "ok", 6000);
      await waitVersion(r.version);
    } catch (e) {
      toast("Обновление не установлено: " + e.message, "error", 9000);
    }
    busy = false;
  }

  async function waitVersion(v) {
    // сервер перезапускается на новом коде (1–2 с); как только ответит новой версией — перезагружаем страницу
    for (let i = 0; i < 60; i++) {
      await new Promise(r => setTimeout(r, 500));
      try {
        const info = await api("GET", "/api/info");
        if (!v || info.version === v) { location.reload(); return; }
      } catch (e) { /* сервер ещё перезапускается */ }
    }
    throw new Error("сервер не вернулся после обновления — закройте и откройте NetCheck");
  }

  function showStatus(st) {
    const el = $("updStatus");
    el.textContent = "";
    if (!st) return;
    if (st.error) { el.textContent = st.error; return; }
    if (!st.checked_at) { el.textContent = st.source ? "ещё не проверялось" : ""; return; }
    const when = new Date(st.checked_at * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    if (st.available) {
      el.appendChild(document.createTextNode("Есть версия " + st.version + " (проверено " + when + ") "));
      const b = h("button", "btn primary", "Обновить сейчас");
      b.type = "button";
      b.addEventListener("click", async () => {
        b.disabled = true;
        try { const r = await api("POST", "/api/update/remote"); toast("✨ Обновляю до " + (r.installed || r.version) + "…", "ok"); await waitVersion(r.installed || r.version); }
        catch (e) { toast("Не удалось: " + e.message, "error", 8000); b.disabled = false; }
      });
      el.appendChild(b);
    } else el.textContent = "Установлена последняя версия (проверено " + when + ")";
  }

  function render() {
    const i = state.info || {};
    const s = state.settings || {};
    if (document.activeElement !== $("updSource")) $("updSource").value = s.update_source || "";
    $("updAuto").checked = s.auto_update !== false;
    $("updVer").textContent = i.version ? "сейчас v" + i.version : "";
    const base = $("updBase");
    const sig = (i.base_version || "") + "|" + (i.version || "");
    if (base.dataset.sig === sig) return;   // не пересоздаём кнопку каждые 2 с: клик по ней мог пропасть
    base.dataset.sig = sig;
    base.textContent = "";
    if (i.base_version && i.base_version !== i.version) {
      base.classList.remove("hidden");
      base.appendChild(document.createTextNode("Работает обновление v" + i.version + " поверх приложения v" + i.base_version + ". "));
      const b = h("button", "btn link", "Вернуть встроенную версию");
      b.type = "button";
      b.addEventListener("click", async () => {
        if (!window.confirm("Удалить обновление и вернуться к версии " + i.base_version + "?")) return;
        try { await api("POST", "/api/update/reset"); toast("Возвращаю встроенную версию…", "ok"); await waitVersion(i.base_version); }
        catch (e) { toast(e.message, "error"); }
      });
      base.appendChild(b);
    } else base.classList.add("hidden");
  }

  function init() {
    $("updFile").addEventListener("change", e => { install(e.target.files[0]); e.target.value = ""; });
    const drop = $("updDrop");
    // файл можно бросить в любое место окна (иначе WKWebView попытается открыть его как страницу)
    let depth = 0;
    window.addEventListener("dragenter", e => { if (hasFiles(e)) { depth++; document.body.classList.add("dragging"); } });
    window.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("dragging"); } });
    window.addEventListener("dragover", e => { if (hasFiles(e)) e.preventDefault(); });
    window.addEventListener("drop", e => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      document.body.classList.remove("dragging");
      install(e.dataTransfer.files[0]);
    });
    drop.addEventListener("click", e => { if (e.target === drop) $("updFile").click(); });
    const src = $("updSource"), auto = $("updAuto");
    src.addEventListener("change", async () => {
      try {
        state.settings = await api("POST", "/api/settings", { update_source: src.value.trim() });
        if ((state.settings.update_source || "") !== src.value.trim()) toast("Источник не принят: нужен «владелец/репозиторий» или https-адрес", "error");
        else toast("Источник обновлений сохранён", "ok", 1500);
      } catch (e) { toast(e.message, "error"); }
    });
    auto.addEventListener("change", async () => {
      try { state.settings = await api("POST", "/api/settings", { auto_update: auto.checked }); } catch (e) { toast(e.message, "error"); }
    });
    $("updCheck").addEventListener("click", async () => {
      $("updStatus").textContent = "Проверяю…";
      try { showStatus(await api("POST", "/api/update/check")); } catch (e) { $("updStatus").textContent = e.message; }
    });
    render();
    api("GET", "/api/update/status").then(showStatus).catch(() => {});
    setInterval(() => { if (state.view === "settings") render(); }, 2000);
  }
  const hasFiles = e => e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") >= 0;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  NC.renderUpdate = render;
})();
