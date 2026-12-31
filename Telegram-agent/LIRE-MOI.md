# Agent de relance Telegram (compte InvestPro Support)

L’agent tourne sur le Mac d’Enrick, dans `~/Documents/ChatGPT/TELEGRAM`. C’est là que le compte Telegram support est connecté : la session et les identifiants (`data/`) ne quittent jamais ce Mac et ne sont jamais dans ce dépôt.

## Utilisation

1. Double-cliquer sur `Lancer-agent-relances.command`. La fenêtre du Terminal doit rester ouverte.
2. La plateforme s’ouvre sur `http://127.0.0.1:8765`. Elle est aussi dans l’admin du site, onglet **Agent Telegram**, ouvert dans Chrome sur ce même Mac.
3. Au lancement, une analyse démarre toute seule si la dernière a plus de 12 heures. Elle parcourt toutes les conversations privées, quelle que soit leur ancienneté, puis vérifie contact par contact qui est déjà membre du groupe **InvestPro Trading VIP**. Les autres groupes (INSTALLATION, chats VIP) ne sont pas regardés.
4. Filtre « À relancer », relire le message, cliquer « Envoyer ». Rien ne part sans ce clic.
5. Réglage « Envoyer quand la personne est en ligne » (activé par défaut, mémorisé dans le navigateur) : le message est programmé côté Telegram (`schedule` = `0x7FFFFFFE`, comme « Envoyer quand en ligne » dans l’app) et il part à la prochaine connexion de la personne, même si le Mac est éteint. Si elle masque son « vu pour la dernière fois », Telegram refuse la programmation et le message part tout de suite. Une relance programmée a le statut « Programmée » (filtre « Programmées ») : elle compte dans les envois du jour, l’analyse suivante voit quand elle est arrivée, et elle est annulée d’office si la personne rejoint InvestPro Trading VIP avant de se connecter. Bouton « Annuler la relance programmée » sur la fiche (route `POST /api/contacts/<id>/cancel-scheduled`) : tant qu’un message attend, « Ne plus contacter », « Lien VIP déjà envoyé » et « Je l’ai envoyé à la main » sont refusés, pour qu’il ne parte pas quand même.
6. Pour voir le rendu dans Telegram : « Tester les 4 messages sur un de tes comptes », taper le @ d’un compte d’Enrick, « Vérifier le compte » (l’agent affiche le nom du compte, rien ne part), puis « Envoyer le test ». Les 4 relances (chauds, tièdes, froids, anciens abonnés) partent tout de suite sur ce compte, avec son prénom, sans programmation. Rien n’est noté dans la file et la limite du jour n’est pas touchée. Groupes, canaux et bots sont refusés (route `POST /api/test-messages`, `{username, send}`).
7. Pour envoyer toute une liste : choisir le filtre (par exemple « Chauds »), cliquer « Tout envoyer », relire le résumé, puis « Lancer l’envoi ». Chacun reçoit le message de sa catégorie, un envoi toutes les 30 à 60 secondes (`BATCH_PAUSE_SECONDS`). Juste avant chaque envoi, l’agent reclasse le contact et revérifie le groupe InvestPro Trading VIP : quelqu’un qui l’a rejoint depuis l’analyse est rangé « déjà membre » et ne reçoit rien. Bouton « Arrêter » à tout moment ; arrêt automatique si Telegram signale une limite ou si les 100 envois du jour sont atteints. L’envoi continue sur le Mac même si l’onglet est fermé.

Sont écartés d’office : les membres d’InvestPro Trading VIP, les refus (« non merci », « stop »…) et les comptes qui ont bloqué le support, les liens VIP déjà envoyés, les échanges de moins de 7 jours et les relances de moins de 7 jours. Si le contrôle VIP échoue pour un contact, l’envoi reste bloqué jusqu’à une vérification à la main. Sécurité : 100 envois par jour au plus, 3 secondes minimum entre deux envois, arrêt immédiat si Telegram signale une limite anti-spam.

