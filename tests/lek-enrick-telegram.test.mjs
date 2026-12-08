import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

// lekacademy.com/enrick (lien en bio TikTok) : le chargeur d'investprotrading.fr ajoute, à côté de la page de la
// conférence, une fenêtre d'arrivée : « Rejoindre mon canal Telegram », puis « Me contacter sur WhatsApp », puis
// « Je m'inscris à la conférence » ; ensuite un bouton Telegram reste en bas de l'écran. La page elle-même ne change pas.
const loader = readFileSync(new URL('../public/conference-assets/lek-enrick-apercu.js', import.meta.url), 'utf8');
const invitation = loader.slice(loader.indexOf('function invitationTelegram()'));

test("la conférence se lance d'abord : une erreur de l'invitation ne peut pas l'empêcher de s'afficher", () => {
  const lancementPage = loader.indexOf('import(pageOrigine)');
  const lancementInvitation = loader.indexOf('try { invitationTelegram(); } catch (_)');
  assert.ok(lancementPage > 0 && lancementInvitation > lancementPage, "l'invitation est installée après le lancement de la page");
  assert.match(invitation, /try \{ installer\(\); \} catch \(_\)/, 'aussi protégée quand elle s’installe plus tard');
  // Toutes ses valeurs sont dans la fonction : appelée avant la fin du fichier, elle ne dépend d'aucune constante déclarée après.
  assert.match(invitation, /^function invitationTelegram\(\) \{\n  const invitationActive = true;\n  const canal = 'https:\/\/t\.me\/\+mAcBYu895IxiMTdk';/);
});

test("uniquement sur la page de la conférence, jamais sur un lien personnel d'inscription ni sur la confidentialité", () => {
  assert.match(invitation, /const surConference = \(\) => \/\^\\\/enrick\\\/\?\$\/\.test\(location\.pathname\);/);
  const surConference = /^\/enrick\/?$/;
  for (const chemin of ['/enrick', '/enrick/']) assert.ok(surConference.test(chemin), chemin);
  for (const chemin of ['/enrick/confidentialite', '/enrick/admin', '/']) assert.ok(!surConference.test(chemin), chemin);
  assert.match(invitation, /new URLSearchParams\(location\.search\)\.has\('inscription'\)/, 'la page a sa propre fenêtre pour les inscrits');
  assert.match(invitation, /document\.querySelector\('\.conference \.conf-hero'\)/, 'attend que la conférence soit à l’écran');
  assert.match(invitation, /document\.querySelector\('dialog\[open\]'\)/, 'jamais par-dessus la fenêtre d’inscription');
});

test("la fenêtre : Telegram d'abord, puis WhatsApp, puis « Je m'inscris à la conférence » qui mène au formulaire", () => {
  assert.match(invitation, /<a class="lek-tg-rejoindre" href="\$\{canal\}" target="_blank" rel="noopener noreferrer" data-lek-tg-rejoindre>/);
  assert.ok(invitation.includes('Rejoindre mon canal Telegram'));
  assert.match(invitation, /<a class="lek-tg-conference" href="#inscription" data-lek-tg-conference><span>Je m’inscris à la conférence<\/span>/);
  assert.match(invitation, /<a class="lek-tg-whatsapp" href="\$\{whatsapp\}" target="_blank" rel="noopener noreferrer" data-lek-tg-whatsapp><span>Me contacter sur WhatsApp<\/span>/);
  const ordre = ['class="lek-tg-rejoindre"', 'class="lek-tg-whatsapp"', 'class="lek-tg-conference"'].map(bouton => invitation.indexOf(bouton));
  assert.ok(ordre[0] > 0 && ordre[0] < ordre[1] && ordre[1] < ordre[2], 'Telegram, WhatsApp, puis la conférence');
  assert.ok(!invitation.includes('CANAL TELEGRAM GRATUIT'), 'plus de pastille en haut de la photo');
  assert.match(invitation, /document\.getElementById\('inscription'\)/);
  assert.match(invitation, /formulaire\.scrollIntoView\(/);
  assert.ok(invitation.includes('Ne rate plus<br><em>mes analyses.</em>'));
  assert.ok(invitation.includes('Le trading comporte un risque de perte en capital.'));
});

test('une fois par visite, et plus pendant 30 jours après un clic sur « Rejoindre »', () => {
  assert.match(invitation, /const vueKey = 'enrick-conference-invitation-telegram';/);
  assert.match(invitation, /ecrire\('sessionStorage', vueKey, '1'\)/);
  assert.match(invitation, /const rejointMemoire = 30 \* 24 \* 60 \* 60 \* 1000;/);
  assert.match(invitation, /ecrire\('localStorage', rejointKey, String\(Date\.now\(\)\)\)/);
  assert.match(invitation, /setTimeout\(ouvrir, 900\)/);
  assert.ok(!/location\.(assign|replace|href\s*=)/.test(invitation), 'personne n’est redirigé');
});

test('le bouton Telegram reste en bas de l’écran, sauf quand il gênerait', () => {
  assert.match(invitation, /flottant\.className = 'lek-tg-flottant';/);
  assert.match(invitation, /flottant\.href = canal;/);
  assert.match(invitation, /pret && surConference\(\) && !\(fenetre && fenetre\.open\) && !formulaireVisible && !saisie && !videoEnLecture/);
  assert.match(invitation, /new IntersectionObserver\(/, 'caché quand le formulaire est à l’écran');
  assert.match(invitation, /document\.addEventListener\('play', event => \{ if \(event\.target instanceof HTMLVideoElement\)/, 'caché pendant la vidéo');
  assert.match(invitation, /env\(safe-area-inset-bottom,0px\)/, 'au-dessus de la barre de l’iPhone');
});

test('les photos viennent d’investprotrading.fr et existent', () => {
  for (const photo of ['telegram-canal-paysage.jpg', 'telegram-canal-portrait.jpg', 'telegram-canal-avatar.jpg']) {
    assert.ok(invitation.includes(photo), photo);
    assert.ok(existsSync(new URL(`../public/business-assets/${photo}`, import.meta.url)), photo);
  }
  assert.match(invitation, /const images = 'https:\/\/investprotrading\.fr\/business-assets\/';/);
});

test('WhatsApp : le numéro d’Enrick, avec un message déjà écrit qui dit d’où vient la personne', () => {
  const ligne = invitation.match(/const whatsapp = 'https:\/\/wa\.me\/(\d+)\?text=' \+ encodeURIComponent\('([^']+)'\);/);
  assert.ok(ligne, 'lien WhatsApp avec message');
  assert.equal(ligne[1], '6285128115218', 'son numéro de Bali, +62 851 2811 5218');
  assert.equal(ligne[2], 'Salut Enrick ! Je viens de ta page de conférence, je voudrais des infos sur ton groupe privé 🙌');
  assert.match(invitation, /querySelector\('\[data-lek-tg-whatsapp\]'\)\.addEventListener\('click', \(\) => setTimeout\(fermer, 400\)\)/, 'la fenêtre se ferme derrière');
});
