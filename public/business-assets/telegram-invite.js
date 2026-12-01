(() => {
  'use strict';
  // Invitation à rejoindre le canal Telegram : elle s'ouvre à l'arrivée sur la page, une fois par visite.
  // Elle ne revient pas pendant 30 jours pour quelqu'un qui a déjà cliqué sur « Rejoindre mon canal Telegram ».
  // Pour la retirer : data-enabled="false" sur <dialog id="business-telegram">.
  const dialog = document.getElementById('business-telegram');
  if (!dialog || dialog.dataset.enabled !== 'true' || typeof dialog.showModal !== 'function') return;

  const seenKey = 'enrick-invitation-telegram';
  const joinedKey = 'enrick-telegram-rejoint';
  const joinedMemory = 30 * 24 * 60 * 60 * 1000;
  let restoreFocus;

  function close() {
    if (dialog.open) dialog.close();
  }

  function open() {
    if (dialog.open) return;
    restoreFocus = document.activeElement;
    dialog.showModal();
    document.documentElement.classList.add('biz-telegram-open');
    try { sessionStorage.setItem(seenKey, '1'); } catch (_) { /* Stockage indisponible en navigation privée. */ }
  }

  dialog.querySelectorAll('[data-telegram-close]').forEach(button => button.addEventListener('click', close));
  dialog.querySelector('[data-telegram-join]')?.addEventListener('click', () => {
    try { localStorage.setItem(joinedKey, String(Date.now())); } catch (_) { /* Sans stockage, l'invitation reviendra à la prochaine visite. */ }
    // Telegram s'ouvre à côté (application ou nouvel onglet) : au retour, la page est déjà dégagée.
    setTimeout(close, 400);
  });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) close();
  });
  dialog.addEventListener('close', () => {
    document.documentElement.classList.remove('biz-telegram-open');
    if (restoreFocus && restoreFocus !== document.body && restoreFocus.isConnected) restoreFocus.focus({ preventScroll: true });
  });

  let seen = false;
  let joinedRecently = false;
  try { seen = sessionStorage.getItem(seenKey) === '1'; } catch (_) { /* Sans stockage, l'invitation s'affiche à chaque chargement. */ }
  try {
    const joinedAt = Number(localStorage.getItem(joinedKey));
    joinedRecently = joinedAt > 0 && Date.now() - joinedAt < joinedMemory;
  } catch (_) { /* Idem. */ }
  if (seen || joinedRecently) return;

  function openOnArrival() {
    // Page ouverte en arrière-plan : on attend que la personne la regarde.
    if (document.hidden) {
      document.addEventListener('visibilitychange', openOnArrival, { once: true });
      return;
    }
    // Jamais par-dessus une image agrandie, le questionnaire d'accompagnement ou un champ en cours de saisie.
    if (document.querySelector('dialog[open], .lead-flow-overlay.is-open') || document.activeElement?.matches('input,textarea,select')) return;
    open();
  }

  setTimeout(openOnArrival, 800);
})();
