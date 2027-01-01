from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

AGENT_VERSION = "5"
# Change quand les règles d’analyse changent : le prochain lancement refait alors une analyse complète.
SCAN_VERSION = "2.3"


def _find_app_dir() -> Path:
    """Resolve the checkout root even when this package is installed in .venv."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path(__file__).resolve().parents[2]


APP_DIR = _find_app_dir()
# Compte Telegram utilisé : le support par défaut. TG_AGENT_ACCOUNT=perso sert seulement aux dossiers VIP du compte
# perso d’Enrick (Dossiers-VIP-perso.command), avec sa propre session ; les relances restent sur le support.
ACCOUNT = "perso" if os.getenv("TG_AGENT_ACCOUNT", "").strip().lower() == "perso" else "support"
ACCOUNT_LABEL = "compte perso" if ACCOUNT == "perso" else "compte support"
SESSION_PATH = APP_DIR / "data" / ("personal_account" if ACCOUNT == "perso" else "support_account")
DB_PATH = APP_DIR / "data" / "followups.sqlite3"
CONFIG_PATH = APP_DIR / "data" / "telegram_api.json"
# Pseudos Telegram (hachés) des demandes VIP, essais et membres enregistrés sur le site.
SITE_CHECKS_PATH = APP_DIR / "data" / "site-checks.json"

DEFAULT_SITE = "https://investprotrading.fr/vip"
# Lien du site qui ouvre le WhatsApp d’Enrick avec un message déjà écrit (« je viens de Telegram »).
WHATSAPP_LINK = os.getenv("TG_AGENT_WHATSAPP_LINK", "https://investprotrading.fr/whatsapp")
# L’essai VIP gratuit sur compte démo s’arrête le 30 novembre 2026 à minuit (heure de Paris).
ESSAI_END = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone(timedelta(hours=1)))
# Offre du moment pour les anciens abonnés : l’abonnement à -25 %, jusqu’au 30 novembre (heure de Paris). Après, la phrase disparaît des relances.
SUBSCRIPTION_OFFER_END = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone(timedelta(hours=1)))
# Notifications officielles de Telegram : jamais des prospects.
TELEGRAM_SERVICE_IDS = {777000, 42777}
DAILY_SEND_LIMIT = 100
MIN_SEND_INTERVAL = 3.0
SENT_ACTION = "Relance envoyée depuis l’agent"
# « Envoyer quand la personne est en ligne » : Telegram garde le message et le remet au moment où la personne se
# connecte (date d’envoi spéciale 0x7FFFFFFE). Possible seulement si elle laisse voir son « vu pour la dernière fois » :
# sinon Telegram refuse, et la relance part tout de suite, comme avant.
WHEN_ONLINE = 0x7FFFFFFE
SCHEDULED_ACTION = "Relance programmée depuis l’agent"
# Dans une relance, « Clique ici » devient un lien vers le WhatsApp d’Enrick ; le reste du texte ne change pas.
WHATSAPP_LINK_PHRASE = re.compile(r"clique ici", re.IGNORECASE)
# « Tout envoyer » : une pause au hasard entre deux messages, pour ne pas ressembler à un robot aux yeux de Telegram.
BATCH_PAUSE_SECONDS = (30.0, 60.0)
BATCH_SENT_DETAIL = "envoyés avec « Tout envoyer » après relecture de la liste"
SNIPPET_MAX = 280

RELEVANT_TERMS = (
    "vip", "copy", "trading", "trade", "trader", "broker", "signal", "investpro", "invest pro",
    "compte demo", "compte démo", "affiliation", "bonus", "depot", "dépôt", "forex", "gold", "xauusd",
    "crypto", "bitcoin", "indice", "nasdaq", "formation", "lek invest", "metatrader", "mt4", "mt5",
    "ftmo", "prop firm", "challenge", "essai", "abonnement", "vt markets", "vtmarkets", "pu prime",
    "puprime", "bullwaves", "raise fx", "raisefx", "enrick",
)
INTEREST_TERMS = (
    "je suis interesse", "je suis intéressé", "ca m'interesse", "ça m'intéresse",
    "comment rejoindre", "rejoindre le vip", "lien vip", "je veux rejoindre",
    "je veux voir le vip", "envoie le lien",
)
CALL_TERMS = ("appel", "telephone", "téléphone", "appeler", "rappelle-moi", "rappeler")
BROKER_TERMS = ("broker", "courtier", "bonus", "depot", "dépôt", "inscription", "ouvrir un compte")
OPT_OUT_TERMS = (
    "ne me contacte plus", "ne me relance plus", "arrete de m'ecrire", "arrête de m'écrire",
    "je ne veux plus recevoir", "pas interesse", "pas intéressé", "plus interesse", "plus intéressé",
    "non merci", "pas pour moi", "laisse moi tranquille", "laisse-moi tranquille", "desabonne",
    "désabonne", "unsubscribe",
)
# Signes qu’il a eu l’abonnement VIP (et pas seulement demandé le prix).
SUBSCRIBER_TERMS = (
    "ton abonnement", "mon abonnement", "votre abonnement", "reabonn", "réabonn", "renouvel", "abonnement expir",
    "abonnement a expir", "fin de ton abonnement", "fin de l'abonnement", "paiement recu", "paiement reçu",
    "paiement bien recu", "paiement bien reçu", "merci pour ton paiement", "merci pour le paiement", "abonnement active",
    "abonnement activé", "abonnement est activ", "prelevement", "prélèvement", "abonne au vip", "abonné au vip",
)
# Signes qu’il est passé par l’affiliation (compte broker ouvert ou rattaché avec le lien d’Enrick).
AFFILIATION_TERMS = (
    "affiliation", "affilie", "affilié", "rattach", "code partenaire", "lien partenaire", "avec mon lien",
    "sous mon lien", "153152",
)
HISTORY_DEPTH = 40  # messages lus par conversation : une seule requête Telegram, quelle que soit la valeur

STATUS_VALUES = {
    "a_verifier", "vip_interesse", "appel_demande", "infos_broker_demandees",
    "pas_interesse", "actif", "relance_envoyee", "reponse_attendue", "deja_invite", "relance_programmee",
}
HOT_STATUSES = {"vip_interesse", "appel_demande", "infos_broker_demandees"}
FOLLOWUP_STATUSES = {"relance_envoyee", "reponse_attendue", "relance_programmee"}
STATUS_LABELS = {
    "a_verifier": "À vérifier", "vip_interesse": "VIP intéressé", "appel_demande": "Appel demandé",
    "infos_broker_demandees": "Infos broker demandées", "pas_interesse": "Ne plus contacter",
    "actif": "Déjà membre VIP", "relance_envoyee": "Relance envoyée", "reponse_attendue": "Réponse attendue",
    "deja_invite": "Lien déjà envoyé", "relance_programmee": "Programmée : part à sa connexion",
}
FOLDER_BY_STATUS = {
    "pas_interesse": "fermes",
    "actif": "actifs",
    "reponse_attendue": "attente",
    "relance_envoyee": "attente",
    "a_verifier": "relance",
    "vip_interesse": "manuel",
    "appel_demande": "manuel",
    "infos_broker_demandees": "manuel",
    "deja_invite": "attente",
    "relance_programmee": "attente",
}
AGE_BUCKETS = (
    ("recent", "Moins de 3 mois", 0, 90),
    ("3m", "3 à 6 mois", 90, 180),
    ("6m", "6 à 12 mois", 180, 365),
    ("1an", "Plus d’un an", 365, None),
)


def normalize(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).replace("’", "'")


def has_any(text: str, terms: Iterable[str]) -> bool:
    normalized = normalize(text)
    return any(normalize(term) in normalized for term in terms)


def is_opt_out(text: str) -> bool:
    return normalize(text).strip(" .,!?:;\n\t") == "stop" or has_any(text, OPT_OUT_TERMS)


def explicit_intent(text: str) -> str | None:
    """Statut chaud suggéré par le dernier message reçu, ou None s’il ne dit rien de clair."""
    if not text:
        return None
    if has_any(text, CALL_TERMS):
        return "appel_demande"
    if has_any(text, BROKER_TERMS):
        return "infos_broker_demandees"
    if has_any(text, INTEREST_TERMS):
        return "vip_interesse"
    return None


def join_hint_of(text: str) -> str | None:
    """« abonnement », « affiliation », « mixte » ou None, d’après les messages de la conversation."""
    subscriber = has_any(text, SUBSCRIBER_TERMS)
    affiliate = has_any(text, AFFILIATION_TERMS)
    if subscriber and affiliate:
        return "mixte"
    return "abonnement" if subscriber else "affiliation" if affiliate else None


def classify_incoming(text: str) -> tuple[str, str]:
    if is_opt_out(text):
        return "pas_interesse", "fermes"
    status = explicit_intent(text) or "a_verifier"
    return status, "manuel"


def age_bucket(days: int | None) -> str | None:
    if days is None:
        return None
    for key, _label, low, high in AGE_BUCKETS:
        if days >= low and (high is None or days < high):
            return key
    return None


def snippet_of(text: str | None) -> str:
    compact = " ".join((text or "").split())
    return compact if len(compact) <= SNIPPET_MAX else compact[: SNIPPET_MAX - 1].rstrip() + "…"


# Débuts de noms affichés qui ne sont pas des prénoms (« La Fouine », « Trader Karim »…).
NOT_FIRST_NAMES = {
    "la", "le", "les", "mr", "mme", "mlle", "mrs", "ms", "dr", "the", "trader", "trading", "invest",
    "crypto", "forex", "official", "officiel", "vip", "support", "team", "equipe",
}


def first_name_from(display_name: str | None) -> str | None:
    """Prénom présentable pour le brouillon, ou None quand le nom affiché n’en contient pas."""
    name = (display_name or "").strip()
    if not name or (name.startswith("Telegram ") and name[9:].isdigit()):
        return None
    # « Sarah_fx », « karim.95 » ou « 🔥Karim » : le prénom s’arrête au tiret bas, au point, aux chiffres et aux symboles.
    words = re.sub(r"[_.\d]+", " ", name).split()
    token = next((word for word in words if any(ch.isalpha() for ch in word)), "")
    cleaned = "".join(ch for ch in token if ch.isalpha() or ch in "-'’").strip("-'’")
    if len(cleaned) < 2 or normalize(cleaned) in NOT_FIRST_NAMES:
        return None
    if cleaned.isupper() or cleaned.islower():
        cleaned = "-".join(part[:1].upper() + part[1:].lower() for part in cleaned.split("-"))
    return cleaned


def db_connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        DB_PATH.parent.chmod(0o700)
    except OSError:
        pass
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS contacts (
            peer_id INTEGER PRIMARY KEY,
            display_name TEXT NOT NULL,
            username TEXT,
            last_message_at TEXT NOT NULL,
            last_message_outgoing INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'a_verifier',
            suggested_folder TEXT NOT NULL DEFAULT 'manuel',
            last_seen_at TEXT NOT NULL
        )"""
    )
    connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(contacts)")}
    # Colonnes ajoutées au fil des versions : une base existante est complétée sans rien perdre.
    for name, kind in (
        ("last_followup_at", "TEXT"),
        ("invited_at", "TEXT"),
        ("vip_checked_manually_at", "TEXT"),
        ("last_snippet", "TEXT"),
        ("snippet_outgoing", "INTEGER"),
        ("last_incoming_at", "TEXT"),
        ("relevant", "INTEGER"),
        ("vip_check", "TEXT"),
        ("vip_checked_at", "TEXT"),
        ("vip_group", "TEXT"),
        ("join_hint", "TEXT"),
        # Relance programmée « quand il est en ligne » : son identifiant chez Telegram, et de quoi l’annuler proprement.
        ("scheduled_msg_id", "INTEGER"),
        ("scheduled_at", "TEXT"),
        ("scheduled_from_status", "TEXT"),
        ("scheduled_prev_followup_at", "TEXT"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE contacts ADD COLUMN {name} {kind}")
    # Journal local des actions (sans le contenu des messages).
    connection.execute(
        """CREATE TABLE IF NOT EXISTS contact_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            peer_id INTEGER NOT NULL,
            at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT
        )"""
    )
    connection.execute("CREATE INDEX IF NOT EXISTS contact_events_peer ON contact_events(peer_id, at)")
    connection.execute("CREATE INDEX IF NOT EXISTS contact_events_action ON contact_events(action, at)")
    connection.commit()
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        pass
    return connection


def log_event(conn: sqlite3.Connection, peer_id: int, action: str, detail: str | None = None) -> None:
    conn.execute(
        "INSERT INTO contact_events(peer_id, at, action, detail) VALUES(?, ?, ?, ?)",
        (peer_id, datetime.now(timezone.utc).isoformat(timespec="seconds"), action, detail),
    )


def meta_value(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn: sqlite3.Connection, values: dict[str, str]) -> None:
    conn.executemany(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        list(values.items()),
    )


def sends_today(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Relances envoyées ou programmées par l’agent depuis minuit, heure de l’ordinateur."""
    local_now = (now or datetime.now(timezone.utc)).astimezone()
    start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    row = conn.execute(
        "SELECT COUNT(*) FROM contact_events WHERE action IN (?, ?) AND at>=?",
        (SENT_ACTION, SCHEDULED_ACTION, start.isoformat(timespec="seconds")),
    ).fetchone()
    return int(row[0])


def _days_since(value: str | None, now: datetime) -> int | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0, (now - moment).days)


SITE_MEMBER_SOURCES = {"acces_approved", "candidature_approved", "candidature_claimed", "paiement_stripe"}
_SITE_CACHE: dict = {"mtime": None, "path": None, "handles": {}}


def site_checks() -> dict:
    """Empreintes des pseudos connus du site, relues seulement quand le fichier change."""
    try:
        mtime = SITE_CHECKS_PATH.stat().st_mtime
    except OSError:
        return {}
    if _SITE_CACHE["mtime"] != mtime or _SITE_CACHE["path"] != str(SITE_CHECKS_PATH):
        try:
            data = json.loads(SITE_CHECKS_PATH.read_text(encoding="utf-8"))
            handles = {str(key): [str(item) for item in value] for key, value in (data.get("handles") or {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            handles = {}
        _SITE_CACHE.update(mtime=mtime, path=str(SITE_CHECKS_PATH), handles=handles)
    return _SITE_CACHE["handles"]


def site_sources(username: str | None) -> set:
    handle = (username or "").strip().lstrip("@").lower()
    if not handle:
        return set()
    return set(site_checks().get(hashlib.sha256(handle.encode("utf-8")).hexdigest(), []))


def _column(row: sqlite3.Row, name: str):
    return row[name] if name in row.keys() else None


def classify_contact(row: sqlite3.Row, vip_verified: bool, now: datetime | None = None) -> dict:
    """Catégorie lisible, raison du classement, motif d’exclusion et alerte éventuelle.

    Ce sont des suggestions : les mots-clés ne prouvent ni l’intérêt ni le consentement.
    """
    now = now or datetime.now(timezone.utc)
    status = row["status"]
    incoming_last = not row["last_message_outgoing"]
    days = _days_since(row["last_message_at"], now)
    followup_days = _days_since(_column(row, "last_followup_at"), now)
    invited_at = _column(row, "invited_at")
    manual_vip = _column(row, "vip_checked_manually_at")
    vip_check = _column(row, "vip_check")
    vip_group = _column(row, "vip_group")
    relevant = _column(row, "relevant")
    ago = "aujourd’hui" if days == 0 else f"il y a {days} j" if days is not None else "date inconnue"
    sources = site_sources(_column(row, "username"))
    join_hint = _column(row, "join_hint")
    joined = {"abonnement": " Venu par abonnement.", "affiliation": " Venu par affiliation.", "mixte": " Abonnement et affiliation évoqués."}.get(join_hint or "", "")

    if status == "actif" or vip_check == "membre":
        category = "vip"
        reason = (f"Membre du groupe VIP « {vip_group} »." if vip_group else "Présent dans un groupe VIP vérifié.") + joined
    elif status == "pas_interesse":
        category, reason = "stop", "A refusé d’autres messages, t’a bloqué ou a été marqué « ne plus contacter »."
    elif sources & SITE_MEMBER_SOURCES:
        category, reason = "vip", "Sa demande d’accès au VIP a été acceptée sur le site."
    elif status == "deja_invite" or invited_at:
        category = "invite"
        reason = "Lien d’invitation déjà envoyé" + (f" (il y a {_days_since(invited_at, now)} j)" if invited_at else "") + "."
    elif join_hint == "abonnement":
        category = "abonne"
        reason = "A eu l’abonnement VIP d’après la conversation, et n’est plus dans le groupe VIP : message spécial anciens abonnés."
    elif status == "relance_programmee":
        category = "froid"
        reason = "Relance programmée : Telegram la lui remet dès qu’il se connecte."
    elif status in HOT_STATUSES:
        category = "chaud"
        reason = {
            "vip_interesse": "A montré de l’intérêt pour le VIP ou demandé le lien",
            "appel_demande": "A parlé d’un appel",
            "infos_broker_demandees": "A demandé des infos broker ou dépôt",
        }[status] + " : relis la conversation pour confirmer."
    elif incoming_last:
        category, reason = "tiede", f"T’a écrit en dernier ({ago}), sans décision claire."
    elif status in FOLLOWUP_STATUSES:
        category = "froid"
        reason = "Déjà relancé" + (f" il y a {followup_days} j" if followup_days is not None else "") + ", pas de réponse depuis."
    else:
        category = "froid"
        reason = (f"Ton dernier message date de {days} j" if days else "Ancien échange") + ", sans réponse de sa part."

    needs_vip_check = False
    exclusion = None
    if category == "vip":
        exclusion = "Déjà membre VIP"
    elif category == "stop":
        exclusion = "Ne veut plus être contacté"
    elif category == "invite":
        exclusion = "Lien VIP déjà envoyé"
    elif status == "relance_programmee":
        exclusion = "Relance programmée : elle part dès qu’il se connecte"
    elif "acces_pending" in sources:
        exclusion = "Demande d’accès VIP en attente sur le site : valide-la dans ton admin plutôt que de le relancer"
    elif any(source.startswith("essai_") for source in sources):
        exclusion = "A déjà demandé l’essai VIP sur le site : traite sa demande dans ton admin"
    elif incoming_last and days is not None and days < 2:
        exclusion = "T’a écrit il y a moins de 2 jours : réponds d’abord dans Telegram"
    elif days is not None and days < 7:
        exclusion = f"Échange récent ({ago}) : attends un peu avant de relancer"
    elif not manual_vip and vip_check != "non_membre" and not (vip_check is None and vip_verified):
        needs_vip_check = True
        exclusion = (
            "Contrôle VIP impossible pour ce contact : vérifie à la main avant de relancer"
            if vip_check == "inconnu"
            else "Pas encore contrôlé dans les groupes VIP : lance « Analyser Telegram »"
        )
    elif followup_days is not None and followup_days < 7:
        exclusion = f"Déjà relancé il y a {followup_days} j"

    warning = None
    if any(source.endswith("_denied") for source in sources) and category not in {"vip", "stop"}:
        warning = "Sa demande VIP a été refusée sur le site : vérifie avant de relancer."
    elif relevant == 0 and category in {"froid", "tiede"}:
        warning = "Aucun mot lié au trading dans ses derniers messages : vérifie que c’est bien un prospect."
    return {
        "category": category,
        "reason": reason,
        "exclusion": exclusion,
        "warning": warning,
        "needs_vip_check": needs_vip_check,
        "can_send": exclusion is None,
        "age_days": days,
        "age_bucket": age_bucket(days),
        "status_label": STATUS_LABELS.get(status, status),
        "join_hint": join_hint,
    }


def decide_status(previous: str | None, last_out: bool, latest_incoming: str, opted_out: bool) -> str:
    """Statut après une nouvelle analyse, sans jamais réouvrir un contact protégé."""
    if previous == "pas_interesse" or opted_out:
        return "pas_interesse"
    if previous in {"actif", "deja_invite"}:
        return previous
    intent = explicit_intent(latest_incoming)
    if previous in FOLLOWUP_STATUSES:
        # Il a répondu après la relance : son message décide du nouveau statut.
        return (intent or "a_verifier") if not last_out else previous
    if intent:
        return intent
    if previous in HOT_STATUSES:
        return previous
    return "a_verifier"


def telegram_client():
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        raise RuntimeError("Dépendance manquante. Installe le projet avec `python -m pip install -e .`.") from exc
    settings = {}
    if CONFIG_PATH.exists():
        try:
            settings = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Le fichier local des identifiants Telegram est illisible. Lance `tg-followup configure` à nouveau.") from exc
    api_id = os.getenv("TELEGRAM_API_ID", str(settings.get("api_id", ""))).strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", str(settings.get("api_hash", ""))).strip()
    if not api_id or not api_hash:
        raise RuntimeError(
            "Définis TELEGRAM_API_ID et TELEGRAM_API_HASH dans ton terminal. "
            "Ne partage jamais ces valeurs ni le code Telegram dans le chat."
        )
    SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        SESSION_PATH.parent.chmod(0o700)
    except OSError:
        pass
    client = TelegramClient(str(SESSION_PATH), int(api_id), api_hash)
    # Les courtes pauses demandées par Telegram sont respectées automatiquement.
    client.flood_sleep_threshold = 90
    return client


async def connect_client(client, interactive: bool) -> None:
    if interactive:
        # Le numéro, le code et le 2FA éventuels se tapent dans la fenêtre du Terminal, jamais ailleurs.
        await client.start()
        return
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        raise RuntimeError(
            "Ta session Telegram n’est plus active : clique sur « Analyser Telegram » et reconnecte-toi "
            "dans la fenêtre du Terminal (numéro, code et 2FA restent sur ton Mac)."
        )


def configure() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        DB_PATH.parent.chmod(0o700)
    except OSError:
        pass
    api_id = input("Telegram API ID (my.telegram.org/apps) : ").strip()
    try:
        int(api_id)
    except ValueError as exc:
        raise ValueError("L’API ID doit être un nombre.") from exc
    api_hash = getpass.getpass("Telegram API hash (saisie masquée) : ").strip()
    if not api_hash:
        raise ValueError("L’API hash ne peut pas être vide.")
    CONFIG_PATH.write_text(json.dumps({"api_id": api_id, "api_hash": api_hash}), encoding="utf-8")
    try:
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass
    print("Identifiants enregistrés localement dans data/telegram_api.json (ignoré par Git).")


def _is_prospect_dialog(entity, user_type) -> bool:
    return (
        isinstance(entity, user_type)
        and not getattr(entity, "bot", False)
        and not getattr(entity, "deleted", False)
        and not getattr(entity, "is_self", False)
        and not getattr(entity, "support", False)
        and entity.id not in TELEGRAM_SERVICE_IDS
    )


def _message_text(message) -> str:
    text = getattr(message, "message", None) or ""
    if text:
        return text
    return "[photo, vidéo ou fichier]" if getattr(message, "media", None) else ""


async def scan(
    min_days: int = 0,
    max_days: int | None = None,
    progress_callback: Callable[[int, str], None] | None = None,
    interactive: bool = True,
) -> int:
    """Check-up de toutes les conversations privées, puis contrôle VIP contact par contact."""
    from telethon.tl.types import User

    def progress(count: int, phase: str) -> None:
        if progress_callback:
            progress_callback(count, phase)
        elif count and count % 10 == 0:
            print(f"{phase.capitalize()} : {count}", end="\r", flush=True)

    progress(0, "connexion")
    client = telegram_client()
    await connect_client(client, interactive)
    now = datetime.now(timezone.utc)
    lower_bound = now - timedelta(days=max_days) if max_days else None
    upper_bound = now - timedelta(days=min_days) if min_days else None
    conn = db_connect()
    found = 0
    processed = 0
    seen: dict[int, object] = {}
    try:
        groups = await load_vip_groups(client)
        async for dialog in client.iter_dialogs():
            processed += 1
            progress(processed, "conversations")
            entity = dialog.entity
            if not _is_prospect_dialog(entity, User):
                continue
            last = dialog.message
            if last is None:
                continue
            last_at = last.date.replace(tzinfo=timezone.utc) if last.date.tzinfo is None else last.date.astimezone(timezone.utc)
            if (lower_bound and last_at < lower_bound) or (upper_bound and last_at > upper_bound):
                continue
            history = [message async for message in client.iter_messages(entity, limit=HISTORY_DEPTH)]
            if not history:
                continue
            recent = history[:8]
            incoming = [message for message in recent if not message.out]
            incoming_texts = [message.message for message in incoming if message.message]
            latest_incoming = incoming_texts[0] if incoming_texts else ""
            opted_out = any(is_opt_out(text) for text in incoming_texts)
            context_text = "\n".join(message.message or "" for message in history if message.message)
            existing = conn.execute("SELECT * FROM contacts WHERE peer_id=?", (entity.id,)).fetchone()
            previous = existing["status"] if existing else None
            status = decide_status(previous, bool(last.out), latest_incoming, opted_out)
            delivered = False
            if previous == "relance_programmee" and status != "pas_interesse":
                # Telegram remet la relance quand il se connecte : un message plus récent que la programmation veut dire
                # qu’elle est partie. Avant ça, ses anciens messages ne comptent pas comme une réponse.
                scheduled_at = existing["scheduled_at"]
                delivered = bool(scheduled_at) and last_at.isoformat(timespec="seconds") >= scheduled_at
                if not delivered:
                    status = "relance_programmee"
                elif status == "relance_programmee":
                    status = "reponse_attendue"
            folder = FOLDER_BY_STATUS.get(status, "manuel")
            if previous is None:
                log_event(conn, entity.id, "Ajouté par l’analyse", STATUS_LABELS.get(status, status))
            elif previous != status:
                log_event(conn, entity.id, "Statut mis à jour par l’analyse", f"{STATUS_LABELS.get(previous, previous)} → {STATUS_LABELS.get(status, status)}")
            name = " ".join(part for part in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if part)
            name = name or f"Telegram {entity.id}"
            last_incoming_at = None
            if incoming:
                moment = incoming[0].date
                last_incoming_at = (moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)).isoformat(timespec="seconds")
            conn.execute(
                """INSERT INTO contacts(peer_id, display_name, username, last_message_at, last_message_outgoing,
                       status, suggested_folder, last_seen_at, last_snippet, snippet_outgoing, last_incoming_at, relevant, join_hint)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(peer_id) DO UPDATE SET
                       display_name=excluded.display_name,
                       username=excluded.username,
                       last_message_at=excluded.last_message_at,
                       last_message_outgoing=excluded.last_message_outgoing,
                       status=excluded.status,
                       suggested_folder=excluded.suggested_folder,
                       last_seen_at=excluded.last_seen_at,
                       last_snippet=excluded.last_snippet,
                       snippet_outgoing=excluded.snippet_outgoing,
                       last_incoming_at=excluded.last_incoming_at,
                       relevant=excluded.relevant,
                       join_hint=excluded.join_hint""",
                (
                    entity.id, name, getattr(entity, "username", None), last_at.isoformat(timespec="seconds"),
                    int(bool(last.out)), status, folder, now.isoformat(timespec="seconds"),
                    snippet_of(_message_text(recent[0])), int(bool(recent[0].out)), last_incoming_at,
                    int(has_any(context_text, RELEVANT_TERMS)), join_hint_of(context_text),
                ),
            )
            if delivered:
                conn.execute(
                    "UPDATE contacts SET scheduled_msg_id=NULL, scheduled_at=NULL, scheduled_from_status=NULL, scheduled_prev_followup_at=NULL WHERE peer_id=?",
                    (entity.id,),
                )
                log_event(conn, entity.id, "Relance reçue", "il s’est connecté, Telegram lui a remis la relance programmée")
            seen[entity.id] = entity
            found += 1
            if found % 20 == 0:
                conn.commit()
        conn.commit()
        summary = await check_vip_members(client, conn, groups, seen, lambda count: progress(count, "contrôle VIP"))
        set_meta(conn, {"last_scan_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "scan_scope": "toutes les conversations privées", "scan_version": SCAN_VERSION})
        conn.commit()
    finally:
        conn.close()
        await client.disconnect()
    if not progress_callback:
        print()
        print(f"Analyse terminée : {processed} conversation(s) parcourue(s), {found} contact(s) suivi(s).")
        print(f"Contrôle VIP : {summary['members']} membre(s) exclu(s), {summary['unknown']} à vérifier à la main.")
        for issue in summary["issues"]:
            print(f"  · {issue}")
        print("Aucun message n’a été envoyé et aucun dossier Telegram n’a été modifié.")
    return found


def is_reference_vip(title: str) -> bool:
    """Le groupe « InvestPro Trading VIP », celui que les membres rejoignent. Ni INSTALLATION ni les chats."""
    words = normalize(title)
    return all(word in words for word in ("investpro", "trading", "vip")) and not any(
        word in words for word in ("installation", "chat")
    )


def still_in_channel(response) -> bool:
    """Réponse de Telegram pour un abonné du canal VIP : faux s’il en est sorti ou s’il en a été retiré.

    Telegram répond aussi pour quelqu’un qui a été retiré du canal (expulsé) : ce n’est plus un membre."""
    from telethon.tl import types

    participant = getattr(response, "participant", None)
    if isinstance(participant, types.ChannelParticipantLeft):
        return False
    return not (isinstance(participant, types.ChannelParticipantBanned) and participant.left)


def is_vip_chat(title: str) -> bool:
    """Les chats VIP : être dedans veut aussi dire être membre, ils servent de sécurité en plus."""
    words = normalize(title)
    return "vip" in words and "chat" in words and ("investpro" in words or "trading" in words) and "installation" not in words


async def load_vip_groups(client) -> list[dict]:
    """InvestPro Trading VIP (référence) et les chats VIP (sécurité en plus), avec les membres visibles."""
    from telethon.tl.types import Channel, Chat

    groups: list[dict] = []
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        title = getattr(entity, "title", "") or ""
        if not isinstance(entity, (Channel, Chat)) or not (is_reference_vip(title) or is_vip_chat(title)):
            continue
        group = {
            "entity": entity, "title": title, "ids": set(), "complete": False,
            "channel": isinstance(entity, Channel), "error": None, "extra": not is_reference_vip(title),
        }
        try:
            async for participant in client.iter_participants(entity):
                group["ids"].add(participant.id)
            expected = getattr(entity, "participants_count", None)
            group["complete"] = expected is not None and len(group["ids"]) >= expected
            group["visible"] = len(group["ids"])
            group["expected"] = expected
        except Exception as exc:  # droits insuffisants : on tentera le contrôle contact par contact
            group["error"] = "droits administrateur requis" if type(exc).__name__ == "ChatAdminRequiredError" else type(exc).__name__
        groups.append(group)
    return groups


async def check_vip_members(client, conn: sqlite3.Connection, groups: list[dict], seen: dict, progress: Callable[[int], None] | None = None) -> dict:
    """Range « déjà membre » tout contact présent dans InvestPro Trading VIP ; « inconnu » si le contrôle échoue."""
    from telethon import errors
    from telethon.tl.functions.channels import GetParticipantRequest

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = conn.execute("SELECT peer_id FROM contacts WHERE status NOT IN ('actif', 'pas_interesse')").fetchall()
    # Seuls les contacts vus pendant cette analyse sont contrôlés : Telegram connaît leur conversation.
    peer_ids = [row["peer_id"] for row in rows if row["peer_id"] in seen]
    member_of: dict[int, str] = {}
    unknown: dict[int, set[str]] = {peer_id: set() for peer_id in peer_ids}
    issues: list[str] = []
    stopped = False
    checked = 0
    references = [group for group in groups if not group["extra"]]
    if not references:
        issues.append("Groupe « InvestPro Trading VIP » introuvable sur ce compte : impossible de savoir qui est déjà membre, vérifie chaque contact à la main")
    # Les chats VIP d’abord (listes complètes, aucun appel en plus), puis le groupe de référence contact par contact.
    for group in sorted(groups, key=lambda item: not item["extra"]):
        attempts = errors_count = 0
        given_up = False
        if group["extra"]:
            for peer_id in peer_ids:
                if peer_id not in member_of and peer_id in group["ids"]:
                    member_of[peer_id] = group["title"]
            if group["error"]:
                issues.append(f"{group['title']} : liste des membres illisible ({group['error']}), seul InvestPro Trading VIP a servi pour ce chat")
            continue
        for peer_id in peer_ids:
            if peer_id in member_of:
                continue
            if peer_id in group["ids"]:
                member_of[peer_id] = group["title"]
                continue
            if group["complete"]:
                continue
            if stopped or given_up or not group["channel"]:
                unknown[peer_id].add(group["title"])
                continue
            # Trois refus d’affilée dès le début : le compte n’a pas les droits, inutile d’insister.
            if attempts >= 3 and errors_count == attempts:
                given_up = True
                unknown[peer_id].add(group["title"])
                continue
            attempts += 1
            try:
                response = await client(GetParticipantRequest(channel=group["entity"], participant=seen.get(peer_id, peer_id)))
                if still_in_channel(response):
                    member_of[peer_id] = group["title"]
            except errors.UserNotParticipantError:
                pass
            except errors.FloodWaitError:
                stopped = True
                unknown[peer_id].add(group["title"])
            except Exception as exc:
                errors_count += 1
                unknown[peer_id].add(group["title"])
                group["error"] = group["error"] or type(exc).__name__
            checked += 1
            if progress:
                progress(checked)
        impossible = given_up or (attempts and errors_count == attempts) or (not group["channel"] and not group["complete"])
        if impossible:
            issues.append(f"{group['title']} : contrôle impossible ({group['error'] or 'liste incomplète'}) : vérifie ces contacts à la main")
        elif attempts and errors_count:
            issues.append(f"{group['title']} : {errors_count} contact(s) non vérifiable(s) ({group['error']})")
    if stopped:
        issues.append("Telegram a demandé une longue pause : relance l’analyse plus tard pour finir le contrôle VIP")

    pending = {
        row["peer_id"]: row["scheduled_msg_id"]
        for row in conn.execute("SELECT peer_id, scheduled_msg_id FROM contacts WHERE status='relance_programmee'")
    }
    members = unknowns = 0
    for peer_id in peer_ids:
        if peer_id in member_of:
            members += 1
            if peer_id in pending:
                # A rejoint le VIP avant de se connecter : sa relance programmée est retirée, il ne la recevra pas.
                cancelled = await _delete_scheduled(client, seen.get(peer_id, peer_id), pending[peer_id])
                log_event(conn, peer_id, "Relance programmée annulée" if cancelled else "Relance programmée à retirer à la main",
                          "a rejoint le VIP" if cancelled else "a rejoint le VIP : supprime le message programmé dans Telegram")
            conn.execute(
                "UPDATE contacts SET status='actif', suggested_folder='actifs', vip_check='membre', vip_group=?, vip_checked_at=?, "
                "scheduled_msg_id=NULL, scheduled_at=NULL, scheduled_from_status=NULL, scheduled_prev_followup_at=NULL WHERE peer_id=?",
                (member_of[peer_id], now_iso, peer_id),
            )
            log_event(conn, peer_id, "Trouvé dans un groupe VIP", member_of[peer_id])
            continue
        blocking = unknown[peer_id]
        if blocking or not references:
            unknowns += 1
        conn.execute(
            "UPDATE contacts SET vip_check=?, vip_group=NULL, vip_checked_at=? WHERE peer_id=?",
            ("inconnu" if blocking or not references else "non_membre", now_iso, peer_id),
        )
    state = "verified" if references and not unknowns and not stopped else "partial" if references else "unverified"
    set_meta(conn, {
        "vip_membership_checked_at": now_iso,
        "vip_membership_state": state,
        "vip_membership_groups": json.dumps([group["title"] for group in groups], ensure_ascii=False),
        "vip_membership_issues": json.dumps(issues, ensure_ascii=False),
    })
    conn.commit()
    return {"members": members, "unknown": unknowns, "issues": issues, "state": state}


class SendRefused(ValueError):
    """Envoi refusé avant tout appel à Telegram (contact exclu, message vide, limite du jour)."""


class SendFailed(RuntimeError):
    """Telegram a refusé l’envoi ; le message dit quoi faire."""


def _send_failure(exc: Exception) -> tuple[str, str | None]:
    """Message lisible et éventuel statut à poser après un refus de Telegram."""
    name = type(exc).__name__
    if name == "FloodWaitError":
        return f"Telegram demande une pause de {getattr(exc, 'seconds', '?')} s avant le prochain envoi. Réessaie après.", None
    if name == "PeerFloodError":
        return "Telegram limite les envois de ton compte pour le moment (protection anti-spam). Arrête les relances pour aujourd’hui et reprends demain.", None
    if name == "UserIsBlockedError":
        return "Ce contact t’a bloqué sur Telegram : il est passé en « ne plus contacter ».", "pas_interesse"
    if name in {"InputUserDeactivatedError", "UserDeactivatedError", "UserDeactivatedBanError"}:
        return "Ce compte Telegram a été supprimé : le contact est passé en « ne plus contacter ».", "pas_interesse"
    if name == "YouBlockedUserError":
        return "Tu as bloqué ce contact sur Telegram : débloque-le si tu veux lui écrire.", None
    if name == "PrivacyPremiumRequiredError":
        return "Ce contact n’accepte les messages que des comptes Telegram Premium.", None
    if name == "ChatWriteForbiddenError":
        return "Telegram n’autorise pas l’envoi dans cette conversation.", None
    return f"Envoi impossible ({name}). Réessaie, ou envoie le message à la main dans Telegram.", None


def with_whatsapp_link(text: str) -> str:
    """La première fois que « Clique ici » apparaît, il devient un lien vers le WhatsApp d’Enrick (format compris par Telegram)."""
    match = WHATSAPP_LINK_PHRASE.search(text)
    if not match or "](" in text:
        return text
    return text[:match.start()] + "[" + match.group(0) + "](" + WHATSAPP_LINK + ")" + text[match.end():]


async def _deliver(client, entity, text: str, when_online: bool):
    """Envoie la relance : « Clique ici » en lien WhatsApp, sans aperçu de lien.

    Avec `when_online`, Telegram garde le message et le remet quand la personne se connecte. Si elle cache son « vu pour
    la dernière fois », Telegram refuse cette option : la relance part tout de suite.
    Renvoie ("programmee", identifiant du message programmé) ou ("envoyee", None).
    """
    body = with_whatsapp_link(text)
    if when_online:
        try:
            sent = await client.send_message(entity, body, link_preview=False, schedule=WHEN_ONLINE)
            return "programmee", getattr(sent, "id", None)
        except Exception as exc:
            if type(exc).__name__ not in {"ScheduleStatusPrivateError", "ScheduleDateInvalidError"}:
                raise
    await client.send_message(entity, body, link_preview=False)
    return "envoyee", None


async def _delete_scheduled(client, entity, message_id: int | None) -> bool:
    """Retire une relance programmée qui n’est pas encore partie. False si Telegram ne la retrouve pas ou refuse."""
    from telethon.tl.functions.messages import DeleteScheduledMessagesRequest

    if not message_id:
        return False
    try:
        await client(DeleteScheduledMessagesRequest(peer=entity, id=[int(message_id)]))
        return True
    except Exception:
        return False


async def _resolve_contact(client, peer_id: int, username: str | None):
    """Retrouve la conversation par son identifiant (mémorisé à l’analyse), sinon par son @pseudo."""
    try:
        return await client.get_input_entity(peer_id)
    except (ValueError, TypeError):
        pass
    if username:
        try:
            return await client.get_input_entity(username)
        except Exception as exc:
            if type(exc).__name__ == "FloodWaitError":
                raise
    raise SendFailed("Telegram ne retrouve pas cette conversation : relance « Analyser Telegram » puis réessaie.")


async def send_followup(peer_id: int, text: str, now: datetime | None = None, when_online: bool = False) -> dict:
    """Envoie (ou programme pour sa connexion) la relance relue et validée par Enrick, depuis le compte support, puis la note."""
    message = (text or "").strip()
    if not message:
        raise SendRefused("Le message est vide.")
    if len(message) > 4000:
        raise SendRefused("Message trop long : 4 000 caractères au maximum.")
    conn = db_connect()
    try:
        row = conn.execute("SELECT * FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
        if not row:
            raise SendRefused("Contact introuvable dans la file.")
        info = classify_contact(row, meta_value(conn, "vip_membership_state") == "verified", now)
        if info["exclusion"]:
            raise SendRefused("Envoi bloqué : " + info["exclusion"] + ".")
        if sends_today(conn, now) >= DAILY_SEND_LIMIT:
            raise SendRefused(f"Limite de {DAILY_SEND_LIMIT} relances par jour atteinte : reprends demain pour protéger ton compte.")
        username = row["username"]
    finally:
        conn.close()

    client = telegram_client()
    await connect_client(client, interactive=False)
    new_status = None
    try:
        try:
            entity = await _resolve_contact(client, peer_id, username)
            mode, scheduled_id = await _deliver(client, entity, message, when_online)
        except SendFailed:
            raise
        except Exception as exc:
            reason, new_status = _send_failure(exc)
            raise SendFailed(reason) from exc
    except SendFailed:
        if new_status:
            _mark_refused(peer_id, new_status)
        raise
    finally:
        await client.disconnect()

    detail = "relus et validés avant envoi" + _delivery_note(when_online, mode)
    count = _record_sent(peer_id, len(message), detail, now, mode=mode, scheduled_id=scheduled_id)
    return {"ok": True, "mode": mode, "sent_today": count, "daily_limit": DAILY_SEND_LIMIT}


# Test sur un compte d’Enrick : les 4 relances partent tout de suite sur le @pseudo qu’il indique, pour voir le rendu
# dans Telegram (lien « Clique ici », mise en page). Rien n’est noté dans la file et la limite du jour n’est pas touchée.
TEST_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
TEST_ORDER = ("chaud", "tiede", "froid", "abonne")


def clean_username(value: object) -> str:
    """« @pseudo », « pseudo » ou « t.me/pseudo » donnent « pseudo ». Tout le reste est refusé (numéro, lien d’invitation…)."""
    text = value.strip() if isinstance(value, str) else ""
    text = re.sub(r"^(?:https?://)?(?:www\.)?(?:t|telegram)\.me/", "", text, flags=re.IGNORECASE).strip().strip("/").lstrip("@")
    if not TEST_USERNAME.match(text):
        raise SendRefused("Pseudo Telegram invalide : écris-le comme @pseudo.")
    return text


def test_drafts(first: str | None, now: datetime | None = None) -> list[tuple[str, str]]:
    """Les 4 relances, exactement comme un prospect de chaque catégorie les reçoit : chauds, tièdes, froids, anciens abonnés."""
    now = now or datetime.now(timezone.utc)
    base = {"display_name": first or "", "username": None, "status": "a_verifier", "last_message_outgoing": 1,
            "last_message_at": (now - timedelta(days=120)).isoformat(timespec="seconds"), "vip_check": "non_membre"}
    rows = {"chaud": {**base, "status": "infos_broker_demandees"}, "tiede": {**base, "last_message_outgoing": 0},
            "froid": base, "abonne": {**base, "join_hint": "abonnement"}}
    return [(category, build_draft(rows[category], name=first, now=now)) for category in TEST_ORDER]


def _account_label(entity, username: str) -> dict:
    name = " ".join(part for part in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if part).strip()
    return {"name": name or "Sans nom", "first_name": first_name_from(name), "username": getattr(entity, "username", None) or username}


async def _test_account(client, username: str):
    """Le compte de test, retrouvé par son @pseudo : un compte personnel, jamais un groupe, un canal ou un bot."""
    try:
        entity = await client.get_entity(username)
    except Exception as exc:
        if type(exc).__name__ == "FloodWaitError":
            raise SendFailed(_send_failure(exc)[0]) from exc
        raise SendRefused(f"Aucun compte Telegram trouvé pour @{username} : vérifie le pseudo.") from exc
    if type(entity).__name__ != "User" or getattr(entity, "bot", False):
        raise SendRefused(f"@{username} n’est pas un compte personnel (groupe, canal ou bot) : indique le @ d’un de tes comptes.")
    return entity


def _test_failure(exc: Exception) -> str:
    name = type(exc).__name__
    if name == "UserIsBlockedError":
        return "Ce compte a bloqué InvestPro Support : débloque-le, puis relance le test."
    if name in {"InputUserDeactivatedError", "UserDeactivatedError", "UserDeactivatedBanError"}:
        return "Ce compte Telegram n’existe plus : prends un autre de tes comptes."
    return _send_failure(exc)[0]


async def find_test_account(username: str) -> dict:
    """Retrouve le compte de test sans rien envoyer : Enrick voit son nom et confirme que c’est bien un des siens."""
    username = clean_username(username)
    client = telegram_client()
    await connect_client(client, interactive=False)
    try:
        return _account_label(await _test_account(client, username), username)
    finally:
        await client.disconnect()


async def send_test_messages(username: str, now: datetime | None = None, pause: float = 1.5, sleep=None) -> dict:
    """Envoie tout de suite les 4 relances sur le compte de test, dans l’ordre chauds, tièdes, froids, anciens abonnés."""
    import asyncio

    username = clean_username(username)
    sleep = sleep or asyncio.sleep
    client = telegram_client()
    await connect_client(client, interactive=False)
    try:
        entity = await _test_account(client, username)
        label = _account_label(entity, username)
        drafts = test_drafts(label["first_name"], now)
        for index, (_, text) in enumerate(drafts):
            if index:
                await sleep(pause)
            try:
                await client.send_message(entity, with_whatsapp_link(text), link_preview=False)
            except Exception as exc:
                done = f" ({index} message(s) de test déjà partis.)" if index else ""
                raise SendFailed(_test_failure(exc) + done) from exc
    finally:
        await client.disconnect()
    return {"ok": True, "sent": len(drafts), **label}


def _delivery_note(when_online: bool, mode: str) -> str:
    if mode == "programmee":
        return ", part quand il se connecte"
    if when_online:
        return ", partie tout de suite : son « vu pour la dernière fois » est masqué"
    return ""


def _record_sent(peer_id: int, length: int, detail: str, now: datetime | None = None, mode: str = "envoyee", scheduled_id: int | None = None) -> int:
    """Note la relance partie (« réponse attendue ») ou programmée, et renvoie le nombre de relances du jour."""
    moment = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    conn = db_connect()
    try:
        if mode == "programmee":
            # On garde le statut d’avant et la relance précédente : « Annuler » remet le contact exactement comme il était.
            conn.execute(
                "UPDATE contacts SET scheduled_from_status=status, scheduled_prev_followup_at=last_followup_at, "
                "status='relance_programmee', suggested_folder='attente', last_followup_at=?, scheduled_at=?, scheduled_msg_id=? WHERE peer_id=?",
                (moment, moment, scheduled_id, peer_id),
            )
            log_event(conn, peer_id, SCHEDULED_ACTION, f"{length} caractères, {detail}")
        else:
            conn.execute(
                "UPDATE contacts SET status='reponse_attendue', suggested_folder='attente', last_followup_at=? WHERE peer_id=?",
                (moment, peer_id),
            )
            log_event(conn, peer_id, SENT_ACTION, f"{length} caractères, {detail}")
        conn.commit()
        return sends_today(conn, now)
    finally:
        conn.close()


def _mark_refused(peer_id: int, new_status: str) -> None:
    """Telegram refuse l’envoi pour de bon (bloqué, compte supprimé) : le contact sort des relances."""
    conn = db_connect()
    try:
        conn.execute("UPDATE contacts SET status=?, suggested_folder=? WHERE peer_id=?", (new_status, FOLDER_BY_STATUS[new_status], peer_id))
        log_event(conn, peer_id, "Envoi refusé par Telegram", "Passé en « ne plus contacter »")
        conn.commit()
    finally:
        conn.close()


def _mark_vip_member(peer_id: int, group_title: str) -> None:
    """Trouvé dans un groupe VIP juste avant l’envoi : rangé « déjà membre », aucun message."""
    conn = db_connect()
    try:
        conn.execute(
            "UPDATE contacts SET status='actif', suggested_folder='actifs', vip_check='membre', vip_group=?, vip_checked_at=? WHERE peer_id=?",
            (group_title, datetime.now(timezone.utc).isoformat(timespec="seconds"), peer_id),
        )
        log_event(conn, peer_id, "Trouvé dans un groupe VIP", f"{group_title} (juste avant l’envoi)")
        conn.commit()
    finally:
        conn.close()


async def send_batch(peer_ids: list[int], state: dict, stop, pause: tuple[float, float] | None = None, sleep=None, when_online: bool = False) -> None:
    """« Tout envoyer » : la liste relue par Enrick, chacun avec le message de sa catégorie, un envoi toutes les 30 à 60 s.

    Juste avant chaque envoi, le contact est reclassé (exclusions, limite du jour) et l’appartenance aux groupes VIP est
    revérifiée : personne qui a rejoint depuis l’analyse n’est relancé. Arrêt immédiat si Telegram signale une limite
    anti-spam, si la limite du jour est atteinte, ou quand Enrick clique « Arrêter » (`stop` : threading.Event).
    `state` est lu par le panneau admin pendant l’envoi.
    """
    import asyncio
    from telethon import errors
    from telethon.tl.functions.channels import GetParticipantRequest

    sleep = sleep or asyncio.sleep
    client = telegram_client()
    await connect_client(client, interactive=False)
    try:
        state["phase"] = "contrôle des groupes VIP"
        groups = await load_vip_groups(client)
        reference = next((group for group in groups if not group["extra"]), None)
        if reference is None:
            state["stopped_reason"] = "Groupe « InvestPro Trading VIP » introuvable : envoi arrêté, aucun message n’est parti."
            return
        state["phase"] = "envoi"
        for position, peer_id in enumerate(peer_ids):
            if stop.is_set():
                state["stopped_reason"] = "Arrêté à ta demande."
                return
            conn = db_connect()
            try:
                row = conn.execute("SELECT * FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
                info = classify_contact(row, meta_value(conn, "vip_membership_state") == "verified") if row else None
                count = sends_today(conn)
            finally:
                conn.close()
            if count >= DAILY_SEND_LIMIT:
                state["stopped_reason"] = f"Limite de {DAILY_SEND_LIMIT} relances par jour atteinte : la suite demain."
                return
            if row is None or info["exclusion"]:
                state["skipped"] += 1
                continue
            state["current"] = row["display_name"]
            try:
                entity = await _resolve_contact(client, peer_id, row["username"])
                member = next((group["title"] for group in groups if peer_id in group["ids"]), None)
                if member is None and not reference["complete"]:
                    try:
                        response = await client(GetParticipantRequest(channel=reference["entity"], participant=entity))
                        if still_in_channel(response):
                            member = reference["title"]
                    except errors.UserNotParticipantError:
                        pass
                if member:
                    _mark_vip_member(peer_id, member)
                    state["members"] += 1
                    continue
                text = build_draft(row)
                mode, scheduled_id = await _deliver(client, entity, text, when_online)
            except SendFailed:
                state["failed"] += 1
                continue
            except Exception as exc:
                reason, new_status = _send_failure(exc)
                if new_status:
                    _mark_refused(peer_id, new_status)
                if type(exc).__name__ in {"FloodWaitError", "PeerFloodError"}:
                    state["stopped_reason"] = reason
                    return
                state["failed"] += 1
                continue
            _record_sent(peer_id, len(text), BATCH_SENT_DETAIL + _delivery_note(when_online, mode), mode=mode, scheduled_id=scheduled_id)
            state["sent"] += 1
            if mode == "programmee":
                state["scheduled"] = state.get("scheduled", 0) + 1
            if position < len(peer_ids) - 1:
                wait = random.uniform(*(pause or BATCH_PAUSE_SECONDS))
                state["next_at"] = time.time() + wait
                waited = 0.0
                while waited < wait and not stop.is_set():
                    step = min(1.0, wait - waited)
                    await sleep(step)
                    waited += step
                state["next_at"] = None
    finally:
        state["current"] = None
        await client.disconnect()


async def cancel_scheduled(peer_id: int) -> dict:
    """Retire une relance programmée qui n’est pas encore partie : le contact redevient comme avant la programmation.

    Si la personne s’est déjà connectée, la relance est partie : rien à annuler, le contact passe en « réponse attendue ».
    """
    conn = db_connect()
    try:
        row = conn.execute("SELECT * FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
    finally:
        conn.close()
    if not row or row["status"] != "relance_programmee":
        raise SendRefused("Aucune relance programmée pour ce contact.")
    client = telegram_client()
    await connect_client(client, interactive=False)
    try:
        entity = await _resolve_contact(client, peer_id, row["username"])
        waiting = {message.id async for message in client.iter_messages(entity, scheduled=True)}
        message_id = row["scheduled_msg_id"]
        already_sent = not message_id or int(message_id) not in waiting
        if not already_sent and not await _delete_scheduled(client, entity, message_id):
            raise SendFailed("Telegram n’a pas pu retirer la relance programmée : supprime-la directement dans la conversation.")
    finally:
        await client.disconnect()
    conn = db_connect()
    try:
        if already_sent:
            conn.execute(
                "UPDATE contacts SET status='reponse_attendue', suggested_folder='attente', scheduled_msg_id=NULL, scheduled_at=NULL, "
                "scheduled_from_status=NULL, scheduled_prev_followup_at=NULL WHERE peer_id=?",
                (peer_id,),
            )
            log_event(conn, peer_id, "Relance reçue", "il s’était déjà connecté : la relance programmée était partie")
        else:
            previous = row["scheduled_from_status"] or "a_verifier"
            conn.execute(
                "UPDATE contacts SET status=?, suggested_folder=?, last_followup_at=?, scheduled_msg_id=NULL, scheduled_at=NULL, "
                "scheduled_from_status=NULL, scheduled_prev_followup_at=NULL WHERE peer_id=?",
                (previous, FOLDER_BY_STATUS.get(previous, "relance"), row["scheduled_prev_followup_at"], peer_id),
            )
            log_event(conn, peer_id, "Relance programmée annulée", "à ta demande, avant qu’il ne se connecte")
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "already_sent": already_sent}


async def sync_folders(apply: bool) -> None:
    from telethon import functions

    client = telegram_client()
    await client.start()
    conn = db_connect()
    try:
        membership_state = meta_value(conn, "vip_membership_state")
        rows = conn.execute(
            "SELECT peer_id, display_name, status, suggested_folder, vip_check, vip_checked_manually_at FROM contacts "
            "WHERE suggested_folder IN ('relance', 'attente', 'manuel', 'actifs', 'fermes') "
            "ORDER BY suggested_folder, display_name"
        ).fetchall()
        if membership_state != "verified" and any(
            row["suggested_folder"] == "relance" and row["vip_check"] != "non_membre" and not row["vip_checked_manually_at"]
            for row in rows
        ):
            print("Classement des relances suspendu : certains contacts n’ont pas pu être contrôlés dans les groupes VIP. Lance `tg-followup scan`.")
            return
        filters_result = await client(functions.messages.GetDialogFiltersRequest())
        filters = {}
        for dialog_filter in filters_result.filters:
            raw_title = getattr(dialog_filter, "title", None)
            if raw_title is None or not hasattr(dialog_filter, "include_peers"):
                continue
            title = getattr(raw_title, "text", str(raw_title))
            key = normalize(title)
            if key in {"relance", "attente", "manuel", "actifs", "fermes"}:
                filters[key] = dialog_filter

        grouped: dict[str, list[sqlite3.Row]] = {
            name: [] for name in ("relance", "attente", "manuel", "actifs", "fermes")
        }
        for row in rows:
            grouped[normalize(row["suggested_folder"])].append(row)

        updates = []
        for name, candidates in grouped.items():
            if not candidates:
                continue
            target_filter = filters.get(name)
            if target_filter is None:
                print(f"Dossier Telegram « {name} » introuvable : {len(candidates)} contact(s) non classé(s).")
                continue
            included = list(target_filter.include_peers)
            excluded = list(getattr(target_filter, "exclude_peers", []))
            added = []
            for row in candidates:
                peer = await client.get_input_entity(row["peer_id"])
                if peer in excluded:
                    print(f"Ignoré (exclu manuellement du dossier {name}) : {row['display_name']}.")
                    continue
                if peer not in included:
                    added.append((peer, row["display_name"]))
            print(f"Dossier {name} : {len(added)} ajout(s) à appliquer, {len(candidates) - len(added)} déjà classé(s) ou ignoré(s).")
            if apply and added:
                target_filter.include_peers = included + [peer for peer, _ in added]
                await client(functions.messages.UpdateDialogFilterRequest(id=target_filter.id, filter=target_filter))
                updates.extend(name_display for _, name_display in added)
        if apply:
            print(f"Classement Telegram mis à jour pour {len(updates)} conversation(s).")
        else:
            print("Aucune modification faite. Relance avec `folder-sync --apply` pour confirmer les déplacements affichés.")
    finally:
        conn.close()
        await client.disconnect()


# Dossiers « VIP » : les conversations privées des membres d’InvestPro Trading VIP, rangées dans des dossiers
# Telegram du compte. Telegram limite un dossier à 100 conversations (200 avec Premium) : au-delà, on
# fait « VIP 1 », « VIP 2 »… Un membre à qui le compte n’a jamais parlé en privé ne peut pas y apparaître.
# Sur le compte perso, les dossiers s’appellent « VIP perso » : aucun risque de toucher un dossier « VIP » à lui.
VIP_FOLDER_SIZE = {False: 100, True: 200}
VIP_FOLDER_PREFIX = "VIP perso" if ACCOUNT == "perso" else "VIP"


def vip_folder_titles(count: int, prefix: str | None = None) -> list[str]:
    prefix = prefix or VIP_FOLDER_PREFIX
    return [prefix] if count <= 1 else [f"{prefix} {index}" for index in range(1, count + 1)]


def is_own_vip_folder(title: str, prefix: str | None = None) -> bool:
    """Seuls les dossiers nommés exactement « VIP » ou « VIP 2 » (« VIP perso »… sur le compte perso) sont gérés ici."""
    return re.fullmatch(re.escape(prefix or VIP_FOLDER_PREFIX) + r"(?: \d+)?", title) is not None


def support_contacts() -> set[int]:
    """Personnes qui ont une conversation avec le compte support, d’après la dernière analyse."""
    try:
        conn = db_connect()
    except (OSError, sqlite3.Error):
        return set()
    try:
        return {row["peer_id"] for row in conn.execute("SELECT peer_id FROM contacts")}
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


def known_vip_members() -> set[int]:
    """Contacts que la dernière analyse a trouvés dans le VIP (repli si Telegram ne répond plus)."""
    try:
        conn = db_connect()
    except (OSError, sqlite3.Error):
        return set()
    try:
        return {row["peer_id"] for row in conn.execute("SELECT peer_id FROM contacts WHERE vip_check='membre'")}
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


def folder_title(dialog_filter) -> str:
    """Nom d’un dossier, que Telegram le donne en texte simple ou avec mise en forme."""
    raw = getattr(dialog_filter, "title", None)
    return str(getattr(raw, "text", raw) or "").strip()


async def vip_folders(apply: bool) -> dict:
    """Range dans des dossiers « VIP » les conversations privées des membres du groupe InvestPro Trading VIP.

    Ne touche qu’aux dossiers nommés exactement « VIP » ou « VIP 1 », « VIP 2 »… (« VIP perso »… sur le compte perso) :
    les autres dossiers restent tels quels.
    Aucun message n’est envoyé. Sans `apply`, affiche seulement ce qui serait fait."""
    from telethon import errors, functions, types, utils

    client = telegram_client()
    await client.start()
    try:
        me = await client.get_me()
        premium = bool(getattr(me, "premium", False))
        size = VIP_FOLDER_SIZE[premium]
        groups = await load_vip_groups(client)
        reference = [group for group in groups if not group["extra"]]
        if not reference:
            raise RuntimeError(f"Groupe « InvestPro Trading VIP » introuvable dans les conversations du {ACCOUNT_LABEL}.")
        readable = [group for group in reference if not group["error"]]
        if not readable:
            group = reference[0]
            raise RuntimeError(f"Impossible de lire les membres de « {group['title']} » : {group['error']}.")
        members: set[int] = set()
        for group in reference:
            if group["error"]:
                print(f"« {group['title']} » : membres illisibles ({group['error']}), ignoré.")
                continue
            members |= group["ids"]
            expected = group.get("expected")
            print(f"« {group['title']} » : {len(group['ids'])} membre(s) lu(s)"
                  + (f" (Telegram en annonce {expected})." if expected else "."))
        members.discard(me.id)
        if len(readable) > 1:
            print(f"Membres VIP au total (sans doublon) : {len(members)}.")

        # Toutes les conversations privées, les plus récentes d’abord : « VIP 1 » reçoit les plus actifs.
        candidates: list = []
        seen: set[int] = set()
        async for dialog in client.iter_dialogs():
            entity = dialog.entity
            if not isinstance(entity, types.User) or entity.id in seen or entity.bot or entity.deleted or entity.is_self:
                continue
            try:
                peer = utils.get_input_peer(entity)
            except TypeError:
                continue
            seen.add(entity.id)
            candidates.append((entity, peer))

        # Un canal ne montre que ses 200 derniers abonnés : les autres conversations sont vérifiées une par une,
        # comme pendant l’analyse. Si Telegram impose une longue pause, le dernier contrôle de l’analyse sert de repli.
        confirmed: set[int] = set()
        checker = next((group for group in readable if group["channel"] and not group["complete"]), None)
        to_verify = [(entity, peer) for entity, peer in candidates if entity.id not in members]
        if checker and to_verify:
            from telethon.tl.functions.channels import GetParticipantRequest

            print(f"Telegram ne montre qu’une partie des membres : vérification une par une de {len(to_verify)} autre(s) "
                  "conversation(s) privée(s), cela peut prendre quelques minutes…")
            known = known_vip_members()
            attempts = failures = fallback = removed = 0
            stopped = False
            for entity, _peer in to_verify:
                if stopped or (attempts >= 3 and failures == attempts):
                    if entity.id in known:
                        confirmed.add(entity.id)
                        fallback += 1
                    continue
                attempts += 1
                try:
                    response = await client(GetParticipantRequest(channel=checker["entity"], participant=entity))
                    if still_in_channel(response):
                        confirmed.add(entity.id)
                    else:
                        removed += 1
                except errors.UserNotParticipantError:
                    pass
                except errors.FloodWaitError:
                    stopped = True
                    if entity.id in known:
                        confirmed.add(entity.id)
                        fallback += 1
                except Exception:
                    failures += 1
                    if entity.id in known:
                        confirmed.add(entity.id)
                        fallback += 1
                if attempts % 200 == 0:
                    print(f"… {attempts} vérifiée(s), {len(confirmed)} membre(s) trouvé(s) en plus.")
            print(f"Vérification terminée : {len(confirmed)} membre(s) trouvé(s) en plus parmi {len(to_verify)} conversation(s).")
            if removed:
                print(f"{removed} ancien(s) membre(s) retiré(s) du canal ou parti(s) : pas mis dans les dossiers.")
            if fallback:
                print(f"Pour {fallback} conversation(s), Telegram n’a pas répondu : la dernière analyse de l’agent a servi.")

        selected = [(entity, peer) for entity, peer in candidates if entity.id in members or entity.id in confirmed]
        visible_without_chat = len(members - seen)
        print(f"Membres VIP avec une conversation privée sur le {ACCOUNT_LABEL} : {len(selected)}.")
        if ACCOUNT == "perso":
            # Pas de doublon : quelqu’un qui a déjà une conversation avec le compte support reste au support (dossiers
            # « VIP »), sinon il recevrait la même relance des deux comptes.
            support = support_contacts()
            if not support:
                raise RuntimeError("Liste des conversations du compte support illisible : dossiers « VIP perso » laissés tels quels, "
                                   "pour ne pas y mettre des gens déjà suivis par le support. Ouvre une fois l’agent de relances "
                                   "(il analyse le support), puis relance cette commande.")
            kept = [(entity, peer) for entity, peer in selected if entity.id not in support]
            print(f"Déjà en conversation avec le compte support, laissés au support (pas de doublon) : {len(selected) - len(kept)}.")
            print(f"À ranger dans « {VIP_FOLDER_PREFIX} » (seulement sur le compte perso) : {len(kept)}.")
            selected = kept
        peers = [peer for _entity, peer in selected]
        if visible_without_chat > 0:
            print(f"Membres sans conversation privée avec ce compte (Telegram ne peut pas les mettre dans un dossier) : "
                  f"au moins {visible_without_chat}.")

        chunks = [peers[start:start + size] for start in range(0, len(peers), size)]
        titles = vip_folder_titles(len(chunks)) if chunks else []
        if chunks:
            print(f"Limite de ce compte : {size} conversations par dossier" + (" (Premium)." if premium else "."))

        result = await client(functions.messages.GetDialogFiltersRequest())
        existing = list(getattr(result, "filters", result))
        current_vip = {folder_title(item): item for item in existing
                       if hasattr(item, "id") and is_own_vip_folder(folder_title(item))}
        used_ids = {item.id for item in existing if hasattr(item, "id")}
        free_ids = (number for number in range(2, 256) if number not in used_ids)
        # Un ancien dossier « VIP … » devenu inutile prête son numéro au nouveau : il garde sa place dans Telegram,
        # et on ne bute jamais sur la limite du nombre de dossiers.
        spare = [item for title, item in sorted(current_vip.items()) if title not in titles]
        plan = []
        for title, chunk in zip(titles, chunks):
            folder = current_vip.get(title)
            if folder is None and spare:
                old = spare.pop(0)
                plan.append({"title": title, "id": old.id, "peers": chunk})
                print(f"Dossier « {title} » : {len(chunk)} conversation(s) (remplace « {folder_title(old)} »).")
                continue
            plan.append({"title": title, "id": folder.id if folder else None, "peers": chunk})
            print(f"Dossier « {title} » : {len(chunk)} conversation(s)" + (" (mis à jour)." if folder else " (nouveau)."))
        obsolete = spare
        for item in obsolete:
            print(f"Dossier « {folder_title(item)} » : plus nécessaire, il sera supprimé.")
        if not plan and not obsolete:
            print("Aucune conversation à ranger : aucun dossier créé.")
            return {"members": len(members | confirmed), "conversations": 0, "folders": []}

        if not apply:
            print("Aperçu seulement : aucun dossier n’a été modifié. Relance avec `vip-folders --apply` pour les créer.")
            return {"members": len(members | confirmed), "conversations": len(peers),
                    "folders": [{"title": step["title"], "count": len(step["peers"])} for step in plan]}

        done = []
        for step in plan:
            folder_id = step["id"] if step["id"] is not None else next(free_ids)
            dialog_filter = types.DialogFilter(
                id=folder_id,
                title=types.TextWithEntities(text=step["title"], entities=[]),
                pinned_peers=[],
                include_peers=step["peers"],
                exclude_peers=[],
            )
            try:
                await client(functions.messages.UpdateDialogFilterRequest(id=folder_id, filter=dialog_filter))
            except errors.RPCError as exc:
                raise RuntimeError(f"Telegram a refusé le dossier « {step['title']} » ({exc.message}). "
                                   "S’il y a trop de dossiers, supprime-en un dans Telegram puis relance.") from exc
            done.append({"title": step["title"], "count": len(step["peers"])})
            print(f"Dossier « {step['title']} » prêt : {len(step['peers'])} conversation(s).")
        for item in obsolete:
            await client(functions.messages.UpdateDialogFilterRequest(id=item.id))
            print(f"Dossier « {folder_title(item)} » supprimé (il n’avait plus de raison d’être).")
        print(f"Terminé sur le {ACCOUNT_LABEL} : aucun message n’a été envoyé, seuls les dossiers « {VIP_FOLDER_PREFIX} » ont changé.")
        return {"members": len(members | confirmed), "conversations": len(peers), "folders": done}
    finally:
        await client.disconnect()


FOLDER_CATEGORY_FLAGS = {"contacts": "contacts", "non_contacts": "non-contacts", "groups": "groupes", "broadcasts": "canaux",
                         "bots": "bots"}


async def folders_report(targets: list[str], reference: list[str], campaign: str | None = None) -> dict:
    """Compare des dossiers Telegram (« Relance 1 »… « Relance 4 ») à d’autres (« VIP 1 », « VIP 2 ») : lecture seule.

    Compte les personnes de chaque dossier, les doublons entre eux, celles qui sont aussi dans les dossiers de référence et,
    si `campaign` est donné, celles qui ont déjà reçu cette campagne depuis le compte perso. Rien n’est modifié ni envoyé."""
    from telethon import functions

    client = telegram_client()
    await connect_client(client, interactive=True)   # lancé dans le Terminal : Telegram peut y redemander la connexion
    try:
        result = await client(functions.messages.GetDialogFiltersRequest())
        folders = {folder_title(item): item for item in getattr(result, "filters", result) if hasattr(item, "id")}
    finally:
        await client.disconnect()

    def people(title: str):
        item = folders.get(title)
        if item is None:
            return None, []
        peers = list(getattr(item, "pinned_peers", None) or []) + list(getattr(item, "include_peers", None) or [])
        flags = [label for flag, label in FOLDER_CATEGORY_FLAGS.items() if getattr(item, flag, False)]
        return {peer.user_id for peer in peers if hasattr(peer, "user_id")}, flags

    missing = [title for title in targets + reference if title not in folders]
    if missing:
        print("Dossier(s) introuvable(s) : " + ", ".join(f"« {title} »" for title in missing) + ".")
    ref_sets = {title: people(title)[0] for title in reference if title in folders}
    ref_all = set().union(*ref_sets.values()) if ref_sets else set()
    already = set()
    if campaign:
        try:
            conn = folder_relances_db()
            try:
                already = {row[0] for row in conn.execute("SELECT peer_id FROM sends WHERE campaign=?", (campaign,))}
            finally:
                conn.close()
        except sqlite3.Error:
            already = set()

    print("Comparaison des dossiers (lecture seule : rien n’est modifié, rien n’est envoyé).")
    seen: dict[int, int] = {}
    report = {"folders": {}}
    for title in targets:
        members, flags = people(title)
        if members is None:
            continue
        for uid in members:
            seen[uid] = seen.get(uid, 0) + 1
        both = members & ref_all
        detail = ", ".join(f"{len(members & ids)} dans « {ref} »" for ref, ids in ref_sets.items())
        print(f"« {title} » : {len(members)} conversation(s), dont {len(both)} aussi dans les dossiers VIP ({detail})."
              + (f" Ont déjà reçu le message : {len(members & already)}." if campaign else ""))
        if flags:
            print(f"   Attention : ce dossier prend aussi automatiquement les {', '.join(flags)} : ceux-là ne sont pas comptés.")
        report["folders"][title] = {"count": len(members), "in_reference": len(both)}
    everyone = set(seen)
    doubles = sum(1 for count in seen.values() if count > 1)
    in_ref = everyone & ref_all
    got_campaign = everyone & already
    clean = everyone - ref_all - already
    print()
    print(f"Total : {len(everyone)} personne(s) différente(s)" + (f", dont {doubles} présente(s) dans plusieurs de ces dossiers." if doubles else "."))
    print(f"Aussi dans les dossiers VIP ({', '.join(f'« {ref} »' for ref in ref_sets)}) : {len(in_ref)}.")
    if campaign:
        where = "ce compte" if ACCOUNT == "support" else "ton compte perso"
        print(f"Ont déjà reçu le message « {campaign} » depuis {where} : {len(got_campaign)}"
              + (f" (et {len(already - everyone)} en dehors de ces dossiers)." if already - everyone else "."))
    print(f"Sans aucun doublon : {len(clean)} personne(s).")
    report.update({"total": len(everyone), "doubles": doubles, "in_reference": len(in_ref), "got_campaign": len(got_campaign),
                   "clean": len(clean), "campaign_outside": len(already - everyone)})
    return report


# Relance d’un dossier Telegram (« VIP perso » sur le compte perso, « Relance 1 »… sur le support) : le message écrit par
# Enrick, à chaque conversation du dossier. Qui a déjà reçu quoi est noté dans un fichier par compte, à part de la file de l’agent.
FOLDER_RELANCES_PATH = APP_DIR / "data" / f"relances_dossier_{ACCOUNT}.sqlite3"
FOLDER_RELANCE_MAX_PER_DAY = 100          # la règle d’Enrick pour les relances : 100 messages par jour au plus
FOLDER_SEND_FAILURES = {
    "UserIsBlockedError": "il t’a bloqué",
    "YouBlockedUserError": "tu l’as bloqué",
    "InputUserDeactivatedError": "compte supprimé",
    "UserDeactivatedError": "compte supprimé",
    "UserDeactivatedBanError": "compte supprimé",
    "PrivacyPremiumRequiredError": "il n’accepte que les messages des comptes Premium",
}


def folder_relances_db() -> sqlite3.Connection:
    FOLDER_RELANCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(FOLDER_RELANCES_PATH), timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS sends(campaign TEXT NOT NULL, peer_id INTEGER NOT NULL, at TEXT NOT NULL, "
                 "mode TEXT, PRIMARY KEY(campaign, peer_id))")
    return conn


async def _ask_in_terminal(prompt: str) -> str:
    """Question posée dans la fenêtre du Terminal, sans couper la connexion Telegram pendant qu’Enrick lit."""
    import asyncio

    try:
        return await asyncio.get_running_loop().run_in_executor(None, input, prompt)
    except EOFError:
        return ""


def _display_name(entity) -> str:
    name = " ".join(part for part in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if part).strip()
    return name or (f"@{entity.username}" if getattr(entity, "username", None) else f"Telegram {entity.id}")


async def already_confirmed(prompt: str) -> str:
    """Enrick a validé le message et les destinataires dans le chat avant le lancement : pas de question dans le Terminal."""
    print(prompt + "OUI (validé par Enrick avant le lancement)")
    return "OUI"


async def folder_relance(folder, message: str, campaign: str, limit: int, told_terms: Iterable[str] = (),
                         when_online: bool = True, confirm=None, pause: tuple[float, float] | None = None,
                         sleep=None, now: datetime | None = None, preview: bool = False, whole_folder: bool = False,
                         skip_vip: bool = False, send_test: bool = True, preview_test: bool = False,
                         daily: bool = False) -> dict:
    """Relance les conversations du dossier `folder` (« VIP perso », ou « Relance » = « Relance 1 »… « Relance 4 ») avec le
    message écrit par Enrick, tel quel.

    Personne ne reçoit deux fois la même campagne. Laissés de côté : sur le compte perso, qui a une conversation avec le
    support (pas de doublon) ; avec `skip_vip`, qui est déjà membre du VIP ; qui a demandé qu’on ne le relance plus ; à qui
    Enrick a déjà écrit un des mots de `told_terms`. Un test part d’abord dans ses « Messages enregistrés » ; ensuite rien ne
    part sans le OUI d’Enrick. Un envoi toutes les 30 à 60 s ; arrêt immédiat si Telegram freine le compte.
    `daily` : appelé chaque jour par folder_relance_daily, `limit` est alors le nombre maximum de la journée.
    """
    import asyncio
    from telethon import errors, functions
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.types import User

    text = (message or "").strip()
    if not text:
        raise RuntimeError("Le message est vide.")
    if len(text) > 4000:
        raise RuntimeError("Message trop long : 4 000 caractères au maximum.")
    sleep = sleep or asyncio.sleep
    confirm = confirm or _ask_in_terminal
    now = now or datetime.now(timezone.utc)
    told = [normalize(term) for term in told_terms if term.strip()]

    # `whole_folder` : Enrick veut que tout le dossier reçoive le message (pas de tri « stop », déjà prévenu ou support).
    check_support = ACCOUNT == "perso" and not whole_folder
    support = support_contacts() if check_support else set()
    if check_support and not support:
        raise RuntimeError("Liste des conversations du compte support illisible : relance arrêtée, pour n’écrire à personne "
                           "qui est déjà suivi par le support. Ouvre une fois l’agent de relances, puis réessaie.")
    day_start = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    conn = folder_relances_db()
    try:
        done = {row[0] for row in conn.execute("SELECT peer_id FROM sends WHERE campaign=?", (campaign,))}
        today = conn.execute("SELECT COUNT(*) FROM sends WHERE at >= ?", (day_start.isoformat(timespec="seconds"),)).fetchone()[0]
    finally:
        conn.close()
    room = (min(limit, FOLDER_RELANCE_MAX_PER_DAY) - today) if daily else min(limit, FOLDER_RELANCE_MAX_PER_DAY - today)
    if preview:
        room = limit   # un aperçu n’envoie rien : il peut passer tout le dossier en revue
    if room <= 0:
        if daily:
            print(f"Déjà {today} relances parties aujourd’hui de ce compte : la suite reprend demain.")
            return {"selected": 0, "sent": 0, "scheduled": 0, "failed": 0, "skipped": {}, "stopped": None,
                    "more": True, "day_full": True}
        raise RuntimeError(f"Déjà {today} relances parties aujourd’hui de ce compte : reprends demain pour le protéger.")

    # Un ou plusieurs dossiers, par leur nom exact (« VIP perso » prend aussi « VIP perso 2 » s’il a fallu le découper).
    names = [folder] if isinstance(folder, str) else list(folder)
    label = ", ".join(f"« {name} »" for name in names)
    client = telegram_client()
    await connect_client(client, interactive=True)
    try:
        result = await client(functions.messages.GetDialogFiltersRequest())
        matched = [item for item in getattr(result, "filters", result)
                   if hasattr(item, "id") and any(is_own_vip_folder(folder_title(item), name) for name in names)]
        wanted = {peer.user_id for item in matched
                  for peer in list(getattr(item, "pinned_peers", None) or []) + list(item.include_peers)
                  if hasattr(peer, "user_id")}
        if not wanted:
            raise RuntimeError(f"Dossier {label} introuvable ou vide sur le {ACCOUNT_LABEL}.")

        vip_known: set[int] = set()
        vip_checker = None
        if skip_vip:   # pas de message « rejoins-nous » à quelqu’un qui est déjà dans le VIP
            groups = await load_vip_groups(client)
            reference = [group for group in groups if not group["extra"]]
            if not reference:
                raise RuntimeError("Canal « InvestPro Trading VIP » introuvable sur ce compte : impossible d’écarter les membres "
                                   "du VIP, relance arrêtée.")
            for group in groups:
                vip_known |= group["ids"]
            vip_checker = reference[0]

        async def vip_member(entity):
            if entity.id in vip_known:
                return True
            if vip_checker["complete"]:
                return False
            try:
                return still_in_channel(await client(GetParticipantRequest(channel=vip_checker["entity"], participant=entity)))
            except errors.UserNotParticipantError:
                return False
            except errors.FloodWaitError:
                raise
            except Exception:
                return None

        skipped: dict[str, int] = {}
        selected = []
        complete = True
        async for dialog in client.iter_dialogs():   # l’ordre de Telegram : les conversations les plus récentes d’abord
            entity = dialog.entity
            if entity.id not in wanted:
                continue
            if len(selected) >= room:
                complete = False
                break
            if entity.id in done:
                reason = "ont déjà reçu ce message"
            elif not _is_prospect_dialog(entity, User):
                reason = "compte supprimé"
            elif whole_folder:
                selected.append((entity, _display_name(entity)))
                continue
            elif entity.id in support:
                reason = "sont en conversation avec le support (pas de doublon)"
            elif skip_vip and (member := await vip_member(entity)) is not False:
                reason = "sont déjà membres du VIP" if member else "n’ont pas pu être vérifiés dans le VIP (laissés de côté par prudence)"
            else:
                history = [item async for item in client.iter_messages(entity, limit=30)]
                incoming = [item.message for item in history[:8] if not item.out and item.message]
                outgoing = [normalize(item.message) for item in history if item.out and item.message]
                if any(is_opt_out(line) for line in incoming):
                    reason = "ont demandé qu’on ne les relance plus"
                elif any(term in line for line in outgoing for term in told):
                    reason = "sont déjà prévenus (" + ", ".join(f"« {term} »" for term in told_terms) + " dans tes messages)"
                else:
                    selected.append((entity, _display_name(entity)))
                    continue
            skipped[reason] = skipped.get(reason, 0) + 1

        print(f"Dossier(s) {', '.join(f'« {folder_title(item)} »' for item in matched)} : {len(wanted)} conversation(s)."
              + (" Tout le dossier, comme demandé par Enrick (pas de tri)." if whole_folder else ""))
        for reason, count in skipped.items():
            print(f"Laissés de côté : {count} qui {reason}.")
        if not selected:
            print("Personne à relancer : aucun message n’est parti.")
            return {"selected": 0, "sent": 0, "scheduled": 0, "failed": 0, "skipped": skipped, "stopped": None, "more": False}
        print()
        print("Message, tel qu’il va partir :")
        print("-" * 50)
        print(text)
        print("-" * 50)
        print(f"À relancer ({len(selected)}) : " + ", ".join(name for _, name in selected) + ".")
        if not complete:
            print(f"Les autres conversations du dossier attendront la prochaine fois (au plus {room} par lancement).")
        if preview and not preview_test:
            print("Aperçu seulement : rien n’est parti, pas même le test.")
            return {"selected": len(selected), "sent": 0, "scheduled": 0, "failed": 0, "skipped": skipped, "stopped": "aperçu",
                    "more": not complete}

        if send_test or preview_test:
            await client.send_message("me", with_whatsapp_link(text), link_preview=False)
            print()
            print("Test envoyé dans tes « Messages enregistrés » : regarde-le dans Telegram, c’est exactement ce qu’ils recevront.")
        if preview:
            print("Aperçu : seul le test est parti, personne d’autre n’a rien reçu.")
            print(f"Résumé : {len(selected)} à relancer sur {len(wanted)}"
                  + "".join(f" ; {count} qui {reason}" for reason, count in skipped.items()) + ".")
            return {"selected": len(selected), "sent": 0, "scheduled": 0, "failed": 0, "skipped": skipped, "stopped": "aperçu",
                    "more": not complete}
        low, high = pause or BATCH_PAUSE_SECONDS
        minutes = max(1, round((len(selected) - 1) * (low + high) / 2 / 60))
        print(("Chaque message part quand la personne ouvre Telegram (tout de suite si elle cache son « vu pour la dernière fois »)."
               if when_online else "Chaque message part tout de suite."))
        print(f"Un envoi toutes les {low:.0f} à {high:.0f} s : environ {minutes} min. Laisse cette fenêtre ouverte ; pour arrêter, ferme-la.")
        answer = await confirm(f"Tape OUI puis Entrée pour l’envoyer à ces {len(selected)} personnes (Entrée seule = annuler) : ")
        if answer.strip().upper() != "OUI":
            print("Annulé : aucun message n’est parti (à part le test dans tes « Messages enregistrés »).")
            return {"selected": len(selected), "sent": 0, "scheduled": 0, "failed": 0, "skipped": skipped, "stopped": "annulé"}

        sent = scheduled = failed = streak = 0
        stopped = None
        for position, (entity, name) in enumerate(selected, 1):
            try:
                mode, _scheduled_id = await _deliver(client, entity, text, when_online)
            except Exception as exc:
                kind = type(exc).__name__
                if kind in {"FloodWaitError", "PeerFloodError"}:
                    stopped = _send_failure(exc)[0]
                    break
                failed += 1
                known = FOLDER_SEND_FAILURES.get(kind)
                streak = 0 if known else streak + 1
                print(f"{position}/{len(selected)} : {name} : pas envoyé, {known or _send_failure(exc)[0]}")
                if streak >= 3:
                    stopped = "Trois échecs de suite : envoi arrêté par prudence."
                    break
                continue
            streak = 0
            conn = folder_relances_db()
            try:
                conn.execute("INSERT OR REPLACE INTO sends(campaign, peer_id, at, mode) VALUES(?, ?, ?, ?)",
                             (campaign, entity.id, datetime.now(timezone.utc).isoformat(timespec="seconds"), mode))
                conn.commit()
            finally:
                conn.close()
            sent += 1
            scheduled += mode == "programmee"
            note = "programmé, part dès qu’il ouvre Telegram" if mode == "programmee" else "envoyé"
            if position < len(selected):
                wait = random.uniform(low, high)
                print(f"{position}/{len(selected)} : {name} : {note}. Prochain dans {wait:.0f} s.")
                await sleep(wait)
            else:
                print(f"{position}/{len(selected)} : {name} : {note}.")
        print()
        print(f"Terminé : {sent} message(s) parti(s)" + (f", dont {scheduled} programmé(s) pour leur connexion" if scheduled else "")
              + (f", {failed} pas envoyé(s)" if failed else "") + ".")
        if stopped:
            print(f"Arrêt : {stopped} Les autres recevront le message au prochain lancement, personne ne l’aura deux fois.")
        return {"selected": len(selected), "sent": sent, "scheduled": scheduled, "failed": failed, "skipped": skipped,
                "stopped": stopped, "more": not complete, "campaign_total": len(done) + sent,
                "remaining": max(0, len(wanted - done) - sent)}
    finally:
        await client.disconnect()


def agent_is_open() -> bool:
    """L’agent de relances (plateforme sur le port 8765) utilise le même compte Telegram : on ne se connecte pas en même temps."""
    import socket

    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=1):
            return True
    except OSError:
        return False


def seconds_until(hour: int, now: datetime | None = None) -> float:
    """Secondes jusqu’à la prochaine fois qu’il est `hour` h pile, à l’heure de l’ordinateur."""
    local = (now or datetime.now(timezone.utc)).astimezone()
    target = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return (target - local).total_seconds()


async def _wait_until(target: datetime, sleep, clock) -> None:
    """Attend l’heure `target` en regardant l’horloge par petits bouts : si le Mac se met en veille, l’attente ne se
    rallonge pas d’autant (une seule longue attente, elle, reprendrait là où elle en était au réveil)."""
    while True:
        remaining = (target - clock()).total_seconds()
        if remaining <= 0:
            return
        await sleep(min(remaining, 300))


async def folder_relance_daily(folder: str, message: str, campaign: str, per_day: int, told_terms: Iterable[str] = (),
                               when_online: bool = True, start_hour: int = 12, skip_vip: bool = False,
                               whole_folder: bool = False, pause: tuple[float, float] | None = None, sleep=None,
                               now_fn=None, agent_open=None) -> dict:
    """Relance tout le dossier par séries de `per_day` personnes par jour (la règle d’Enrick sur le support : 100 par jour).

    Une série tout de suite, puis une chaque jour à `start_hour` h, jusqu’à ce que tout le dossier ait reçu le message.
    Lancé après le OUI d’Enrick dans le chat ; le test ne part qu’à la première série. Fermer la fenêtre arrête tout ;
    relancer reprend là où on en était, sans doublon."""
    import asyncio

    sleep = sleep or asyncio.sleep
    agent_open = agent_open or agent_is_open
    totals = {"sent": 0, "scheduled": 0, "failed": 0, "stopped": None}
    progress = APP_DIR / f"suivi-{campaign}.txt"

    def note(line: str) -> None:   # chiffres seulement, aucun nom : sert au petit point quotidien
        try:
            with progress.open("a", encoding="utf-8") as handle:
                handle.write(f"{datetime.now().astimezone():%d/%m %H:%M} : {line}\n")
        except OSError:
            pass

    first = True
    while True:
        if ACCOUNT != "perso" and agent_open():
            print("L’agent de relances est ouvert (il utilise le même compte) : je réessaie dans 10 minutes. "
                  "Ferme sa fenêtre pour que la série parte.")
            await sleep(600)
            continue
        current = now_fn() if now_fn else None
        result = await folder_relance(folder, message, campaign, per_day, told_terms, when_online=when_online,
                                      confirm=already_confirmed, pause=pause, sleep=sleep, now=current, send_test=first,
                                      skip_vip=skip_vip, whole_folder=whole_folder, daily=True)
        first = False
        for key in ("sent", "scheduled", "failed"):
            totals[key] += result.get(key, 0)
        if result.get("day_full"):
            note("quota du jour déjà atteint, prochaine série demain")
        else:
            note(f"série du jour : {result.get('sent', 0)} parti(s) dont {result.get('scheduled', 0)} programmé(s), "
                 f"{result.get('failed', 0)} échec(s) ; total campagne {result.get('campaign_total', 0)} ; "
                 f"reste {result.get('remaining', 0)}" + (f" ; ARRÊT : {result['stopped']}" if result.get("stopped") else ""))
        if result.get("stopped"):
            totals["stopped"] = result["stopped"]
            break
        if not result.get("more"):
            break
        print()
        print(f"Série du jour terminée ({totals['sent']} message(s) parti(s) depuis le début). Prochaine série demain à "
              f"{start_hour} h, {per_day} personnes au plus : laisse le Mac allumé et cette fenêtre ouverte.")
        clock = now_fn or (lambda: datetime.now(timezone.utc))
        start = current or clock()
        await _wait_until(start + timedelta(seconds=seconds_until(start_hour, start)), sleep, clock)
    print()
    print(f"Campagne « {campaign} » : {totals['sent']} message(s) parti(s) au total"
          + (f", dont {totals['scheduled']} programmé(s) pour leur connexion" if totals["scheduled"] else "")
          + (f", {totals['failed']} pas envoyé(s)" if totals["failed"] else "") + ".")
    if totals["stopped"]:
        print("Campagne arrêtée avant la fin : relance la même commande plus tard, elle reprend sans doublon.")
    else:
        note("campagne terminée")
    return totals


def list_contacts(status: str | None = None) -> None:
    conn = db_connect()
    try:
        if status:
            rows = conn.execute("SELECT * FROM contacts WHERE status=? ORDER BY last_message_at", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM contacts ORDER BY last_message_at").fetchall()
    finally:
        conn.close()
    if not rows:
        print("Aucun contact dans la file. Lance d’abord `tg-followup scan`.")
        return
    for row in rows:
        when = datetime.fromisoformat(row["last_message_at"]).astimezone().strftime("%Y-%m-%d")
        username = f" @{row['username']}" if row["username"] else ""
        print(f"{row['peer_id']} | {row['display_name']}{username} | dernier message : {when} | {row['status']} | dossier suggéré : {row['suggested_folder']}")


def set_status(peer_id: int, status: str) -> None:
    if status not in STATUS_VALUES:
        raise ValueError(f"Statut inconnu. Valeurs possibles : {', '.join(sorted(STATUS_VALUES))}")
    folder = FOLDER_BY_STATUS.get(status, "manuel")
    conn = db_connect()
    try:
        current = conn.execute("SELECT status FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
        if current and current["status"] in {"actif", "pas_interesse"} and status != current["status"] and status != "pas_interesse":
            raise ValueError("Statut protégé : un contact actif ou fermé ne peut pas être remis dans la file de relance.")
        updated = conn.execute(
            "UPDATE contacts SET status=?, suggested_folder=? WHERE peer_id=?",
            (status, folder, peer_id),
        ).rowcount
        if updated:
            log_event(conn, peer_id, "Statut changé (terminal)", STATUS_LABELS.get(status, status))
        conn.commit()
    finally:
        conn.close()
    if not updated:
        raise ValueError(f"Contact {peer_id} introuvable dans la file.")
    print(f"Statut du contact {peer_id} mis à jour : {status}.")


def mark_followup(peer_id: int) -> None:
    conn = db_connect()
    try:
        current = conn.execute("SELECT status FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
        if current and current["status"] in {"actif", "pas_interesse"}:
            raise ValueError("Relance bloquée : ce contact est actif ou fermé.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        updated = conn.execute(
            "UPDATE contacts SET status='reponse_attendue', suggested_folder='attente', last_followup_at=? WHERE peer_id=?",
            (now, peer_id),
        ).rowcount
        if updated:
            log_event(conn, peer_id, "Relance envoyée à la main (terminal)")
        conn.commit()
    finally:
        conn.close()
    if not updated:
        raise ValueError(f"Contact {peer_id} introuvable dans la file.")
    print(f"Relance manuelle enregistrée pour {peer_id}; aucune action Telegram n’a été effectuée.")


def show_draft(peer_id: int, name: str | None = None) -> None:
    conn = db_connect()
    try:
        row = conn.execute("SELECT * FROM contacts WHERE peer_id=?", (peer_id,)).fetchone()
        verified = meta_value(conn, "vip_membership_state") == "verified"
    finally:
        conn.close()
    if not row:
        raise ValueError(f"Contact {peer_id} introuvable dans la file.")
    info = classify_contact(row, verified)
    if info["exclusion"] and not info["exclusion"].startswith("Déjà relancé"):
        raise ValueError("Brouillon bloqué : " + info["exclusion"] + ".")
    print(build_draft(row, name))
    print("\nBrouillon uniquement : vérifie le contexte avant tout envoi.")


def build_draft(row: sqlite3.Row, name: str | None = None, now: datetime | None = None) -> str:
    """Message proposé selon la catégorie. Tout le monde est envoyé sur WhatsApp (« Clique ici » devient le lien),
    avec Telegram pour ceux qui n’ont pas WhatsApp. Il pousse à rejoindre le VIP (affiliation ou abonnement), pas à tester."""
    now = now or datetime.now(timezone.utc)
    try:
        category = classify_contact(row, True, now)["category"]
    except (KeyError, IndexError, TypeError):
        category = "froid"
    first = name or first_name_from(row["display_name"])
    # Le bonus de 100 % : un exemple chiffré, pour qu’on comprenne qu’il s’ajoute au dépôt.
    bonus_line = ("Et tu peux avoir un bonus de 100\u00a0% en plus de ton dépôt : par exemple, si tu déposes 500\u00a0$, "
                  "le broker t’ajoute 500\u00a0$ de bonus, donc tu trades avec 1\u00a0000\u00a0$.")
    free_line = "Avec un de mes brokers partenaires, le VIP est gratuit, sans abonnement. " + bonus_line
    subscription_line = "Sinon, il y a aussi l’abonnement."
    call_line = "Si besoin, on peut aussi se faire un petit appel pour en parler."
    telegram_line = "Si tu n’as pas WhatsApp, réponds-moi directement ici."
    contact = "👉 Clique ici pour m’écrire sur WhatsApp.\n" + telegram_line
    # Ce qui arrive sur le VIP. Le passage à la nouvelle année suit la date d’envoi : « On arrive bientôt en 2027 » en décembre,
    # « 2027 commence » en janvier, puis plus d’année du tout.
    if now.month == 12:
        coming = f"On arrive bientôt en {now.year + 1}, et il y a de bonnes choses qui arrivent"
    elif now.month == 1:
        coming = f"{now.year} commence, et il y a de bonnes choses qui arrivent"
    else:
        coming = "Il y a de bonnes choses qui arrivent"
    copy = "le copy (relié à mon propre compte)"
    extras = "mais aussi de la formation, de l’accompagnement et plein d’autres choses"
    news = f"{coming} sur le VIP : une toute nouvelle infrastructure, avec les signaux, {copy} et le journal de trading, {extras}."
    if category == "abonne":
        hello = f"Salut {first}, ça fait un moment ! 👋" if first else "Salut, ça fait un moment ! 👋"
        brokers = "tu ouvres ton compte chez un de mes brokers partenaires avec mon lien, tu fais ton dépôt, et le VIP est gratuit. " + bonus_line
        if now <= SUBSCRIPTION_OFFER_END:
            parts = [
                hello,
                "Tu avais pris l’abonnement VIP. " + news,
                "Bonne nouvelle si tu veux revenir : en ce moment, l’abonnement est à -25 %, jusqu’au 30 novembre.",
                "Tu peux aussi rejoindre sans abonnement : " + brokers,
            ]
        else:
            parts = [hello, "Tu avais pris l’abonnement VIP. " + news, "Si tu as envie de revenir, tu peux aussi rejoindre sans abonnement : " + brokers]
        parts += ["👉 Clique ici pour m’écrire sur WhatsApp, je te remets dedans rapidement.\n" + telegram_line, call_line]
    elif category == "chaud":
        parts = [
            f"Salut {first} ! 👋" if first else "Salut ! 👋",
            f"Tu m’avais demandé des infos pour rejoindre le VIP, je reviens vers toi. {coming} : une toute nouvelle infrastructure, "
            f"avec les signaux, {copy} et le journal de trading, {extras}.",
            "Si tu veux toujours le rejoindre, c’est le bon moment. On s’en occupe ensemble : "
            "je t’envoie le lien du broker, je te guide pour le dépôt et j’active ton accès.",
            contact,
            free_line,
            subscription_line,
            call_line,
        ]
    elif category == "tiede":
        parts = [
            f"Salut {first}, désolé pour le retour tardif ! 🙏" if first else "Salut, désolé pour le retour tardif ! 🙏",
            "J’ai bien vu ton message et je ne veux pas te laisser sans réponse. " + news,
            "Si tu veux toujours rejoindre le VIP, écris-moi sur WhatsApp : je t’explique comment entrer et je t’accompagne pour la mise en place.",
            contact,
            free_line,
            subscription_line,
            call_line,
        ]
    else:
        # Les froids : un message court, sans détails sur les brokers ni l’offre. D’abord WhatsApp, puis un appel s’ils le veulent.
        parts = [
            f"Salut {first}, j’espère que tu vas bien !" if first else "Salut, j’espère que tu vas bien !",
            f"On avait échangé il y a quelque temps sur le trading. {coming} sur le VIP : une toute nouvelle infrastructure, "
            f"avec les signaux et mes analyses, {copy} et le journal de trading, {extras}.",
            "Si ça t’intéresse 👉 Clique ici pour m’écrire sur WhatsApp.\n" + telegram_line,
            "Ensuite, si tu veux, on se fait un petit appel pour que je t’explique tout ce que j’ai à disposition et ce que je peux t’apporter.",
            "Et si ce n’est plus d’actualité, dis-le-moi simplement, je ne te relancerai plus.",
        ]
    return "\n\n".join(parts)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent local de relance Telegram InvestPro.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("configure", help="Saisir les identifiants API Telegram dans le terminal local.")
    scan_parser = sub.add_parser("scan", help="Check-up de toutes les conversations privées et contrôle VIP.")
    scan_parser.add_argument("--min-days", type=int, default=0, help="Ignorer les échanges plus récents que N jours (défaut : 0, tout).")
    scan_parser.add_argument("--max-days", type=int, default=0, help="Ignorer les échanges plus vieux que N jours (défaut : 0, aucune limite).")
    list_parser = sub.add_parser("list", help="Afficher la file locale de suivi.")
    list_parser.add_argument("--status", choices=sorted(STATUS_VALUES))
    status_parser = sub.add_parser("status", help="Changer le statut d’un contact dans la file locale.")
    status_parser.add_argument("peer_id", type=int)
    status_parser.add_argument("value", choices=sorted(STATUS_VALUES))
    sent_parser = sub.add_parser("mark-followup", help="Enregistrer une relance envoyée manuellement.")
    sent_parser.add_argument("peer_id", type=int)
    folders_parser = sub.add_parser("folder-sync", help="Prévisualiser ou appliquer le classement aux dossiers Telegram existants.")
    folders_parser.add_argument("--apply", action="store_true", help="Appliquer les ajouts aux dossiers existants.")
    vip_parser = sub.add_parser("vip-folders", help="Ranger les conversations des membres d’InvestPro Trading VIP dans des dossiers « VIP ».")
    vip_parser.add_argument("--apply", action="store_true", help="Créer ou mettre à jour les dossiers (sinon : aperçu seulement).")
    report_parser = sub.add_parser("folders-report", help="Comparer des dossiers Telegram (doublons), en lecture seule.")
    report_parser.add_argument("--dossiers", nargs="+", required=True, help="Dossiers à vérifier (ex. « Relance 1 » « Relance 2 »).")
    report_parser.add_argument("--contre", nargs="+", default=[], help="Dossiers de référence (ex. « VIP 1 » « VIP 2 »).")
    report_parser.add_argument("--campagne", default=None, help="Compter aussi ceux qui ont déjà reçu cette campagne du compte perso.")
    relance_parser = sub.add_parser("relance-dossier", help="Compte perso : relancer les conversations d’un dossier avec un message écrit à l’avance.")
    relance_parser.add_argument("--dossier", nargs="+", required=True, help="Nom exact du ou des dossiers (ex. « Relance 1 » « Relance 2 »).")
    relance_parser.add_argument("--message-fichier", required=True, help="Fichier texte du message, envoyé tel quel.")
    relance_parser.add_argument("--campagne", required=True, help="Nom de la campagne : personne ne la reçoit deux fois.")
    relance_parser.add_argument("--nombre", type=int, default=30, help="Nombre maximum de personnes relancées ce coup-ci.")
    relance_parser.add_argument("--deja-dit", action="append", default=[], help="Sauter qui a déjà reçu de toi un message contenant ce mot.")
    relance_parser.add_argument("--tout-de-suite", action="store_true", help="Envoyer tout de suite au lieu d’attendre que la personne ouvre Telegram.")
    relance_parser.add_argument("--apercu", action="store_true", help="Montrer la liste sans rien envoyer, pas même le test.")
    relance_parser.add_argument("--confirme", action="store_true", help="Enrick a déjà validé message et destinataires : pas de question OUI.")
    relance_parser.add_argument("--tout-le-dossier", action="store_true", help="Tout le dossier reçoit le message : pas de tri (stop, déjà prévenu, support).")
    relance_parser.add_argument("--sauf-vip", action="store_true", help="Laisser de côté ceux qui sont déjà membres du VIP.")
    relance_parser.add_argument("--apercu-test", action="store_true", help="Montrer la liste et envoyer seulement le test dans tes Messages enregistrés.")
    relance_parser.add_argument("--par-jour", type=int, default=0, help="Envoyer tout le dossier, ce nombre de personnes par jour au plus.")
    relance_parser.add_argument("--heure", type=int, default=12, help="Heure de départ de chaque série quotidienne (avec --par-jour).")
    dashboard_parser = sub.add_parser("dashboard", help="Lancer la plateforme locale dans ton navigateur.")
    dashboard_parser.add_argument("--port", type=int, default=8765)
    dashboard_parser.add_argument("--no-browser", action="store_true", help="Ne pas ouvrir le navigateur automatiquement.")
    draft_parser = sub.add_parser("draft", help="Afficher un brouillon sans l’envoyer.")
    draft_parser.add_argument("peer_id", type=int)
    draft_parser.add_argument("--name", help="Prénom à utiliser dans le brouillon.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        if args.command == "configure":
            configure()
        elif args.command == "scan":
            if args.min_days < 0 or args.max_days < 0 or (args.max_days and args.max_days < args.min_days):
                raise ValueError("Choisis min-days >= 0, et max-days = 0 (aucune limite) ou >= min-days.")
            import asyncio
            asyncio.run(scan(args.min_days, args.max_days or None))
        elif args.command == "list":
            list_contacts(args.status)
        elif args.command == "status":
            set_status(args.peer_id, args.value)
        elif args.command == "mark-followup":
            mark_followup(args.peer_id)
        elif args.command == "folder-sync":
            import asyncio
            asyncio.run(sync_folders(args.apply))
        elif args.command == "vip-folders":
            import asyncio
            asyncio.run(vip_folders(args.apply))
        elif args.command == "folders-report":
            import asyncio
            asyncio.run(folders_report(args.dossiers, args.contre, args.campagne))
        elif args.command == "relance-dossier":
            import asyncio
            try:
                text = Path(args.message_fichier).read_text(encoding="utf-8")
            except OSError as exc:
                raise RuntimeError(f"Fichier du message introuvable : {args.message_fichier}") from exc
            if args.par_jour:
                if not args.confirme:
                    raise RuntimeError("L’envoi sur plusieurs jours part sans question : il faut --confirme (validé par Enrick).")
                asyncio.run(folder_relance_daily(args.dossier, text, args.campagne, args.par_jour, tuple(args.deja_dit),
                                                 when_online=not args.tout_de_suite, start_hour=args.heure,
                                                 skip_vip=args.sauf_vip, whole_folder=args.tout_le_dossier))
            else:
                asyncio.run(folder_relance(args.dossier, text, args.campagne, args.nombre, tuple(args.deja_dit),
                                           when_online=not args.tout_de_suite, preview=args.apercu or args.apercu_test,
                                           preview_test=args.apercu_test,
                                           confirm=already_confirmed if args.confirme else None,
                                           whole_folder=args.tout_le_dossier, skip_vip=args.sauf_vip))
        elif args.command == "draft":
            show_draft(args.peer_id, args.name)
        elif args.command == "dashboard":
            from .dashboard import serve
            serve(args.port, open_browser=not args.no_browser)
    except (RuntimeError, ValueError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
