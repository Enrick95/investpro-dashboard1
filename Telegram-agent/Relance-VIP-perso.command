#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Relance du dossier « VIP perso » depuis ton compte Telegram PERSO ==="
echo "Le message est dans « message-relance-VIP-perso.txt » (dans ce dossier) : il part tel quel."
echo "D'abord un test dans tes « Messages enregistrés », puis la liste des personnes."
echo "Rien ne part tant que tu n'as pas tapé OUI."
echo
TG_AGENT_ACCOUNT=perso .venv/bin/tg-followup relance-dossier --dossier "VIP perso" --message-fichier message-relance-VIP-perso.txt --campagne blue-edge-2027 --nombre 71 --deja-dit "blue edge"
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
