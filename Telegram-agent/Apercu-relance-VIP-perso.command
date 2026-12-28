#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Aperçu de la relance « VIP perso » : rien n'est envoyé, pas même le test ==="
echo
TG_AGENT_ACCOUNT=perso .venv/bin/tg-followup relance-dossier --dossier "VIP perso" --message-fichier message-relance-VIP-perso.txt --campagne blue-edge-2027 --nombre 71 --deja-dit "blue edge" --apercu
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
