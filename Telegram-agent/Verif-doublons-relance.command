#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Doublons : dossiers « Relance 1 » à « Relance 5 » comparés à « VIP 1 » et « VIP 2 » (compte support) ==="
echo "Lecture seule : rien n'est modifié, rien n'est envoyé."
if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "L'agent de relances est ouvert : ferme d'abord sa fenêtre, puis relance cette commande."
  read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
  exit 1
fi
echo
.venv/bin/tg-followup folders-report --dossiers "Relance 1" "Relance 2" "Relance 3" "Relance 4" "Relance 5" --contre "VIP 1" "VIP 2" --campagne blue-edge-2027-prospects
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
