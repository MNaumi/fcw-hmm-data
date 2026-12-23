"""Tests für update_from_thesportsdb.py — Mapping-, Zeit- und Merge-Logik.
Aufruf: python3 -m unittest test_update_from_thesportsdb -v
"""
import unittest

from update_from_thesportsdb import (
    utc_to_local_iso,
    map_team,
    map_competition,
    event_to_match,
    merge,
    season_for,
)


def tsdb_event(**overrides):
    """Realistisches TheSportsDB-Event (Struktur wie eventsnext/eventslast/eventsseason)."""
    e = {
        "idEvent": "2492232",
        "strEvent": "Basel vs Winterthur",
        "strLeague": "Club Friendlies",
        "strHomeTeam": "Basel",
        "strAwayTeam": "Winterthur",
        "dateEvent": "2026-07-11",
        "strTime": "11:00:00",
        "strStatus": "NS",
        "intHomeScore": None,
        "intAwayScore": None,
        "strPostponed": "no",
    }
    e.update(overrides)
    return e


class TestZeitkonvertierung(unittest.TestCase):
    def test_sommerzeit(self):
        # 11:00 UTC am 11.07. = 13:00 MESZ
        self.assertEqual(utc_to_local_iso("2026-07-11", "11:00:00"),
                         "2026-07-11T13:00:00+02:00")

    def test_winterzeit(self):
        # 19:00 UTC am 05.12. = 20:00 MEZ
        self.assertEqual(utc_to_local_iso("2026-12-05", "19:00:00"),
                         "2026-12-05T20:00:00+01:00")


class TestTeamMapping(unittest.TestCase):
    def test_bekannte_teams(self):
        self.assertEqual(map_team("Stade Lausanne Ouchy"), "Stade Lausanne-Ouchy")
        self.assertEqual(map_team("Kriens"), "SC Kriens")
        self.assertEqual(map_team("Wil"), "FC Wil")
        self.assertEqual(map_team("Basel"), "FC Basel")
        self.assertEqual(map_team("St. Gallen"), "FC St. Gallen")

    def test_unbekanntes_team_unveraendert(self):
        self.assertEqual(map_team("Borussia Dortmund"), "Borussia Dortmund")


class TestCompetitionMapping(unittest.TestCase):
    def test_wettbewerbe(self):
        self.assertEqual(map_competition("Swiss Challenge League"), "Challenge League")
        self.assertEqual(map_competition("Swiss Cup"), "Schweizer Cup")
        self.assertEqual(map_competition("Club Friendlies"), "Testspiel")


class TestEventToMatch(unittest.TestCase):
    def test_auswaertsspiel(self):
        m = event_to_match(tsdb_event())
        self.assertEqual(m["opponent"], "FC Basel")
        self.assertFalse(m["isHome"])
        self.assertEqual(m["date"], "2026-07-11T13:00:00+02:00")
        self.assertEqual(m["competition"], "Testspiel")
        self.assertNotIn("homeScore", m)

    def test_heimspiel_mit_endergebnis(self):
        m = event_to_match(tsdb_event(
            strEvent="Winterthur vs St. Gallen",
            strHomeTeam="Winterthur", strAwayTeam="St. Gallen",
            dateEvent="2026-07-01", strTime="16:00:00",
            strStatus="FT", intHomeScore="0", intAwayScore="1"))
        self.assertTrue(m["isHome"])
        self.assertEqual(m["homeScore"], 0)
        self.assertEqual(m["awayScore"], 1)

    def test_laufendes_spiel_liefert_keinen_score(self):
        # Zwischenstände (2H etc.) nicht als Endergebnis übernehmen
        m = event_to_match(tsdb_event(strStatus="2H", intHomeScore="1", intAwayScore="0"))
        self.assertNotIn("homeScore", m)

    def test_ohne_winterthur_none(self):
        self.assertIsNone(event_to_match(tsdb_event(
            strHomeTeam="Aarau", strAwayTeam="Wil")))

    def test_mitternacht_utc_ist_platzhalter(self):
        m = event_to_match(tsdb_event(strTime="00:00:00"))
        self.assertTrue(m["timeTBD"])

    def test_verschobenes_spiel_gilt_als_tbd(self):
        m = event_to_match(tsdb_event(strPostponed="yes"))
        self.assertTrue(m["timeTBD"])


