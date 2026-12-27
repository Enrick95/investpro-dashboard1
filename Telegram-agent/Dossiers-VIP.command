#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Dossiers VIP (compte InvestPro Support) ==="
echo "Range les conversations des membres d'InvestPro Trading VIP dans des dossiers Telegram « VIP »."
echo "Aucun message n'est envoyé. Les autres dossiers ne bougent pas."
echo
if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "L'agent de relances est ouvert dans une autre fenêtre du Terminal."
  echo "Ferme cette fenêtre-là, puis double-clique à nouveau sur Dossiers-VIP.command."
  echo
  read -r -p "Appuie sur Entrée pour fermer." _
  exit 1
fi
echo "Si Telegram demande ton numéro, un code ou ton mot de passe 2FA, tape-les ici."
echo
.venv/bin/tg-followup vip-folders --apply
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
