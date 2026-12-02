"""Maç öncesi oranları çekip data/odds.json dosyasına yazar.

Kaynak: The Odds API (ODDS_API_KEY ortam değişkeni gerekir; yoksa sessizce çıkar).
Kredi: lig başına istek = market sayısı x bölge sayısı = 2 kredi.
Oranlar, bahis sitelerinin ortalaması olarak tek değer halinde saklanır;
dosyada hiçbir bahis sitesinin adı yer almaz.
"""
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from statistics import mean

from common import MATCHES_FILE, ODDS_FILE, get_json, leagues, load, save

URL = ("https://api.the-odds-api.com/v4/sports/{sport}/odds/"
       "?apiKey={key}&regions=eu&markets=h2h,totals&oddsFormat=decimal")
MIN_SIMILARITY = 0.55
NOISE = {"fc", "cf", "sk", "fk", "ac", "as", "sc", "afc", "jk", "as", "club", "de", "calcio"}


def norm(name):
    text = unicodedata.normalize("NFKD", name.replace("ı", "i").replace("İ", "I"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    words = [w for w in re.split(r"[^a-z0-9]+", text) if w and w not in NOISE]
    return " ".join(words)


def similarity(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def find_match(event, candidates):
    """Aynı ligde, başlama saati yakın ve takım adları en çok benzeyen maçı bulur."""
    start = parse_time(event["commence_time"])
    best, best_score = None, 0.0
    for match in candidates:
        if abs(parse_time(match["kickoff"]) - start) > timedelta(hours=3):
            continue
        score = min(similarity(event["home_team"], match["home"]),
                    similarity(event["away_team"], match["away"]))
        if score > best_score:
            best, best_score = match, score
    return best if best_score >= MIN_SIMILARITY else None


def average_odds(event):
    """Tüm bahis sitelerinin ortalamasını alır: 1X2 ve alt/üst."""
    h2h = {"home": [], "draw": [], "away": []}
    totals = {}
    for book in event.get("bookmakers", []):
        for market in book.get("markets", []):
            for out in market.get("outcomes", []):
                if market["key"] == "h2h":
                    side = ("home" if out["name"] == event["home_team"] else
                            "away" if out["name"] == event["away_team"] else "draw")
                    h2h[side].append(out["price"])
                elif market["key"] == "totals" and "point" in out:
                    line = totals.setdefault(str(out["point"]), {"over": [], "under": []})
                    line[out["name"].lower()].append(out["price"])
    result = {}
    if all(h2h.values()):
        result["h2h"] = {k: round(mean(v), 2) for k, v in h2h.items()}
    lines = {p: {k: round(mean(v), 2) for k, v in sides.items()}
             for p, sides in sorted(totals.items()) if sides["over"] and sides["under"]}
    if lines:
        result["totals"] = lines
    return result


def main():
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        print("ODDS_API_KEY tanımlı değil; oranlar atlandı.")
        return

    now = datetime.now(timezone.utc)
    matches = load(MATCHES_FILE, {"matches": []})["matches"]
    odds = load(ODDS_FILE, {"odds": {}})["odds"]
    matched = unmatched = failed = 0

    for league in leagues():
        candidates = [m for m in matches
                      if m["league"] == league["id"] and m["status"] == "scheduled"]
        try:
            events, headers = get_json(URL.format(sport=league["odds"], key=key))
        except Exception as exc:
            failed += 1
            # Hata metninde URL (ve anahtar) geçebileceği için sadece türü yazılır.
            print(f"HATA {league['id']}: {type(exc).__name__}", file=sys.stderr)
            continue
        print(f"{league['id']}: {len(events)} maç, kalan kredi "
              f"{headers.get('x-requests-remaining', '?')}")
        for event in events:
            # Başlamış maçın oranı canlı orandır; maç öncesi son oran korunur.
            if parse_time(event["commence_time"]) <= now:
                continue
            match = find_match(event, candidates)
            values = average_odds(event)
            if not match or not values:
                unmatched += 1
                print(f"  eşleşmedi: {event['home_team']} - {event['away_team']}")
                continue
            odds[match["id"]] = values
            matched += 1

    known = {m["id"] for m in matches}
    odds = {mid: odds[mid] for mid in sorted(odds) if mid in known}
    changed = save(ODDS_FILE, {"odds": odds})
    print(f"{matched} eşleşti, {unmatched} eşleşmedi, {failed} lig hatalı, "
          f"dosya {'güncellendi' if changed else 'aynı'}")


if __name__ == "__main__":
    main()
