"""Faux client Telegram pour tester l’agent sans réseau, avec les vrais types Telethon 1.45."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from telethon import errors
from telethon.tl.functions.channels import GetParticipantRequest
from telethon.tl.functions.messages import DeleteScheduledMessagesRequest, GetDialogFiltersRequest, UpdateDialogFilterRequest
from telethon.tl.types import Channel, Chat, ChatPhotoEmpty, DialogFilterDefault, User
from telethon.tl.types.messages import DialogFilters

NOW = datetime.now(timezone.utc)


def user(uid, first, last=None, username=None, **flags):
    return User(id=uid, first_name=first, last_name=last, username=username, **flags)


def channel(cid, title, count=None, megagroup=True):
    return Channel(id=cid, title=title, photo=ChatPhotoEmpty(), date=NOW, participants_count=count, megagroup=megagroup)


def chat(cid, title, count):
    return Chat(id=cid, title=title, photo=ChatPhotoEmpty(), participants_count=count, date=NOW, version=1)


class Msg:
    def __init__(self, out, text, days_ago, media=None):
        self.out = out
        self.message = text
        self.date = NOW - timedelta(days=days_ago)
        self.media = media


class Dialog:
    def __init__(self, entity, message):
        self.entity = entity
        self.message = message


class FakeClient:
    def __init__(self):
        self.authorized = True
        self.dialogs = []          # [(entity, [Msg newest first])]
        self.visible = {}          # group id -> ids listed by iter_participants
        self.list_error = {}       # group id -> exception raised by iter_participants
        self.participant = {}      # group id -> callable(peer_id) -> True/False or raises
        self.cached = set()        # peer ids resolvable without username
        self.usernames = {}        # username -> peer id
        self.accounts = {}         # username -> User retrouvé par get_entity sans conversation
        self.send_error = None
        self.sent = []
        self.sent_options = []     # options de chaque envoi (aperçu de lien, programmation)
        self.private_status = set()  # ids qui cachent leur « vu pour la dernière fois »
        self.scheduled = {}        # peer id -> identifiants des relances programmées en attente
        self.deleted_scheduled = []
        self._next_scheduled_id = 500
        self.participant_calls = 0
        self.calls_by_channel = {}
        self.connected = False
        self.flood_sleep_threshold = 60
        self.me = User(id=1, first_name="Support", is_self=True, access_hash=1)
        self.filters = []          # dossiers Telegram du compte (DialogFilter)
        self.filter_updates = []   # (id, filtre ou None) dans l’ordre des appels

    def add(self, entity, messages):
        self.dialogs.append((entity, messages))
        if isinstance(entity, User):
            self.cached.add(entity.id)
            if entity.username:
                self.usernames[entity.username] = entity.id

    async def connect(self):
        self.connected = True

    async def start(self):
        self.connected = True

    async def is_user_authorized(self):
        return self.authorized

    async def disconnect(self):
        self.connected = False

    async def iter_dialogs(self):
        for entity, messages in self.dialogs:
            yield Dialog(entity, messages[0] if messages else None)

    async def iter_messages(self, entity, limit=8, scheduled=False):
        if scheduled:
            for message_id in list(self.scheduled.get(_peer(entity), [])):
                yield type("Scheduled", (), {"id": message_id})()
            return
        for candidate, messages in self.dialogs:
            if candidate.id == entity.id:
                for message in messages[:limit]:
                    yield message

    async def iter_participants(self, entity):
        if entity.id in self.list_error:
            raise self.list_error[entity.id]
        for pid in self.visible.get(entity.id, []):
            yield user(pid, "x")

    async def get_me(self):
        return self.me

    async def __call__(self, request):
        if isinstance(request, GetDialogFiltersRequest):
            return DialogFilters(filters=[DialogFilterDefault()] + list(self.filters))
        if isinstance(request, UpdateDialogFilterRequest):
            self.filter_updates.append((request.id, request.filter))
            self.filters = [item for item in self.filters if item.id != request.id]
            if request.filter is not None:
                self.filters.append(request.filter)
            return True
        if isinstance(request, DeleteScheduledMessagesRequest):
            peer = _peer(request.peer)
            self.deleted_scheduled.append((peer, list(request.id)))
            self.scheduled[peer] = [i for i in self.scheduled.get(peer, []) if i not in request.id]
            return object()
        if isinstance(request, GetParticipantRequest):
            self.participant_calls += 1
            self.calls_by_channel[request.channel.id] = self.calls_by_channel.get(request.channel.id, 0) + 1
            pid = request.participant.id if hasattr(request.participant, "id") else request.participant
            rule = self.participant.get(request.channel.id)
            outcome = rule(pid) if rule is not None else False
            if not outcome:
                raise errors.UserNotParticipantError(request=None)
            if outcome is True:
                return object()
            # Une règle peut rendre le type exact (ex. ChannelParticipantBanned pour quelqu’un retiré du canal).
            return type("ParticipantResponse", (), {"participant": outcome})()
        raise AssertionError(f"Requête inattendue : {type(request).__name__}")

    def add_account(self, entity):
        """Un compte qu’on retrouve par son @pseudo sans conversation avec le support (ex. un compte de test d’Enrick)."""
        self.accounts[entity.username] = entity

    async def get_entity(self, peer):
        if isinstance(peer, str):
            if peer in self.accounts:
                return self.accounts[peer]
            for entity, _ in self.dialogs:
                if getattr(entity, "username", None) == peer:
                    return entity
            raise ValueError(f'No user has "{peer}" as username')
        raise AssertionError("get_entity n’est appelé qu’avec un @pseudo")

    async def get_input_entity(self, peer):
        if isinstance(peer, str):
            if peer in self.usernames:
                return ("input", self.usernames[peer])
            raise ValueError("unknown username")
        if peer in self.cached:
            return ("input", peer)
        raise ValueError("Could not find the input entity")

    async def send_message(self, entity, text, **options):
        if self.send_error is not None:
            raise self.send_error
        peer = _peer(entity)
        if options.get("schedule") is not None and peer in self.private_status:
            raise errors.ScheduleStatusPrivateError(request=None)
        self.sent.append((entity, text))
        self.sent_options.append(options)
        if options.get("schedule") is not None:
            self._next_scheduled_id += 1
            self.scheduled.setdefault(peer, []).append(self._next_scheduled_id)
            return type("Sent", (), {"id": self._next_scheduled_id})()
        return type("Sent", (), {"id": None})()


def _peer(entity):
    """Identifiant d’une conversation, qu’elle vienne de get_input_entity (tuple) ou d’un vrai type Telethon."""
    if isinstance(entity, tuple):
        return entity[1]
    return getattr(entity, "id", getattr(entity, "user_id", entity))
