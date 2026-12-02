"""Yedek sonuç kaynakları: ESPN bir maçın sonucunu vermediyse sırayla diğer kaynaklardan tamamlar.

Sıra: 1) API-Football (API_FOOTBALL_KEY)  2) The Odds API "scores" ucu (ODDS_API_KEY).
fetch_matches.py'den sonra çalışır. Önce dosyaya bakar: başlamasının üzerinden 3 saat geçtiği halde
hâlâ sonuçlanmamış maç yoksa hiçbir istek atmaz. Varsa ilk kaynağa gider; onun tamamlayamadıkları için
ikinciye geçer. Anahtarı tanımlı olmayan kaynak atlanır.

Sınırlar: yalnızca son 3 günün maçlarına bakılır. API-Football'da 90 dakikalık skor (score.fulltime)
kullanılır; Odds API'de uzatmalı maçın skorunun 90 dakikalık olduğu garanti değildir. ESPN geri gelirse
onun verisi bunların üzerine yazar. Fikstür (yeni maçlar) için yedek yoktur.

Kullanım: python scripts/fetch_scores_fallback.py
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

from common import MATCHES_FILE, get_json, leagues, load, save
from fetch_odds import find_match, parse_time

FOOTBALL_URL = "https://v3.football.api-sports.io/fixtures?date={day}"
ODDS_URL = "https://api.the-odds-api.com/v4/sports/{sport}/scores/?apiKey={key}&daysFrom=3"
LATE_AFTER = timedelta(hours=3)   # maç en geç bu kadar sürede biter; hâlâ sonuç yoksa kaynak vermemiştir
WINDOW = timedelta(days=3)        # yedek kaynakların geriye dönük baktığı süre
OPEN = ("scheduled", "live")
FINISHED = {"FT": None, "AET": "aet", "PEN": "pen"}   # API-Football durum kodu -> maç notu


def stale(matches, now):
    """Sonucu gelmesi gerekirken gelmemiş maçlar."""
    return [m for m in matches
            if m["status"] in OPEN and now - WINDOW <= parse_time(m["kickoff"]) <= now - LATE_AFTER]


def apply(events, candidates):
    """Biten olayların skorunu eşleşen maçlara yazar; kaç maçın tamamlandığını döndürür.

    Olay biçimi (Odds API'ninki): home_team, away_team, commence_time, completed, scores=[{name, score}].
    """
    done = 0
    for event in events:
        if not event.get("completed") or not event.get("scores"):
            continue
        match = find_match(event, candidates)
        if not match or match["status"] not in OPEN:
            continue
        scores = {s["name"]: s["score"] for s in event["scores"]}
        try:
            home, away = int(scores[event["home_team"]]), int(scores[event["away_team"]])
        except (KeyError, TypeError, ValueError):
            continue
        match.update(status="finished", homeScore=home, awayScore=away)
        if event.get("note"):
            match["note"] = event["note"]
        done += 1
    return done


def football_events(payload, league_id):
    """API-Football yanıtındaki bir ligin biten maçlarını ortak olay biçimine çevirir."""
    events = []
    for item in payload.get("response") or []:
        try:
            if item["league"]["id"] != league_id:
                continue
            code = item["fixture"]["status"]["short"]
            if code not in FINISHED:
                continue
            full = (item.get("score") or {}).get("fulltime") or {}
            home = full.get("home") if full.get("home") is not None else item["goals"]["home"]
            away = full.get("away") if full.get("away") is not None else item["goals"]["away"]
            names = item["teams"]["home"]["name"], item["teams"]["away"]["name"]
            events.append({
                "home_team": names[0], "away_team": names[1], "commence_time": item["fixture"]["date"],
                "completed": True, "note": FINISHED[code],
                "scores": [{"name": names[0], "score": str(home)}, {"name": names[1], "score": str(away)}],
            })
        except (KeyError, TypeError):
            continue
    return events


def from_api_football(waiting, key):
    """Eksik maçların günleri için birer istek atar (bir istek o günün bütün liglerini verir)."""
    done = 0
    ids = {league["id"]: league.get("apifootball") for league in leagues()}
    for day in sorted({m["kickoff"][:10] for m in waiting}):
        req = urllib.request.Request(FOOTBALL_URL.format(day=day),
                                     headers={"x-apisports-key": key, "User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read())
        except Exception as exc:
            print(f"HATA api-football {day}: {type(exc).__name__}", file=sys.stderr)
            continue
        # Servis, plan izin vermediğinde de 200 döndürüp nedeni "errors" alanına yazar.
        if payload.get("errors"):
            print(f"HATA api-football {day}: {str(payload['errors'])[:200]}", file=sys.stderr)
            continue
        for league_id, football_id in ids.items():
            candidates = [m for m in waiting if m["league"] == league_id and m["status"] in OPEN]
            if football_id and candidates:
                done += apply(football_events(payload, football_id), candidates)
    return done


def from_odds_api(waiting, key):
    done = 0
    for league in leagues():
        candidates = [m for m in waiting if m["league"] == league["id"] and m["status"] in OPEN]
        if not candidates:
            continue
        try:
            events, headers = get_json(ODDS_URL.format(sport=league["odds"], key=key))
        except Exception as exc:
            # Hata metninde URL (ve anahtar) geçebileceği için sadece türü yazılır.
            print(f"HATA odds-api {league['id']}: {type(exc).__name__}", file=sys.stderr)
            continue
        found = apply(events, candidates)
        done += found
        print(f"odds-api {league['id']}: {len(candidates)} eksik, {found} tamamlandı, "
              f"kalan kredi {headers.get('x-requests-remaining', '?')}")
    return done


SOURCES = (("API-Football", "API_FOOTBALL_KEY", from_api_football), ("Odds API", "ODDS_API_KEY", from_odds_api))


def main():
    data = load(MATCHES_FILE, {"matches": []})
    waiting = stale(data["matches"], datetime.now(timezone.utc))
    if not waiting:
        print("Sonucu eksik maç yok; yedek kaynaklara gidilmedi.")
        return
    total = 0
    for name, variable, fetch in SOURCES:
        left = [m for m in waiting if m["status"] in OPEN]
        if not left:
            break
        key = os.environ.get(variable, "").strip()
        if not key:
            print(f"{name}: {variable} tanımlı değil; atlandı.")
            continue
        found = fetch(left, key)
        total += found
        print(f"{name}: {len(left)} eksik maçtan {found} tamamlandı.")
    changed = save(MATCHES_FILE, data) if total else False
    left = len([m for m in waiting if m["status"] in OPEN])
    print(f"Yedek kaynaklar: {len(waiting)} eksikten {total} tamamlandı, {left} kaldı, dosya {'güncellendi' if changed else 'aynı'}")


if __name__ == "__main__":
    main()
