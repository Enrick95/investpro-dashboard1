#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Dossiers VIP sur ton compte Telegram PERSO ==="
echo "Range dans un dossier « VIP perso » tes conversations avec les membres d'InvestPro Trading VIP."
echo "Aucun message n'est envoyé. Les autres dossiers de ton compte ne bougent pas."
echo "L'agent de relances peut rester ouvert : il reste sur le compte support."
echo
echo "La première fois, Telegram te demande de connecter ton compte perso, ici, dans cette fenêtre :"
echo "  1. ton numéro au format international : +33 puis ton numéro sans le 0 du début, puis Entrée ;"
echo "  2. le code que Telegram t'envoie dans l'application, puis Entrée ;"
echo "  3. ton mot de passe de double authentification si tu en as un, puis Entrée (il ne s'affiche pas)."
echo "Ces informations restent sur ton Mac : ne les envoie jamais dans le chat."
echo
TG_AGENT_ACCOUNT=perso .venv/bin/tg-followup vip-folders --apply
echo
read -r -p "Appuie sur Entrée pour fermer cette fenêtre." _
