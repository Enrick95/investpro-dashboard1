"""Relance du dossier « VIP perso » depuis le compte perso, avec le message écrit par Enrick."""
import asyncio

import pytest
from telethon import errors
from telethon.tl.types import DialogFilter, InputPeerUser, TextWithEntities, User

from fake_telegram import Msg
from telegram_followup import cli

MESSAGE = "Salut, j’espère que tu vas bien !💙\n\nPour 2027, tout se passe sur BLUE EDGE.🤝"


def member(uid, **flags):
    return User(id=uid, first_name=f"Membre {uid}", access_hash=uid * 7, **flags)


def folder(folder_id, title, ids):
    return DialogFilter(id=folder_id, title=TextWithEntities(text=title, entities=[]), pinned_peers=[],
                        include_peers=[InputPeerUser(user_id=uid, access_hash=uid * 7) for uid in ids], exclude_peers=[])


@pytest.fixture
def perso(env, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "ACCOUNT", "perso")
    monkeypatch.setattr(cli, "ACCOUNT_LABEL", "compte perso")
    monkeypatch.setattr(cli, "VIP_FOLDER_PREFIX", "VIP perso")
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "relances.sqlite3")
    monkeypatch.setattr(cli, "support_contacts", lambda: {500})
    return env["client"]


def run(answer="OUI", limit=80, told=("blue edge",), when_online=True):
    async def confirm(_prompt):
        return answer

    async def no_wait(_seconds):
        return None

    return asyncio.run(cli.folder_relance("VIP perso", MESSAGE, "blue-edge-2027", limit, told, when_online=when_online,
                                          confirm=confirm, sleep=no_wait))


def recipients(client):
    return [getattr(entity, "id", entity) for entity, _text in client.sent]


def test_test_first_then_everyone_in_the_folder_after_oui(perso, capsys):
    client = perso
    for uid in (11, 12, 13):
        client.add(member(uid), [Msg(False, "Merci pour le trade", 2)])
    client.add(member(99), [Msg(False, "Pas dans le dossier", 1)])
    client.filters = [folder(4, "VIP perso", [11, 12, 13]), folder(5, "VIP", [99])]
    result = run()
    assert recipients(client) == ["me", 11, 12, 13]                     # le test d’abord, puis le dossier, dans l’ordre
    assert all(text == MESSAGE for _entity, text in client.sent)       # le texte d’Enrick, tel quel
    assert [options.get("schedule") for options in client.sent_options[1:]] == [cli.WHEN_ONLINE] * 3
    assert result["sent"] == 3 and result["scheduled"] == 3
    out = capsys.readouterr().out
    assert "Messages enregistrés" in out and "À relancer (3)" in out and "Terminé : 3 message(s) parti(s)" in out


def test_nothing_leaves_without_oui(perso, capsys):
    client = perso
    client.add(member(11), [Msg(False, "Salut", 2)])
    client.filters = [folder(4, "VIP perso", [11])]
    result = run(answer="")
    assert recipients(client) == ["me"]
    assert result["sent"] == 0
    assert "Annulé : aucun message n’est parti" in capsys.readouterr().out
    assert run(answer="oui")["sent"] == 1                                # rien n’a été noté : il peut relancer ensuite


def test_people_left_out(perso, capsys):
    client = perso
    client.add(member(500), [Msg(False, "Je parle aussi au support", 1)])        # en conversation avec le support
    client.add(member(21), [Msg(False, "stop", 1)])                               # a dit stop
    client.add(member(22), [Msg(True, "Le VIP passe sur Blue Edge, je t’explique", 1)])   # déjà prévenu
    client.add(member(23, deleted=True), [Msg(False, "…", 3)])                   # compte supprimé
    client.add(member(24), [Msg(True, "Bon trade à toi", 5)])
    client.filters = [folder(4, "VIP perso", [500, 21, 22, 23, 24])]
    result = run()
    assert recipients(client) == ["me", 24]
    assert sum(result["skipped"].values()) == 4
    out = capsys.readouterr().out
    assert "pas de doublon" in out and "ne les relance plus" in out and "« blue edge »" in out


def test_nobody_gets_the_campaign_twice_and_the_limit_is_respected(perso, capsys):
    client = perso
    for uid in (11, 12, 13):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(4, "VIP perso", [11, 12, 13])]
    assert run(limit=2)["sent"] == 2
    assert "attendront la prochaine fois" in capsys.readouterr().out
    client.sent.clear()
    client.sent_options.clear()
    assert run(limit=2)["sent"] == 1
    assert recipients(client) == ["me", 13]
    client.sent.clear()
    assert run()["selected"] == 0 and client.sent == []


def test_hidden_last_seen_goes_out_right_away(perso):
    client = perso
    client.add(member(11), [Msg(False, "Salut", 2)])
    client.private_status.add(11)
    client.filters = [folder(4, "VIP perso", [11])]
    result = run()
    assert result["sent"] == 1 and result["scheduled"] == 0
    assert client.sent_options[-1].get("schedule") is None


