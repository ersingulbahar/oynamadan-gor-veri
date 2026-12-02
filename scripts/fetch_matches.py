"""Fikstür ve sonuçları çekip data/matches.json dosyasına yazar.

Kaynak: ESPN'in anahtarsız skor uç noktası (resmi/belgeli bir API değildir).
Kullanım: python scripts/fetch_matches.py --back 1 --ahead 1
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone

from common import DATA, MATCHES_FILE, get_json, leagues, load, save

URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={day}"
KEEP_DAYS = 60  # bundan eski maçlar ana dosyadan çıkar, aylık arşive taşınır
ARCHIVE = DATA / "archive"

VOID = {"STATUS_POSTPONED": "postponed", "STATUS_CANCELED": "canceled",
        "STATUS_ABANDONED": "abandoned", "STATUS_SUSPENDED": "postponed"}
NOTES = {"STATUS_FINAL_AET": "aet", "STATUS_FINAL_PEN": "pen"}


def parse_event(event, league_id):
    comp = event["competitions"][0]
    status_type = comp["status"]["type"]
    teams = {c["homeAway"]: c for c in comp["competitors"]}
    home, away = teams["home"], teams["away"]

    name = status_type.get("name", "")
    if name in VOID:
        status = VOID[name]
    elif status_type.get("completed"):
        status = "finished"
    elif status_type.get("state") == "in":
        status = "live"
    else:
        status = "scheduled"

    match = {
        "id": event["id"],
        "league": league_id,
        "kickoff": event["date"],
        "home": home["team"]["displayName"],
        "away": away["team"]["displayName"],
        "status": status,
    }
    if status == "finished":
        match["homeScore"] = int(home["score"])
        match["awayScore"] = int(away["score"])
        # Uzatma/penaltı ile biten maçta skor 90 dakikayı aşar; uygulama bunu bilmeli.
        if name in NOTES:
            match["note"] = NOTES[name]
    elif status == "live":
        match.update(live_state(comp["status"], home, away))
    return match


def live_state(status, home, away):
    """Oynanan maçın anlık skoru, dakikası ve devresi. Eksik alan maçı düşürmez.

    minute: çekim anındaki dakika; uygulama, verinin yaşını ekleyip devre sonunda durdurur.
    period: 1 ilk yarı, 2 ikinci yarı, 3+ uzatma. paused: devre arası ya da uzatma öncesi ara.
    """
    out = {}
    try:
        out["homeScore"] = int(home["score"])
        out["awayScore"] = int(away["score"])
    except (KeyError, TypeError, ValueError):
        return {}
    digits = ""
    for ch in str(status.get("displayClock", "")):
        if not ch.isdigit():
            break
        digits += ch
    try:
        minute = int(digits) if digits else int(float(status.get("clock", 0)) // 60)
    except (TypeError, ValueError):
        minute = 0
    if minute > 0:
        out["minute"] = min(minute, 130)
    try:
        out["period"] = int(status.get("period", 0))
    except (TypeError, ValueError):
        pass
    name = status.get("type", {}).get("name", "")
    if "HALFTIME" in name or name.startswith("STATUS_END_OF"):
        out["paused"] = True
    return out


def archive(old):
    """Ana dosyadan çıkan maçları başlama ayına göre data/archive/YYYY-AA.json dosyalarına ekler.

    Uygulama bu dosyaları yalnızca eski bir kuponu sonuçlandırması gerektiğinde okur.
    """
    months = {}
    for m in old:
        months.setdefault(m["kickoff"][:7], []).append(m)
    for month, items in months.items():
        path = ARCHIVE / f"{month}.json"
        merged = {m["id"]: m for m in load(path, {"matches": []})["matches"]}
        merged.update((m["id"], m) for m in items)
        save(path, {"matches": sorted(merged.values(), key=lambda m: (m["kickoff"], m["id"]))})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--back", type=int, default=1, help="kaç gün geriye bakılsın")
    ap.add_argument("--ahead", type=int, default=1, help="kaç gün ileriye bakılsın")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    days = [(now + timedelta(days=d)).strftime("%Y%m%d")
            for d in range(-args.back, args.ahead + 1)]

    matches = {m["id"]: m for m in load(MATCHES_FILE, {"matches": []})["matches"]}
    ok = failed = 0
    for league in leagues():
        for day in days:
            try:
                data, _ = get_json(URL.format(league=league["espn"], day=day))
            except Exception as exc:  # tek istek düşerse eldeki veri korunur
                failed += 1
                print(f"HATA {league['id']} {day}: {exc}", file=sys.stderr)
                continue
            ok += 1
            for event in data.get("events", []):
                try:
                    match = parse_event(event, league["id"])
                except Exception as exc:
                    print(f"ATLANDI {league['id']} {event.get('id')}: {exc}", file=sys.stderr)
                    continue
                matches[match["id"]] = match

    if ok == 0:
        sys.exit("Hiçbir istek başarılı olmadı; dosyaya dokunulmadı.")

    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%MZ")
    archive([m for m in matches.values() if m["kickoff"] < cutoff])
    kept = sorted((m for m in matches.values() if m["kickoff"] >= cutoff),
                  key=lambda m: (m["kickoff"], m["id"]))
    changed = save(MATCHES_FILE, {"matches": kept})
    print(f"{ok} istek başarılı, {failed} hatalı, {len(kept)} maç, "
          f"dosya {'güncellendi' if changed else 'aynı'}")


if __name__ == "__main__":
    main()