Le message proposé dépend de la catégorie : les plus chauds (infos broker, lien VIP, appel), les tièdes (ils ont écrit en dernier sans réponse) et les froids. Tout le monde est renvoyé sur WhatsApp : dans le texte, « Clique ici » devient un lien caché vers `investprotrading.fr/whatsapp` (réglable avec `TG_AGENT_WHATSAPP_LINK`), qui ouvre le WhatsApp d’Enrick avec un message déjà écrit (« je viens de ton Telegram InvestPro Support »). Juste en dessous : « Si tu n’as pas WhatsApp, réponds-moi directement ici. » Aucune adresse de site n’apparaît dans le message, et l’aperçu de lien est désactivé. Si « Clique ici » est retiré à la main, le message part sans lien ; un lien écrit en Markdown (`[texte](url)`) est gardé tel quel. Les messages poussent à rejoindre le VIP (gratuit avec un broker partenaire, ou par abonnement) plutôt qu’à tester : l’essai démo n’y est plus mentionné. Chaque message propose aussi un petit appel pour en parler. Les chauds et les froids parlent de la nouvelle infrastructure (signaux, copy, journal de trading…). Les froids reçoivent un message court : écrire sur WhatsApp, puis un appel s’ils le veulent, sans détails sur les brokers ni offre. Les anciens abonnés voient l’offre -25 % sur l’abonnement jusqu’au 30 novembre (`SUBSCRIPTION_OFFER_END`) ; la phrase disparaît ensuite d’elle-même. Les chauds, les tièdes et les anciens abonnés lisent aussi le bonus de 100 % proposé par tous les brokers partenaires, avec un exemple chiffré : 500 $ déposés, 500 $ de bonus en plus, 1 000 $ pour trader.

Les membres des chats VIP sont aussi écartés (sécurité en plus, sans appel Telegram supplémentaire). L’agent lit les 40 derniers messages de chaque conversation pour repérer qui est venu par abonnement ou par affiliation : les anciens abonnés qui ne sont plus dans le groupe forment la catégorie « Anciens abonnés », avec un message à part. Quand les règles changent (`SCAN_VERSION`), le lancement suivant refait une analyse complète.

Avant d’envoyer, l’agent écarte aussi les pseudos connus du site (`data/site-checks.json`, empreintes SHA-256 des pseudos Telegram) : demande d’accès VIP en attente, demande d’essai déjà faite, accès déjà accepté.

Un abonné retiré du canal VIP (expulsé) ou qui en est parti n’est plus compté comme membre : Telegram répond quand même pour lui (`ChannelParticipantBanned` avec `left`, `ChannelParticipantLeft`), d’où `still_in_channel()` partout où l’agent vérifie un contact un par un. Les contacts déjà passés « actif » à tort avant ce correctif (27/12) gardent ce statut : l’analyse ne revérifie pas les « actif ».

## Dossiers VIP

Double-cliquer sur `Dossiers-VIP.command` (fermer d’abord la fenêtre de l’agent : le lanceur refuse sinon). La commande `tg-followup vip-folders --apply` range dans des dossiers Telegram « VIP 1 », « VIP 2 »… les conversations privées du compte support avec les membres actuels d’InvestPro Trading VIP. Le canal ne montre que ses 200 derniers abonnés : les autres conversations sont vérifiées une par une (2 à 3 minutes pour environ 1 100 conversations). Telegram limite un dossier à 200 conversations avec Premium (100 sans), et un membre sans conversation privée avec le support ne peut pas y figurer. Seuls les dossiers nommés exactement « VIP » ou « VIP n » sont modifiés ; aucun message n’est envoyé. Relancer la commande remet les dossiers à jour. Premier passage le 27/12/2026 : 336 membres, « VIP 1 » (200) et « VIP 2 » (136).

Compte perso d’Enrick : `Dossiers-VIP-perso.command` (l’agent peut rester ouvert). `TG_AGENT_ACCOUNT=perso` donne une session à part (`data/personal_account.session`, créée à la première connexion : numéro, code et 2FA tapés par Enrick dans le Terminal) et des dossiers « VIP perso », « VIP perso 1 »… pour ne jamais toucher un dossier « VIP » à lui. Pas de doublon avec le support : les membres qui ont déjà une conversation avec le compte support (liste des contacts de l’agent) restent au support et ne vont pas dans « VIP perso », pour ne jamais recevoir la même relance des deux comptes. Si cette liste est illisible, la commande s’arrête sans toucher aux dossiers. Un ancien dossier « VIP perso N » inutile prête son numéro au nouveau (même place dans Telegram). 27/12/2026 : 238 membres VIP en conversation sur le perso, dont 167 déjà au support → « VIP perso » = 71. Les relances et l’analyse restent sur le compte support.

