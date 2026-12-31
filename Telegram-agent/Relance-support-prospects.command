#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Relance « Relance 1 » à « Relance 5 » depuis le compte support (validée par Enrick le 31/12) ==="
echo "Tout le dossier, sans tri (demandé par Enrick). 100 personnes par jour au plus, chaque message programmé pour quand la personne ouvre Telegram."
echo "Une série maintenant, puis une chaque jour à 12 h jusqu'à la fin. Laisse le Mac allumé et cette fenêtre ouverte."
echo "Pendant ce temps, l'agent de relances reste fermé (même compte Telegram). Fermer cette fenêtre arrête la relance ;"
echo "la relancer reprend là où on en était, sans doublon."
if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "L'agent de relances est ouvert : ferme d'abord sa fenêtre, puis relance cette commande."
  read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
  exit 1
fi
echo
caffeinate -i .venv/bin/tg-followup relance-dossier --dossier "Relance 1" "Relance 2" "Relance 3" "Relance 4" "Relance 5" --message-fichier message-relance-prospects-2027.txt --campagne blue-edge-2027-prospects --par-jour 100 --heure 12 --tout-le-dossier --confirme
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