class TestMerge(unittest.TestCase):
    def bestehend_tbd(self):
        return [{
            "id": "A1000010-0000-0000-0000-000000000010",
            "opponent": "Neuchâtel Xamax",
            "date": "2026-10-10T12:00:00+02:00",
            "isHome": False,
            "competition": "Challenge League",
            "timeTBD": True,
        }]

    def test_tbd_zeit_wird_bestaetigt(self):
        incoming = [event_to_match(tsdb_event(
            strHomeTeam="Neuchâtel Xamax", strAwayTeam="Winterthur",
            dateEvent="2026-10-10", strTime="16:00:00"))]
        merged, changes = merge(self.bestehend_tbd(), incoming)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["date"], "2026-10-10T18:00:00+02:00")
        self.assertNotIn("timeTBD", merged[0])
        # Bestehende ID bleibt erhalten
        self.assertEqual(merged[0]["id"], "A1000010-0000-0000-0000-000000000010")
        self.assertEqual(len(changes), 1)

    def test_tbd_bleibt_bei_platzhalterzeit(self):
        incoming = [event_to_match(tsdb_event(
            strHomeTeam="Neuchâtel Xamax", strAwayTeam="Winterthur",
            dateEvent="2026-10-10", strTime="00:00:00"))]
        merged, changes = merge(self.bestehend_tbd(), incoming)
        self.assertTrue(merged[0].get("timeTBD"))
        self.assertEqual(merged[0]["date"], "2026-10-10T12:00:00+02:00")
        self.assertEqual(changes, [])

    def test_match_auch_bei_nachbartag(self):
        # TBD steht auf Sa 10.10., SFL legt das Spiel auf So 11.10.
        incoming = [event_to_match(tsdb_event(
            strHomeTeam="Neuchâtel Xamax", strAwayTeam="Winterthur",
            dateEvent="2026-10-11", strTime="12:15:00"))]
        merged, _ = merge(self.bestehend_tbd(), incoming)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["date"], "2026-10-11T14:15:00+02:00")

    def test_endergebnis_wird_nachgetragen(self):
        existing = [{
            "id": "A1000001-0000-0000-0000-000000000001",
            "opponent": "Yverdon Sport",
            "date": "2026-07-24T20:15:00+02:00",
            "isHome": True,
            "competition": "Challenge League",
        }]
        incoming = [event_to_match(tsdb_event(
            strHomeTeam="Winterthur", strAwayTeam="Yverdon Sport",
            dateEvent="2026-07-24", strTime="18:15:00",
            strStatus="FT", intHomeScore="2", intAwayScore="1"))]
        merged, changes = merge(existing, incoming)
        self.assertEqual(merged[0]["homeScore"], 2)
        self.assertEqual(merged[0]["awayScore"], 1)
        self.assertEqual(merged[0]["id"], "A1000001-0000-0000-0000-000000000001")
        self.assertEqual(len(changes), 1)

    def test_neues_spiel_wird_ergaenzt(self):
        incoming = [event_to_match(tsdb_event())]  # Basel-Testspiel, nicht in existing
        merged, changes = merge([], incoming)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["opponent"], "FC Basel")
        self.assertIn("id", merged[0])
        self.assertEqual(len(changes), 1)

    def test_deterministische_id_fuer_neue_spiele(self):
        a, _ = merge([], [event_to_match(tsdb_event())])
        b, _ = merge([], [event_to_match(tsdb_event())])
        self.assertEqual(a[0]["id"], b[0]["id"])

    def test_bestehendes_wird_nie_geloescht(self):
        merged, changes = merge(self.bestehend_tbd(), [])
        self.assertEqual(len(merged), 1)
        self.assertEqual(changes, [])

    def test_namensvarianten_matchen(self):
        # "FC Basel" (App) vs. gemapptes TheSportsDB-"Basel" darf kein Duplikat erzeugen
        existing = [{
            "id": "FF204185-8803-484B-A27B-4F9C22527736",
            "opponent": "FC Basel",
            "date": "2026-07-11T13:00:00+02:00",
            "isHome": False,
            "competition": "Testspiel",
        }]
        merged, _ = merge(existing, [event_to_match(tsdb_event())])
        self.assertEqual(len(merged), 1)

    def test_ergebnis_sortiert_nach_datum(self):
        existing = [{
            "id": "X", "opponent": "FC Aarau",
            "date": "2026-09-18T20:15:00+02:00",
            "isHome": True, "competition": "Challenge League",
        }]
        merged, _ = merge(existing, [event_to_match(tsdb_event())])  # 11.07.
        self.assertEqual([m["opponent"] for m in merged], ["FC Basel", "FC Aarau"])


