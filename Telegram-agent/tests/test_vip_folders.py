"""Dossiers « VIP » : les conversations privées des membres d’InvestPro Trading VIP rangées dans Telegram."""
import asyncio

import pytest
from telethon.tl.types import DialogFilter, InputPeerUser, TextWithEntities, User

from fake_telegram import Msg, channel
from telegram_followup import cli

VIP_ID = 900


def member(uid, **flags):
    return User(id=uid, first_name=f"Membre {uid}", access_hash=uid * 7, **flags)


def setup_group(client, member_ids, conversation_ids, title="InvestPro Trading VIP ™"):
    client.add(channel(VIP_ID, title, count=len(member_ids), megagroup=False), [])
    client.visible[VIP_ID] = list(member_ids)
    for uid in conversation_ids:
        client.add(member(uid), [Msg(False, "Salut", 1)])


def existing_folder(folder_id, title, peers=()):
    return DialogFilter(id=folder_id, title=TextWithEntities(text=title, entities=[]), pinned_peers=[],
                        include_peers=list(peers), exclude_peers=[])


def titles(client):
    return sorted(cli.folder_title(item) for item in client.filters)


def test_preview_lists_member_conversations_without_touching_folders(env, capsys):
    client = env["client"]
    setup_group(client, [10, 11, 12, 13], [10, 11])
    client.add(member(99), [Msg(False, "Pas membre", 2)])       # pas dans le VIP
    client.add(member(12, bot=True), [Msg(False, "bot", 1)])    # un bot membre : ignoré
    result = asyncio.run(cli.vip_folders(apply=False))
    assert result == {"members": 4, "conversations": 2, "folders": [{"title": "VIP", "count": 2}]}
    assert client.filter_updates == []
    out = capsys.readouterr().out
    assert "4 membre(s) lu(s)" in out and "Aperçu seulement" in out
    assert "sans conversation privée" in out


def test_apply_splits_into_folders_of_100_and_keeps_other_folders(env):
    client = env["client"]
    ids = list(range(1000, 1150))
    setup_group(client, ids, ids)
    client.filters = [existing_folder(2, "actifs", [InputPeerUser(user_id=5, access_hash=5)])]
    result = asyncio.run(cli.vip_folders(apply=True))
    assert result["folders"] == [{"title": "VIP 1", "count": 100}, {"title": "VIP 2", "count": 50}]
    assert titles(client) == ["VIP 1", "VIP 2", "actifs"]
    created = {cli.folder_title(item): item for item in client.filters}
    assert {created["VIP 1"].id, created["VIP 2"].id} == {3, 4}
    assert created["actifs"].include_peers == [InputPeerUser(user_id=5, access_hash=5)]
    assert all(isinstance(peer, InputPeerUser) for peer in created["VIP 1"].include_peers)
    # Les conversations les plus récentes d’abord : l’ordre de Telegram.
    assert created["VIP 1"].include_peers[0].user_id == 1000


def test_premium_allows_200_per_folder(env):
    client = env["client"]
    client.me = User(id=1, first_name="Support", is_self=True, access_hash=1, premium=True)
    ids = list(range(2000, 2150))
    setup_group(client, ids, ids)
    result = asyncio.run(cli.vip_folders(apply=True))
    assert result["folders"] == [{"title": "VIP", "count": 150}]


def test_rerun_updates_own_folders_and_removes_extra_ones(env):
    client = env["client"]
    setup_group(client, [10, 11, 12], [10, 11, 12])
    client.filters = [existing_folder(7, "VIP 1"), existing_folder(8, "VIP 2"), existing_folder(9, "TEJ.GRPVIP")]
    asyncio.run(cli.vip_folders(apply=True))
    assert titles(client) == ["TEJ.GRPVIP", "VIP"]
    # « VIP » reprend le numéro de « VIP 1 » (même place dans Telegram, pas de dossier en trop) ; « VIP 2 » part.
    assert {cli.folder_title(item): item.id for item in client.filters}["VIP"] == 7
    deleted = [folder_id for folder_id, folder in client.filter_updates if folder is None]
    assert deleted == [8]


def test_rerun_with_same_layout_reuses_folder_ids(env):
    client = env["client"]
    setup_group(client, [10, 11], [10, 11])
    client.filters = [existing_folder(5, "VIP", [InputPeerUser(user_id=10, access_hash=70)])]
    asyncio.run(cli.vip_folders(apply=True))
    assert [(folder_id, cli.folder_title(folder)) for folder_id, folder in client.filter_updates] == [(5, "VIP")]
    assert len(client.filters[0].include_peers) == 2


