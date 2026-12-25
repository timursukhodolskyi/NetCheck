#!/usr/bin/env node
/* Проверка интерфейса настоящим браузером: щелчки, клавиши, тесты, телефон, вёрстка.
     node tests/ui/ui.js <порт> [часть названия]
   На порту должна работать симуляция: python3 tests/sim/run_sim.py --port 8770 --token dev
   Обычно всё это запускает tests/test_ui.py. Снимки неудач — в папке из переменной UI_SHOTS.
   UI_SIM_NET — файл, которым симуляция «теряет связь» (см. run_sim.py). Без него шаг про обрыв пропускается. */
const path = require("path"), fs = require("fs");
const { chromium } = require("playwright");
const layout = require(path.join(__dirname, "layout.js"));

const [, , PORT, ONLY] = process.argv, HOME = "http://127.0.0.1:" + PORT;
const SECTIONS = "overview network ping speed full monitor history cpu gpu memory disk power temperature programs settings".split(" ");
const REPORT = ["Выводы и советы", "Пинг игр во время скачивания и отдачи", "Пинг до игровых серверов", "Скорость: Cloudflare", "Скорость: Apple networkQuality",
  "Wi-Fi", "Что потянет интернет", "Подключение", "Подробный разбор"];
const steps = [], notes = [];
const step = (name, run) => steps.push([name, run]);
const must = (cond, what) => { if (!cond) throw new Error(what); };
let browser;

/** Новое окно: ширина меньше 700 — это телефон. Ошибки консоли собираются отовсюду. */
async function open(url, width, theme, height) {
  const phone = width < 700;
  const page = await (await browser.newContext({ viewport: { width: width, height: height || (phone ? 800 : 780) }, colorScheme: theme || "light", hasTouch: phone, isMobile: phone,
    permissions: ["clipboard-read", "clipboard-write"] })).newPage();
  page.on("pageerror", e => notes.push("ошибка на странице: " + e.message));
  page.on("console", m => { if (/error|warning/.test(m.type()) && !page.expected) notes.push("консоль: " + m.text()); });
  await page.goto(url);
  await page.waitForFunction(() => window.NC && NC.state && NC.state.info);
  await page.waitForTimeout(600);
  return page;
}
const own = (width, theme) => open(HOME + "/?t=dev", width || 1000, theme);
const show = async (page, id, ms) => { await page.evaluate(v => NC.showView(v), id); await page.waitForTimeout(ms || 700); };
const api = (page, method, url, body) => page.evaluate(([m, u, b]) => NC.api(m, u, b), [method, url, body]);
const state = async page => (await api(page, "GET", "/api/status?v=0")).state;
const words = (page, sel) => page.evaluate(s => document.querySelector(s).innerText.replace(/\u2060/g, "").replace(/\u00a0/g, " "), sel);
const toast = page => page.evaluate(() => ([...document.querySelectorAll(".toast")].pop() || {}).innerText || "");
async function until(what, check, seconds) {
  for (const end = Date.now() + (seconds || 5) * 1000; Date.now() < end; await new Promise(r => setTimeout(r, 200))) if (await check()) return;
  throw new Error("не дождались: " + what);
}
/** Замечания к вёрстке. Строки списков в движении на миг перекрываются: считается только то, что осталось и через полсекунды. */
async function flaws(page, touch) {
  const look = () => page.evaluate("(" + layout + ")(" + !!touch + ")"), first = await look();
  if (!first.length) return first;
  await page.waitForTimeout(700);
  const again = await look();
  return again.filter(x => first.includes(x));
}
const quick = async (page, id) => { await show(page, id); await page.locator("#hero-" + id + " .seg button", { hasText: "Быстрый" }).click(); await page.locator("#hero-" + id + " .btn.primary").click(); };

