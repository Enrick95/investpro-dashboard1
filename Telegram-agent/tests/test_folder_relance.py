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


def test_support_account_does_not_skip_its_own_contacts(env, monkeypatch, tmp_path):
    # Sur le compte support, tout le monde est « en conversation avec le support » : ce tri-là ne s’applique qu’au perso.
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "relances.sqlite3")
    monkeypatch.setattr(cli, "support_contacts", lambda: {11})
    env["client"].add(member(11), [Msg(False, "Salut", 2)])
    env["client"].filters = [folder(2, "Relance 1", [11])]
    result = asyncio.run(cli.folder_relance("Relance", MESSAGE, "c", 80, (), confirm=cli.already_confirmed))
    assert result["sent"] == 1 and recipients(env["client"]) == ["me", 11]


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


def test_folders_report_counts_overlaps_without_changing_anything(env, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "relances.sqlite3")
    conn = cli.folder_relances_db()
    conn.execute("INSERT INTO sends(campaign, peer_id, at, mode) VALUES('blue-edge-2027', 31, '2026-12-28T20:00:00+00:00', 'envoyee')")
    conn.commit()
    conn.close()
    client = env["client"]
    client.filters = [folder(2, "Relance 1", [10, 11, 12]), folder(3, "Relance 2", [12, 13, 31]),
                      folder(4, "VIP 1", [11, 40]), folder(5, "VIP 2", [13])]
    report = asyncio.run(cli.folders_report(["Relance 1", "Relance 2"], ["VIP 1", "VIP 2"], "blue-edge-2027"))
    assert report["total"] == 5 and report["doubles"] == 1                  # 12 est dans les deux dossiers Relance
    assert report["in_reference"] == 2 and report["got_campaign"] == 1     # 11 et 13 sont VIP ; 31 a reçu le message perso
    assert report["clean"] == 2                                            # 10 et 12
    assert client.filter_updates == [] and client.sent == []
    out = capsys.readouterr().out
    assert "lecture seule" in out and "Sans aucun doublon : 2" in out


def test_folders_report_flags_automatic_categories_and_missing_folders(env, capsys):
    client = env["client"]
    auto = folder(2, "Relance 3", [10])
    auto.non_contacts = True
    client.filters = [auto, folder(4, "VIP 1", [10])]
    asyncio.run(cli.folders_report(["Relance 3", "Relance 9"], ["VIP 1"]))
    out = capsys.readouterr().out
    assert "« Relance 9 »" in out and "introuvable" in out and "non-contacts" in out


VIP_CHANNEL = 900


def support_setup(client, monkeypatch, tmp_path, vip_members=(), visible=()):
    from fake_telegram import channel
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "relances_support.sqlite3")
    client.add(channel(VIP_CHANNEL, "InvestPro Trading VIP ™", count=500, megagroup=False), [])
    client.visible[VIP_CHANNEL] = list(visible)
    members = set(vip_members) | set(visible)
    client.participant[VIP_CHANNEL] = lambda pid: pid in members


def test_support_relance_of_the_relance_folders_skips_vip_members_and_stops(env, monkeypatch, tmp_path, capsys):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path, vip_members=[12], visible=[13])
    for uid in (10, 11, 12, 13, 14):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.add(member(15), [Msg(False, "stop", 1)])
    client.filters = [folder(2, "Relance 1", [10, 11, 12]), folder(3, "Relance 2", [13, 14, 15]), folder(4, "VIP 1", [12])]

    async def no_wait(_seconds):
        return None

    result = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 100, ("blue edge",),
                                            confirm=cli.already_confirmed, sleep=no_wait, skip_vip=True))
    assert sorted(recipients(client)[1:]) == [10, 11, 14]                  # 12 et 13 sont VIP, 15 a dit stop
    assert result["skipped"] == {"sont déjà membres du VIP": 2, "ont demandé qu’on ne les relance plus": 1}
    assert result["more"] is False


def test_vip_check_failure_leaves_the_person_out(env, monkeypatch, tmp_path):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)

    def broken(pid):
        raise RuntimeError("panne")

    client.participant[VIP_CHANNEL] = broken
    client.add(member(10), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10])]
    result = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 100, (), confirm=cli.already_confirmed,
                                            skip_vip=True))
    assert result["selected"] == 0 and client.sent == []


def test_preview_with_test_only_sends_the_test(env, monkeypatch, tmp_path, capsys):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    client.add(member(10), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10])]
    result = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 100, (), preview=True, preview_test=True,
                                            skip_vip=True))
    assert recipients(client) == ["me"] and result["selected"] == 1
    assert "seul le test est parti" in capsys.readouterr().out


def test_daily_campaign_sends_per_day_until_everyone_got_it(env, monkeypatch, tmp_path, capsys):
    from datetime import datetime, timedelta, timezone
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    for uid in (10, 11, 12, 13, 14):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10, 11, 12]), folder(3, "Relance 2", [13, 14])]
    days = iter(range(10))
    waits = []

    def now_fn():
        return datetime.now(timezone.utc) + timedelta(days=next(days))

    async def fake_sleep(seconds):
        waits.append(seconds)

    totals = asyncio.run(cli.folder_relance_daily("Relance", MESSAGE, "prospects-2027", 2, (), skip_vip=True,
                                                  sleep=fake_sleep, now_fn=now_fn, pause=(0, 0)))
    assert totals["sent"] == 5 and totals["stopped"] is None
    assert recipients(client).count("me") == 1                              # le test seulement le premier jour
    assert sorted(recipients(client)[1:]) == [10, 11, 12, 13, 14]           # chacun une fois
    out = capsys.readouterr().out
    assert out.count("Prochaine série demain à 12 h") == 2 and "5 message(s) parti(s) au total" in out


