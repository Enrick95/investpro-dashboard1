import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import vm from "node:vm";

// investprotrading.fr/business : à l'arrivée, une invitation à rejoindre le canal Telegram d'Enrick s'ouvre, une fois
// par visite. « Rejoindre mon canal Telegram » ouvre Telegram ; « Découvre mon univers » ferme l'invitation pour
// continuer sur le site. Pour la retirer : data-enabled="false" sur <dialog id="business-telegram">.
const root = path.resolve(import.meta.dirname, "..");
const html = fs.readFileSync(path.join(root, "public/business.html"), "utf8");
const script = fs.readFileSync(path.join(root, "public/business-assets/telegram-invite.js"), "utf8");
const css = fs.readFileSync(path.join(root, "public/business-assets/telegram-invite.css"), "utf8");
const dialog = html.slice(html.indexOf('<dialog id="business-telegram"'), html.indexOf("</dialog>", html.indexOf('<dialog id="business-telegram"')));
const telegram = "https://t.me/+mAcBYu895IxiMTdk";

test("the business page loads the Telegram invitation, its styles and its photos", () => {
  assert.match(html, /<link rel="stylesheet" href="\/business-assets\/telegram-invite\.css\?v=[\w-]+">/);
  assert.match(html, /<script defer src="\/business-assets\/telegram-invite\.js\?v=[\w-]+"><\/script>/);
  assert.match(html, /<dialog id="business-telegram" class="biz-telegram"[^>]* data-enabled="true">/);
  for (const name of ["biz-telegram", "biz-telegram-visual", "biz-telegram-channel", "biz-telegram-join", "biz-telegram-more"]) {
    assert.match(css, new RegExp(`\\.${name}\\{`), name);
  }
  for (const photo of ["telegram-canal-paysage.jpg", "telegram-canal-portrait.jpg", "telegram-canal-avatar.jpg"]) {
    assert.ok(dialog.includes(`/business-assets/${photo}`), photo);
    assert.ok(fs.existsSync(path.join(root, "public/business-assets", photo)), photo);
  }
});

test("the main button joins the Telegram channel, « Découvre mon univers » comes right under it", () => {
  assert.match(dialog, new RegExp(`<a class="biz-telegram-join" href="${telegram.replace(/[.+]/g, "\\$&")}" target="_blank" rel="noopener noreferrer" data-telegram-join><span>Rejoindre mon canal Telegram</span>`));
  assert.match(dialog, /<button class="biz-telegram-more" type="button" data-telegram-close><span>Découvre mon univers<\/span>/);
  assert.ok(dialog.indexOf('class="biz-telegram-join"') < dialog.indexOf('class="biz-telegram-more"'), "Telegram d'abord, puis le site");
  // Même canal que le bouton « Rejoindre mon Telegram » du bas de page.
  assert.ok(html.includes(`<a class="biz-button biz-button-telegram" href="${telegram}"`));
  assert.ok(dialog.includes("Ne rate plus<br><em>mes analyses.</em>"));
  assert.ok(dialog.includes("Le trading comporte un risque de perte en capital."));
});

test("the TikTok access guide stays as it was: no invitation before the site", () => {
  const access = fs.readFileSync(path.join(root, "public/business-access.html"), "utf8");
  assert.ok(!access.includes("business-telegram") && !access.includes("telegram-invite"));
  assert.ok(access.includes("Ouvrir dans le navigateur"));
});

// Exécute le script avec un document minimal pour vérifier quand l'invitation s'ouvre.
function load({ session = {}, local = {}, otherWindow = false, hidden = false, enabled = "true", showModal = true } = {}) {
  const events = () => {
    const listeners = {};
    return {
      addEventListener(type, listener) { (listeners[type] ||= []).push(listener); },
      fire(type, event = {}) { (listeners[type] || []).forEach(listener => listener(event)); },
    };
  };
  const timers = [];
  const classes = new Set();
  const closeButtons = [events(), events()];
  const join = events();
  const element = Object.assign(events(), {
    dataset: { enabled },
    open: false,
    showModal: showModal ? function () { this.open = true; } : undefined,
    close() { this.open = false; this.fire("close"); },
    querySelectorAll: selector => (selector === "[data-telegram-close]" ? closeButtons : []),
    querySelector: selector => (selector === "[data-telegram-join]" ? join : null),
    getBoundingClientRect: () => ({ left: 12, right: 378, top: 32, bottom: 632 }),
  });
  const storage = values => ({ getItem: key => (key in values ? values[key] : null), setItem: (key, value) => { values[key] = String(value); } });
  const document = Object.assign(events(), {
    hidden,
    body: {},
    activeElement: { matches: () => false, isConnected: true, focus() {} },
    documentElement: { classList: { add: name => classes.add(name), remove: name => classes.delete(name) } },
    getElementById: id => (id === "business-telegram" ? element : null),
    querySelector: selector => (otherWindow && selector.includes("dialog[open]") ? {} : null),
  });
  vm.runInNewContext(script, {
    document,
    sessionStorage: storage(session),
    localStorage: storage(local),
    setTimeout: (callback, delay) => timers.push({ callback, delay }),
    Date,
    Number,
    String,
  });
  const runTimers = () => timers.splice(0).forEach(timer => timer.callback());
  return { element, closeButtons, join, timers, runTimers, classes, session, local, document };
}

test("the invitation opens shortly after arrival, once per visit", () => {
  const page = load();
  assert.deepEqual(page.timers.map(timer => timer.delay), [800]);
  assert.equal(page.element.open, false);
  page.runTimers();
  assert.equal(page.element.open, true);
  assert.ok(page.classes.has("biz-telegram-open"), "la page derrière ne défile pas");
  assert.equal(page.session["enrick-invitation-telegram"], "1");
  // Déjà vue pendant cette visite : elle ne revient pas.
  const again = load({ session: { "enrick-invitation-telegram": "1" } });
  assert.equal(again.timers.length, 0);
});

test("« Découvre mon univers » closes the invitation and gives the page back", () => {
  const page = load();
  page.runTimers();
  page.closeButtons[1].fire("click");
  assert.equal(page.element.open, false);
  assert.ok(!page.classes.has("biz-telegram-open"));
});

test("after a click on « Rejoindre », the invitation closes and stays away for 30 days", () => {
  const page = load();
  page.runTimers();
  page.join.fire("click");
  const joinedAt = Number(page.local["enrick-telegram-rejoint"]);
  assert.ok(Math.abs(Date.now() - joinedAt) < 5000);
  assert.deepEqual(page.timers.map(timer => timer.delay), [400]);
  page.runTimers();
  assert.equal(page.element.open, false);
  const day = 24 * 60 * 60 * 1000;
  assert.equal(load({ local: { "enrick-telegram-rejoint": String(Date.now() - 2 * day) } }).timers.length, 0);
  assert.equal(load({ local: { "enrick-telegram-rejoint": String(Date.now() - 31 * day) } }).timers.length, 1);
});

test("the invitation never opens over another window, and waits for a page opened in the background", () => {
  const busy = load({ otherWindow: true });
  busy.runTimers();
  assert.equal(busy.element.open, false);
  const background = load({ hidden: true });
  background.runTimers();
  assert.equal(background.element.open, false);
  background.document.hidden = false;
  background.document.fire("visibilitychange");
  assert.equal(background.element.open, true);
});

test("switched off, or in a browser without <dialog>, nothing opens and nobody is redirected", () => {
  assert.equal(load({ enabled: "false" }).timers.length, 0);
  assert.equal(load({ showModal: false }).timers.length, 0);
  assert.ok(!/location\.(assign|replace|href\s*=)/.test(script));
});