def test_members_of_vip_channel_and_group_are_merged(env, capsys):
    client = env["client"]
    setup_group(client, [10, 11], [10, 11, 12])
    client.add(channel(901, "InvestPro Trading VIP", count=2), [])
    client.visible[901] = [11, 12]
    client.add(channel(902, "CHAT VIP - INVESTPRO TRADING", count=1), [])   # chat VIP : pas une référence
    client.visible[902] = [13]
    result = asyncio.run(cli.vip_folders(apply=False))
    assert result["members"] == 3 and result["conversations"] == 3
    assert "Membres VIP au total (sans doublon) : 3." in capsys.readouterr().out


def test_channel_showing_only_part_of_members_is_checked_one_by_one(env, capsys):
    client = env["client"]
    # Le canal annonce 5 abonnés mais n’en liste que 2 (Telegram : 200 au plus pour un canal).
    client.add(channel(VIP_ID, "InvestPro Trading VIP ™", count=5, megagroup=False), [])
    client.visible[VIP_ID] = [10, 11]
    for uid in (10, 20, 11, 21, 22):
        client.add(member(uid), [Msg(False, "Salut", 1)])
    client.participant[VIP_ID] = lambda pid: pid in {20, 22}
    result = asyncio.run(cli.vip_folders(apply=True))
    assert result == {"members": 4, "conversations": 4, "folders": [{"title": "VIP", "count": 4}]}
    assert [peer.user_id for peer in client.filters[0].include_peers] == [10, 20, 11, 22]
    assert client.participant_calls == 3          # 20, 21, 22 : les membres déjà listés ne sont pas revérifiés
    assert "2 membre(s) trouvé(s) en plus" in capsys.readouterr().out


def test_people_removed_from_or_who_left_the_channel_are_not_members(env, capsys):
    from datetime import datetime, timezone
    from telethon.tl.types import ChannelParticipant, ChannelParticipantBanned, ChannelParticipantLeft, ChatBannedRights, PeerUser
    client = env["client"]
    client.add(channel(VIP_ID, "InvestPro Trading VIP ™", count=9, megagroup=False), [])
    client.visible[VIP_ID] = [10]
    for uid in (10, 20, 21, 22, 23):
        client.add(member(uid), [Msg(False, "Salut", 1)])
    now = datetime.now(timezone.utc)
    rights = ChatBannedRights(until_date=None, view_messages=True)
    answers = {
        20: ChannelParticipant(user_id=20, date=now),
        21: ChannelParticipantBanned(peer=PeerUser(21), kicked_by=1, date=now, banned_rights=rights, left=True),   # retiré
        22: ChannelParticipantLeft(peer=PeerUser(22)),                                                             # parti
        23: ChannelParticipantBanned(peer=PeerUser(23), kicked_by=1, date=now, banned_rights=rights),              # restreint, toujours là
    }
    client.participant[VIP_ID] = lambda pid: answers.get(pid, False)
    asyncio.run(cli.vip_folders(apply=True))
    assert [peer.user_id for peer in client.filters[0].include_peers] == [10, 20, 23]
    assert "2 ancien(s) membre(s) retiré(s) du canal ou parti(s)" in capsys.readouterr().out


def test_still_in_channel():
    from datetime import datetime, timezone
    from telethon.tl.types import ChannelParticipantBanned, ChannelParticipantLeft, ChatBannedRights, PeerUser
    rights = ChatBannedRights(until_date=None, view_messages=True)
    now = datetime.now(timezone.utc)

    def answer(participant):
        return type("R", (), {"participant": participant})()

    assert cli.still_in_channel(object())
    assert not cli.still_in_channel(answer(ChannelParticipantLeft(peer=PeerUser(1))))
    assert not cli.still_in_channel(answer(ChannelParticipantBanned(peer=PeerUser(1), kicked_by=2, date=now, banned_rights=rights, left=True)))
    assert cli.still_in_channel(answer(ChannelParticipantBanned(peer=PeerUser(1), kicked_by=2, date=now, banned_rights=rights)))


def test_long_telegram_pause_falls_back_to_last_analysis(env, monkeypatch, capsys):
    from telethon import errors
    client = env["client"]
    client.add(channel(VIP_ID, "InvestPro Trading VIP ™", count=5, megagroup=False), [])
    client.visible[VIP_ID] = [10]
    for uid in (10, 20, 21):
        client.add(member(uid), [Msg(False, "Salut", 1)])

    def flood(pid):
        raise errors.FloodWaitError(request=None, capture=600)

    client.participant[VIP_ID] = flood
    monkeypatch.setattr(cli, "known_vip_members", lambda: {21})
    result = asyncio.run(cli.vip_folders(apply=True))
    assert [peer.user_id for peer in client.filters[0].include_peers] == [10, 21]
    assert result["conversations"] == 2
    assert client.participant_calls == 1          # arrêt dès la longue pause
    assert "la dernière analyse de l’agent a servi" in capsys.readouterr().out


