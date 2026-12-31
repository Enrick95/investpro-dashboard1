#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Aperçu de la relance « Relance 1 » à « Relance 5 » (compte support) ==="
echo "Seul le test part, dans les « Messages enregistrés » du compte support. Personne d'autre ne reçoit rien."
if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "L'agent de relances est ouvert : ferme d'abord sa fenêtre, puis relance cette commande."
  read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
  exit 1
fi
echo
.venv/bin/tg-followup relance-dossier --dossier "Relance 1" "Relance 2" "Relance 3" "Relance 4" "Relance 5" --message-fichier message-relance-prospects-2027.txt --campagne blue-edge-2027-prospects --nombre 1000 --sauf-vip --deja-dit "blue edge" --apercu-test
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
