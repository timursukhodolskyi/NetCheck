/* NetPulse — «Телефон»: доступ с телефона в той же сети. На Mac: включить, показать QR-код и одноразовый код, отключить.
   На телефоне: отключить этот телефон и что поставить на экран «Домой». */
(function () {
  "use strict";
  const NC = window.NC, { h, $, api, toast, state, button, icon } = NC;
  const root = $("setPhone");
  let lan = null, timer = 0, open = false, sig = "", face = null, welcomed = null;

  const ago = t => window.NC.system.ago(t * 1000);
  const note = text => h("p", "note", text);
  function rowOf(title, small, control) {
    const r = h("div", "row"), t = h("span", "row-t", title);
    if (small) t.appendChild(h("small", null, small));
    r.appendChild(t);
    if (control) r.appendChild(control);
    return r;
  }
  function heading(text) { root.textContent = ""; root.appendChild(h("h2", null, text)); }

  /* ---------------------------------------------------------------- на Mac */
  const STATE = {
    off: "Откройте NetPulse на телефоне в той же сети Wi-Fi: на нём видны показатели этого Mac, а тесты запускаются здесь.",
    on: "Включён. Страница открывается только подключённым телефонам и только в этой сети.",
    offline: "Mac не подключён к домашней сети. Доступ появится сам, когда связь вернётся.",
    public: "Здесь доступ не включается: у Mac внешний адрес, и страницу было бы видно из интернета.",
    paused: "Mac сейчас в другой сети, поэтому доступ приостановлен. Дома он включится сам.",
    error: "Не получилось включить",
  };
  async function act(action, extra) {
    try { apply(await api("POST", "/api/lan", Object.assign({ action: action }, extra))); return true; } catch (e) { toast("Не получилось: " + e.message, "error"); load(); return false; }
  }
  async function load() {
    clearTimeout(timer);
    if (state.phone || state.view !== "settings" || !NC.awake()) return;
    try { apply(await api("GET", "/api/lan")); } catch (e) { root.textContent = ""; root.appendChild(h("h2", null, "Телефон")); root.appendChild(note("Недоступно: " + e.message)); }
    clearTimeout(timer);
    // Пока открыт QR-код, важна каждая секунда: телефон вот-вот подключится. В остальное время достаточно узнавать, кто на связи.
    if (state.view === "settings" && NC.awake()) timer = setTimeout(load, lan && lan.door ? 1000 : 6000);
  }
  function apply(v) {
    lan = v;
    if (v.welcomed && v.welcomed !== welcomed) { toast("Подключён " + v.welcomed, "ok", 5000); if (face) NC.closeSheet(); }
    welcomed = v.welcomed;
    if (face) { if (v.door) face(v.door); else if (open) { face(null); } }
    const now = JSON.stringify([v.enabled, v.state, v.error, v.url, (v.devices || []).map(d => [d.id, d.name, d.online, Math.round((d.seen || 0) / 60)])]);
    if (now === sig) return;
    sig = now;
    draw(v);
  }
  function draw(v) {
    const kept = document.activeElement && root.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    heading("Телефон");
    const sw = h("input", "sw"), row = h("label", "row"), t = h("span", "row-t", "Доступ с телефона");
    sw.type = "checkbox"; sw.checked = !!v.enabled; sw.dataset.k = "sw";
    t.appendChild(h("small", null, (STATE[v.state] || "") + (v.state === "error" && v.error ? ": " + v.error : "")));
    sw.addEventListener("change", async () => { sw.disabled = true; sig = ""; await act(sw.checked ? "enable" : "disable"); });
    row.appendChild(t); row.appendChild(sw);
    root.appendChild(row);
    if (v.enabled && v.state === "paused") root.appendChild(rowOf("Разрешить и в этой сети", "Подключённые телефоны смогут открыть страницу и здесь. Включайте только в сети, которой доверяете", key(button("Разрешить", null, () => { sig = ""; act("trust"); }), "trust")));
    if (v.enabled && v.state === "on") {
      root.appendChild(rowOf("Подключить телефон", "Покажет QR-код и одноразовый код на несколько минут", key(button("Показать код", "qr", door, "primary"), "door")));
      if (v.url) root.appendChild(rowOf("Адрес для подключённых телефонов", "Может измениться, если роутер выдаст Mac другой адрес: тогда подключите телефон заново", h("b", "num addr", v.url.replace(/^http:\/\//, ""))));
    }
    (v.devices || []).forEach(d => {
      root.appendChild(rowOf(d.name || "Телефон", d.online ? "Сейчас на связи" : "Заходил " + ago(d.seen || d.added), key(button("Отключить", null, async () => {
        if (await NC.ask("Отключить " + (d.name || "телефон") + "?", "Страница на нём сразу перестанет открываться. Подключить снова можно по новому коду.", "Отключить", true)) { sig = ""; act("forget", { id: d.id }); }
      }), "d" + d.id)));
    });
    if ((v.devices || []).length > 1) {
      const r = h("div", "row"), b = button("Отключить все телефоны", null, async () => {
        if (await NC.ask("Отключить все телефоны?", "Каждый придётся подключать заново.", "Отключить все", true)) { sig = ""; act("forget_all"); }
      }, "link danger");
      r.appendChild(key(b, "all"));
      root.appendChild(r);
    }
    if (v.enabled) {
      const d = h("details", "more"), ul = h("ul", "dots");
      d.appendChild(h("summary", null, "Если телефон не открывает страницу"));
      ["Телефон и Mac должны быть в одной сети Wi-Fi. Гостевая сеть обычно не пускает устройства друг к другу.",
        "Если macOS спросит, принимать ли входящие подключения для Python, разрешите. Проверить можно в «Системных настройках»: Сеть, Брандмауэр.",
        "Mac не должен спать, а NetPulse должен быть открыт, хотя бы в строке меню.",
        "Пустая страница на телефоне значит, что доступ для него закрыт: подключите его заново по QR-коду."].forEach(x => ul.appendChild(h("li", null, x)));
      d.appendChild(ul);
      root.appendChild(d);
      root.appendChild(note("Внутри вашей сети данные идут без шифрования, поэтому не включайте доступ в чужих и открытых сетях. С телефона нельзя выключить программу, поставить обновление, удалить историю и записать что-либо на Mac."));
    }
    if (kept) { const e = root.querySelector('[data-k="' + kept + '"]'); if (e) e.focus({ preventScroll: true }); }
  }
  const key = (b, k) => { b.dataset.k = k; return b; };

  function qrPicture(rows) {
    const NS = "http://www.w3.org/2000/svg", n = rows.length, s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    let d = "";
    rows.forEach((r, y) => { for (let x = 0; x < n; x++) if (r[x] === "1") { let w = 1; while (r[x + w] === "1") w++; d += "M" + (x + 4) + " " + (y + 4) + "h" + w + "v1h-" + w + "z"; x += w; } });
    s.setAttribute("viewBox", "0 0 " + (n + 8) + " " + (n + 8)); s.setAttribute("class", "qr"); s.setAttribute("role", "img");
    s.setAttribute("aria-label", "QR-код для подключения телефона"); s.setAttribute("shape-rendering", "crispEdges");
    p.setAttribute("d", d);
    s.appendChild(p);
    return s;
  }
  /** Лист с QR-кодом. Код одноразовый: после входа одного телефона лист закрывается сам. */
  async function door() {
    if (!await act("open") || !lan || !lan.door) { if (lan && !lan.door) toast("Код не появился: " + (STATE[lan.state] || "попробуйте ещё раз"), "error"); return; }
    open = true;
    NC.sheet("Подключить телефон", box => {
      const cols = h("div", "qr-cols"), pic = h("div", "qr-box"), side = h("div", "stack"), code = h("div", "qr-code num"), left = h("p", "muted small num");
      const steps = h("ol", "steps-n");
      ["Подключите телефон к той же сети Wi-Fi, что и Mac.", "Наведите камеру телефона на код и откройте ссылку.", "Телефон подключится сам, а это окно закроется."].forEach(x => steps.appendChild(h("li", null, x)));
      side.appendChild(steps);
      const hand = h("div"), addr = h("b", "num addr");
      hand.appendChild(h("p", "muted small", "Не получается навести камеру? Откройте на телефоне этот адрес и введите код:"));
      hand.appendChild(addr); hand.appendChild(code);
      side.appendChild(hand); side.appendChild(left);
      const again = button("Показать новый код", null, () => act("open"), "primary");
      side.appendChild(again);
      cols.appendChild(pic); cols.appendChild(side);
      box.appendChild(cols);
      let shown = "";
      face = d => {
        const live = !!d;
        again.hidden = live;
        cols.classList.toggle("over", !live);
        if (!live) { left.textContent = "Время вышло. Код больше не действует."; return; }
        if (shown !== d.url) { shown = d.url; pic.textContent = ""; pic.appendChild(qrPicture(d.qr)); addr.textContent = d.url.replace(/^http:\/\//, "").replace(/\/p\/.*$/, ""); }
        code.textContent = d.code ? d.code.replace(/(\d{4})(\d{4})/, "$1 $2") : "Попытки кончились: покажите новый код";
        left.textContent = "Действует ещё " + Math.floor(d.left / 60) + ":" + String(d.left % 60).padStart(2, "0") + ", для одного телефона";
      };
      face(lan.door);
    }, () => { face = null; open = false; api("POST", "/api/lan", { action: "close" }).then(apply).catch(() => {}); });
    load();
  }

  /* ---------------------------------------------------------------- на самом телефоне */
  function drawPhone() {
    heading("Этот телефон");
    root.appendChild(rowOf((state.info && state.info.device) || "Телефон", "Подключён к Mac. Показатели и тесты идут на Mac, а не на телефоне", button("Отключить", null, async () => {
      if (!await NC.ask("Отключить этот телефон?", "Страница перестанет открываться. Подключить снова можно по новому коду с Mac.", "Отключить", true)) return;
      state.leaving = true;
      try { await api("POST", "/api/phone/forget"); NC.revoked(); } catch (e) { if (!state.revoked) { state.leaving = false; toast("Не получилось: " + e.message, "error"); } }
    })));
    const d = h("details", "more"), ul = h("ul", "dots");
    d.appendChild(h("summary", null, "Поставить на экран «Домой»"));
    ["iPhone: в Safari нажмите «Поделиться», затем «На экран „Домой“».", "Android: в Chrome откройте меню и выберите «Добавить на главный экран».",
      "Ярлык может попросить войти ещё раз: откройте на Mac «Настройки», «Телефон», «Показать код» и введите код."].forEach(x => ul.appendChild(h("li", null, x)));
    d.appendChild(ul);
    root.appendChild(d);
    root.appendChild(note("Тема, прозрачность и анимация на этом телефоне свои. Настройки проверок общие с Mac."));
  }

  NC.renderPhone = () => { if (state.phone) drawPhone(); else { sig = ""; load(); } };
  NC.closePhone = () => { clearTimeout(timer); if (face) NC.closeSheet(); };
  NC.page("settings", { show: () => { if (!state.phone) load(); } });
})();