step("тест отменяется клавишей Esc и кнопкой, сразу запускается снова", async () => {
  const page = await own();
  await quick(page, "ping");
  await until("тест пошёл", async () => await state(page) === "running");
  await page.keyboard.press("Escape");
  await until("Esc отменил тест", async () => await state(page) === "cancelled");
  await page.locator("#hero-ping .btn.primary").click();
  await until("второй запуск", async () => await state(page) === "running");
  await page.getByRole("button", { name: "Отмена" }).first().click();
  await until("кнопка отменила тест", async () => await state(page) === "cancelled");
  await page.locator("#hero-ping .btn.primary").click();
  await until("третий запуск дошёл до конца", async () => await state(page) === "done", 60);
});

step("Esc сразу после «Начать» тоже отменяет: ответа о тесте ещё нет", async () => {
  const page = await own(), slow = async r => { await new Promise(f => setTimeout(f, 600)); await r.continue(); }, id = async () => (await api(page, "GET", "/api/status?v=0")).id;
  await page.route("**/api/start", slow);                  // запрос на запуск ещё в пути
  await quick(page, "ping");
  await page.waitForTimeout(100);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(800);
  await until("отменён, хотя запуск ещё не подтверждён", async () => await state(page) === "cancelled");
  await page.unroute("**/api/start");
  const first = await id();
  await page.waitForTimeout(700);
  await page.route("**/api/status*", slow);                // тест идёт, но страница об этом ещё не знает
  const started = page.waitForResponse(/api\/start/);
  await page.locator("#hero-ping .btn.primary").click();
  await started;
  await page.keyboard.press("Escape");
  await until("отменён, хотя страница ещё не видела теста", async () => await state(page) === "cancelled" && await id() !== first, 8);
});

step("общий тест доходит до отчёта", async () => {
  const page = await own();
  await quick(page, "full");
  await page.waitForTimeout(6000);
  const live = await words(page, "#view-full");
  must(/Отмена/.test(live) && /%/.test(live), "не видно хода теста");
  must((await api(page, "GET", "/api/system/now?viewer=ui&page=cpu&wait=0")).testing, "датчики не знают, что идёт тест");
  await until("тест закончился", async () => await state(page) !== "running", 150);
  await until("отчёт показан", async () => /Выводы и советы/.test(await words(page, "#view-full")));
  const report = await words(page, "#view-full"), lost = REPORT.filter(t => !report.includes(t));
  must(!lost.length, "в отчёте нет: " + lost.join(", "));
  must((await page.locator("#view-full .btn.primary").first().innerText()) === "Начать", "после теста нельзя начать новый");
  const cut = await page.evaluate(() => [...document.querySelectorAll("#view-full .db-row .lbl, #view-full .db-row .lbl small")].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent));
  must(!cut.length, "не видно целиком: " + cut.join("; "));
});

step("отчёт сохраняется текстом, JSON и картинкой, копируется", async () => {
  const page = await own();
  await show(page, "full", 1500);
  for (const name of ["Текст", "JSON", "Картинка"]) {
    await page.evaluate(() => document.querySelectorAll(".toast").forEach(t => t.remove()));
    await page.getByRole("button", { name: name }).first().click();
    await until("«" + name + "» сохранена", async () => /Сохранено/.test(await toast(page)), 10);
  }
  await page.getByRole("button", { name: "Копировать" }).first().click();
  await until("отчёт в буфере", async () => (await page.evaluate(() => navigator.clipboard.readText())).length > 400);
});