class TestIsSettled(unittest.TestCase):
    """Eine Runde darf nur dann gecacht (und nie wieder abgefragt) werden,
    wenn WIRKLICH alle Spiele darin ein Endergebnis haben - sonst würde sich
    ein noch offenes Spiel (verschoben, läuft gerade) nie mehr aktualisieren."""

    def test_alle_spiele_beendet(self):
        from update_from_thesportsdb import _is_settled
        self.assertTrue(_is_settled([tsdb_event(strStatus="FT"), tsdb_event(strStatus="AET")]))

    def test_ein_spiel_noch_offen(self):
        from update_from_thesportsdb import _is_settled
        self.assertFalse(_is_settled([tsdb_event(strStatus="FT"), tsdb_event(strStatus="NS")]))

    def test_leere_runde_ist_nicht_settled(self):
        from update_from_thesportsdb import _is_settled
        self.assertFalse(_is_settled([]))


class TestRoundEvents(unittest.TestCase):
    """fetch_league_events darf einen Netz-/429-Fehler (data is None) nicht
    wie ein echtes Rundenende (genuine leere Runde) behandeln, sonst bricht
    die Runden-Schleife bei zwei zufällig rate-gelimiteten Runden vorzeitig
    ab und verpasst alle späteren Spieltage samt ihren Resultaten."""

    def test_fetch_fehler_liefert_none(self):
        from update_from_thesportsdb import _round_events
        self.assertIsNone(_round_events(None))

    def test_echte_leere_runde_liefert_leere_liste(self):
        from update_from_thesportsdb import _round_events
        self.assertEqual(_round_events({"events": None}), [])
        self.assertEqual(_round_events({}), [])

    def test_gefuellte_runde(self):
        from update_from_thesportsdb import _round_events
        self.assertEqual(_round_events({"events": [{"a": 1}]}), [{"a": 1}])


class TestStandingsTrustworthy(unittest.TestCase):
    """Sicherheitsnetz: die Tabelle darf nie aus weniger Runden berechnet
    werden, als laut bereits bekannten FCW-Ligaresultaten gespielt sein
    müssten - sonst schreibt ein Lauf, der (z.B. wegen 429) nur einen
    Bruchteil der Runden abrufen konnte, eine falsche Tabelle."""

    def test_zu_wenig_runden_ist_nicht_vertrauenswuerdig(self):
        from update_from_thesportsdb import standings_trustworthy
        league_matches = [{"competition": "Challenge League", "homeScore": 1}] * 5
        league_events = [{"intRound": "9"}, {"intRound": "10"}]
        self.assertFalse(standings_trustworthy(league_matches, league_events))

    def test_genug_runden_ist_vertrauenswuerdig(self):
        from update_from_thesportsdb import standings_trustworthy
        league_matches = [{"competition": "Challenge League", "homeScore": 1}] * 2
        league_events = [{"intRound": str(r)} for r in range(1, 11)]
        self.assertTrue(standings_trustworthy(league_matches, league_events))

    def test_cup_spiele_zaehlen_nicht_als_erwartete_ligarunde(self):
        from update_from_thesportsdb import standings_trustworthy
        league_matches = [{"competition": "Schweizer Cup", "homeScore": 1}] * 5
        self.assertTrue(standings_trustworthy(league_matches, []))


class TestCollectMatches(unittest.TestCase):
    """main() darf Resultate nicht nur aus events (eventsnext/eventslast/
    eventsseason - vom Gratis-Key gekappt) ziehen, sonst bleiben Resultate
    dauerhaft auf null stehen, sobald eventslast sie nicht mehr erfasst."""

    def test_resultat_nur_aus_league_events_wird_erfasst(self):
        from update_from_thesportsdb import collect_matches
        events = []  # eventsnext/eventslast/eventsseason liefern dieses Spiel nicht mehr
        league_events = [tsdb_event(
            strLeague="Swiss Challenge League",
            strHomeTeam="Neuchâtel Xamax", strAwayTeam="Winterthur",
            dateEvent="2026-10-09", strTime="17:30:00",
            strStatus="FT", intHomeScore="3", intAwayScore="0")]
        matches = collect_matches(events, league_events)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["homeScore"], 3)
        self.assertEqual(matches[0]["awayScore"], 0)
        self.assertNotIn("id", matches[0])


