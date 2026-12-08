// Page lekacademy.com/enrick : l'image d'aperçu de la vidéo, une page qui tient bon quand le serveur redémarre,
// et l'invitation à rejoindre le canal Telegram d'Enrick (lien en bio TikTok).
// Une règle Vercel du projet lekacademy-enrick sert ce fichier à la place du fichier principal de la page
// (/enrick/assets/index-<empreinte>.js, quelle que soit l'empreinte : la règle tient quand la page est republiée).
// Le fichier d'origine est chargé tel quel juste après, à la même adresse avec ?orig=1 (qui passe à côté de la règle).
//
// Pourquoi les relances : le serveur de lekacademy.com démarre et s'arrête à la demande. Quand une visite tombe à ce
// moment-là, le chargement de la vidéo échoue (sur iPhone : triangle barré, la vidéo ne se lance plus), ou bien les
// informations de la conférence n'arrivent pas et la page reste sur un message d'erreur. Le navigateur ne réessaie
// pas de lui-même : ce fichier le fait, quelques fois, uniquement pour ces lectures.

// Adresse du fichier demandé par la page (la règle réécrit sans changer l'adresse vue par le navigateur).
const pageOrigine = new URL(import.meta.url).pathname + '?orig=1';
const apercu = 'https://investprotrading.fr/conference-assets/apercu-video-enrick.jpg';
const attendre = ms => new Promise(resolve => setTimeout(resolve, ms));