step("нет интернета, нет Wi-Fi: тест сам останавливается и называет одну причину", async () => {
  const file = process.env.UI_SIM_NET, page = await own();
  if (!file) { console.log("  пропущено: не задан UI_SIM_NET"); return; }
  try {
    for (const [net, head] of [["offline", "Нет интернета"], ["nowifi", "Mac не подключён к сети"]]) {
      fs.writeFileSync(file, net);
      await quick(page, "full");
      await until("тест пошёл", async () => await state(page) === "running");
      await until("тест сам остановился", async () => await state(page) === "done", 40);
      await until("причина в отчёте: " + head, async () => (await words(page, "#view-full")).includes(head));
      const text = await words(page, "#view-full");
      must(!/0,0 Мбит|Что потянет интернет/.test(text), "в отчёте выводы по нулям: " + net);
      must((text.match(/не ответил/g) || []).length < 3, "причина повторяется много раз: " + net);
      await show(page, "history", 1000);
      must((await page.locator("#histTable tbody tr").first().locator(".badge.bad").count()) === 1, "в истории нет пометки: " + net);
    }
  } finally { fs.rmSync(file, { force: true }); }
  await quick(page, "ping");
  await until("тест пошёл", async () => await state(page) === "running");
  await until("связь вернулась, тест обычный", async () => await state(page) === "done", 60);
  must(!/Нет интернета|не подключён к сети/.test(await words(page, "#view-ping")), "после возвращения связи отчёт прежний");
});

step("тема системы и ширина окна меняются при открытой странице", async () => {
  // Как в Chrome: если прочитать matches раньше события «change», этот объект событие уже не получит.
  const context = await browser.newContext({ viewport: { width: 1000, height: 780 }, colorScheme: "light" }), page = await context.newPage();
  await page.addInitScript(() => {
    const real = window.matchMedia.bind(window), made = [];
    let dark = false;
    window.matchMedia = q => {
      if (!/prefers-color-scheme/.test(q)) return real(q);
      const m = { seen: dark, fns: [], get matches() { m.seen = dark; return dark; }, addEventListener: (t, fn) => m.fns.push(fn) };
      made.push(m);
      return m;
    };
    window.flip = v => { dark = v; window.NC.showView(v ? "cpu" : "memory"); made.forEach(m => { if (m.seen !== dark) { m.seen = dark; m.fns.forEach(fn => fn({ matches: dark })); } }); };
  });
  await page.goto(HOME + "/?t=dev");
  await page.waitForFunction(() => window.NC && NC.state && NC.state.info);
  await page.waitForTimeout(500);
  for (const dark of [true, false]) {
    await page.evaluate(v => window.flip(v), dark);
    must(await page.evaluate(() => document.documentElement.dataset.theme) === (dark ? "dark" : "light"), "система стала " + (dark ? "тёмной" : "светлой") + ", а страница нет");
  }
  const place = () => page.evaluate(() => document.getElementById("progFind").parentNode.id || document.getElementById("progFind").parentNode.className);
  await show(page, "programs", 1500);
  const wide = await place();
  await page.setViewportSize({ width: 700, height: 780 });
  await until("поиск переехал к списку", async () => await place() === "view-programs");
  await page.setViewportSize({ width: 1000, height: 780 });
  await until("поиск вернулся в заголовок", async () => await place() === wide);
});

step("программа не отвечает: предупреждение появляется и само пропадает", async () => {
  const page = await own(), text = () => page.evaluate(() => document.body.innerText.replace(/\u2060|\u00a0/g, " "));
  page.expected = true;
  await page.route("**/api/**", r => r.abort());
  await until("предупреждение", async () => /Нет связи с программой NetPulse/.test(await text()), 15);
  await page.unroute("**/api/**");
  await until("предупреждение убрано", async () => !/Нет связи с программой NetPulse/.test(await text()), 15);
});

/** Ответ программы, подменённый на лету: так видно экраны, которые в симуляции сами не появятся. */
const fake = (page, url, change) => page.route(url, async r => { const a = await r.fetch(), v = await a.json().catch(() => null); await r.fulfill({ response: a, json: change(v || {}) }); });

step("датчики не собраны: раздел называет причину, а не ждёт вечно", async () => {
  const page = await own();
  await fake(page, "**/api/system/now**", () => ({ seq: 0, ready: false, available: false, error: "программа датчиков не собрана" }));
  for (const id of ["cpu", "gpu", "programs", "power", "overview"]) {
    await show(page, id, 900);
    const t = await words(page, "#view-" + id);
    must(/программа датчиков не собрана/.test(t) && !/Собираю данные|не сообщает/.test(t), id + ": " + t.slice(0, 200));
  }
});

