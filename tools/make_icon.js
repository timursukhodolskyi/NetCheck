#!/usr/bin/env node
/* Иконка из tools/icon.svg: app/AppIcon.icns и app/web/icon.png. Нужен Playwright (только разработчику):
     node tools/make_icon.js
   Файл .icns собирается здесь же, программа iconutil не требуется. */
"use strict";
const fs = require("fs"), path = require("path"), { chromium } = require("playwright");
const root = path.join(__dirname, ".."), svg = fs.readFileSync(path.join(__dirname, "icon.svg"), "utf8");
// Самой большой картинки (1024) нет: она весила бы больше всей остальной программы, а видна только при просмотре иконки во весь экран.
const ENTRIES = [["icp4", 16], ["icp5", 32], ["ic07", 128], ["ic08", 256], ["ic11", 32], ["ic12", 64], ["ic13", 256], ["ic14", 512]];
(async () => {
  const browser = await chromium.launch(), page = await browser.newPage();
  const shot = async (px, box) => {                     // box: какая часть рисунка попадает в картинку
    await page.setViewportSize({ width: px, height: px });
    await page.setContent('<style>html,body{margin:0;background:transparent}svg{display:block;width:' + px + "px;height:" + px + 'px}</style>' + svg.replace('viewBox="0 0 1024 1024"', 'viewBox="' + box + '"'));
    return page.screenshot({ omitBackground: true });
  };
  const made = {};
  for (const [, px] of ENTRIES) if (!made[px]) made[px] = await shot(px, "0 0 1024 1024");
  const parts = ENTRIES.map(([code, px]) => { const h = Buffer.alloc(8); h.write(code, 0, "ascii"); h.writeUInt32BE(made[px].length + 8, 4); return Buffer.concat([h, made[px]]); });
  const body = Buffer.concat(parts), head = Buffer.alloc(8);
  head.write("icns", 0, "ascii"); head.writeUInt32BE(body.length + 8, 4);
  fs.writeFileSync(path.join(root, "app", "AppIcon.icns"), Buffer.concat([head, body]));
  // Для страницы и экрана «Домой» на телефоне: без полей, скругляет сам телефон.
  fs.writeFileSync(path.join(root, "app", "web", "icon.png"), await shot(192, "100 100 824 824"));
  await browser.close();
  console.log("готово");
})();
