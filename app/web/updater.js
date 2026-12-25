/* NetPulse — обновление: проверка новых версий и установка файла .ncupdate прямо из окна, без перезапуска. */
(function () {
  "use strict";
  const NC = window.NC;
  const { $, api, toast, state } = NC;
  let busy = false;

  async function install(file) {
    if (busy || !file) return;
    if (!/\.ncupdate$/i.test(file.name)) { toast("Это не файл обновления NetPulse: нужен .ncupdate", "error"); return; }
    if (state.job && state.job.state === "running") { toast("Дождитесь окончания теста, потом обновим", "error"); return; }
    busy = true;
    const from = (state.info || {}).version;
    toast("Проверяю подпись и устанавливаю " + file.name + "…", null, 4000);
    try {
      const r = await NC.apiRaw("POST", "/api/update", await file.arrayBuffer());
      toast("Обновляю " + from + " → " + r.version + "…", "ok", 6000);
      await waitVersion(r.version);
    } catch (e) {
      toast("Обновление не установлено: " + e.message, "error", 9000);
    }
    busy = false;
  }

  async function waitVersion(v) {
    // программа перезапускается на новом коде за 1–2 с; ответила новой версией: перезагружаем страницу
    for (let i = 0; i < 60; i++) {
      await new Promise(r => setTimeout(r, 500));
      try {
        const info = await api("GET", "/api/info");
        if (!v || info.version === v) { location.reload(); return; }
      } catch (e) { /* сервер ещё перезапускается */ }
    }
    throw new Error("программа не ответила после обновления: закройте и откройте NetPulse");
  }

  function showStatus(st) {
    const el = $("updStatus");
    el.textContent = "";
    if (!st) return;
    if (st.error) { el.textContent = st.error; return; }
    if (!st.checked_at) { el.textContent = st.source ? "Ещё не проверялось" : ""; return; }
    const when = new Date(st.checked_at * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    if (st.available) {
      el.appendChild(document.createTextNode("Есть версия " + st.version + ", проверено " + when + " "));
      el.appendChild(NC.button("Обновить сейчас", null, async b => {
        b.disabled = true;
        try { const r = await api("POST", "/api/update/remote"); toast("Обновляю до " + (r.installed || r.version) + "…", "ok"); await waitVersion(r.installed || r.version); }
        catch (e) { toast("Не удалось: " + e.message, "error", 8000); b.disabled = false; }
      }, "primary"));
    } else el.textContent = "Установлена последняя версия, проверено " + when;
  }

  function render() {
    const i = state.info || {};
    const s = state.settings || {};
    if (document.activeElement !== $("updSource")) $("updSource").value = s.update_source || "";
    $("updAuto").checked = s.auto_update !== false;
    $("updVer").textContent = i.version ? "Сейчас " + i.version : "";
    const base = $("updBase");
    base.textContent = "";
    if (i.base_version && i.base_version !== i.version) {
      base.classList.remove("hidden");
      base.appendChild(document.createTextNode("Работает обновление " + i.version + " поверх приложения " + i.base_version + ". "));
      base.appendChild(NC.button("Вернуть встроенную версию", null, async () => {
        if (!await NC.ask("Вернуть версию " + i.base_version + "?", "Обновление " + i.version + " будет удалено. История и настройки останутся.", "Вернуть")) return;
        try { await api("POST", "/api/update/reset"); toast("Возвращаю встроенную версию…", "ok"); await waitVersion(i.base_version); }
        catch (e) { toast(e.message, "error"); }
      }, "link"));
    } else base.classList.add("hidden");
    api("GET", "/api/update/status").then(showStatus).catch(() => {});
  }

  const hasFiles = e => !state.phone && e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") >= 0;
  // Файл можно бросить в любое место окна: иначе браузер попытался бы открыть его как страницу.
  let depth = 0;
  const over = on => document.body.classList.toggle("dragging", on);
  window.addEventListener("dragenter", e => { if (hasFiles(e)) { depth++; over(true); } });
  window.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; over(false); } });
  window.addEventListener("dragover", e => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("drop", e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    over(false);
    install(e.dataTransfer.files[0]);
  });
  $("updPick").addEventListener("click", () => $("updFile").click());
  $("updFile").addEventListener("change", e => { install(e.target.files[0]); e.target.value = ""; });
  const src = $("updSource"), auto = $("updAuto");
  src.addEventListener("change", async () => {
    try {
      state.settings = await api("POST", "/api/settings", { update_source: src.value.trim() });
      if ((state.settings.update_source || "") !== src.value.trim()) toast("Источник не принят: нужен «владелец/репозиторий» или https-адрес", "error");
      else toast("Источник обновлений сохранён", "ok", 1500);
    } catch (e) { toast(e.message, "error"); }
  });
  auto.addEventListener("change", () => NC.saveSettings({ auto_update: auto.checked }, true));
  $("updCheck").addEventListener("click", async () => {
    $("updStatus").textContent = "Проверяю…";
    try { showStatus(await api("POST", "/api/update/check")); } catch (e) { $("updStatus").textContent = e.message; }
  });
  NC.renderUpdate = () => { if (!state.phone) render(); };
})();