step("монитор: обрыв и перерыв в замерах не выдаются за ответ", async () => {
  const page = await own(), now = Math.floor(Date.now() / 1000), pts = [];
  for (let i = 200; i > 0; i--) if (i < 80 || i > 120) pts.push([now - i * 60, i > 40 && i < 60 ? null : 20, i > 40 && i < 60 ? 100 : 0]);
  await fake(page, "**/api/monitor?**", v => Object.assign(v, { enabled: true, interval: 60, series: { "base:1.1.1.1": pts }, last: { "base:1.1.1.1": { t: now, ms: 20, loss: 0 } }, last_tick: now - 3 * 86400, trouble: "нет права записи" }));
  await show(page, "monitor", 1200);
  must(/нет права записи/.test(await words(page, "#monState")) && /Последний замер: \d+ [а-я]+/.test(await words(page, "#monState")), "шапка: " + await words(page, "#monState"));
  const svg = page.locator("#monChart svg").first();
  await svg.scrollIntoViewIfNeeded();
  const b = await svg.boundingBox(), said = new Set();
  for (let x = 60; x < b.width; x += 6) { await page.mouse.move(b.x + x, b.y + b.height / 2); said.add((await page.evaluate(() => document.querySelector("#monChart .tip").innerText)).replace(/\u2060|\u00a0/g, " ").match(/20 мс|нет ответа|нет данных/)?.[0]); }
  for (const t of ["20 мс", "нет ответа", "нет данных"]) must(said.has(t), "в подсказке не встретилось «" + t + "»: " + [...said].join(", "));
});

step("телефон: после пяти неверных кодов новый код можно получить тут же", async () => {
  const page = await own();
  await api(page, "POST", "/api/lan", { action: "enable" });
  await until("доступ включился", async () => (await api(page, "GET", "/api/lan")).state === "on");
  await show(page, "settings");
  await fake(page, "**/api/lan", v => { if (v.door && !page.fresh) Object.assign(v.door, { code: null, tries: 0 }); return v; });
  await page.getByRole("button", { name: /Показать код/ }).first().click();
  const again = page.getByRole("button", { name: "Показать новый код" });
  await again.waitFor({ state: "visible", timeout: 5000 });
  page.on("request", q => { if (q.method() === "POST" && /"open"/.test(q.postData() || "")) page.fresh = true; });
  await again.click();
  await until("новый код на экране", async () => /\d{4} \d{4}/.test(await words(page, ".qr-code")));
  await page.keyboard.press("Escape");
  await api(page, "POST", "/api/lan", { action: "disable" });
});

step("отменённый тест показывает измеренное и сохраняется после запуска другого", async () => {
  const page = await own();
  await quick(page, "speed");
  await until("пошла отдача", async () => ((await api(page, "GET", "/api/status?v=0")).steps || []).some(s => s.id === "down" && s.state === "done"), 40);
  const id = (await api(page, "GET", "/api/status?v=0")).id;
  await page.keyboard.press("Escape");
  await until("отменён", async () => await state(page) === "cancelled");
  await until("скорость скачивания видна", async () => /Скачивание\s*[\d,]+\s*Мбит/.test(await words(page, "#view-speed")));
  await api(page, "POST", "/api/start", { mode: "ping", settings: { profile: "quick" } });
  must((await page.evaluate(i => fetch("/api/report/" + i + ".txt?token=dev").then(r => r.status), id)) === 200, "отчёт отменённого теста пропал");
  await api(page, "POST", "/api/cancel");
  await until("второй отменён", async () => await state(page) === "cancelled");
});

step("открывается тот же раздел, что был", async () => {
  for (const [id, title] of [["memory", "Память"], ["overview", "Обзор"]]) {
    const page = await own();
    await show(page, id, 1500);
    const again = await own();
    must((await again.locator(".head h1").first().innerText()) === title, "вместо «" + title + "» открылся другой раздел");
  }
});