def test_telegram_slowing_down_stops_everything(perso, capsys):
    client = perso
    for uid in (11, 12):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(4, "VIP perso", [11, 12])]
    original = client.send_message

    async def send(entity, text, **options):
        if entity != "me":
            raise errors.PeerFloodError(request=None)
        return await original(entity, text, **options)

    client.send_message = send
    result = run()
    assert result["sent"] == 0 and result["stopped"]
    assert "Arrêt" in capsys.readouterr().out
    client.send_message = original
    assert run()["sent"] == 2                                            # rien de noté : tout repart au prochain lancement


def test_blocked_contact_is_skipped_and_the_rest_continues(perso, capsys):
    client = perso
    for uid in (11, 12):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(4, "VIP perso", [11, 12])]
    original = client.send_message

    async def send(entity, text, **options):
        if getattr(entity, "id", None) == 11:
            raise errors.UserIsBlockedError(request=None)
        return await original(entity, text, **options)

    client.send_message = send
    result = run()
    assert result["sent"] == 1 and result["failed"] == 1
    assert "il t’a bloqué" in capsys.readouterr().out


def test_only_from_the_personal_account(env, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "relances.sqlite3")
    with pytest.raises(RuntimeError, match="compte perso"):
        run()
    assert env["client"].sent == []


def test_stops_when_the_support_list_is_unreadable(perso, monkeypatch):
    monkeypatch.setattr(cli, "support_contacts", lambda: set())
    perso.add(member(11), [Msg(False, "Salut", 2)])
    perso.filters = [folder(4, "VIP perso", [11])]
    with pytest.raises(RuntimeError, match="support illisible"):
        run()
    assert perso.sent == []


def test_missing_folder(perso):
    perso.add(member(11), [Msg(False, "Salut", 2)])
    with pytest.raises(RuntimeError, match="introuvable ou vide"):
        run()
    assert perso.sent == []


def test_preview_sends_nothing_not_even_the_test(perso, capsys):
    perso.add(member(11), [Msg(False, "Salut", 2)])
    perso.filters = [folder(4, "VIP perso", [11])]

    async def never(_prompt):
        raise AssertionError("pas de question en aperçu")

    result = asyncio.run(cli.folder_relance("VIP perso", MESSAGE, "blue-edge-2027", 80, ("blue edge",), confirm=never, preview=True))
    assert result["selected"] == 1 and perso.sent == []
    assert "Aperçu seulement" in capsys.readouterr().out


def test_already_confirmed_in_chat(perso, capsys):
    perso.add(member(11), [Msg(False, "Salut", 2)])
    perso.filters = [folder(4, "VIP perso", [11])]

    async def no_wait(_seconds):
        return None

    result = asyncio.run(cli.folder_relance("VIP perso", MESSAGE, "blue-edge-2027", 80, ("blue edge",),
                                            confirm=cli.already_confirmed, sleep=no_wait))
    assert result["sent"] == 1 and recipients(perso) == ["me", 11]
    assert "OUI (validé par Enrick avant le lancement)" in capsys.readouterr().out


def test_cli_flags():
    args = cli.build_parser().parse_args(["relance-dossier", "--dossier", "VIP perso", "--message-fichier", "m.txt",
                                          "--campagne", "c", "--apercu", "--confirme"])
    assert args.apercu and args.confirme and not args.tout_de_suite


def test_whole_folder_sends_to_everyone_in_it(perso, monkeypatch, capsys):
    monkeypatch.setattr(cli, "support_contacts", lambda: set())          # pas besoin de la liste du support
    perso.add(member(21), [Msg(False, "stop", 1)])
    perso.add(member(22), [Msg(True, "Le VIP passe sur Blue Edge", 1)])
    perso.add(member(23, deleted=True), [Msg(False, "…", 3)])
    perso.add(member(24), [Msg(True, "Bon trade", 5)])
    perso.filters = [folder(4, "VIP perso", [21, 22, 23, 24])]

    async def no_wait(_seconds):
        return None

    result = asyncio.run(cli.folder_relance("VIP perso", MESSAGE, "blue-edge-2027", 80, ("blue edge",),
                                            confirm=cli.already_confirmed, sleep=no_wait, whole_folder=True))
    assert recipients(perso) == ["me", 21, 22, 24]                       # seul le compte supprimé est sauté
    assert result["sent"] == 3
    assert "Tout le dossier" in capsys.readouterr().out
    perso.sent.clear()
    assert asyncio.run(cli.folder_relance("VIP perso", MESSAGE, "blue-edge-2027", 80, (), confirm=cli.already_confirmed,
                                          sleep=no_wait, whole_folder=True))["selected"] == 0   # jamais deux fois
