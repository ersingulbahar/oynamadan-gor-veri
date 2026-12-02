"""Veri sağlığını denetler; sorun varsa depoda bir GitHub issue açar (ya da açık olana yorum yazar) ve
işi başarısız bitirir. Böylece depo sahibi hem issue bildirimi hem "iş başarısız" e-postası alır.

Sorun sayılanlar:
- ESPN adımı hata verdi (yedek kaynak boşluğu doldurmuş olsa bile bildirilir).
- Bütün kaynaklardan sonra hâlâ sonucu eksik maç var.
- Önümüzdeki günlerde hiç maç yok (fikstür kaynağı çalışmıyor olabilir).
- Firestore yayını ya da başka bir adım hata verdi.

Ortam: GITHUB_TOKEN ve GITHUB_REPOSITORY (issue için), STEP_OUTCOMES ("ad=sonuç,ad=sonuç" biçiminde adım sonuçları),
GITHUB_SERVER_URL ve GITHUB_RUN_ID (bağlantı için), NOTIFY_EVERY_HOURS (aynı sorun için en sık kaç saatte bir
bildirim; iş 10 dakikada bir çalıştığı için gerekir). Bildirim gönderilmeyen çalışma başarılı biter.
Token yoksa yalnızca yazdırır ve başarısız biter.

Kullanım: python scripts/check_health.py
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from common import MATCHES_FILE, load
from fetch_odds import parse_time
from fetch_scores_fallback import stale

TITLE = "Veri sorunu: maç verisi güncellenemiyor"


def problems(matches, now, outcomes):
    found = []
    for name, outcome in outcomes.items():
        if outcome == "failure":
            found.append(f"Adım hata verdi: {name}")
    waiting = stale(matches, now)
    if waiting:
        sample = ", ".join(f"{m['home']} - {m['away']} ({m['kickoff'][:10]})" for m in waiting[:5])
        found.append(f"{len(waiting)} maçın sonucu hiçbir kaynaktan alınamadı: {sample}")
    if matches and not any(m["status"] == "scheduled" and parse_time(m["kickoff"]) > now for m in matches):
        found.append("Yaklaşan maç yok; fikstür kaynağı çalışmıyor olabilir.")
    return found


def api(method, path, token, body=None):
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "User-Agent": "oynamadan-gor-health", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def notify(found, token, repo):
    """Açık bir sorun kaydı varsa ona yorum yazar, yoksa yenisini açar; depo sahibini anar.

    Açık kayıt yakın zamanda güncellendiyse yeniden yazmaz ve False döndürür.
    """
    owner = repo.split("/")[0]
    run = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    text = (f"@{owner} veri güncellemesinde sorun var ({datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC):\n\n"
            + "\n".join(f"- {line}" for line in found) + f"\n\nÇalışma: {run}")
    query = urllib.parse.quote(f'repo:{repo} is:issue is:open in:title "{TITLE}"')
    items = api("GET", f"/search/issues?q={query}", token).get("items", [])
    quiet = timedelta(hours=float(os.environ.get("NOTIFY_EVERY_HOURS", "0") or 0))
    if items and quiet and datetime.now(timezone.utc) - parse_time(items[0]["updated_at"]) < quiet:
        print(f"Açık kayıt #{items[0]['number']} yakın zamanda güncellendi; yeniden bildirilmedi.")
        return False
    if items:
        api("POST", f"/repos/{repo}/issues/{items[0]['number']}/comments", token, {"body": text})
        print(f"Açık kayda yorum yazıldı: #{items[0]['number']}")
    else:
        issue = api("POST", f"/repos/{repo}/issues", token, {"title": TITLE, "body": text})
        print(f"Sorun kaydı açıldı: #{issue['number']}")
    return True


def main():
    outcomes = dict(pair.split("=", 1) for pair in os.environ.get("STEP_OUTCOMES", "").split(",") if "=" in pair)
    found = problems(load(MATCHES_FILE, {"matches": []})["matches"], datetime.now(timezone.utc), outcomes)
    if not found:
        print("Veri sağlıklı.")
        return
    for line in found:
        print("SORUN:", line)
    token, repo = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    told = True
    if token and repo:
        try:
            told = notify(found, token, repo)
        except Exception as exc:
            print(f"Bildirim gönderilemedi: {type(exc).__name__}: {exc}", file=sys.stderr)
    # Bildirim az önce yapıldıysa bu çalışma başarılı biter; yoksa her 10 dakikada bir "iş başarısız" e-postası giderdi.
    sys.exit(1 if told else 0)


if __name__ == "__main__":
    main()