step("программы: сортировка, раскрытие, поиск", async () => {
  const page = await own(), names = () => page.evaluate(() => [...document.querySelectorAll("#view-programs .pr:not(.member)")]
    .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).map(e => e.querySelector(".nm").textContent).join());
  await show(page, "programs", 2500);
  const before = await names();
  await page.locator(".prog-head button", { hasText: "Память" }).click();
  await until("порядок сменился", async () => await names() !== before);
  await page.locator("#view-programs button.pr").first().click();
  await until("процессы раскрылись", async () => await page.locator("#view-programs .pr.member").count() > 0);
  await page.fill("#progQuery", "муз");
  await until("поиск", async () => await names() === "Музыка");
});

step("настройки запоминаются", async () => {
  const page = await own();
  await show(page, "settings");
  await page.locator("#setTheme button", { hasText: "Тёмная" }).click();
  await page.locator("#glassRange").fill("20");
  await page.selectOption("#setInterval", "5");
  await until("сохранено", async () => { const s = await api(page, "GET", "/api/settings"); return s.theme === "dark" && s.transparency === 0.2 && s.sys_interval === 5; });
  await page.reload();
  await page.waitForTimeout(1200);
  must(await page.evaluate(() => document.documentElement.dataset.theme) === "dark", "тема не пережила перезагрузку");
  await api(page, "POST", "/api/settings", { theme: "auto", transparency: 0.75, sys_interval: 2 });
});

[[360, "light"], [390, "dark"], [430, "light"], [782, "dark"], [860, "light"], [1000, "dark"], [1440, "light"]].forEach(([width, theme]) =>
  step("вёрстка " + width + " px, " + (theme === "dark" ? "тёмная" : "светлая") + " тема", async () => {
    const page = await own(width, theme), found = [];
    const look = async where => (await flaws(page, width < 700)).forEach(x => found.push(where + " — " + x));
    for (const id of SECTIONS) {
      await show(page, id, 900);
      await look(id);
    }
    await show(page, "speed");
    await page.getByText("Сервер:", { exact: false }).first().click();
    await page.waitForTimeout(1300);
    await look("выбор сервера");
    await page.keyboard.press("Escape");
    await show(page, "history", 900);
    await page.locator("#histClear").click();
    await page.waitForTimeout(500);
    await look("вопрос об очистке");
    must(!found.length, found.slice(0, 12).join("\n      "));
  }));

step("телефон: вход по ссылке, все разделы, отзыв доступа, вход по коду, отключение", async () => {
  const mac = await own(), lan = body => api(mac, "POST", "/api/lan", body);
  await lan({ action: "enable" });
  await until("доступ включился", async () => (await api(mac, "GET", "/api/lan")).state === "on");
  await lan({ action: "forget_all" });
  let door = (await lan({ action: "open" })).door;
  const phone = await open(door.url, 360, "light"), found = [];
  phone.expected = true;                                   // отказ после отзыва доступа — это и проверяем
  must(await phone.evaluate(() => NC.state.phone), "страница не поняла, что она на телефоне");
  for (const id of SECTIONS) {
    await show(phone, id, 700);
    (await flaws(phone, true)).forEach(x => found.push(id + " — " + x));
  }
  must(!found.length, found.slice(0, 12).join("\n      "));
  await lan({ action: "forget", id: (await api(mac, "GET", "/api/lan")).devices[0].id });
  await until("телефон узнал, что отключён", async () => /отключён/i.test(await phone.evaluate(() => document.body.innerText)), 12);
  door = (await lan({ action: "open" })).door;
  await phone.goto(door.url.replace(/\/p\/.*/, "/"));
  await phone.fill("input", "00000000".replace(/0/g, door.code[0] === "0" ? "1" : "0"));
  await phone.click("button");
  await until("неверный код отклонён", async () => /Осталось попыток/.test(await phone.evaluate(() => document.body.innerText)));
  await phone.fill("input", door.code.slice(0, 4) + " " + door.code.slice(4));
  await phone.click("button");
  await phone.waitForFunction(() => window.NC && NC.state && NC.state.info);
  await phone.waitForTimeout(600);
  await show(phone, "settings");
  await phone.getByRole("button", { name: "Отключить" }).click();
  await phone.waitForTimeout(400);
  await phone.locator(".modal button", { hasText: "Отключить" }).last().click();
  await until("телефона нет в списке", async () => !(await api(mac, "GET", "/api/lan")).devices.length);
  await lan({ action: "disable" });
});