def test_missing_vip_group_is_an_error(env):
    client = env["client"]
    client.add(member(10), [Msg(False, "Salut", 1)])
    with pytest.raises(RuntimeError, match="introuvable"):
        asyncio.run(cli.vip_folders(apply=True))
    assert client.filter_updates == []


def test_unreadable_member_list_is_an_error(env):
    from telethon import errors
    client = env["client"]
    setup_group(client, [10], [10])
    client.list_error[VIP_ID] = errors.ChatAdminRequiredError(request=None)
    with pytest.raises(RuntimeError, match="droits administrateur requis"):
        asyncio.run(cli.vip_folders(apply=True))
    assert client.filter_updates == []


def test_own_folder_names():
    assert cli.is_own_vip_folder("VIP", "VIP") and cli.is_own_vip_folder("VIP 2", "VIP")
    assert not cli.is_own_vip_folder("VIP perso", "VIP") and not cli.is_own_vip_folder("TEJ.GRPVIP", "VIP")
    assert cli.is_own_vip_folder("VIP perso 2", "VIP perso") and not cli.is_own_vip_folder("VIP 2", "VIP perso")
    assert cli.vip_folder_titles(2, "VIP perso") == ["VIP perso 1", "VIP perso 2"]


@pytest.fixture
def perso(monkeypatch):
    monkeypatch.setattr(cli, "ACCOUNT", "perso")
    monkeypatch.setattr(cli, "ACCOUNT_LABEL", "compte perso")
    monkeypatch.setattr(cli, "VIP_FOLDER_PREFIX", "VIP perso")


def test_personal_account_leaves_people_already_followed_by_support_out(env, perso, monkeypatch, capsys):
    monkeypatch.setattr(cli, "support_contacts", lambda: {10})
    client = env["client"]
    setup_group(client, [10, 11, 12], [10, 11, 12])
    client.filters = [existing_folder(4, "VIP", [InputPeerUser(user_id=99, access_hash=1)])]   # un dossier « VIP » à lui
    result = asyncio.run(cli.vip_folders(apply=True))
    assert result["folders"] == [{"title": "VIP perso", "count": 2}]
    assert titles(client) == ["VIP", "VIP perso"]
    assert [folder_id for folder_id, _ in client.filter_updates] == [2]      # son dossier « VIP » n’est pas touché
    folder = {cli.folder_title(item): item for item in client.filters}["VIP perso"]
    assert sorted(peer.user_id for peer in folder.include_peers) == [11, 12]  # 10 a déjà une conversation avec le support
    out = capsys.readouterr().out
    assert "sur le compte perso : 3" in out
    assert "laissés au support (pas de doublon) : 1" in out and "(seulement sur le compte perso) : 2" in out


def test_personal_rerun_merges_old_folders_into_one(env, perso, monkeypatch):
    monkeypatch.setattr(cli, "support_contacts", lambda: {10})
    client = env["client"]
    setup_group(client, [10, 11, 12], [10, 11, 12])
    client.filters = [existing_folder(5, "VIP perso 1"), existing_folder(6, "VIP perso 2"), existing_folder(7, "VIP")]
    asyncio.run(cli.vip_folders(apply=True))
    assert {cli.folder_title(item): item.id for item in client.filters} == {"VIP perso": 5, "VIP": 7}
    assert [folder_id for folder_id, folder in client.filter_updates if folder is None] == [6]


def test_personal_folder_removed_when_everyone_is_followed_by_support(env, perso, monkeypatch):
    monkeypatch.setattr(cli, "support_contacts", lambda: {10, 11})
    client = env["client"]
    setup_group(client, [10, 11], [10, 11])
    client.filters = [existing_folder(5, "VIP perso"), existing_folder(7, "VIP")]
    result = asyncio.run(cli.vip_folders(apply=True))
    assert result["folders"] == [] and titles(client) == ["VIP"]


def test_personal_account_refuses_without_support_list(env, perso, monkeypatch):
    monkeypatch.setattr(cli, "support_contacts", lambda: set())
    client = env["client"]
    setup_group(client, [10, 11], [10, 11])
    client.filters = [existing_folder(5, "VIP perso")]
    with pytest.raises(RuntimeError, match="compte support illisible"):
        asyncio.run(cli.vip_folders(apply=True))
    assert client.filter_updates == []
