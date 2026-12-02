"""fetch_scores_fallback.py için çevrimdışı sınama: python scripts/test_fetch_scores_fallback.py"""
from datetime import datetime, timezone

from fetch_scores_fallback import apply, stale

NOW = datetime(2026, 12, 2, 21, 0, tzinfo=timezone.utc)


def match(mid, home, away, kickoff, status="scheduled"):
    return {"id": mid, "league": "tur.1", "home": home, "away": away, "kickoff": kickoff, "status": status}


def event(home, away, start, hs, as_, completed=True):
    scores = None if hs is None else [{"name": home, "score": str(hs)}, {"name": away, "score": str(as_)}]
    return {"home_team": home, "away_team": away, "commence_time": start, "completed": completed, "scores": scores}


matches = [
    match("1", "Galatasaray", "Fenerbahce", "2026-12-02T17:00Z"),                  # 4 saat önce başladı, sonuç yok -> eksik
    match("2", "Besiktas", "Trabzonspor", "2026-12-02T19:30Z"),                    # 1,5 saat önce -> henüz erken
    match("3", "Goztepe", "Samsunspor", "2026-12-01T17:00Z", "finished"),          # zaten bitmiş
    match("4", "Konyaspor", "Kayserispor", "2026-11-28T17:00Z"),                   # 3 günden eski -> kaynak vermez
    match("5", "Antalyaspor", "Alanyaspor", "2026-12-01T14:00Z", "live"),          # dünden beri "canlı" kalmış -> eksik
    match("6", "Rizespor", "Kasimpasa", "2026-12-03T17:00Z"),                      # yarın
]

waiting = stale(matches, NOW)
assert [m["id"] for m in waiting] == ["1", "5"], [m["id"] for m in waiting]

events = [
    event("Galatasaray SK", "Fenerbahçe", "2026-12-02T17:00:00Z", 2, 1),           # ad yazımı farklı, yine eşleşir
    event("Antalyaspor", "Alanyaspor", "2026-12-01T14:00:00Z", 0, 0),
    event("Besiktas JK", "Trabzonspor", "2026-12-02T19:30:00Z", 1, 0, completed=False),   # bitmemiş: yazılmaz
    event("Sivasspor", "Bursaspor", "2026-12-02T17:00:00Z", 3, 3),                 # listede olmayan maç
    event("Galatasaray SK", "Fenerbahçe", "2026-12-02T17:00:00Z", None, None),     # skorsuz kayıt
]
assert apply(events, waiting) == 2
assert matches[0]["status"] == "finished" and (matches[0]["homeScore"], matches[0]["awayScore"]) == (2, 1)
assert matches[4]["status"] == "finished" and (matches[4]["homeScore"], matches[4]["awayScore"]) == (0, 0)
assert matches[1]["status"] == "scheduled" and "homeScore" not in matches[1]
assert apply(events, waiting) == 0          # ikinci kez çalışınca değişiklik yok
assert stale(matches, NOW) == []
print("tamam")

# API-Football yanıtı: yalnızca istenen lig ve bitmiş maçlar alınır; 90 dakikalık skor kullanılır.
from fetch_scores_fallback import football_events
from check_health import problems

payload = {"response": [
    {"fixture": {"date": "2026-12-02T17:00:00+00:00", "status": {"short": "AET"}}, "league": {"id": 203},
     "teams": {"home": {"name": "Besiktas"}, "away": {"name": "Trabzonspor"}}, "goals": {"home": 3, "away": 2},
     "score": {"fulltime": {"home": 2, "away": 2}}},
    {"fixture": {"date": "2026-12-02T17:00:00+00:00", "status": {"short": "1H"}}, "league": {"id": 203},
     "teams": {"home": {"name": "A"}, "away": {"name": "B"}}, "goals": {"home": 1, "away": 0}, "score": {"fulltime": {"home": None, "away": None}}},
    {"fixture": {"date": "2026-12-02T17:00:00+00:00", "status": {"short": "FT"}}, "league": {"id": 39},
     "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}}, "goals": {"home": 1, "away": 0}, "score": {"fulltime": {"home": 1, "away": 0}}},
]}
found = football_events(payload, 203)
assert len(found) == 1 and found[0]["note"] == "aet" and [s["score"] for s in found[0]["scores"]] == ["2", "2"], found
late = [match("9", "Besiktas", "Trabzonspor", "2026-12-02T17:00Z")]
assert apply(found, late) == 1 and late[0]["note"] == "aet" and late[0]["homeScore"] == 2

# Sağlık denetimi
ok = [match("1", "A", "B", "2026-12-03T17:00Z")]
assert problems(ok, NOW, {"ESPN": "success"}) == []
assert len(problems(ok, NOW, {"ESPN": "failure"})) == 1
bad = [match("1", "A", "B", "2026-12-02T10:00Z")]
assert len(problems(bad, NOW, {})) == 2      # sonucu eksik maç + yaklaşan maç yok
print("tamam 2")