## Mise à jour sur le Mac

Le paquet est installé dans le venv sans mode éditable : copier `src/telegram_followup/*` à la fois dans `src/telegram_followup/` et dans `.venv/lib/python3.9/site-packages/telegram_followup/` du dossier du Mac. Le Mac utilise Python 3.9 : garder une syntaxe compatible. La base `data/followups.sqlite3` se met à jour seule au lancement. Version actuelle : 5 (`AGENT_VERSION`, la même dans `app/dashboard/admin/telegram/AgentTelegram.tsx`) ; si les deux ne correspondent pas, l’admin demande de relancer l’agent.

## Tests

`python -m pytest tests` avec Telethon 1.45 disponible (dossier `libs/` à côté, ou installé). Un faux client Telegram construit avec les vrais types Telethon couvre l’analyse, le contrôle VIP, l’envoi et les routes HTTP.

## Relance du dossier « VIP perso » (compte perso)

`Relance-VIP-perso.command` envoie, depuis le compte perso, le message de `message-relance-VIP-perso.txt` (tel quel) à chaque
conversation du dossier « VIP perso » (`relance-dossier`, campagne `blue-edge-2027`). D’abord un test dans les « Messages
enregistrés », puis la liste ; rien ne part sans le OUI tapé par Enrick dans le Terminal. Un envoi toutes les 30 à 60 s, chaque
message programmé « quand la personne ouvre Telegram » (tout de suite si elle cache son « vu pour la dernière fois »).
Laissés de côté : qui a déjà reçu la campagne (suivi dans `data/relances_dossier_perso.sqlite3`, à part de la file du support),
qui a une conversation avec le support, qui a dit stop, et à qui Enrick a déjà écrit « blue edge ». Arrêt immédiat si Telegram
freine le compte ; relancer la commande reprend là où ça s’est arrêté, sans doublon. 80 envois par jour au plus.
`Apercu-relance-VIP-perso.command` montre la liste sans rien envoyer. Options : `--tout-le-dossier` (pas de tri : tout le dossier reçoit le message, sauf comptes supprimés et ceux qui l’ont déjà reçu), `--confirme` (Enrick a validé message et destinataires dans le chat : pas de question OUI). 28/12/2026 à 21:00 : Enrick a validé l’envoi de son message Blue Edge 2027 aux 71 du dossier, lancé avec ces deux options.

## Relance des dossiers « Relance 1 » à « Relance 5 » (compte support)

`Relance-support-prospects.command` (agent de relances fermé : même compte) envoie `message-relance-prospects-2027.txt` à tout
« Relance 1 » à « Relance 4 » (799 personnes, aucune dans « VIP 1 »/« VIP 2 » d’après `Verif-doublons-relance.command`), sans tri
à la demande d’Enrick, campagne `blue-edge-2027-prospects` : 100 par jour au plus (sa règle sur le support), une série tout de
suite puis chaque jour à 12 h, chaque message programmé pour quand la personne ouvre Telegram, un envoi toutes les 30 à 60 s.
Fermer la fenêtre arrête ; relancer reprend sans doublon. Les dossiers sont pris par leur nom exact (`--dossier` accepte plusieurs
noms). Le 31/12 vers 13 h, Enrick a précisé « Relance 1 à 5 » : « Relance 5 » (148) ajouté, soit 947 personnes, aucune dans les
dossiers VIP ; les 2 envois du tout premier lancement (préfixe « Relance ») étaient dans « Relance 5 ». `--sauf-vip` (écarter les membres du VIP) et `--apercu-test` (seul le test part) existent aussi.
Le suivi est par compte : `data/relances_dossier_support.sqlite3` et `data/relances_dossier_perso.sqlite3`.

