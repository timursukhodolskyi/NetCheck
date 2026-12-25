#!/usr/bin/env node
/* Проверка интерфейса настоящим браузером: щелчки, клавиши, тесты, телефон, вёрстка.
     node tests/ui/ui.js <порт> [часть названия]
   На порту должна работать симуляция: python3 tests/sim/run_sim.py --port 8770 --token dev
   Обычно всё это запускает tests/test_ui.py. Снимки неудач — в папке из переменной UI_SHOTS. */
const path = require("path");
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
  for (const s of steps) if (!ONLY || s[0].includes(ONLY)) await run(s);
  await browser.close();
  console.log(failed ? "не прошло: " + failed : "всё прошло");
  process.exit(failed ? 1 : 0);
})();