class TestSaison(unittest.TestCase):
    def test_saisonwechsel_im_juli(self):
        self.assertEqual(season_for(2026, 7), "2026-2027")
        self.assertEqual(season_for(2027, 1), "2026-2027")
        self.assertEqual(season_for(2027, 6), "2026-2027")
        self.assertEqual(season_for(2027, 7), "2027-2028")


class TestRueckrunde(unittest.TestCase):
    """Challenge League: jede Paarung je Heimrecht einmal pro Saisonhälfte."""

    def vorrunde(self):
        return [{"id": "A1", "opponent": "FC Wil", "date": "2026-08-07T19:30:00+02:00",
                 "isHome": True, "competition": "Challenge League",
                 "homeScore": 5, "awayScore": 0}]

    def quelle(self, datum, runde=None, wettbewerb="Challenge League"):
        m = {"opponent": "FC Wil", "date": f"{datum}T18:00:00+01:00",
             "isHome": True, "competition": wettbewerb}
        if runde is not None:
            m["round"] = runde
        return m

    def test_rueckrundenspiel_wird_angelegt(self):
        merged, _ = merge(self.vorrunde(), [self.quelle("2027-01-23", 20)])
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["homeScore"], 5)

    def test_rueckrundenspiel_ohne_rundennummer(self):
        merged, _ = merge(self.vorrunde(), [self.quelle("2027-01-23")])
        self.assertEqual(len(merged), 2)

    def test_rueckrundenspiel_ist_keine_verschiebung(self):
        from update_from_thesportsdb import detect_reschedules
        self.assertEqual(detect_reschedules(self.vorrunde(), [self.quelle("2027-01-23", 20)]), [])

    def test_nachholspiel_der_vorrunde_bleibt_verschiebung(self):
        from update_from_thesportsdb import detect_reschedules
        inc = [self.quelle("2027-02-10", 3)]
        self.assertEqual(len(merge(self.vorrunde(), inc)[0]), 1)
        self.assertEqual(len(detect_reschedules(self.vorrunde(), inc)), 1)

    def test_cup_wird_nicht_nach_halbserie_getrennt(self):
        bestand = [dict(self.vorrunde()[0], competition="Schweizer Cup",
                        date="2026-12-12T18:00:00+01:00")]
        merged, _ = merge(bestand, [self.quelle("2027-02-10", wettbewerb="Schweizer Cup")])
        self.assertEqual(len(merged), 1)

    def test_rundennummer_aus_event(self):
        self.assertEqual(event_to_match(tsdb_event(intRound="20"))["round"], 20)


if __name__ == "__main__":
    unittest.main()


class TestStandings(unittest.TestCase):
    """Tabellenberechnung aus Liga-Resultaten."""

    def liga_event(self, home, away, hs, as_, status="FT"):
        return tsdb_event(
            strLeague="Swiss Challenge League",
            strHomeTeam=home, strAwayTeam=away,
            dateEvent="2026-07-24", strTime="18:15:00",
            strStatus=status, intHomeScore=hs, intAwayScore=as_)

    def test_punkte_und_rangfolge(self):
        from update_from_thesportsdb import compute_standings
        events = [
            self.liga_event("Winterthur", "Aarau", "2", "0"),   # Winti 3 Pkt
            self.liga_event("Wil", "Aarau", "1", "1"),          # Wil 1, Aarau 1
        ]
        table = compute_standings(events)
        self.assertEqual(table["FC Winterthur"], 1)
        self.assertEqual(table["FC Wil"], 2)      # 1 Pkt, TD 0
        self.assertEqual(table["FC Aarau"], 3)    # 1 Pkt, TD -2

    def test_tordifferenz_und_tore_als_tiebreak(self):
        from update_from_thesportsdb import compute_standings
        events = [
            self.liga_event("Winterthur", "Kriens", "3", "0"),
            self.liga_event("Aarau", "Wil", "1", "0"),
        ]
        table = compute_standings(events)
        # Beide 3 Pkt: Winterthur TD +3 vor Aarau TD +1
        self.assertEqual(table["FC Winterthur"], 1)
        self.assertEqual(table["FC Aarau"], 2)

    def test_nur_beendete_ligaspiele_zaehlen(self):
        from update_from_thesportsdb import compute_standings
        events = [
            self.liga_event("Winterthur", "Aarau", "1", "0", status="2H"),
            self.liga_event("Winterthur", "Aarau", None, None, status="NS"),
            tsdb_event(strLeague="Swiss Cup", strHomeTeam="Winterthur",
                       strAwayTeam="Aarau", strStatus="FT",
                       intHomeScore="5", intAwayScore="0"),
            tsdb_event(strStatus="FT", intHomeScore="1", intAwayScore="0"),  # Friendly
        ]
        self.assertEqual(compute_standings(events), {})

    def test_detail_spiele_punkte_tore(self):
        from update_from_thesportsdb import compute_table
        events = [
            self.liga_event("Winterthur", "Aarau", "2", "0"),
            self.liga_event("Wil", "Aarau", "1", "1"),
        ]
        t = compute_table(events)
        self.assertEqual(t["FC Winterthur"], {"rank": 1, "played": 1, "points": 3, "goalsFor": 2, "goalsAgainst": 0})
        self.assertEqual(t["FC Aarau"]["played"], 2)
        self.assertEqual(t["FC Aarau"]["points"], 1)
        self.assertEqual(t["FC Aarau"]["goalsAgainst"], 3)

    def test_leere_saison_ergibt_leere_tabelle(self):
        from update_from_thesportsdb import compute_standings
        self.assertEqual(compute_standings([]), {})