// 1. Les informations de la conférence (lecture seule) : on réessaie si le serveur ne répond pas ou répond en erreur.
//    Les envois (inscription, code e-mail) ne sont jamais renvoyés automatiquement.
const lecturesConference = /^\/api\/conference(?:\?[^/#]*)?$|^\/api\/conference\/registration\/[^/?#]+$/;
const fetchOrigine = window.fetch.bind(window);
window.fetch = async function fetchConference(ressource, options) {
  const adresse = typeof ressource === 'string' ? ressource : ressource instanceof URL ? ressource.href : ressource && ressource.url;
  const methode = String((options && options.method) || (ressource instanceof Request && ressource.method) || 'GET').toUpperCase();
  if (methode !== 'GET' || typeof adresse !== 'string' || !lecturesConference.test(adresse)) return fetchOrigine(ressource, options);
  for (let essai = 1; ; essai += 1) {
    try {
      const reponse = await fetchOrigine(ressource, options);
      if (reponse.status < 500 || essai >= 4) return reponse;
    } catch (erreur) {
      if (essai >= 4) throw erreur;
    }
    await attendre(800 * essai);
  }
};

// 2. La vidéo : l'image d'aperçu, la copie servie par investprotrading.fr (réseau de diffusion de Vercel, sans le
//    serveur de lekacademy.com), puis de nouveaux essais si son chargement échoue, en reprenant là où la personne en était.
//    Si la copie ne répond pas, la vidéo repasse sur l'adresse d'origine.
const videoOrigine = 'https://lekacademy.com/enrick-presentation-hd.mp4';
const videoCopie = 'https://investprotrading.fr/conference-assets/enrick-presentation-hd.mp4';
const videosSuivies = new WeakSet();
let relancesVideo = 0;

function fiabiliserVideo(video) {
  const adresse = video.currentSrc || video.src || '';
  const lisible = !/\.mp4(?:[?#]|$)/i.test(adresse) || video.canPlayType('video/mp4; codecs="avc1.640028"') !== '';
  let essais = 0, position = 0, enLecture = false, reprise = null;
  video.addEventListener('timeupdate', () => { if (!video.seeking && video.currentTime > 0) position = video.currentTime; });
  video.addEventListener('play', () => { enLecture = true; });
  video.addEventListener('pause', () => { if (!video.error) enLecture = false; });
  video.addEventListener('ended', () => { enLecture = false; position = 0; });
  video.addEventListener('playing', () => { essais = 0; });

  function relancer() {
    if (!lisible) return;
    const surCopie = video.getAttribute('src') === videoCopie;
    if (!surCopie && (essais >= 5 || relancesVideo >= 15)) return;
    if (!surCopie) { essais += 1; relancesVideo += 1; }
    const instant = position, relire = enLecture;
    setTimeout(() => {
      if (reprise) video.removeEventListener('loadedmetadata', reprise);
      reprise = null;
      if (instant > 0 || relire) {
        reprise = () => {
          reprise = null;
          if (instant > 0) { try { video.currentTime = instant; } catch (_) { /* La vidéo repartira du début. */ } }
          if (relire) { const lecture = video.play(); if (lecture && lecture.catch) lecture.catch(() => {}); }
        };
        video.addEventListener('loadedmetadata', reprise, { once: true });
      }
      if (surCopie) video.setAttribute('src', videoOrigine);
      else video.load();
    }, surCopie ? 0 : 700 * essais);
  }

  video.addEventListener('error', relancer);
  if (video.error) relancer();
}

function preparerVideos() {
  for (const video of document.querySelectorAll('.conf-video video')) {
    if (videosSuivies.has(video)) continue;
    videosSuivies.add(video);
    if (!video.hasAttribute('poster')) video.setAttribute('poster', apercu);
    if (video.getAttribute('src') === videoOrigine) video.setAttribute('src', videoCopie);
    fiabiliserVideo(video);
  }
}

new MutationObserver(preparerVideos).observe(document.documentElement, { childList: true, subtree: true });

// 3. Enfin, la page elle-même (servie par le réseau de diffusion de Vercel, donc fiable ; un second essai au cas où).
import(pageOrigine).catch(() => attendre(1000).then(() => import(pageOrigine + '&essai=2')));

// 4. L'invitation à rejoindre le canal Telegram (voir plus bas), installée une fois la page lancée : une erreur ici
//    ne peut pas empêcher la conférence de s'afficher.
try { invitationTelegram(); } catch (_) { /* La page de la conférence reste telle quelle. */ }

// Invitation Telegram : les gens arrivent sur la conférence depuis le lien en bio TikTok ; sans elle, ils ne trouvaient
// plus le canal Telegram. À l'arrivée, une fenêtre (une fois par visite) : « Rejoindre mon canal Telegram », puis
// « Me contacter sur WhatsApp » (son numéro de Bali, avec un message qui dit que la personne vient de la conférence),
// puis « Je m'inscris à la conférence », qui mène au formulaire. Ensuite, un bouton Telegram reste en bas de
// l'écran (caché quand le formulaire, une vidéo en lecture ou le clavier sont à l'écran). Tout est ajouté à côté de la
// page, jamais dedans : la conférence elle-même ne change pas. Pour tout retirer : invitationActive = false.
function invitationTelegram() {
  const invitationActive = true;
  const canal = 'https://t.me/+mAcBYu895IxiMTdk';
  const whatsapp = 'https://wa.me/6285128115218?text=' + encodeURIComponent('Salut Enrick ! Je viens de ta page de conférence, je voudrais des infos sur ton groupe privé 🙌');
  const images = 'https://investprotrading.fr/business-assets/';
  const vueKey = 'enrick-conference-invitation-telegram';
  const rejointKey = 'enrick-telegram-rejoint';
  const rejointMemoire = 30 * 24 * 60 * 60 * 1000;
  const surConference = () => /^\/enrick\/?$/.test(location.pathname);
  if (!invitationActive || !surConference()) return;

  const avion = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" focusable="false"><path d="m21 3-6.5 18-4-7.5L3 9.5 21 3Z"/><path d="m10.5 13.5 5-5"/></svg>';
  const coche = '<span aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" focusable="false"><path d="m5 12.5 4.2 4.2L19 7"/></svg></span>';
  const calendrier = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" focusable="false"><rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M8 3v4M16 3v4M3.5 10h17M8.5 14.5l2.2 2.2 4.8-4.7"/></svg>';
  const bulle = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" focusable="false"><path d="M20.5 11.6a8.4 8.4 0 0 1-12.4 7.4L3.5 20.5l1.6-4.4a8.4 8.4 0 1 1 15.4-4.5Z"/><path d="M9.2 8.6c.2-.4.6-.5.9-.4l.8.2c.2.1.4.3.4.5l.2 1.3c0 .2 0 .4-.2.6l-.5.5c.6 1.2 1.5 2.1 2.7 2.7l.5-.5c.2-.2.4-.2.6-.2l1.3.2c.2 0 .4.2.5.4l.2.8c.1.3 0 .7-.4.9-.7.4-1.6.5-2.4.2-2-.7-3.6-2.3-4.3-4.3-.3-.8-.2-1.7.2-2.4Z"/></svg>';
  const croix = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" focusable="false"><path d="m6 6 12 12M18 6 6 18"/></svg>';

  const styles = `
.lek-tg{--tg-texte:#edf3ff;--tg-doux:#aebfd8;--tg-discret:#8ea3bf;--tg-bleu:#0066ff;--tg-bleu-clair:#428cff;--tg-telegram:#2aabee;--tg-telegram-fonce:#1688cf;box-sizing:border-box;position:fixed;width:calc(100% - 24px);max-width:440px;max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px);margin:auto;padding:0;overflow:auto;overscroll-behavior:contain;border:1px solid #365480;border-radius:24px;background:linear-gradient(160deg,#101e33,#080f1b 62%);color:var(--tg-texte);font:14px/1.45 Inter,Arial,sans-serif;text-align:left;box-shadow:0 28px 100px #000b,0 0 48px #0066ff1f,inset 0 1px #ffffff14;color-scheme:dark}
.lek-tg:not([open]){display:none}
.lek-tg[open]{animation:lek-tg-arrivee .5s cubic-bezier(.2,.8,.2,1) both}
.lek-tg::backdrop{background:#01050dd9;-webkit-backdrop-filter:blur(7px);backdrop-filter:blur(7px)}
.lek-tg[open]::backdrop{animation:lek-tg-fondu .35s ease both}
.lek-tg *,.lek-tg-flottant,.lek-tg-flottant *{box-sizing:border-box}
.lek-tg svg,.lek-tg-flottant svg{display:block;flex:none;pointer-events:none}
html.lek-tg-ouverte{overflow:hidden}
.lek-tg-visuel{position:relative;height:clamp(150px,26dvh,205px);overflow:hidden;background:#0c1524}
.lek-tg-photo{position:absolute;inset:0;display:block;width:100%;height:100%;max-width:none;object-fit:cover;object-position:50% 42%;filter:brightness(1.12) saturate(1.05)}
.lek-tg-visuel:after{content:"";position:absolute;inset:0;background:linear-gradient(180deg,#0009,transparent 34%,transparent 56%,#0d192b 100%);pointer-events:none}
.lek-tg-canal{position:absolute;z-index:1;left:22px;bottom:10px;display:flex;align-items:center;gap:11px}
.lek-tg-avatar{position:relative;width:48px;height:48px;flex:none;padding:2px;border-radius:50%;background:linear-gradient(140deg,#9adcff,var(--tg-telegram) 55%,#0b5f99)}
.lek-tg-avatar img{display:block;width:100%;height:100%;border:2px solid #0d192b;border-radius:50%;object-fit:cover}
.lek-tg-avatar>span{position:absolute;right:-3px;bottom:-3px;display:grid;place-items:center;width:21px;height:21px;border:2px solid #0d192b;border-radius:50%;background:var(--tg-telegram);color:#fff}
.lek-tg-avatar>span svg{width:11px;height:11px}
.lek-tg-canal-texte{display:grid;gap:1px}
.lek-tg-canal-texte strong{color:#fff;font-size:15px;font-weight:700;letter-spacing:-.01em}
.lek-tg-canal-texte span{color:#cfe6ff;font-size:12px}
.lek-tg-fermer{position:absolute;z-index:3;top:12px;right:12px;display:grid;place-items:center;width:44px;height:44px;margin:0;padding:0;border:1px solid #ffffff30;border-radius:50%;background:#0b1526c2;-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);color:#fff;cursor:pointer}
.lek-tg-fermer svg{width:20px;height:20px}
.lek-tg-contenu{display:grid;gap:14px;padding:14px 24px 18px}
.lek-tg h2{margin:0;color:var(--tg-texte);font-size:34px;font-weight:700;line-height:1.04;letter-spacing:-.04em;text-wrap:balance}
.lek-tg h2 em{color:var(--tg-bleu-clair);font-style:normal}
.lek-tg h2:focus{outline:none}
.lek-tg-texte{margin:0;color:var(--tg-doux);font-size:14px;line-height:1.55}
.lek-tg-points{display:grid;gap:9px;margin:0;padding:0;list-style:none}
.lek-tg-points li{display:flex;align-items:center;gap:11px;margin:0;color:#e3ecfb;font-size:14px;line-height:1.35}
.lek-tg-points li>span{display:grid;place-items:center;width:22px;height:22px;flex:none;border:1px solid #6fb8ff4d;border-radius:50%;background:#2aabee24;color:#9adcff}
.lek-tg-points svg{width:13px;height:13px}
.lek-tg-actions{display:grid;gap:10px;margin-top:4px}
.lek-tg-rejoindre,.lek-tg-conference,.lek-tg-whatsapp{display:flex;align-items:center;justify-content:center;gap:14px;text-decoration:none;cursor:pointer;-webkit-tap-highlight-color:transparent}
.lek-tg-rejoindre{position:relative;isolation:isolate;overflow:hidden;min-height:58px;padding:10px 12px 10px 22px;border:1px solid #7fd0ff;border-radius:12px;background:linear-gradient(135deg,#35b4f2,var(--tg-telegram-fonce));color:#fff;font-size:16px;font-weight:700;letter-spacing:-.01em;box-shadow:0 12px 32px #1688cf4d,0 0 28px #2aabee38,inset 0 1px #ffffff40;transition:transform .2s,box-shadow .2s,filter .2s}
.lek-tg-reflet{position:absolute;z-index:-1;inset:-150%;pointer-events:none;background:conic-gradient(transparent 82%,#ffffffa8,transparent);animation:lek-tg-reflet 4.6s linear infinite;-webkit-mask-image:linear-gradient(#000,transparent 36%,transparent 64%,#000);mask-image:linear-gradient(#000,transparent 36%,transparent 64%,#000)}
.lek-tg-rejoindre-icone{display:grid;place-items:center;width:34px;height:34px;flex:none;border:1px solid #ffffff73;border-radius:50%;background:linear-gradient(140deg,#ffffff40,#ffffff0f)}
.lek-tg-rejoindre-icone svg{width:17px;height:17px}
.lek-tg-rejoindre:hover{transform:translateY(-1.5px);filter:brightness(1.06);box-shadow:0 14px 36px #1688cf66,0 0 36px #2aabee4d,inset 0 1px #ffffff40}
.lek-tg-rejoindre:active{transform:translateY(0) scale(.99)}
.lek-tg-conference{min-height:52px;padding:8px 12px 8px 20px;border:1px solid #84b4ff66;border-radius:12px;background:#0066ff29;color:#e8f1ff;font-size:15px;font-weight:600;transition:border-color .2s,background .2s}
.lek-tg-conference-icone{display:grid;place-items:center;width:30px;height:30px;flex:none;border:1px solid #8ab8ff66;border-radius:9px;background:linear-gradient(140deg,#c5dfff24,#ffffff05);color:#aed0ff}
.lek-tg-conference-icone svg{width:17px;height:17px}
.lek-tg-conference:hover{border-color:#9cc5ff;background:#0066ff40}
.lek-tg-whatsapp{min-height:52px;padding:8px 12px 8px 20px;border:1px solid #57d68d4d;border-radius:12px;background:#25d36617;color:#e8f1ff;font-size:15px;font-weight:600;transition:border-color .2s,background .2s}
.lek-tg-whatsapp-icone{display:grid;place-items:center;width:30px;height:30px;flex:none;border:1px solid #5fe39a66;border-radius:9px;background:linear-gradient(140deg,#25d36638,#ffffff05);color:#7ff0ad}
.lek-tg-whatsapp-icone svg{width:18px;height:18px}
.lek-tg-whatsapp:hover{border-color:#7ff0ad;background:#25d3662b}
.lek-tg-risque{margin:0;color:var(--tg-discret);font-size:11px;line-height:1.4;text-align:center}
.lek-tg a:focus-visible,.lek-tg button:focus-visible,.lek-tg-flottant:focus-visible{outline:2px solid #9adcff;outline-offset:4px}
.lek-tg-flottant{position:fixed;z-index:50;right:max(16px,env(safe-area-inset-right,0px));bottom:calc(16px + env(safe-area-inset-bottom,0px));display:flex;align-items:center;gap:10px;min-height:50px;padding:6px 18px 6px 7px;border:1px solid #7fd0ff;border-radius:999px;background:linear-gradient(135deg,#35b4f2,#1688cf);color:#fff;font:700 14px/1.2 Inter,Arial,sans-serif;letter-spacing:-.01em;text-decoration:none;box-shadow:0 12px 30px #000a,0 0 24px #2aabee59,inset 0 1px #ffffff40;opacity:0;visibility:hidden;transform:translateY(14px);transition:opacity .3s,transform .3s,visibility 0s .3s;-webkit-tap-highlight-color:transparent}
.lek-tg-flottant.est-visible{opacity:1;visibility:visible;transform:none;transition:opacity .3s,transform .3s}
.lek-tg-flottant-icone{display:grid;place-items:center;width:36px;height:36px;flex:none;border-radius:50%;background:#ffffff2e;border:1px solid #ffffff66}
.lek-tg-flottant-icone svg{width:17px;height:17px}
.lek-tg-court,.lek-tg-libelle-court{display:none}
@media (min-width:760px) and (min-height:560px){
  .lek-tg{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr);width:calc(100% - 64px);max-width:880px;max-height:calc(100vh - 48px);max-height:calc(100dvh - 48px);border-radius:28px}
  .lek-tg-visuel{height:auto;min-height:540px}
  .lek-tg-visuel:after{background:linear-gradient(180deg,#0008,transparent 30%,transparent 60%,#0d192be0 100%)}
  .lek-tg-canal{left:26px;bottom:24px}
  .lek-tg-contenu{align-content:center;gap:16px;padding:58px 48px 34px}
  .lek-tg h2{font-size:46px}
  .lek-tg-texte{max-width:36ch;font-size:15px}
  .lek-tg-points li{font-size:15px}
  .lek-tg-actions{margin-top:8px}
  .lek-tg-flottant{right:max(24px,env(safe-area-inset-right,0px));bottom:calc(24px + env(safe-area-inset-bottom,0px))}
}
@media (max-width:400px){
  .lek-tg-rejoindre{gap:10px;padding-left:18px;font-size:15px}
  .lek-tg-rejoindre-icone{width:30px;height:30px}
  .lek-tg-conference,.lek-tg-whatsapp{gap:12px;padding-left:16px;font-size:14.5px}
}
@media (max-width:380px){
  .lek-tg-long{display:none}
  .lek-tg-court{display:inline}
}
@media (max-width:360px){
  .lek-tg{border-radius:20px}
  .lek-tg-contenu{gap:12px;padding:12px 16px 14px}
  .lek-tg h2{font-size:29px}
  .lek-tg-canal{left:16px}
  .lek-tg-rejoindre{gap:8px;min-height:54px;padding:8px 8px 8px 14px;font-size:14.5px}
  .lek-tg-rejoindre-icone{width:28px;height:28px}
  .lek-tg-libelle-long{display:none}
  .lek-tg-libelle-court{display:inline}
  .lek-tg-conference,.lek-tg-whatsapp{padding:8px 14px;font-size:14px}
  .lek-tg-conference-icone,.lek-tg-whatsapp-icone{display:none}
}
@media (max-width:759px) and (max-height:719px){
  .lek-tg-visuel{height:140px}
  .lek-tg-texte{display:none}
  .lek-tg-contenu{gap:12px}
  .lek-tg h2{font-size:30px}
}
@media (max-width:759px) and (max-height:600px){
  .lek-tg-visuel{height:116px}
  .lek-tg-contenu{gap:10px;padding-top:10px;padding-bottom:12px}
  .lek-tg h2{font-size:27px}
  .lek-tg-points{gap:6px}
  .lek-tg-actions{gap:8px;margin-top:2px}
  .lek-tg-rejoindre{min-height:50px}
  .lek-tg-conference,.lek-tg-whatsapp{min-height:46px}
}
@media (prefers-reduced-motion:reduce){
  .lek-tg[open],.lek-tg[open]::backdrop,.lek-tg-reflet{animation:none}
  .lek-tg-rejoindre,.lek-tg-conference,.lek-tg-whatsapp,.lek-tg-flottant,.lek-tg-flottant.est-visible{transition:none}
}
@keyframes lek-tg-arrivee{from{opacity:0;transform:translateY(16px) scale(.985)}}
@keyframes lek-tg-fondu{from{opacity:0}}
@keyframes lek-tg-reflet{to{transform:rotate(360deg)}}
`;

  const fenetreHtml = `
  <div class="lek-tg-visuel">
    <picture><source media="(min-width: 760px) and (min-height: 560px)" srcset="${images}telegram-canal-portrait.jpg" width="720" height="1058"><img class="lek-tg-photo" src="${images}telegram-canal-paysage.jpg" alt="Enrick devant ses écrans de trading" width="1100" height="594" decoding="async"></picture>
    <div class="lek-tg-canal">
      <span class="lek-tg-avatar"><img src="${images}telegram-canal-avatar.jpg" alt="" width="144" height="144" decoding="async"><span aria-hidden="true">${avion}</span></span>
      <span class="lek-tg-canal-texte"><strong>Enrick 95</strong><span>Près de 4 000 membres</span></span>
    </div>
  </div>
  <button class="lek-tg-fermer" type="button" data-lek-tg-fermer aria-label="Fermer">${croix}</button>
  <div class="lek-tg-contenu">
    <h2 id="lek-tg-titre" tabindex="-1" autofocus>Ne rate plus<br><em>mes analyses.</em></h2>
    <p class="lek-tg-texte" id="lek-tg-texte">Je partage sur mon canal Telegram ma façon de travailler, pour t’aider à comprendre tes décisions.</p>
    <ul class="lek-tg-points">
      <li>${coche}Mes analyses et mes zones en H4</li>
      <li>${coche}Les retours de la communauté</li>
      <li>${coche}Gratuit, tu rejoins en un clic</li>
    </ul>
    <div class="lek-tg-actions">
      <a class="lek-tg-rejoindre" href="${canal}" target="_blank" rel="noopener noreferrer" data-lek-tg-rejoindre><span class="lek-tg-reflet" aria-hidden="true"></span><span class="lek-tg-libelle-long">Rejoindre mon canal Telegram</span><span class="lek-tg-libelle-court">Rejoindre mon Telegram</span><span class="lek-tg-rejoindre-icone" aria-hidden="true">${avion}</span></a>
      <a class="lek-tg-whatsapp" href="${whatsapp}" target="_blank" rel="noopener noreferrer" data-lek-tg-whatsapp><span>Me contacter sur WhatsApp</span><span class="lek-tg-whatsapp-icone" aria-hidden="true">${bulle}</span></a>
      <a class="lek-tg-conference" href="#inscription" data-lek-tg-conference><span>Je m’inscris à la conférence</span><span class="lek-tg-conference-icone" aria-hidden="true">${calendrier}</span></a>
    </div>
    <p class="lek-tg-risque">Le trading comporte un risque de perte en capital.</p>
  </div>`;

  let fenetre = null, flottant = null, pret = false, formulaireVisible = false, saisie = false, videoEnLecture = false, retourFocus = null;

  function lire(stockage, cle) { try { return window[stockage].getItem(cle); } catch (_) { return null; } }
  function ecrire(stockage, cle, valeur) { try { window[stockage].setItem(cle, valeur); } catch (_) { /* Navigation privée : sans mémoire. */ } }

  function majFlottant() {
    if (!flottant) return;
    const visible = pret && surConference() && !(fenetre && fenetre.open) && !formulaireVisible && !saisie && !videoEnLecture;
    flottant.classList.toggle('est-visible', visible);
    if (visible) flottant.removeAttribute('tabindex'); else flottant.setAttribute('tabindex', '-1');
  }

  function fermer() {
    if (fenetre && fenetre.open) fenetre.close();
  }

  function installer() {
    const style = document.createElement('style');
    style.id = 'lek-tg-styles';
    style.textContent = styles;
    document.head.appendChild(style);

    flottant = document.createElement('a');
    flottant.className = 'lek-tg-flottant';
    flottant.href = canal;
    flottant.target = '_blank';
    flottant.rel = 'noopener noreferrer';
    flottant.setAttribute('aria-label', 'Rejoindre mon canal Telegram');
    flottant.innerHTML = `<span class="lek-tg-flottant-icone" aria-hidden="true">${avion}</span><span class="lek-tg-long" aria-hidden="true">Rejoindre mon Telegram</span><span class="lek-tg-court" aria-hidden="true">Mon Telegram</span>`;
    flottant.addEventListener('click', () => ecrire('localStorage', rejointKey, String(Date.now())));
    document.body.appendChild(flottant);

    // Le bouton s'efface quand il gênerait : formulaire d'inscription à l'écran, clavier ouvert, vidéo en lecture.
    document.addEventListener('focusin', event => { saisie = !!(event.target && event.target.matches && event.target.matches('input,textarea,select')); majFlottant(); });
    document.addEventListener('focusout', () => { saisie = false; majFlottant(); });
    document.addEventListener('play', event => { if (event.target instanceof HTMLVideoElement) { videoEnLecture = true; majFlottant(); } }, true);
    for (const type of ['pause', 'ended']) document.addEventListener(type, event => { if (event.target instanceof HTMLVideoElement) { videoEnLecture = false; majFlottant(); } }, true);
    window.addEventListener('popstate', majFlottant);
    if ('IntersectionObserver' in window) {
      let suivi = null;
      const observateur = new IntersectionObserver(entrees => {
        for (const entree of entrees) formulaireVisible = entree.isIntersecting;
        majFlottant();
      });
      const suivreFormulaire = () => {
        const formulaire = document.getElementById('inscription');
        if (formulaire && formulaire !== suivi) {
          if (suivi) observateur.unobserve(suivi);
          suivi = formulaire;
          observateur.observe(formulaire);
        }
      };
      suivreFormulaire();
      new MutationObserver(() => { suivreFormulaire(); majFlottant(); }).observe(document.getElementById('root') || document.body, { childList: true, subtree: true });
    }

    // La fenêtre d'arrivée : une fois par visite, et pas pendant 30 jours après un clic sur « Rejoindre ».
    const dejaVue = lire('sessionStorage', vueKey) === '1';
    const rejointLe = Number(lire('localStorage', rejointKey));
    const rejointRecemment = rejointLe > 0 && Date.now() - rejointLe < rejointMemoire;
    const lienPersonnel = new URLSearchParams(location.search).has('inscription');
    if (dejaVue || rejointRecemment || lienPersonnel || typeof HTMLDialogElement !== 'function') {
      pret = true;
      majFlottant();
      return;
    }

    fenetre = document.createElement('dialog');
    fenetre.className = 'lek-tg';
    fenetre.setAttribute('aria-labelledby', 'lek-tg-titre');
    fenetre.setAttribute('aria-describedby', 'lek-tg-texte');
    fenetre.innerHTML = fenetreHtml;
    document.body.appendChild(fenetre);
    if (typeof fenetre.showModal !== 'function') { fenetre.remove(); fenetre = null; pret = true; majFlottant(); return; }

    fenetre.querySelector('[data-lek-tg-fermer]').addEventListener('click', fermer);
    fenetre.querySelector('[data-lek-tg-rejoindre]').addEventListener('click', () => {
      ecrire('localStorage', rejointKey, String(Date.now()));
      // Telegram s'ouvre à côté (application ou nouvel onglet) : au retour, la conférence est dégagée.
      setTimeout(fermer, 400);
    });
    // WhatsApp s'ouvre à côté : au retour, la conférence est dégagée.
    fenetre.querySelector('[data-lek-tg-whatsapp]').addEventListener('click', () => setTimeout(fermer, 400));
    fenetre.querySelector('[data-lek-tg-conference]').addEventListener('click', event => {
      event.preventDefault();
      fermer();
      const formulaire = document.getElementById('inscription');
      if (!formulaire) return;
      const doux = !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
      requestAnimationFrame(() => formulaire.scrollIntoView({ behavior: doux ? 'smooth' : 'auto', block: 'start' }));
    });
    fenetre.addEventListener('click', event => {
      if (event.target !== fenetre) return;
      const zone = fenetre.getBoundingClientRect();
      if (event.clientX < zone.left || event.clientX > zone.right || event.clientY < zone.top || event.clientY > zone.bottom) fermer();
    });
    fenetre.addEventListener('close', () => {
      document.documentElement.classList.remove('lek-tg-ouverte');
      if (retourFocus && retourFocus !== document.body && retourFocus.isConnected) retourFocus.focus({ preventScroll: true });
      pret = true;
      majFlottant();
    });

    function ouvrir() {
      // Page ouverte en arrière-plan : on attend que la personne la regarde.
      if (document.hidden) { document.addEventListener('visibilitychange', ouvrir, { once: true }); return; }
      // Jamais par-dessus la fenêtre d'inscription de la page ni pendant une saisie.
      if (document.querySelector('dialog[open]') || saisie || !surConference()) { pret = true; majFlottant(); return; }
      retourFocus = document.activeElement;
      fenetre.showModal();
      document.documentElement.classList.add('lek-tg-ouverte');
      ecrire('sessionStorage', vueKey, '1');
      majFlottant();
    }
    setTimeout(ouvrir, 900);
  }

  // On attend que la conférence soit à l'écran (la page se construit après le chargement de ses informations).
  let fini = false;
  const lancer = () => {
    if (fini || !document.querySelector('.conference .conf-hero')) return false;
    fini = true;
    try { installer(); } catch (_) { /* La conférence reste telle quelle. */ }
    return true;
  };
  if (lancer()) return;
  const attente = new MutationObserver(() => { if (lancer()) attente.disconnect(); });
  attente.observe(document.documentElement, { childList: true, subtree: true });
  setTimeout(() => attente.disconnect(), 30000);
}
