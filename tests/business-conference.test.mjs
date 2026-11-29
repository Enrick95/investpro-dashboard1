import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

// investprotrading.fr/business : la conférence « Mon parcours » est terminée (29 novembre 2026). La page revient à son
// état d'avant l'annonce : plus d'invitation à l'arrivée, plus de lien « Prochaine conférence » dans l'en-tête, plus
// de bouton d'inscription en bas de page. Pour une prochaine conférence, l'historique Git garde l'invitation
// (commits 541de11 et 74b1746) et les liens (5d80c95).
const root = path.resolve(import.meta.dirname, "..");
const html = fs.readFileSync(path.join(root, "public/business.html"), "utf8");
const css = fs.readFileSync(path.join(root, "public/business-assets/business.css"), "utf8");

test("the business page no longer shows the conference invitation", () => {
  assert.ok(!html.includes("business-conference"), "plus de pop-up");
  assert.ok(!/conference\.(js|css)/.test(html), "plus de script ni de styles du pop-up");
  assert.ok(!fs.existsSync(path.join(root, "public/business-assets/conference.js")));
  assert.ok(!fs.existsSync(path.join(root, "public/business-assets/conference.css")));
});

test("no link to the finished conference remains on the business page", () => {
  assert.ok(!html.includes("lekacademy.com"), "plus de lien d'inscription");
  assert.ok(!/conf[ée]rence/i.test(html), "plus de mention de la conférence");
  assert.ok(!/biz-conference|biz-button-conference/.test(css), "plus de styles des liens de la conférence");
});

test("the closing section keeps the accompaniment and Telegram buttons", () => {
  const closing = html.slice(html.indexOf('<section class="biz-closing">'), html.indexOf("</section>", html.indexOf('<section class="biz-closing">')));
  assert.match(closing, /data-lead-form><span class="biz-button-content"><span>Découvrir mon accompagnement<\/span>/);
  assert.match(closing, /<a class="biz-button biz-button-telegram" href="https:\/\/t\.me\/\+mAcBYu895IxiMTdk"/);
});

test("the TikTok access guide stays as it was: no invitation before the site", () => {
  const access = fs.readFileSync(path.join(root, "public/business-access.html"), "utf8");
  assert.ok(!access.includes("business-conference"), "pas de pop-up sur le guide TikTok");
  assert.ok(!access.includes("conference.js") && !access.includes("conference.css"));
  assert.ok(access.includes("Ouvrir dans le navigateur"));
});