class TestReschedule(unittest.TestCase):
    """Verdacht auf echte Terminverschiebung fester Spiele (meldet nur)."""

    def fixes_aarau(self):
        return [{
            "id": "A0000009-0000-0000-0000-000000000009",
            "opponent": "FC Aarau",
            "date": "2026-09-18T20:15:00+02:00",
            "isHome": True,
            "competition": "Challenge League",
        }]

    def quelle(self, date_event):
        return event_to_match(tsdb_event(
            strLeague="Swiss Challenge League",
            strHomeTeam="Winterthur", strAwayTeam="Aarau",
            dateEvent=date_event, strTime="18:15:00"))

    def test_grosse_abweichung_wird_gemeldet(self):
        from update_from_thesportsdb import detect_reschedules
        w = detect_reschedules(self.fixes_aarau(), [self.quelle("2026-09-25")])
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["opponent"], "FC Aarau")
        self.assertEqual(w[0]["current"], "2026-09-18")
        self.assertEqual(w[0]["source"], "2026-09-25")

    def test_kleine_abweichung_ist_rauschen(self):
        from update_from_thesportsdb import detect_reschedules
        # 2 Tage Differenz <= Toleranz -> kein Alarm (schützt vor Quellen-Rauschen
        # wie dem 14.08/15.08-Cupfehler)
        self.assertEqual(detect_reschedules(self.fixes_aarau(),
                                            [self.quelle("2026-09-20")]), [])

    def test_tbd_spiel_ist_keine_verschiebung(self):
        from update_from_thesportsdb import detect_reschedules
        existing = self.fixes_aarau()
        existing[0]["timeTBD"] = True   # Termin noch offen -> darf befüllt werden
        self.assertEqual(detect_reschedules(existing, [self.quelle("2026-09-25")]), [])

    def test_anderes_heimrecht_ist_anderes_spiel(self):
        from update_from_thesportsdb import detect_reschedules
        # Rückrunde: Aarau auswärts ist eine andere Partie als Aarau daheim
        incoming = event_to_match(tsdb_event(
            strLeague="Swiss Challenge League",
            strHomeTeam="Aarau", strAwayTeam="Winterthur",
            dateEvent="2026-12-18", strTime="19:15:00"))
        self.assertEqual(detect_reschedules(self.fixes_aarau(), [incoming]), [])

    def test_merge_legt_verschobenes_spiel_nicht_doppelt_an(self):
        merged, changes = merge(self.fixes_aarau(), [self.quelle("2026-09-25")])
        self.assertEqual(len(merged), 1)                       # kein Geister-Duplikat
        self.assertEqual(merged[0]["date"][:10], "2026-09-18")  # fester Termin bleibt
        self.assertTrue(any("nicht angelegt" in c for c in changes))

    def test_format_hinweis(self):
        from update_from_thesportsdb import format_hinweis
        self.assertEqual(format_hinweis([]), ("", ""))
        commit, content = format_hinweis([{
            "opponent": "FC Aarau", "competition": "Challenge League",
            "current": "2026-09-18", "source": "2026-09-25"}])
        self.assertIn("Terminverschiebung", commit)
        self.assertIn("FC Aarau", commit)
        self.assertIn("2026-09-25", content)