step("история: удалить запись, открыть, очистить", async () => {
  const page = await own(), rows = () => page.locator("#histTable tbody tr").count();
  while ((await api(page, "GET", "/api/history")).items.length < 3) {         // шагу нужно несколько записей, кто бы их ни оставил
    await api(page, "POST", "/api/start", { mode: "ping", settings: { profile: "quick" } });
    await until("тест дошёл до конца", async () => await state(page) === "done", 60);
  }
  await page.reload();
  await page.waitForFunction(() => window.NC && NC.state && NC.state.info);
  await show(page, "history", 1200);
  const before = await rows();
  must(before > 1, "в истории мало записей: " + before);
  await page.locator("#histTable tbody tr").last().hover();
  await page.locator("#histTable tbody tr").last().getByRole("button", { name: /Удалить/ }).click();
  await page.waitForTimeout(400);
  await page.locator(".modal button", { hasText: "Удалить" }).last().click();
  await until("запись удалена", async () => await rows() === before - 1);
  await page.locator("#histTable tbody tr").first().click();
  await until("отчёт открылся", async () => (await words(page, "#history-result")).length > 300);
  await page.locator("#histBack").click();
  await page.route("**/api/history/*", async r => { const x = await r.fetch(), j = await x.json(); j.errors = [{ where: "networkQuality", message: "не ответил за 75 с" }]; await r.fulfill({ response: x, json: j }); });
  await page.locator("#histTable tbody tr").first().click();
  await until("ошибки шагов видны в отчёте", async () => /networkQuality: не ответил за 75 с/.test(await words(page, "#history-result")));
  await page.locator("#histBack").click();
  await page.evaluate(() => { Object.assign(NC.state.info, { data_dir: "/Users/someone/Library/Application Support/NetPulse", export_dir: "/Users/someone/Downloads" }); NC.showView("settings"); NC.showView("history"); });
  await page.waitForTimeout(900);
  for (const id of ["history", "settings"]) {
    await show(page, id, 600);
    const t = await page.evaluate(i => document.getElementById("view-" + i).textContent, id);
    must(!t.includes("someone") && t.includes("~/Library/Application Support/NetPulse"), "имя пользователя Mac видно на экране: " + id);
  }
  await show(page, "history");
  await page.locator("#histClear").click();
  await page.waitForTimeout(400);
  await page.locator(".modal button", { hasText: "Удалить всё" }).click();
  await until("история пуста", async () => await rows() === 0);
});

(async () => {
  browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  let failed = 0;
  const run = async ([name, body]) => {
    const t0 = Date.now(), old = new Set(browser.contexts());
    try {
      await body();
      const said = [...new Set(notes.splice(0))];
      must(!said.length, said.join("; "));
      console.log("✓ " + name + " (" + Math.round((Date.now() - t0) / 1000) + " с)");
    } catch (e) {
      failed++;
      console.log("✗ " + name + "\n      " + e.message.split("\n").slice(0, 14).join("\n"));
      if (process.env.UI_SHOTS) for (const c of browser.contexts()) if (!old.has(c)) for (const p of c.pages()) await p.screenshot({ path: path.join(process.env.UI_SHOTS, "ui-" + failed + ".png") }).catch(() => 0);
    }
    for (const c of browser.contexts()) if (!old.has(c)) await c.close();
  };
  for (const s of steps) if (!ONLY || new RegExp(ONLY).test(s[0])) await run(s);
  await browser.close();
  console.log(failed ? "не прошло: " + failed : "всё прошло");
  process.exit(failed ? 1 : 0);
})();
