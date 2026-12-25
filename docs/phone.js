/* NetPulse — страница «только телефон»: замеры делает сам браузер, без Mac и без Python.
   Чего браузер не умеет (ping, температура, процессы, Wi-Fi), здесь нет: об этом сказано в разделе «О режиме». */
(function () {
  "use strict";
  const C = window.Charts, L = window.Look, $ = id => document.getElementById(id);
  const CF = "https://speed.cloudflare.com/", VERSION = document.documentElement.dataset.version || "";
  const known = v => typeof v === "number" && isFinite(v);

  /** Число и единица не расходятся по строкам, «Мбит/с» и «Wi-Fi» не рвутся посередине. */
  const glue = t => t.replace(/(бит|Б)\/с/g, "$1/\u2060с").replace(/Wi-Fi/g, "Wi-\u2060Fi").replace(/(\d) (мс|Мбит|[кМГ]?Б|с|мин|ч)(?![а-яёА-ЯЁ])/g, "$1\u00a0$2");
  function h(tag, cls) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    for (let i = 2; i < arguments.length; i++) {
      const x = arguments[i];
      if (Array.isArray(x)) x.forEach(y => y && e.appendChild(y));
      else if (x instanceof Node) e.appendChild(x);
      else if (x !== undefined && x !== null) e.appendChild(document.createTextNode(glue(String(x))));
    }
    return e;
  }
  function icon(name, cls) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS("http://www.w3.org/2000/svg", "use");
    s.setAttribute("class", "ic" + (cls ? " " + cls : ""));
    s.setAttribute("aria-hidden", "true");
    u.setAttribute("href", "#i-" + name);
    s.appendChild(u);
    return s;
  }
  function button(text, cls, fn, ic) {
    const b = h("button", "btn " + (cls || ""));
    b.type = "button";
    if (ic) b.appendChild(icon(ic));
    b.appendChild(h("span", null, text));
    b.addEventListener("click", fn);
    return b;
  }
  const put = (box, list) => { box.textContent = ""; [].concat(list).forEach(x => x && box.appendChild(x)); return box; };
  const num = (v, digits) => v.toFixed(digits).replace(".", ",");
  const msNum = v => (!known(v) ? "—" : v >= 10 ? String(Math.round(v)) : num(Math.round(v * 10) / 10, v % 1 ? 1 : 0).replace(",0", ""));
  const ms = v => (known(v) ? msNum(v) + "\u00a0мс" : "—");
  const mbNum = v => (!known(v) ? "—" : v >= 100 ? String(Math.round(v)) : num(v, 1));
  const mbps = v => (known(v) ? mbNum(v) + "\u00a0Мбит/с" : "—");
  const size = n => (n >= 1e9 ? num(n / 1e9, 2) + "\u00a0ГБ" : Math.max(1, Math.round(n / 1e6)) + "\u00a0МБ");
  const when = t => new Date(t).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  const plural = (n, a, b, c) => n + " " + (n % 10 === 1 && n % 100 !== 11 ? a : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? b : c);

  /* ---------------------------------------------------------------- статистика: те же формулы, что в программе на Mac */
  const clean = a => a.filter(known);
  function percentile(a, p) {
    const v = clean(a).sort((x, y) => x - y);
    if (!v.length) return null;
    const k = (v.length - 1) * p / 100, lo = Math.floor(k), hi = Math.ceil(k);
    return v[lo] + (v[hi] - v[lo]) * (k - lo);
  }
  const mean = a => { const v = clean(a); return v.length ? v.reduce((x, y) => x + y, 0) / v.length : null; };
  function jitter(a) {
    const v = clean(a);
    if (v.length < 2) return v.length ? 0 : null;
    let s = 0;
    for (let i = 1; i < v.length; i++) s += Math.abs(v[i] - v[i - 1]);
    return s / (v.length - 1);
  }
  const summary = a => ({ sent: a.length, recv: clean(a).length, median: percentile(a, 50), min: percentile(a, 0), max: percentile(a, 100), p95: percentile(a, 95), jitter: jitter(a) });
  /** Насколько растёт задержка, когда канал занят: буквы как в отчёте на Mac. */
  function grade(idle, loaded) {
    if (!known(idle) || !known(loaded)) return null;
    const d = loaded - idle;
    return d < 5 ? "A+" : d < 30 ? "A" : d < 60 ? "B" : d < 200 ? "C" : d < 400 ? "D" : "F";
  }

  /* ---------------------------------------------------------------- замеры */
  const sleep = (t, signal) => new Promise(done => {
    if (signal.aborted) { done(); return; }
    const end = () => { clearTimeout(id); signal.removeEventListener("abort", end); done(); }, id = setTimeout(end, t);
    signal.addEventListener("abort", end);
  });
  let serial = 0;
  const unique = () => "r=" + Date.now().toString(36) + (++serial).toString(36);
  /** Сигнал, который сработает от общей отмены или через t мс. */
  function limited(signal, t) {
    const own = new AbortController(), stop = () => own.abort(), id = setTimeout(stop, t);
    if (signal.aborted) own.abort();
    signal.addEventListener("abort", stop, { once: true });
    return { signal: own.signal, done: () => { clearTimeout(id); signal.removeEventListener("abort", stop); } };
  }
  /** Время от отправки запроса до первого байта ответа, мс. null: ответа нет. */
  async function latency(url, signal, timeout) {
    const lim = limited(signal, timeout || 4000), t0 = performance.now();
    try {
      const r = await fetch(url, { cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer", signal: lim.signal });
      const total = performance.now() - t0;
      await r.arrayBuffer();
      if (!r.ok) return null;
      // Точные отметки браузера: без очереди запросов и установки соединения. Запись появляется чуть позже ответа.
      const e = performance.getEntriesByName(url).pop();
      if (e && e.requestStart > 0 && e.responseStart > e.requestStart) {
        const work = (e.serverTiming || []).find(x => x.name === "cfSpeedEdge");      // время обработки на сервере к сети не относится
        return Math.max(0.1, e.responseStart - e.requestStart - (work ? work.duration : 0));
      }
      return total;
    } catch (e) {
      return null;
    } finally { lim.done(); performance.clearResourceTimings(); }
  }
  async function latencies(url, count, gap, signal, each) {
    const out = [];
    const first = await latency(url(), signal);       // первый запрос устанавливает соединение: его не считаем
    // Молчит и на второй раз: ждать по четыре секунды на каждый из двадцати замеров незачем.
    if (first === null && !signal.aborted) { out.push(await latency(url(), signal)); if (out[0] === null) return out; }
    for (let i = out.length; i < count && !signal.aborted; i++) {
      const v = await latency(url(), signal);
      if (signal.aborted) break;
      out.push(v);
      if (each) each(v, i + 1);
      await sleep(gap, signal);
    }
    return out;
  }

  const SILENCE = 5000;                 // столько без единого байта: связь пропала, а не замедлилась
  const WARMUP = 2000;                  // разгон соединения в среднюю скорость не входит
  /** Скачивание или отдача в несколько потоков. limit: сколько байт можно потратить. */
  async function stream(kind, seconds, limit, signal, tick) {
    const own = new AbortController(), stop = () => own.abort(), marks = [], errors = [], lat = [], t0 = performance.now();
    if (signal.aborted) own.abort();
    signal.addEventListener("abort", stop, { once: true });
    let bytes = 0, granted = 0, full = false, cut = false, heard = 0, alive = 0;      // heard: последний байт, alive: последний ответ на замер задержки
    const at = () => performance.now() - t0;
    const count = n => {
      bytes += n;
      heard = at();
      marks.push([heard, n]);
      if (bytes >= limit) { full = true; stop(); }
    };
    const rate = () => bytes / Math.max(0.3, at() / 1000);
    async function down() {
      let part = 1e6;
      while (!own.signal.aborted && granted < limit) {
        const ask = Math.min(part, limit - granted);
        granted += ask;
        const r = await fetch(CF + "__down?bytes=" + Math.round(ask) + "&" + unique(), { cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer", signal: own.signal });
        if (!r.ok) throw new Error(r.status === 429 ? "сервер просит подождать: слишком много тестов подряд" : "сервер ответил ошибкой " + r.status);
        const reader = r.body && r.body.getReader ? r.body.getReader() : null;
        if (reader) for (;;) { const x = await reader.read(); if (x.done) break; count(x.value.length); }
        else count((await r.arrayBuffer()).byteLength);
        part = Math.min(5e7, Math.max(1e6, rate()));        // следующая порция примерно на секунду
      }
    }
    const junk = kind === "up" ? new Blob([noise(4e6)]) : null;
    function send(n) {
      return new Promise((ok, fail) => {
        const x = new XMLHttpRequest();
        let seen = 0;
        x.open("POST", CF + "__up");
        x.upload.onprogress = e => { if (!own.signal.aborted && e.loaded > seen) { count(e.loaded - seen); seen = e.loaded; } };
        x.onload = () => (x.status >= 200 && x.status < 300 ? ok() : fail(new Error(x.status === 429 ? "сервер просит подождать: слишком много тестов подряд" : "сервер ответил ошибкой " + x.status)));
        x.onerror = () => fail(new Error("соединение оборвалось"));
        x.onabort = () => ok();
        own.signal.addEventListener("abort", () => x.abort(), { once: true });
        x.send(junk.slice(0, n, "text/plain;charset=UTF-8"));
      });
    }
    async function up() {
      let part = 6e4;       // начинаем с малого: на медленной отдаче крупный кусок целиком ушёл бы в буфер и счётчик соврал бы
      while (!own.signal.aborted && granted < limit) {
        const ask = Math.min(part, limit - granted);
        granted += ask;
        await send(Math.round(ask));
        part = Math.min(4e6, Math.max(6e4, rate() / 2));
      }
    }
    async function worker(fn) {
      let tries = 0;
      while (!own.signal.aborted && granted < limit) {
        try { await fn(); } catch (e) {
          if (own.signal.aborted) return;
          // Отказ сервера («слишком много запросов») приходит без разрешения читать ответ: браузер сообщает о нём как об обрыве.
          errors.push(e instanceof TypeError ? "сервер замера отказал в части запросов или связь прервалась" : e.message || String(e));
          if (++tries > 3) return;
          await sleep(400 * tries, own.signal);
        }
      }
    }
    async function ping() {
      await sleep(700, own.signal);
      while (!own.signal.aborted) {
        const v = await latency(CF + "__down?bytes=0&" + unique(), own.signal);
        if (own.signal.aborted) return;
        lat.push([at(), v]);
        if (v !== null) alive = at();
        await sleep(350, own.signal);
      }
    }
    const timer = setInterval(() => {
      tick(at(), marks, lat);
      if (at() - Math.max(heard, alive) > SILENCE && !own.signal.aborted) { cut = true; stop(); }
    }, 200), end = setTimeout(stop, seconds * 1000);
    const jobs = [];
    // Браузер держит с сервером не больше шести соединений: одно остаётся свободным для замера задержки.
    for (let i = 0; i < (kind === "up" ? 4 : 5); i++) jobs.push(worker(kind === "up" ? up : down));
    ping();
    await Promise.all(jobs);
        // Тишина в самом конце или все потоки сдались раньше срока: среднее по такому замеру ничего не значит.
    if (!full && !signal.aborted && (at() - Math.max(heard, alive) > SILENCE / 2 || (at() < seconds * 1000 - 500 && errors.length > 3))) cut = true;
    const total = cut ? Math.max(1, heard) : at();
    stop();
    clearInterval(timer); clearTimeout(end);
    signal.removeEventListener("abort", stop);
    const r = measure(marks, total, bytes, lat.filter(x => x[0] <= total), errors, full);
    r.cut = cut;
    return r;
  }
  /** Случайные данные: сжать их по дороге нельзя. */
  function noise(n) {
    const a = new Uint8Array(n);
    for (let i = 0; i < n; i += 65536) crypto.getRandomValues(a.subarray(i, Math.min(n, i + 65536)));
    return a;
  }
  function buckets(marks, from, to, width) {
    const n = Math.floor((to - from) / width + 0.3), out = new Array(Math.max(0, n)).fill(0);
    marks.forEach(m => { const i = Math.floor((m[0] - from) / width); if (m[0] >= from && i < n) out[i] += m[1]; });
    return out.map((b, i) => b * 8 / Math.min(width, to - from - i * width) / 1000);
  }
  function measure(marks, total, bytes, lat, errors, full) {
    const from = total > WARMUP * 1.8 ? WARMUP : total > 600 ? total * 0.3 : 0, sec = buckets(marks, from, total, 1000), half = buckets(marks, 0, total, 500);
    let used = 0;
    marks.forEach(m => { if (m[0] >= from) used += m[1]; });
    const avg = used > 0 ? used * 8 / Math.max(50, total - from) / 1000 : null;
    const loaded = lat.filter(x => x[0] >= Math.min(1000, total / 3)).map(x => x[1]);
    return {
      mbps: avg, peak: used > 0 ? Math.max.apply(null, sec.concat(avg)) : null, bytes: bytes, seconds: total / 1000,
      series: half.map((v, i) => [i / 2 + 0.25, Math.round(v * 10) / 10]), latency: summary(loaded), errors: errors.filter((e, i) => errors.indexOf(e) === i), limited: full,
    };
  }

  /* ---------------------------------------------------------------- серверы Amazon: те же города, что у многих игр */
  const REGIONS = [
    ["eu-central-1", "Франкфурт", "Германия", 1], ["eu-north-1", "Стокгольм", "Швеция", 1], ["eu-west-2", "Лондон", "Великобритания", 1], ["eu-west-3", "Париж", "Франция", 1],
    ["eu-south-1", "Милан", "Италия", 1], ["eu-west-1", "Дублин", "Ирландия", 1], ["me-central-1", "Дубай", "ОАЭ", 0], ["ap-south-1", "Мумбаи", "Индия", 0],
    ["us-east-1", "Вирджиния", "США", 1], ["us-west-2", "Орегон", "США", 0], ["sa-east-1", "Сан-Паулу", "Бразилия", 0], ["ap-southeast-1", "Сингапур", "Сингапур", 0],
    ["ap-northeast-1", "Токио", "Япония", 0], ["ap-southeast-2", "Сидней", "Австралия", 0],
  ];

  /* ---------------------------------------------------------------- память телефона */
  const store = {
    read(key, fallback) { try { const v = JSON.parse(localStorage.getItem(key)); return v === null ? fallback : v; } catch (e) { return fallback; } },
    write(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); return true; } catch (e) { return false; } },
  };
  // На этом же адресе живут и другие страницы: чужие или испорченные записи пропускаем.
  const side = x => !!x && typeof x === "object" && known(x.bytes) && !!x.latency && Array.isArray(x.errors);
  const good = r => !!r && typeof r === "object" && known(r.t) && (r.kind === "speed" ? side(r.down) && side(r.up) && !!r.idle :
    r.kind === "latency" && Array.isArray(r.rows) && r.rows.length > 0 && r.rows.every(x => x && x.st && typeof x.city === "string"));
  let list = [].concat(store.read("np.phone", [])).filter(good);
  function remember(r) {
    list = [r].concat(list).slice(0, 100);
    if (!store.write("np.phone", list)) toast("История не сохранилась: браузер не разрешает хранить данные (так бывает в частном режиме)", "error");
  }
  // Мобильный интернет (об этом сообщает только Android) и «Экономия трафика»: начинаем с экономного теста.
  const link = navigator.connection || {}, opt = Object.assign({ save: !!link.saveData || link.type === "cellular", far: false }, store.read("np.phone.opt", {}));
  const setOpt = o => { Object.assign(opt, o); store.write("np.phone.opt", opt); };

  /* ---------------------------------------------------------------- общие части экрана */
  function toast(text, cls) {
    const t = h("div", "toast " + (cls || ""), h("span", null, text));
    $("toasts").appendChild(t);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 350); }, 4200);
  }
  function tile(label, value, unit, sub, color) {
    const l = h("div", "lbl"), v = h("div", "val", value);
    if (color) { const d = h("i", "kdot"); d.style.background = color; l.appendChild(d); }
    l.appendChild(document.createTextNode(label));
    if (unit) v.appendChild(h("small", null, unit));
    return h("div", "tile", l, v, sub ? h("div", "sub", sub) : null);
  }
  const gradeEl = (g, small) => h("span", "grade " + (small ? "sm " : "") + "g-" + (g || "").replace("+", "p"), g || "—");
  function choice(label, items, value, fn) {
    const box = h("div", "seg");
    box.setAttribute("role", "radiogroup"); box.setAttribute("aria-label", label);
    const thumb = h("span", "thumb");
    const place = () => {
      const b = box.querySelector('[aria-checked="true"]');
      if (!b || !b.offsetWidth) return;
      thumb.style.width = b.offsetWidth + "px"; thumb.style.transform = "translateX(" + b.offsetLeft + "px)"; thumb.classList.add("on");
    };
    items.forEach(it => {
      const b = h("button", null, it[1]);
      b.type = "button"; b.setAttribute("role", "radio"); b.setAttribute("aria-checked", String(it[0] === value));
      b.addEventListener("click", () => { box.querySelectorAll("button").forEach(x => x.setAttribute("aria-checked", String(x === b))); place(); fn(it[0]); });
      box.appendChild(b);
    });
    box.appendChild(thumb);
    box.place = place;
    return box;
  }
  function toggle(title, note, value, fn) {
    const i = h("input", "sw");
    i.type = "checkbox"; i.checked = value;
    i.addEventListener("change", () => fn(i.checked));
    return h("label", "row", h("span", "row-t", title, note ? h("small", null, note) : null), i);
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast("Скопировано", "ok"); } catch (e) {
      const a = h("textarea", null, text);
      a.style.position = "fixed"; a.style.opacity = "0"; a.setAttribute("readonly", "");
      document.body.appendChild(a); a.select(); a.setSelectionRange(0, text.length);
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e2) { /* старый браузер */ }
      a.remove();
      toast(ok ? "Скопировано" : "Не удалось скопировать", ok ? "ok" : "error");
    }
  }
  function share(text) {
    if (!navigator.share) { copy(text); return; }
    navigator.share({ title: "NetPulse", text: text }).catch(e => { if (e && e.name !== "AbortError") copy(text); });
  }
  const shareRow = text => h("div", "btn-row", button(navigator.share ? "Поделиться" : "Скопировать", "", () => share(text), navigator.share ? "out" : "copy"));

  /* ---------------------------------------------------------------- один тест за раз */
  let job = null;           // { kind, stop, lock }
  async function run(kind, work) {
    if (job) return;
    if (navigator.onLine === false) { toast("Телефон не подключён к интернету", "error"); return; }
    const c = new AbortController();
    job = { kind: kind, stop: () => c.abort() };
    nav();
    try { if (navigator.wakeLock) job.lock = await navigator.wakeLock.request("screen"); } catch (e) { /* экран может погаснуть: тест прервётся */ }
    let error = null;
    try { await work(c.signal); } catch (e) { error = e; }
    if (job.lock) job.lock.release().catch(() => {});
    const why = job.why;
    job = null;
    nav();
    if (why) toast(why, "error"); else if (error) toast("Тест не получился: " + (error.message || error), "error");
  }
  // Свёрнутому браузеру система почти не даёт работать: цифры вышли бы неверными, поэтому тест останавливается.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && job) { job.why = "Тест остановлен: браузер свернули или экран погас"; job.stop(); }
    C.sleep(document.hidden);
  });
  window.addEventListener("offline", () => { if (job) { job.why = "Тест остановлен: пропал интернет"; job.stop(); } });

  /* ---------------------------------------------------------------- скорость */
  const speed = { live: null, last: null };
  const plan = () => (opt.save ? { down: 5, up: 5, dmax: 25e6, umax: 12e6 } : { down: 8, up: 6, dmax: 1e9, umax: 4e8 });
  function speedView() {
    const box = $("view-speed");
    if (speed.live) { put(box, speed.live.el); return; }
    const text = opt.save
      ? "Скачивание, отдача и задержка на этом устройстве. Не больше 40 МБ: на быстром интернете цифры выйдут ниже настоящих."
      : "Скачивание, отдача и задержка на этом устройстве. Тест расходует трафик: чем быстрее интернет, тем больше. При 100 Мбит/с это около 170 МБ.";
    const start = button(speed.last ? "Повторить" : "Начать тест", "primary big", startSpeed);
    start.id = "speedStart";
    const seg = choice("Сколько трафика можно потратить", [[false, "Точнее"], [true, "Экономно"]], opt.save, v => { setOpt({ save: v }); speedView(); });
    put(box, [h("div", "card hero", h("div", "hero-main", h("p", "hero-text", text), h("div", "opts", seg), h("div", "actions", start))), speed.last ? speedReport(speed.last) : null]);
    seg.place();
  }
  function liveSpeed() {
    const value = h("span", null, "—"), unit = h("span", "cap", "мс"), step = h("span", "run-step", "Задержка в покое"), time = h("span", "run-time num"), bar = h("i"), chart = h("div");
    const row = h("div", "facts"), facts = {};
    [["idle", "Задержка в покое"], ["down", "Скачивание"], ["up", "Отдача"], ["load", "Под нагрузкой"]].forEach(f => { facts[f[0]] = h("b", null, "—"); row.appendChild(h("div", "fact", h("span", null, f[1]), facts[f[0]])); });
    const cancel = button("Отмена", "big", () => job && job.stop());
    const el = h("div", "card", h("div", "lead", h("span", "big b48 num", value), unit), h("div", "bar t-blue progress", bar), h("div", "run-line", step, time), h("div", "run", chart), h("div", "run", row), h("div", "actions", cancel));
    let down = [], up = [];
    const draw = () => C.line(chart, {
      series: [{ name: "Скачивание", color: "var(--s1)", points: down }, { name: "Отдача", color: "var(--s2)", points: up }], height: 170, xFormat: x => Math.round(x) + " с", xMinStep: 1,
      tipX: x => num(x, 1) + " с от начала этапа", yFormat: v => C.fmtNum(v), tipY: v => mbps(v), ariaLabel: "Скорость по времени, Мбит/с", emptyText: "График появится, когда начнётся скачивание",
    });
    draw();
    return {
      el: el, facts: facts,
      stage(name, u) { step.textContent = name; unit.textContent = u; value.textContent = "—"; },
      value(v) { value.textContent = v; },
      progress(p, left) { bar.style.transform = "translateX(" + (-100 + Math.min(100, p * 100)) + "%)"; time.textContent = left > 0 ? "осталось " + Math.ceil(left) + " с" : ""; },
      points(kind, list) { if (kind === "down") down = list; else up = list; draw(); },
    };
  }
  function startSpeed() {
    run("speed", async signal => {
      const p = plan(), live = speed.live = liveSpeed(), all = 4 + p.down + p.up;
      show("speed");
      try {
        live.progress(0.01, all);
        const url = () => CF + "__down?bytes=0&" + unique(), idle = await latencies(url, 20, 80, signal, (v, n) => { live.value(msNum(v)); live.progress(4 * n / 20 / all, all - 4 * n / 20); });
        if (signal.aborted) return;
        if (!clean(idle).length) throw new Error("сервер замера не отвечает. Проверьте интернет или блокировщик рекламы");
        const res = { t: Date.now(), kind: "speed", save: opt.save, idle: summary(idle) };
        live.facts.idle.textContent = ms(res.idle.median);
        for (const kind of ["down", "up"]) {
          const before = kind === "down" ? 4 : 4 + p.down, secs = p[kind];
          live.stage(kind === "down" ? "Скачивание" : "Отдача", "Мбит/с");
          const r = await stream(kind, secs, kind === "down" ? p.dmax : p.umax, signal, (t, marks, lat) => {
            const from = Math.max(0, t - 1000), now = marks.reduce((s, m) => (m[0] >= from ? s + m[1] : s), 0) * 8 / Math.max(300, t - from) / 1000;
            live.value(mbNum(now));
            live.progress((before + Math.min(secs, t / 1000)) / all, all - before - t / 1000);
            live.points(kind, buckets(marks, 0, t, 500).map((v, i) => [i / 2 + 0.25, v]));
            const last = lat.length ? lat[lat.length - 1][1] : null;
            if (known(last)) live.facts.load.textContent = ms(last);
          });
          if (signal.aborted) return;
          res[kind] = r;
          if (r.cut) {
            res.cut = true;
            r.errors = [kind === "down" ? "связь пропала во время скачивания" : "связь пропала во время отдачи"];
            if (kind === "down") { res.up = Object.assign(measure([], 1, 0, [], [], false), { series: [] }); break; }
          }
          live.facts[kind].textContent = mbps(r.mbps);
        }
        if (!known(res.down.mbps) && !known(res.up.mbps)) throw new Error(res.down.errors[0] || res.up.errors[0] || "данные не пришли");
        const worst = Math.max(res.down.latency.median || 0, res.up.latency.median || 0) || null;
        res.loaded = worst; res.grade = res.cut ? null : grade(res.idle.median, worst);
        speed.last = res;
        remember(res);
      } finally { speed.live = null; if (view === "speed") speedView(); }
    });
  }
  const speedText = r => "NetPulse, замер с телефона " + when(r.t) + "\nСкачивание: " + mbps(r.down.mbps) + "\nОтдача: " + mbps(r.up.mbps) +
    "\nЗадержка (HTTP): " + ms(r.idle.median) + " в покое, " + ms(r.loaded) + " под нагрузкой" + (r.grade ? "\nBufferbloat: " + r.grade : "");
  function speedReport(r) {
    const loss = r.down.latency.sent + r.up.latency.sent - r.down.latency.recv - r.up.latency.recv;
    const tiles = h("div", "tiles", tile("Скачивание", mbNum(r.down.mbps), "Мбит/с", "пик " + mbps(r.down.peak), "var(--s1)"), tile("Отдача", mbNum(r.up.mbps), "Мбит/с", "пик " + mbps(r.up.peak), "var(--s2)"),
      tile("Задержка в покое", msNum(r.idle.median), "мс", "джиттер " + ms(r.idle.jitter)), tile("Под нагрузкой", msNum(r.loaded), "мс", "↓ " + ms(r.down.latency.median) + ", ↑ " + ms(r.up.latency.median)));
    const bloat = tile("Bufferbloat", "", null, "рост задержки, когда канал занят");
    bloat.querySelector(".val").appendChild(gradeEl(r.grade));
    tiles.appendChild(bloat);
    tiles.appendChild(tile("Потрачено", size(r.down.bytes + r.up.bytes), null, "↓ " + size(r.down.bytes) + ", ↑ " + size(r.up.bytes)));
    const chart = h("div"), notes = h("div", "stack");
    if (r.save) notes.appendChild(h("p", "muted small", "Экономный тест: на быстром интернете настоящая скорость выше."));
    if (r.down.limited && !r.save) notes.appendChild(h("p", "muted small", "Скачивание остановлено раньше: тест потратил 1 ГБ."));
    const errors = r.down.errors.concat(r.up.errors);
    if (errors.length) notes.appendChild(h("p", "small warn-t", "Во время теста были сбои: " + errors.filter((e, i) => errors.indexOf(e) === i).join("; ") + "."));
    if (loss > 0) notes.appendChild(h("p", "small warn-t", "Без ответа под нагрузкой: " + plural(loss, "запрос", "запроса", "запросов") + "."));
    notes.appendChild(h("p", "muted small", verdict(r)));
    const el = h("div", "card", h("div", "card-head", h("div", null, h("div", "headline", "Результат"), h("div", "muted small", when(r.t))), shareRow(speedText(r))), tiles, h("h3", null, "Скорость во времени"), chart, notes);
    C.line(chart, {
      series: [{ name: "Скачивание", color: "var(--s1)", points: r.down.series || [] }, { name: "Отдача", color: "var(--s2)", points: r.up.series || [] }], height: 170, xFormat: x => Math.round(x) + " с", xMinStep: 1,
      tipX: x => num(x, 1) + " с от начала этапа", yFormat: v => C.fmtNum(v), tipY: v => mbps(v), ariaLabel: "Скорость по времени, Мбит/с",
    });
    return el;
  }
  function verdict(r) {
    if (r.cut) return "Связь оборвалась, поэтому вывода о задержке нет: проверьте интернет и повторите замер.";
    if (!r.grade) return "Задержку под нагрузкой измерить не удалось.";
    if (r.grade === "A+" || r.grade === "A") return "Когда канал занят, задержка почти не растёт: игры и звонки не страдают от чужих загрузок.";
    if (r.grade === "B") return "Когда канал занят, задержка немного растёт. В динамичных играх это иногда заметно.";
    return "Когда канал занят, задержка сильно растёт: пока кто-то качает, игры и звонки будут подтормаживать. По Wi-Fi помогает ограничить скорость в роутере (SQM или QoS).";
  }

  /* ---------------------------------------------------------------- задержка */
  const lat = { live: null, last: null };
  function latencyView() {
    const box = $("view-latency");
    if (lat.live) { put(box, lat.live.el); return; }
    const start = button(lat.last ? "Повторить" : "Измерить", "primary big", startLatency);
    start.id = "latencyStart";
    const seg = choice("Какие города", [[false, "Ближние"], [true, "Все города"]], opt.far, v => { setOpt({ far: v }); });
    put(box, [h("div", "card hero", h("div", "hero-main",
      h("p", "hero-text", "Сколько идёт запрос до дата-центров Amazon в разных городах. Там же стоят серверы многих игр, поэтому видно, какой регион ближе."),
      h("p", "note", "Это HTTP-задержка, а не ping: браузер не умеет отправлять ICMP-пакеты. Она выше пинга в игре, обычно на несколько миллисекунд."),
      h("div", "opts", seg), h("div", "actions", start))), lat.last ? latencyReport(lat.last) : null]);
    seg.place();
  }
  function rowsEl(rows, live) {
    const top = C.niceMax(Math.max(10, Math.max.apply(null, rows.map(r => (r.st && known(r.st.median) ? r.st.median : 0)))));
    return h("div", "cities", rows.map(r => {
      const i = h("i"), st = r.st, ok = st && known(st.median), lost = st ? st.sent - st.recv : 0;
      i.style.transform = "translateX(" + (-100 + (ok ? st.median / top * 100 : 0)) + "%)";
      return h("div", "city", h("div", "ends", h("span", null, h("b", null, r.city), h("small", "muted", r.land)), h("span", "num " + (st && !ok ? "bad-t" : ""), ok ? ms(st.median) : st ? "нет ответа" : "…")),
        h("div", "bar t-green", i),
        ok && !live ? h("div", "tiny muted num", "от " + msNum(st.min) + " до " + ms(st.max) + ", джиттер " + ms(st.jitter) + (lost ? ", без ответа " + lost + " из " + st.sent : "")) : null);
    }));
  }
  function startLatency() {
    run("latency", async signal => {
      const rows = REGIONS.filter(r => opt.far || r[3]).map(r => ({ id: r[0], city: r[1], land: r[2], st: null })), total = rows.length;
      const list = h("div"), bar = h("i"), step = h("span", "run-step"), cancel = button("Отмена", "big", () => job && job.stop());
      lat.live = { el: h("div", "card", h("div", "bar t-blue progress", bar), h("div", "run-line", step), h("div", "run", list), h("div", "actions", cancel)) };
      const draw = () => {
        const n = rows.filter(r => r.st).length;
        put(list, rowsEl(rows, true));
        bar.style.transform = "translateX(" + (-100 + 100 * Math.max(0.02, n / total)) + "%)";
        step.textContent = "Готово " + n + " из " + total;
      };
      draw();
      show("latency");
      try {
        const queue = rows.slice();
        const worker = async () => {
          while (queue.length && !signal.aborted) {
            const r = queue.shift(), got = await latencies(() => "https://dynamodb." + r.id + ".amazonaws.com/ping?" + unique(), 10, 60, signal);
            if (signal.aborted) return;
            r.st = summary(got);
            draw();
          }
        };
        await Promise.all([worker(), worker(), worker()]);      // не больше трёх сразу: иначе запросы мешали бы друг другу
        if (signal.aborted) return;
        if (!rows.some(r => known(r.st.median))) throw new Error("ни один сервер не ответил. Проверьте интернет или блокировщик рекламы");
        rows.sort((a, b) => (known(a.st.median) ? a.st.median : 1e9) - (known(b.st.median) ? b.st.median : 1e9));
        lat.last = { t: Date.now(), kind: "latency", rows: rows };
        remember(lat.last);
      } finally { lat.live = null; if (view === "latency") latencyView(); }
    });
  }
  const latencyText = r => "NetPulse, HTTP-задержка с телефона " + when(r.t) + "\n" + r.rows.map(x => x.city + ": " + ms(x.st.median)).join("\n");
  function latencyReport(r) {
    const best = r.rows[0];
    return h("div", "card", h("div", "card-head", h("div", null, h("div", "headline", "Ближе всего " + best.city + ": " + ms(best.st.median)), h("div", "muted small", when(r.t))), shareRow(latencyText(r))),
      rowsEl(r.rows), h("p", "note", "Большое число: середина десяти замеров. Джиттер: насколько соседние замеры отличаются друг от друга. Первый запрос не считается: он устанавливает соединение."));
  }

  /* ---------------------------------------------------------------- история */
  function historyView() {
    const box = $("view-history");
    if (!list.length) { put(box, h("div", "card", h("h2", null, "Пока пусто"), h("p", "muted", "Здесь появятся замеры с этого устройства. Они хранятся только в этом браузере и никуда не отправляются."))); return; }
    const out = [], runs = list.filter(r => r.kind === "speed").slice(0, 30).reverse();
    if (runs.length > 1) {
      const chart = h("div");
      out.push(h("div", "card", h("h2", null, "Скорость по замерам"), chart));
      put(box, out);
      const pts = k => runs.map(r => [r.t, r[k].mbps]).filter(p => known(p[1]));
      C.line(chart, {
        series: [{ name: "Скачивание", color: "var(--s1)", points: pts("down"), markers: true }, { name: "Отдача", color: "var(--s2)", points: pts("up"), markers: true }], height: 170, snap: Infinity,
        xFormat: x => new Date(x).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }), tipX: when, yFormat: v => C.fmtNum(v), tipY: v => mbps(v), ariaLabel: "Скорость в разные дни, Мбит/с",
      });
    }
    const items = h("div", "past");
    list.forEach(r => {
      const main = r.kind === "speed" ? "↓ " + mbps(r.down.mbps) + " · ↑ " + mbps(r.up.mbps) : r.rows[0].city + " " + ms(r.rows[0].st.median);
      const body = h("div", "past-body"), d = h("details", null, h("summary", null, h("span", "grow", h("b", null, main), h("small", "muted", when(r.t) + (r.kind === "speed" ? " · скорость" + (r.save ? ", экономно" : "") : " · задержка"))), r.grade ? gradeEl(r.grade, true) : null), body);
      d.addEventListener("toggle", () => {
        if (!d.open || body.firstChild) return;
        const inner = r.kind === "speed" ? speedReport(r) : latencyReport(r);
        inner.classList.remove("card");
        body.appendChild(inner);
        body.appendChild(button("Удалить этот замер", "danger", () => { list = list.filter(x => x !== r); store.write("np.phone", list); forget(r); historyView(); }));
      });
      items.appendChild(d);
    });
    out.push(h("div", "card", h("div", "card-head", h("h2", null, plural(list.length, "замер", "замера", "замеров")), clearButton()), items, h("p", "note", "Хранится только в этом браузере, не больше ста последних замеров.")));
    put(box, out);
  }
  function forget(r) { if (speed.last === r) speed.last = null; if (lat.last === r) lat.last = null; }
  function clearButton() {
    let armed = 0;
    const b = button("Очистить", "", () => {
      if (!armed) { b.querySelector("span").textContent = "Точно удалить всё?"; b.classList.add("danger"); armed = setTimeout(() => { armed = 0; b.querySelector("span").textContent = "Очистить"; b.classList.remove("danger"); }, 4000); return; }
      clearTimeout(armed);
      list.forEach(forget);
      list = [];
      store.write("np.phone", list);
      historyView();
    });
    return b;
  }

  /* ---------------------------------------------------------------- о режиме */
  function aboutView() {
    const look = L.get(), range = h("input"), shown = h("span", "muted num");
    range.type = "range"; range.min = 0; range.max = 100; range.value = Math.round(look.transparency * 100); range.disabled = L.solid();
    range.setAttribute("aria-label", "Прозрачность");
    const paint = () => { range.style.setProperty("--p", range.value + "%"); shown.textContent = range.value + "%"; };
    range.addEventListener("input", () => { paint(); L.set({ transparency: range.value / 100 }); });
    paint();
    const theme = choice("Тема", [["auto", "Как в системе"], ["light", "Светлая"], ["dark", "Тёмная"]], look.theme, v => L.set({ theme: v }));
    const no = [
      ["scope", "Обычный ping и потери пакетов", "браузеру запрещено отправлять ICMP и UDP. Поэтому здесь HTTP-задержка, а потерь пакетов нет вовсе."],
      ["wifi", "Wi-Fi: сигнал, канал, соседние сети", "браузер не сообщает о сети ничего."],
      ["thermo", "Температура, мощность, частоты", "датчики телефона страницам недоступны."],
      ["apps", "Программы и процессы", "страница не видит, что ещё запущено на телефоне."],
    ];
    put($("view-about"), [
      h("div", "card form", h("h2", null, "Оформление"), h("div", "row wrap", h("span", "row-t", "Тема"), theme),
        h("div", "row wrap", h("span", "row-t", "Прозрачность"), shown, h("div", "slider full", icon("solid"), range, icon("dashed")), L.solid() ? h("p", "note full", "В настройках телефона включено «Понижение прозрачности».") : null),
        toggle("Анимация", "Плавные переходы. Выключается сама, если в телефоне включено «Уменьшение движения»", look.animated, v => L.set({ animated: v }))),
      h("div", "card", h("h2", null, "Чего здесь нет и почему"), h("ul", "why", no.map(x => h("li", null, icon(x[0]), h("div", null, h("b", null, x[1]), h("p", "muted small", x[2])))))),
      h("div", "card", h("h2", null, "Как увидеть всё"), h("p", "muted", "Полная версия работает на Mac: пинг игр, Wi-Fi, температура, процессы. С телефона её можно открыть через домашний Wi-Fi:"),
        h("ol", "steps-n", h("li", null, "Откройте NetPulse на Mac."), h("li", null, "Настройки → Телефон → включите доступ."), h("li", null, "Наведите камеру телефона на код с экрана Mac."))),
      h("div", "card", h("h2", null, "Куда идут запросы"), h("p", "muted", "Скорость измеряется на серверах Cloudflare, задержка на серверах Amazon. Они, как любой сайт, видят ваш IP-адрес. Больше страница никуда не обращается, ничего не собирает и не хранит вне этого браузера.")),
      h("p", "notice", "NetPulse " + VERSION + ", страница «только телефон»"),
    ]);
    theme.place();
  }

  /* ---------------------------------------------------------------- разделы */
  const TABS = [["speed", "Скорость", "gauge", speedView, "Замер с этого устройства", "blue"], ["latency", "Задержка", "globe", latencyView, "HTTP-задержка с этого устройства", "aqua"],
    ["history", "История", "clock", historyView, "Замеры этого устройства", "violet"], ["about", "О режиме", "info", aboutView, "Что умеет эта страница", null]];
  let view = "";
  function nav() {
    $("tabbar").querySelectorAll("button").forEach(b => {
      if (b.dataset.v === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
      b.classList.toggle("dot", !!job && job.kind === b.dataset.v);
    });
    // Пока идёт один тест, второй не начать: они мешали бы друг другу.
    ["speedStart", "latencyStart"].forEach(id => { const b = $(id); if (b) b.disabled = !!job; });
  }
  function show(id) {
    const t = TABS.find(x => x[0] === id) || TABS[0], changed = view !== t[0];
    view = t[0];
    $("pageTitle").textContent = t[1];
    $("pageSub").textContent = t[4];
    TABS.forEach(x => { const s = $("view-" + x[0]); s.classList.toggle("active", x === t); if (changed) s.classList.toggle("enter", x === t); });
    if (changed) { L.tint(t[5]); window.scrollTo(0, 0); store.write("np.phone.view", view); }
    t[3]();
    nav();
  }
  document.addEventListener("DOMContentLoaded", () => {
    TABS.forEach(t => {
      const b = h("button", null, icon(t[2]), h("span", null, t[1]));
      b.type = "button"; b.dataset.v = t[0];
      b.addEventListener("click", () => show(t[0]));
      $("tabbar").appendChild(b);
    });
    speed.last = list.find(r => r.kind === "speed") || null;
    lat.last = list.find(r => r.kind === "latency") || null;
    const last = store.read("np.phone.view", "speed");
    show(typeof last === "string" ? last : "speed");
    if (!window.fetch || !window.AbortController || !window.crypto || typeof Blob === "undefined") toast("Этот браузер слишком старый для замеров", "error");
    window.addEventListener("resize", () => document.querySelectorAll(".seg").forEach(s => s.place && s.place()));
  });
})();