def test_daily_campaign_respects_the_day_already_used(env, monkeypatch, tmp_path):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    for uid in (10, 11, 12):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10, 11, 12])]

    async def no_wait(_seconds):
        return None

    first = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 2, (), confirm=cli.already_confirmed,
                                           sleep=no_wait, daily=True, send_test=False))
    again = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 2, (), confirm=cli.already_confirmed,
                                           sleep=no_wait, daily=True, send_test=False))
    assert first["sent"] == 2 and again.get("day_full") and again["sent"] == 0   # jamais plus de 2 le même jour


def test_seconds_until_next_start_hour():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 31, 13, 30, tzinfo=timezone.utc)
    assert 0 < cli.seconds_until(12, now) <= 24 * 3600


def test_daily_flags_need_confirmation():
    args = cli.build_parser().parse_args(["relance-dossier", "--dossier", "Relance", "--message-fichier", "m.txt",
                                          "--campagne", "c", "--par-jour", "100", "--sauf-vip", "--apercu-test"])
    assert args.par_jour == 100 and args.sauf_vip and args.apercu_test and args.heure == 12


def test_daily_campaign_waits_while_the_agent_is_open(env, monkeypatch, tmp_path, capsys):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    client.add(member(10), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10])]
    states = iter([True, False])
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)

    totals = asyncio.run(cli.folder_relance_daily("Relance", MESSAGE, "prospects-2027", 100, (), sleep=fake_sleep,
                                                  agent_open=lambda: next(states), pause=(0, 0)))
    assert totals["sent"] == 1 and waits[0] == 600
    assert "L’agent de relances est ouvert" in capsys.readouterr().out


def test_preview_reviews_the_whole_folder_beyond_the_daily_limit(env, monkeypatch, tmp_path):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    ids = list(range(100, 230))
    for uid in ids:
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", ids)]
    result = asyncio.run(cli.folder_relance("Relance", MESSAGE, "prospects-2027", 1000, (), preview=True))
    assert result["selected"] == 130 and client.sent == []


def test_only_the_named_folders_never_a_plain_prefix_folder(env, monkeypatch, tmp_path):
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    for uid in (10, 11, 12, 99):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    # Un dossier « Relance » (sans numéro) existe aussi : il ne doit pas être relancé.
    client.filters = [folder(2, "Relance 1", [10, 11]), folder(3, "Relance 2", [12]), folder(4, "Relance", [99])]
    result = asyncio.run(cli.folder_relance(["Relance 1", "Relance 2"], MESSAGE, "prospects-2027", 100, (),
                                            confirm=cli.already_confirmed, whole_folder=True, pause=(0, 0)))
    assert sorted(recipients(client)[1:]) == [10, 11, 12] and result["sent"] == 3


def test_folders_report_counts_campaign_sends_outside_the_folders(env, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "FOLDER_RELANCES_PATH", tmp_path / "r.sqlite3")
    conn = cli.folder_relances_db()
    conn.execute("INSERT INTO sends VALUES('c', 10, '2026-12-31T11:52:31+00:00', 'programmee')")
    conn.execute("INSERT INTO sends VALUES('c', 99, '2026-12-31T11:53:28+00:00', 'programmee')")
    conn.commit()
    conn.close()
    env["client"].filters = [folder(2, "Relance 1", [10, 11])]
    report = asyncio.run(cli.folders_report(["Relance 1"], [], "c"))
    assert report["got_campaign"] == 1 and report["campaign_outside"] == 1
    assert "1 en dehors de ces dossiers" in capsys.readouterr().out


def test_daily_campaign_writes_a_progress_file_with_numbers_only(env, monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    client = env["client"]
    support_setup(client, monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "APP_DIR", tmp_path)
    for uid in (10, 11, 12):
        client.add(member(uid), [Msg(False, "Salut", 2)])
    client.filters = [folder(2, "Relance 1", [10, 11, 12])]
    days = iter(range(10))

    async def no_wait(_seconds):
        return None

    asyncio.run(cli.folder_relance_daily(["Relance 1"], MESSAGE, "prospects-2027", 2, (), sleep=no_wait, pause=(0, 0),
                                         now_fn=lambda: datetime.now(timezone.utc) + timedelta(days=next(days)),
                                         agent_open=lambda: False))
    lines = (tmp_path / "suivi-prospects-2027.txt").read_text(encoding="utf-8").splitlines()
    assert "total campagne 2 ; reste 1" in lines[0] and "total campagne 3 ; reste 0" in lines[1]
    assert lines[-1].endswith("campagne terminée")
    assert "Membre" not in "\n".join(lines)                                  # aucun nom


def test_wait_until_checks_the_clock_in_small_steps():
    from datetime import datetime, timedelta, timezone
    start = datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc)
    now = [start]
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)
        now[0] += timedelta(seconds=seconds) if len(waits) != 2 else timedelta(hours=10)   # le Mac dort 10 h

    asyncio.run(cli._wait_until(start + timedelta(hours=2), fake_sleep, lambda: now[0]))
    assert max(waits) <= 300 and len(waits) == 2        # réveil juste après la veille : pas 10 h de trop
