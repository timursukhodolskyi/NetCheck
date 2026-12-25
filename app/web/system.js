/* NetPulse — показатели Mac: обзор, подключение, процессор, видеокарта, память, накопитель, энергия, температура, программы.
   Данные приходят по одному длинному запросу: программа отвечает, когда готов новый замер. Скрытое окно не спрашивает. */
(function () {
  "use strict";
  const NC = window.NC, C = window.Charts, h = NC.h, icon = NC.icon, put = NC.put;
  const { F, NB, comma, known, card, Num, Lead, Facts, Bar, Rate, AppList, appIcon, narrow } = window.Parts;

  /* ---------------------------------------------------------------- история показателей: по ней рисуются графики */
  const KEYS = ["cpu", "gpu", "memory", "disk_read", "disk_write", "net_down", "net_up", "t_cpu", "t_gpu", "watts", "battery"];
  const empty = () => { const o = { t: [] }; KEYS.forEach(k => { o[k] = []; }); return o; };
  const hist = { 180: empty(), 3600: null, 86400: null };
  let skew = null, interval = 2, testing = false, range = 180, charts = [], tiles = [];
  const clock = () => performance.now() / 1000 + (skew || 0);
  function sync(t, age) {
    const want = t + (age || 0) - performance.now() / 1000;
    skew = skew === null || Math.abs(want - skew) > 0.6 ? want : skew + (want - skew) * 0.1;
  }
  function push(s) {
    const H = hist[180], n = H.t.length;
    if (n && s.t <= H.t[n - 1]) return;
    H.t.push(s.t);
    KEYS.forEach(k => { const v = k === "battery" ? s.battery && s.battery.percent : s[k]; H[k].push(known(v) ? v : null); });
    let cut = 0;
    while (cut < H.t.length - 1 && H.t[cut + 1] < s.t - 215) cut++;
    if (cut > 20) { H.t.splice(0, cut); KEYS.forEach(k => H[k].splice(0, cut)); }
  }
  function source(r) {
    const glide = r === 180 && !testing && window.Look.motion();
    return Object.assign({}, hist[r] || empty(), { window: r, lag: glide ? interval * 2.15 : 0, gap: Math.max(r / 80, 14), now: clock });
  }
  /** Прошлое за выбранный период. Живые три минуты дополняются замерами, остальное перечитывается. */
  async function load(r, mine) {
    const live = r === 180, d = await NC.api("GET", "/api/system/history?range=" + r + "&m=" + (live ? KEYS : metrics()).join(","));
    if (mine !== turn || !Array.isArray(d.t)) return;
    const o = empty(), had = hist[180], last = d.t.length ? d.t[d.t.length - 1] : -Infinity;
    o.t = d.t.slice();
    KEYS.forEach(k => { o[k] = Array.isArray(d[k]) ? d[k].slice() : d.t.map(() => null); });
    if (live) had.t.forEach((t, i) => { if (t > last) { o.t.push(t); KEYS.forEach(k => o[k].push(had[k][i])); } });   // снимки, пришедшие, пока шёл запрос
    hist[r] = o;
    draw();
  }
  const metrics = () => Array.from(new Set([].concat.apply([], charts.map(c => c.o.series.map(s => s.key))))).concat(charts.length ? [] : ["cpu"]);
  let loadT = 0;
  function reload() {
    clearTimeout(loadT);
    if (range === 180 || !charts.length) return;
    const mine = turn;
    load(range, mine).catch(() => {}).then(() => { if (mine === turn) loadT = setTimeout(reload, range === 3600 ? 6000 : 60000); });
  }
  function draw() {
    if (!NC.awake()) return;
    const s = charts.length ? source(range) : null, live = tiles.length ? source(180) : null;
    charts.forEach(c => c.draw(s));
    tiles.forEach(t => t.plot.draw(live, 100));
  }
  function setRange(r) {
    if (r === range) return;
    range = r;
    if (r !== 180) hist[r] = null;                      // не показывать кривую прошлого периода
    charts.forEach(c => c.setRange(r));
    draw(); reload();
    NC.remember("chart_range", r);
  }
  const chart = o => new C.History(h("div"), Object.assign({ onRange: setRange }, o));

  /* ---------------------------------------------------------------- разделы */
  const missing = text => { const c = card(); const p = h("p", "none ic-line"); p.appendChild(icon("info")); p.appendChild(h("span", null, text)); c.appendChild(p); return c; };
  const LOST = "Показатели Mac недоступны: программа датчиков не собрана. Установите Command Line Tools и откройте NetPulse снова. Проверки сети работают и без них.";
  const show = (e, on) => { if (e.hidden === on) e.hidden = !on; };
  const VIEWS = {};

  /** Раздел с одним крупным числом и графиком. */
  function hero(cls, chartOptions) {
    const c = card(), lead = new Lead("b48"), ch = chart(chartOptions);
    c.appendChild(lead.el);
    c.appendChild(ch.box);
    return { el: c, lead: lead, chart: ch };
  }
  function factsCard(title) { const c = card("", title), f = new Facts(); c.appendChild(f.el); return { el: c, set: l => f.set(l) }; }

  VIEWS.cpu = root => {
    const top = hero("", { series: [{ key: "cpu", name: "", tone: "blue" }], maximum: 100, format: F.pct });
    const facts = factsCard(), cores = h("div", "grid2"), apps = new AppList("cpu");
    let made = "", bars = [];
    [top.el, facts.el, cores, apps.el].forEach(e => root.appendChild(e));
    function build(all, saving) {
      made = all.length + "|" + saving.join();
      cores.textContent = ""; bars = [];
      const fast = all.map((_, i) => i).filter(i => saving.indexOf(i) < 0);
      const part = (title, list) => {
        const c = card("", title);
        list.forEach((i, n) => {
          const r = h("div", "core"), b = new Bar("blue"), v = h("b");
          r.appendChild(h("span", null, String(n + 1))); r.appendChild(b.el); r.appendChild(v);
          c.appendChild(r);
          bars[i] = { b: b, v: v };
        });
        cores.appendChild(c);
      };
      cores.className = saving.length ? "grid2" : "stack";
      if (saving.length) { part("Быстрые ядра", fast); part("Экономичные ядра", saving); } else part("Ядра", fast);
    }
    return { charts: [top.chart], update: (s, r) => {
      const all = s.cores || [], saving = (r.mac && r.mac.efficiency) || [], split = saving.length > 0;
      top.lead.set(F.pct(s.cpu), "сейчас");
      facts.set([["Программы", F.pct(s.cpu_user)], ["Система", F.pct(s.cpu_system)],
        split && known(s.p_mhz) && ["Частота быстрых ядер", F.freq(s.p_mhz), "Средняя частота производительных ядер, пока они работают"],
        split && known(s.e_mhz) && ["Частота экономичных ядер", F.freq(s.e_mhz), "Средняя частота энергоэффективных ядер, пока они работают"],
        ["Температура", F.temp(s.t_cpu)],
        ["Средняя нагрузка", (s.loads || []).map(v => comma(v, 1)).join(" · ") || "—", "Сколько задач одновременно просили процессор: за 1, 5 и 15 минут. Больше " + all.length + " значит, что ядер не хватает"],
        ["Процессов", F.count(s.tasks)], ["Потоков", F.count(s.threads)]]);
      if (all.length && made !== all.length + "|" + saving.join()) build(all, saving);
      all.forEach((v, i) => { if (bars[i]) { bars[i].b.set(v); put(bars[i].v, F.pct(v)); } });
    }, apps: apps };
  };

  VIEWS.gpu = root => {
    const top = hero("", { series: [{ key: "gpu", name: "", tone: "orange" }], maximum: 100, format: F.pct });
    const none = missing("Видеокарта не сообщает о нагрузке"), facts = factsCard(), apps = new AppList("gpu");
    [none, top.el, facts.el, apps.el].forEach(e => root.appendChild(e));
    return { charts: [top.chart], update: (s, r) => {
      const has = known(s.gpu);
      show(none, !has); show(top.el, has); show(apps.el, has);
      top.lead.set(F.pct(s.gpu), "сейчас");
      facts.set([known(s.gpu_mhz) && ["Частота", F.freq(s.gpu_mhz), "Средняя частота, пока видеокарта работает"], known(s.gpu_watts) && ["Мощность", F.watts(s.gpu_watts)],
        ["Температура", F.temp(s.t_gpu)], ["Занято памяти", F.memory(s.gpu_mem)], ["Ядер", r.mac && r.mac.gpu_cores ? String(r.mac.gpu_cores) : "—"], ["Пик за час", F.pct(r.gpu_peak)]]);
    }, apps: apps };
  };

  VIEWS.memory = root => {
    const top = hero("", { series: [{ key: "memory", name: "", tone: "aqua" }], maximum: 100, format: F.pct });
    const split = card(), head = h("div", "card-head"), state = h("span", "mem-state small"), parts = h("div", "parts"), key = h("div", "part-key");
    const LIST = [["Программы", "mem_app", "aqua"], ["Система", "mem_wired", "yellow"], ["Сжатая", "mem_compressed", "pink"]];
    const cells = LIST.map(p => {
      const i = h("i", "t-" + p[2]), k = h("span", "dotted small t-" + p[2]), v = h("b", "num");
      k.appendChild(h("span", "muted", p[0])); k.appendChild(v);
      parts.appendChild(i); key.appendChild(k);
      return { i: i, v: v, key: p[1] };
    });
    head.appendChild(h("h2", null, "Чем занята память")); head.appendChild(state);
    split.appendChild(head); split.appendChild(parts); split.appendChild(key);
    const facts = factsCard(), apps = new AppList("memory");
    [top.el, split, facts.el, apps.el].forEach(e => root.appendChild(e));
    let mood = "";
    return { charts: [top.chart], update: s => {
      top.lead.set(F.pct(s.memory), "занято");
      cells.forEach(c => { c.i.style.width = (known(s[c.key]) && s.mem_total ? 100 * s[c.key] / s.mem_total : 0).toFixed(1) + "%"; put(c.v, F.memory(s[c.key])); });
      const now = !known(s.pressure) ? "" : s.pressure >= 4 ? "bad" : s.pressure >= 2 ? "warn" : "good";
      if (now !== mood) {
        mood = now;
        state.textContent = ""; state.className = "mem-state small " + now;
        if (now) { state.appendChild(icon(now === "good" ? "check" : "warn")); state.appendChild(document.createTextNode(now === "bad" ? "Памяти не хватает" : now === "warn" ? "Памяти мало" : "Памяти достаточно")); }
      }
      facts.set([["Занято", F.memory(s.mem_used)], ["Свободно", F.memory(s.mem_free)],
        ["Кеш файлов", F.memory(s.mem_cached), "Недавно открытые файлы. macOS отдаст это место, как только оно понадобится"],
        ["Подкачка на диске", F.memory(s.swap), "Часть памяти, которую macOS временно убрала на накопитель"],
        ["Сжато", s.mem_compressed > 0 && known(s.mem_squeezed) ? F.memory(s.mem_squeezed) + " в " + F.memory(s.mem_compressed) : "—", "Сколько данных macOS уместила в меньший объём, чтобы освободить место"]]);
    }, apps: apps };
  };

  VIEWS.disk = root => {
    const space = card(), lead = new Lead("b48"), bar = new Bar("yellow", "h10"), line = h("div", "ends muted small num"), used = h("span"), free = h("span");
    space.title = "Свободное место считается вместе с тем, что macOS может освободить сама";
    line.appendChild(used); line.appendChild(free);
    [lead.el, bar.el, line].forEach(e => space.appendChild(e));
    const io = card(), pair = h("div", "pair wide"), rd = new Rate("Чтение", "read"), wr = new Rate("Запись", "write");
    const ch = chart({ series: [{ key: "disk_read", name: "Чтение", tone: "yellow" }, { key: "disk_write", name: "Запись", tone: "pink" }], least: 1e6, format: F.rate });
    pair.appendChild(rd.el); pair.appendChild(wr.el); io.appendChild(pair); io.appendChild(ch.box);
    const facts = factsCard("Накопитель"), vols = card("", "Диски"), list = h("div", "vols"), apps = new AppList("disk");
    vols.appendChild(list);
    vols.hidden = true;
    [space, io, facts.el, vols, apps.el].forEach(e => root.appendChild(e));
    return { charts: [ch], update: (s, r) => {
      lead.set(F.pct(s.disk), "занято"); bar.set(s.disk);
      put(used, "Занято " + F.file(s.disk_used)); put(free, "Свободно " + F.file(s.disk_free));
      rd.set(F.rate(s.disk_read)); wr.set(F.rate(s.disk_write));
      const d = r.details || {}, m = d.smart;
      facts.set([["Чтений в секунду", F.count(s.disk_reads)], ["Записей в секунду", F.count(s.disk_writes)], ["Температура SSD", F.temp(s.t_ssd)],
        m && ["Состояние SSD", m.warning ? "Есть проблемы" : "Исправен", "Самопроверка накопителя (SMART)"],
        m && ["Износ SSD", F.pct(m.wear), "Какая часть расчётного ресурса записи уже израсходована"],
        m && ["Записано за всё время", F.file(m.written)], m && ["Прочитано за всё время", F.file(m.read)], m && ["Часов работы", F.count(m.hours)], m && ["Включений", F.count(m.cycles)]]);
      const v = Array.isArray(d.volumes) ? d.volumes : [], sig = JSON.stringify(v);
      show(vols, v.length > 1);
      if (sig !== list.dataset.sig) {
        list.dataset.sig = sig; list.textContent = "";
        v.forEach(q => {
          const row = h("div", "vol"), top = h("div", "ends small"), nm = h("span", "ic-line"), b = new Bar("yellow", "h5");
          nm.appendChild(icon(q.external ? "external" : "drive")); nm.appendChild(h("span", null, q.name));
          top.appendChild(nm); top.appendChild(h("span", "muted num", "Свободно " + F.file(q.free) + " из " + F.file(q.total)));
          b.set(q.total ? 100 * (q.total - q.free) / q.total : 0);
          row.appendChild(top); row.appendChild(b.el); list.appendChild(row);
        });
      }
    }, apps: apps };
  };

  VIEWS.network = root => {
    const io = card(), pair = h("div", "pair wide");
    const speed = ["Скачивание", "Отдача"].map((t, i) => {
      const b = h("div", "rate"), cap = h("span", "cap2"), n = new Num("b32");
      cap.appendChild(icon(i ? "out" : "in")); cap.appendChild(document.createTextNode(t));
      b.appendChild(cap); b.appendChild(n.el); pair.appendChild(b);
      return n;
    });
    const ch = chart({ series: [{ key: "net_down", name: "Скачивание", tone: "green" }, { key: "net_up", name: "Отдача", tone: "violet" }], least: 1e5, format: F.rate });
    io.appendChild(pair); io.appendChild(ch.box);
    const facts = factsCard("Соединение"), apps = new AppList("network");
    [io, facts.el, apps.el].forEach(e => root.appendChild(e));
    return { charts: [ch], update: (s, r) => {
      speed[0].set(F.rate(s.net_down)); speed[1].set(F.rate(s.net_up));
      const l = (r.details || {}).link, out = [];
      if (r.details && "link" in r.details) {
        out.push(["Сеть", l ? l.name : "Нет подключения"]);
        if (l) {
          if (l.address) out.push(["Адрес этого Mac", l.address, "Адрес внутри вашей сети"]);
          if (l.router) out.push(["Роутер", l.router]);
          if (l.vpn) out.push(["VPN", "Включён", "Программы выходят в интернет через VPN: пинг и скорость измеряются вместе с ним"]);
          if (known(l.signal)) out.push(["Сигнал Wi-Fi", l.signal >= -55 ? "Отличный" : l.signal >= -67 ? "Хороший" : l.signal >= -75 ? "Средний" : "Слабый", NC.R.dbm(l.signal)]);
          if (known(l.rate) && l.rate > 0) out.push(["Скорость связи с роутером", F.count(l.rate) + NB + "Мбит/с"]);
          if (l.channel) out.push(["Канал Wi-Fi", l.channel + (l.band ? " (" + NC.R.ghz(l.band) + ")" : "")]);
        }
      } else out.push(["Сеть", "—"]);
      out.push(["Скачано", F.file(s.net_total_down), "С запуска NetPulse"], ["Отдано", F.file(s.net_total_up), "С запуска NetPulse"]);
      facts.set(out);
    }, apps: apps };
  };

  function batteryState(b) {
    const left = known(b.minutes) && b.minutes > 0 ? F.duration(b.minutes * 60) : null;
    if (b.charging) return left ? "Заряжается, осталось " + left : "Заряжается";
    if (b.plugged) return b.percent >= 99 ? "Заряжена" : "Подключена к сети, не заряжается";
    return left ? "Хватит на " + left : "Работает от батареи";
  }
  VIEWS.power = root => {
    const bat = card("bat"), ring = new C.Ring("green", 92, 10), sign = h("span", "sign"), info = h("div"), num = new Num("b44"), cap = h("div", "cap");
    ring.el.appendChild(sign);
    info.appendChild(num.el); info.appendChild(cap); bat.appendChild(ring.el); bat.appendChild(info);
    const none = missing("Этот Mac не сообщает, сколько энергии расходует");
    const top = hero("", { series: [{ key: "watts", name: "", tone: "pink" }], least: 10, format: F.watts });
    const facts = factsCard("Батарея"), charge = card(), ch = chart({ title: "Заряд", series: [{ key: "battery", name: "", tone: "green" }], maximum: 100, format: F.pct });
    charge.appendChild(ch.box);
    [bat, none, top.el, facts.el, charge].forEach(e => root.appendChild(e));
    let how = "";
    return { charts: [top.chart, ch], update: (s, r) => {
      const b = s.battery, has = known(s.watts);
      show(bat, !!b); show(facts.el, !!b); show(charge, !!b); show(none, !has); show(top.el, has);
      top.lead.set(F.watts(s.watts), "расходует Mac");
      if (!b) return;
      ring.tone(b.percent <= 20 && !b.plugged ? "red" : "green"); ring.set(b.percent); num.set(F.pct(b.percent)); put(cap, batteryState(b));
      const now = b.plugged ? "bolt" : "battery";
      if (now !== how) { how = now; sign.textContent = ""; sign.appendChild(icon(now)); }
      const health = (r.details || {}).health;
      facts.set([["Ёмкость от новой", F.pct(known(health) ? health : b.health), "Сколько заряда батарея держит сейчас по сравнению с заводской ёмкостью"],
        ["Циклов зарядки", F.count(b.cycles)], ["Температура", F.temp(s.t_battery)], ["Питание", b.plugged ? "Адаптер" + (known(b.adapter) ? " " + Math.round(b.adapter) + NB + "Вт" : "") : "Батарея"]]);
    } };
  };

  const THERMAL = ["Норма", "Тепло", "Горячо, Mac замедляется", "Перегрев"];
  VIEWS.temperature = root => {
    const none = missing("На этом Mac датчики чипа недоступны");
    const two = hero("", { series: [{ key: "t_cpu", name: "Процессор", tone: "blue" }, { key: "t_gpu", name: "Видеокарта", tone: "orange" }], maximum: 110, format: F.temp });
    const facts = factsCard();
    [none, two.el, facts.el].forEach(e => root.appendChild(e));
    return { charts: [two.chart], update: s => {
      const has = known(s.t_cpu);
      show(none, !has); show(two.el, has);
      two.lead.set(F.temp(s.t_cpu), "в среднем по процессору");
      const fans = Array.isArray(s.fans) ? s.fans : [];
      facts.set([["Состояние", THERMAL[s.thermal] || "—"], ["Самая горячая точка", F.temp(s.t_max), "Самый горячий из датчиков чипа. На мгновения он бывает намного выше среднего"],
        ["Видеокарта", F.temp(s.t_gpu)], ["SSD", F.temp(s.t_ssd)], s.battery && ["Батарея", F.temp(s.t_battery)]]
        .concat(fans.length ? fans.map((f, i) => [fans.length > 1 ? "Вентилятор " + (i + 1) : "Вентилятор", f.rpm < 1 ? "Стоит" : F.count(f.rpm) + NB + "об/мин", f.max > 0 ? "Не больше " + F.count(f.max) + NB + "об/мин" : undefined]) : [["Вентиляторы", "Нет"]]));
    } };
  };

  /* ---------------------------------------------------------------- обзор */
  function tileHead(id) {
    const p = NC.PAGES.find(q => q.id === id), t = h("div", "tile-h"), b = h("span", "badge-ic");
    b.appendChild(icon(p.icon)); t.appendChild(b); t.appendChild(h("span", null, p.title === "Подключение" ? "Сеть" : p.title)); t.appendChild(icon("right", "go"));
    return t;
  }
  function tile(id, cls) {
    const p = NC.PAGES.find(q => q.id === id), b = h("button", "card t-" + p.tone + " " + cls);
    b.type = "button";
    b.appendChild(tileHead(id));
    b.addEventListener("click", () => NC.showView(id));
    return b;
  }
  const ago = ms => {
    const m = Math.round((Date.now() - ms) / 60000);
    return m < 1 ? "только что" : m < 60 ? m + NB + "мин назад" : m < 1440 ? Math.round(m / 60) + NB + "ч назад" : Math.round(m / 1440) + NB + "дн назад";
  };
  VIEWS.overview = root => {
    const big = h("div", "grid2"), small = h("div", "grid3"), plots = [], T = {};
    [["cpu", "blue"], ["gpu", "orange"], ["memory", "aqua"]].forEach(([id, tone]) => {
      const t = tile(id, "lg"), lead = new Lead(), box = h("div", "lc");
      t.appendChild(lead.el); t.appendChild(box); big.appendChild(t);
      T[id] = lead;
      plots.push({ plot: new C.Plot(box, [{ key: id, tone: tone }], true) });
    });
    const disk = tile("disk", "lg"), dl = new Lead(), body = h("div", "body"), pr = h("div", "pair"), rd = new Rate("Чтение", "read"), wr = new Rate("Запись", "write"), db = new Bar("yellow", "h7");
    pr.appendChild(rd.el); pr.appendChild(wr.el); body.appendChild(pr); body.appendChild(db.el); disk.appendChild(dl.el); disk.appendChild(body); big.appendChild(disk);
    const two = (id, a, b) => { const t = tile(id, "sm"), p = h("div", "pair"), x = new Rate(a[0], a[1]), y = new Rate(b[0], b[1]); p.appendChild(x.el); p.appendChild(y.el); t.appendChild(p); small.appendChild(t); return [x, y, t]; };
    const net = two("network", ["Скачивание", "in"], ["Отдача", "out"]), pow = two("power", ["Батарея", "battery"], ["Расход", "bolt"]), tmp = two("temperature", ["Чип", "cpu"], ["SSD", "drive"]);
    const ping = two("ping", ["До игры", "scope"], ["Проверено", "clock"]), spd = two("speed", ["Скачивание", "in"], ["Отдача", "out"]), mon = two("monitor", ["Сейчас", "pulse"], ["Слежение", "clock"]);
    const apps = new AppList("cpu", "Больше всего нагружают процессор"), mac = factsCard("Этот Mac");
    [big, small, apps.el, mac.el].forEach(e => root.appendChild(e));
    const none = missing(LOST);
    root.insertBefore(none, root.firstChild);
    none.hidden = true;
    /** Плитки сети живут отдельно от датчиков: последний тест и монитор пинга. */
    function network() {
      const list = NC.state.history || [], p = list.find(x => known(x.game_ping)), s = list.find(x => known(x.download));
      ping[0].set(p ? Math.round(p.game_ping) + NB + "мс" : "—");
      ping[1].set(p ? ago(Date.parse(p.started_at)) : "Ещё нет");
      ping[2].title = p && p.game_best ? "Лучший результат последнего теста: " + p.game_best : "";
      spd[0].set(s ? NC.R.mbps(s.download) : "—"); spd[1].set(s ? NC.R.mbps(s.upload) : "—");
      const m = NC.monitorNow || {};
      mon[0].set(m.enabled && known(m.ms) ? Math.round(m.ms) + NB + "мс" : "—"); mon[1].set(m.enabled === undefined ? "—" : m.enabled ? "Включено" : "Выключено");
    }
    network();
    return { plots: plots, network: network, update: (s, r) => {
      const off = r.available === false;
      show(none, off); [big, net[2], pow[2], tmp[2], apps.el, mac.el].forEach(e => show(e, !off));
      T.cpu.set(F.pct(s.cpu), known(s.cpu_user) ? "Программы " + F.pct(s.cpu_user) + ", система " + F.pct(s.cpu_system) : "");
      T.gpu.set(F.pct(s.gpu), known(s.gpu) ? "Занято " + F.memory(s.gpu_mem) : "Нет данных");
      T.memory.set(F.pct(s.memory), known(s.mem_used) ? F.memory(s.mem_used) + " из " + F.memory(s.mem_total) : "");
      dl.set(F.pct(s.disk), known(s.disk_free) ? "Свободно " + F.file(s.disk_free) + " из " + F.file(s.disk_total) : "");
      db.set(s.disk); rd.set(F.rate(s.disk_read)); wr.set(F.rate(s.disk_write));
      net[0].set(F.rate(s.net_down)); net[1].set(F.rate(s.net_up));
      const b = s.battery;
      show(pow[0].el, !!b);
      if (b) { pow[0].head(b.plugged ? "От сети" : "Батарея", b.plugged ? "plug" : "battery"); pow[0].set(F.pct(b.percent)); }
      pow[1].set(F.watts(s.watts)); tmp[0].set(F.temp(s.t_cpu)); tmp[1].set(F.temp(s.t_ssd));
      const m = r.mac || {};
      mac.set([["Чип", m.chip || "—"], ["Система", m.system || "—"], ["Работает без перезагрузки", known(m.booted) && known(s.at) ? F.duration(s.at - m.booted) : "—"], ["Процессов", F.count(s.tasks)]]);
    }, apps: apps };
  };

  /* ---------------------------------------------------------------- программы: видимые строки большого списка */
  const COLS = [["cpu", "Процессор", a => F.share(a.cpu)], ["gpu", "Видеокарта", a => F.share(a.gpu)], ["memory", "Память", a => F.memory(a.memory)], ["disk", "Диск", a => F.rate(a.disk)], ["network", "Сеть", a => F.rate(a.network)]];
  VIEWS.programs = root => {
    const c = card("prog"), head = h("div", "prog-head"), total = h("span", "grow"), box = h("div", "prog-box"), list = h("div", "prog-list"), none = h("p", "none", "Собираю данные…"), pick = h("div", "seg prog-pick");
    let col = "cpu", all = [], rated = false, query = "", raf = 0;
    const open = new Set(), rows = new Map();
    head.appendChild(total);
    pick.setAttribute("role", "radiogroup"); pick.setAttribute("aria-label", "Что показывать");
    const heads = COLS.map(([k, t]) => {
      const b = h("button"), s = h("button", null, t);
      [b, s].forEach(q => { q.type = "button"; q.title = "Сначала те, у кого больше"; q.addEventListener("click", () => { col = k; order(true); }); });
      b.appendChild(icon("down")); b.appendChild(h("span", null, t));
      s.setAttribute("role", "radio");
      head.appendChild(b); pick.appendChild(s);
      return { k: k, b: b, s: s };
    });
    box.tabIndex = -1;
    box.appendChild(none); box.appendChild(list);
    c.appendChild(pick); c.appendChild(head); c.appendChild(box);
    root.appendChild(c);
    let flat = [];
    const val = (a, k) => (known(a[k]) ? a[k] : -1);
    const match = a => !query || (a.name + " " + (a.note || "") + " " + (a.inside || "")).toLocaleLowerCase("ru").indexOf(query) >= 0;
    function order(move) {
      heads.forEach(q => { q.b.setAttribute("aria-pressed", String(q.k === col)); q.b.firstChild.style.display = q.k === col ? "" : "none"; q.s.setAttribute("aria-checked", String(q.k === col)); });
      NC.thumb(pick);
      const sorted = all.filter(match).sort((a, b) => val(b, col) - val(a, col) || val(b, "memory") - val(a, "memory") || a.id - b.id);
      const H = narrow.matches ? 48 : 30, M = narrow.matches ? 34 : 24;
      flat = [];
      let y = 4;
      sorted.forEach(a => {
        flat.push({ id: "a" + a.id, a: a, y: y, h: H }); y += H;
        if (open.has(a.id)) (a.members || []).forEach(m => { flat.push({ id: "m" + a.id + "/" + m.id, m: m, y: y, h: M }); y += M; });
      });
      list.style.height = (flat.length ? y + 4 : 0) + "px";
      none.hidden = flat.length > 0;
      put(none, all.length ? "Ничего не нашлось" : "Собираю данные…");
      put(total, all.length ? "Программ и служб: " + all.length : "");
      paint(move);
    }
    function cells(r, q) {
      COLS.forEach(([k, , f], i) => { const s = r.cs.children[i]; put(s, k === "cpu" && !rated ? "—" : f(q)); s.classList.toggle("on", k === col); });
    }
    function make(f) {
      const a = f.a, m = f.m, many = a && a.count > 1, el = h(many ? "button" : "div", "pr" + (m ? " member" : "")), cs = h("span", "cs");
      COLS.forEach(() => cs.appendChild(h("span")));
      if (many) { el.type = "button"; el.addEventListener("click", () => flip(a.id)); }
      if (a) {
        const cv = h("span", "cv");
        if (many) cv.appendChild(icon("right"));
        el.appendChild(cv); el.appendChild(appIcon(a)); el.appendChild(h("span", "nm", a.name));
        if (a.note) el.appendChild(h("span", "nt", a.note));
        if (many) el.appendChild(h("span", "ct num"));
        el.title = [a.name, a.note, a.path].filter(Boolean).join("\n");
        if (!NC.state.phone && a.path && a.path[0] === "/") el.addEventListener("contextmenu", e => { e.preventDefault(); menu(e, a); });
      } else { el.appendChild(h("span", "nm", m.name)); el.title = (m.path || "") + "\nНомер процесса: " + m.id; }
      el.appendChild(cs);
      el.style.height = f.h + "px";
      return { el: el, cs: cs, ct: el.querySelector(".ct"), path: (a || m).path, many: many };
    }
    /** Рисуем только то, что видно, и чуть больше: у Mac сотни программ. */
    function paint(move) {
      const r = list.getBoundingClientRect(), clip = narrow.matches ? { top: 0, bottom: window.innerHeight } : box.getBoundingClientRect();
      const from = clip.top - r.top - 200, to = clip.bottom - r.top + 200, seen = new Set(), animate = move && window.Look.motion();
      flat.forEach(f => {
        if (f.y + f.h < from || f.y > to) return;
        seen.add(f.id);
        const q = f.a || f.m;
        let row = rows.get(f.id);
        if (row && (row.path !== q.path || (f.a && row.many !== f.a.count > 1))) { row.el.remove(); row = null; }
        const fresh = !row;
        if (fresh) { row = make(f); rows.set(f.id, row); }
        if (f.a) {
          row.el.classList.toggle("open", open.has(f.a.id));
          if (row.many) { row.el.setAttribute("aria-expanded", String(open.has(f.a.id))); put(row.ct, String(f.a.count)); }
        }
        cells(row, q);
        const at = "translateY(" + f.y + "px)";
        if (row.at !== at) { row.el.classList.toggle("move", animate && !fresh); row.el.style.transform = row.at = at; }
        if (fresh || row.i !== f.y) { row.i = f.y; row.el.style.order = ""; }
        if (fresh) list.appendChild(row.el);
      });
      rows.forEach((row, id) => { if (!seen.has(id)) { row.el.remove(); rows.delete(id); } });
    }
    function flip(id) {
      if (!open.delete(id)) { if (open.size >= 12) open.delete(open.values().next().value); open.add(id); }
      const a = all.find(q => q.id === id);
      order(true);
      if (open.has(id) && a && !a.members) restart();   // состав приходит вместе со следующим ответом
    }
    function menu(e, a) {
      document.querySelectorAll(".menu").forEach(m => m.remove());
      const m = h("div", "menu pop"), b = NC.button("Показать в Finder", null, () => { m.remove(); NC.api("POST", "/api/system/reveal", { id: a.id }).catch(err => NC.toast("Не удалось показать: " + err.message, "error")); });
      m.appendChild(b);
      document.body.appendChild(m);
      m.style.left = Math.min(e.clientX, window.innerWidth - m.offsetWidth - 8) + "px";
      m.style.top = Math.min(e.clientY, window.innerHeight - m.offsetHeight - 8) + "px";
      const off = ev => { if (ev.type === "pointerdown" && m.contains(ev.target)) return; m.remove(); ["pointerdown", "scroll", "keydown"].forEach(n => removeEventListener(n, off, true)); };
      ["pointerdown", "scroll", "keydown"].forEach(n => addEventListener(n, off, true));
      b.focus();
    }
    const later = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (NC.state.view === "programs") paint(false); }); };
    box.addEventListener("scroll", later, { passive: true });
    window.addEventListener("scroll", later, { passive: true });
    window.addEventListener("resize", () => { if (NC.state.view === "programs") { rows.forEach(r => r.el.remove()); rows.clear(); order(false); } });
    NC.$("progQuery").addEventListener("input", e => { query = e.target.value.trim().toLocaleLowerCase("ru"); box.scrollTop = 0; order(false); });
    order(false);
    return { open: () => Array.from(open), update: () => {}, programs: (list2, r) => {
      const old = new Map(all.map(a => [a.id, a]));
      rated = !!r.rated;
      list2.forEach(a => { if (!a.members && open.has(a.id) && old.get(a.id) && old.get(a.id).members) a.members = old.get(a.id).members; });
      all = list2;
      const ids = new Set(all.map(a => a.id));
      open.forEach(id => { if (!ids.has(id)) open.delete(id); });
      order(false);
    }, shown: () => order(false) };
  };

  /* ---------------------------------------------------------------- длинный запрос: снимок приходит, когда готов */
  const viewer = Math.random().toString(36).slice(2, 10), built = {};
  let turn = 0, abort = null, last = null, reason = "";
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  async function run(page) {
    const mine = turn;
    let seq = 0, apps = -1, fails = 0;
    while (mine === turn) {
      const v = built[page], opened = v && v.open ? v.open().join(",") : "";
      abort = new AbortController();
      const ask = abort;
      try {
        const r = await NC.api("GET", "/api/system/now?viewer=" + viewer + "&page=" + page + "&since=" + seq + "&wait=10&apps=" + apps + (opened ? "&open=" + opened : ""), undefined, { wait: 20000, signal: ask.signal });
        if (mine !== turn) return;
        fails = 0;
        interval = r.interval || 2;
        testing = !!r.testing;
        if (r.now) { sync(r.now.t, r.age); push(r.now); last = r; }
        if (r.apps_seq !== undefined) apps = r.apps_seq;
        apply(page, r);
        if (r.available === false) { await sleep(15000); continue; }
        if (r.seq) seq = r.seq; else await sleep(r.error ? 1500 : 250);
      } catch (e) {
        if (mine !== turn || NC.state.revoked) return;
        fails++;
        await sleep(Math.min(5000, 700 * fails));
      }
    }
  }
  function apply(page, r) {
    const s = r.now || (last && last.now) || {}, v = built[page];
    if (r.now || r.available === false) {
      side(s);
      if (v) v.update(s, r.mac && Object.keys(r.mac).length ? r : Object.assign({}, r, { mac: (last && last.mac) || {} }));
      titles(r.mac || {}, s);
    }
    if (v && r.apps) { if (v.programs) v.programs(r.apps, r); else if (v.apps) v.apps.set(r.apps, page === "memory" ? true : r.rated !== false); }
    if (r.now) draw();
    // Причина, по которой числа не меняются: одной строкой над карточками.
    const lost = r.available === false && page !== "overview", root = document.getElementById("view-" + page);
    if (v && root) root.classList.toggle("lost", lost);         // без датчиков разделу показать нечего: остаётся только причина
    const text = lost ? LOST : r.available === false ? "" : r.error ? "Датчики не отвечают: " + r.error + ". Пробую снова." : r.testing && v ? "Идёт проверка сети: показатели обновляются раз в 10 секунд, чтобы не мешать замеру." : "";
    if (text !== reason) { reason = text; notice(text); }
  }
  let note = null;
  function notice(text) {
    if (!note) { note = h("p", "notice"); note.setAttribute("role", "status"); }
    const view = built[NC.state.view] && document.getElementById("view-" + NC.state.view);
    note.textContent = text;
    if (text && view) view.insertBefore(note, view.firstChild); else note.remove();
  }
  function side(s) {
    [["cpu", F.pct(s.cpu)], ["gpu", F.pct(s.gpu)], ["memory", F.pct(s.memory)], ["disk", F.pct(s.disk)], ["network", F.rate(s.net_down).replace(/^(\d{3}),\d+/, "$1")],
      ["power", s.battery ? F.pct(s.battery.percent) : F.watts(s.watts)], ["temperature", F.temp(s.t_cpu)]].forEach(p => NC.sideValue(p[0], p[1] === "—" ? "" : p[1]));
  }
  let titled = "";
  function titles(m, s) {
    const sig = [m.model, m.chip, m.gpu, m.gpu_cores, s.mem_total].join("|");
    if (sig === titled || !m.chip) return;
    titled = sig;
    NC.subtitle("overview", m.model || ""); NC.subtitle("cpu", m.chip || "");
    NC.subtitle("gpu", (m.gpu || "") + (m.gpu_cores ? ", ядер: " + m.gpu_cores : "")); NC.subtitle("memory", known(s.mem_total) ? F.memory(s.mem_total) : "");
  }
  NC.subtitle("programs", "Вместе со вспомогательными процессами");
  /** Поиск программы: на широком экране в шапке, на узком над списком. */
  const find = document.getElementById("progFind"), tools = find.parentNode, progs = document.getElementById("view-programs");
  function seat() {
    const to = narrow.matches ? progs : tools;
    if (find.parentNode !== to) to.insertBefore(find, to.firstChild);
  }
  seat();
  narrow.listen(seat);

  /** Начать опрос заново для открытого раздела. */
  function restart() {
    turn++;
    if (abort) abort.abort();
    clearTimeout(loadT);
    const id = NC.state.view, page = built[id] ? id : NC.state.phone || narrow.matches ? "none" : "side";
    if (page === "none" || NC.state.revoked || !NC.awake()) return;
    run(page);
  }
  function enter(id) {
    const root = document.getElementById("view-" + id);
    if (VIEWS[id] && !built[id]) built[id] = VIEWS[id](root);
    const v = built[id];
    charts = (v && v.charts) || []; tiles = (v && v.plots) || [];
    charts.forEach(c => { c.setRange(range); c.active = true; });
    tiles.forEach(t => { t.plot.active = true; });
    document.getElementById("progFind").classList.toggle("hidden", id !== "programs");
    document.documentElement.classList.toggle("finding", id === "programs");       // поле поиска стоит рядом с кнопками: подзаголовок под него не заходит
    reason = ""; if (note) note.remove();
    if (v && v.shown) v.shown();
    if (v && v.network) v.network();
    monitorSoon();
    if (v && last && last.now) { v.update(last.now, last); draw(); }        // сразу последнее известное, потом новое
    restart();
    const mine = turn;
    if (v && (charts.length || tiles.length)) load(180, mine).catch(() => {}).then(() => { if (mine === turn) reload(); });
  }
  function leave() {
    turn++;
    if (abort) abort.abort();
    clearTimeout(loadT); clearTimeout(monT);
    charts.forEach(c => { c.active = false; }); tiles.forEach(t => { t.plot.active = false; });
    // Уходим с последнего раздела показателей или прячем окно: датчики могут отдохнуть сразу, а не через время ожидания.
    if (!NC.awake() && NC.state.info && !NC.state.revoked) NC.api("POST", "/api/system/leave?viewer=" + viewer).catch(() => {});
  }
  // Пинг из монитора: в плитке обзора и в боковой панели. Обновляется раз в полминуты.
  let monT = 0, monAt = -1e9;
  const monWanted = () => NC.awake() && !NC.state.revoked && (NC.state.view === "overview" || !narrow.matches);
  function monitorSoon() {
    clearTimeout(monT);
    if (monWanted()) monT = setTimeout(monitorNow, Math.max(0, 30000 - (performance.now() - monAt)));
  }
  async function monitorNow() {
    monAt = performance.now();
    try {
      const m = await NC.api("GET", "/api/monitor/now");
      NC.monitorNow = m;
      NC.sideValue("ping", m.enabled && known(m.ms) ? Math.round(m.ms) + NB + "мс" : "");
      if (built.overview && NC.state.view === "overview") built.overview.network();
    } catch (e) { /* скажет основной опрос */ }
    monitorSoon();
  }

  NC.page(NC.PAGES.map(p => p.id).join(" "), { show: enter, hide: leave });
  window.Look.onChange(() => { if (NC.state.view && NC.awake()) draw(); });
  NC.system = {
    F: F, Num: Num, Facts: Facts, Bar: Bar, Rate: Rate, card: card, ago: ago, restart: restart,
    setRange: r => { if ([180, 3600, 86400].indexOf(r) >= 0) range = r; },
    network: () => { if (built.overview) built.overview.network(); },
  };
})();
