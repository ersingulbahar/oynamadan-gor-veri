"""data/ altındaki dosyaları Firestore'da tek belgeler olarak yayınlar: public/matches,
public/odds, public/popular. Uygulama açılışta bu belgeleri okur (belge başına 1 okuma).
Aylık arşiv dosyaları (data/archive/2026-10.json) public/archive-2026-10 olarak yazılır.

Varsayılan olarak yalnızca bu çalışmada değişen dosyalar yazılır (git'e göre);
--all hepsini yazar.

Kimlik: GitHub Actions'ta saklanan anahtar yoktur. İş, GitHub'ın verdiği kısa ömürlü
kimlik belgesini Google'da erişim belirtecine çevirir (Workload Identity Federation);
Google tarafı yalnızca bu deponun main dalını tanır. Yerelde FIRESTORE_TOKEN verilebilir.
Hiçbiri yoksa adım atlanır.

Kullanım: python scripts/publish_firestore.py [--all]
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import urllib.error
import urllib.parse
import urllib.request

from common import DATA, ROOT, load, post_json

NAMES = ("matches", "odds", "popular")
MAX_BYTES = 900_000  # Firestore belge sınırı 1 MiB


def documents():
    """Belge adı -> dosya."""
    docs = {n: DATA / f"{n}.json" for n in NAMES}
    for path in sorted((DATA / "archive").glob("*.json")):
        docs["archive-" + path.stem] = path
    return docs


def changed(docs):
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", "data"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return {n: p for n, p in docs.items() if p.relative_to(ROOT).as_posix() in out}


def access_token():
    token = os.environ.get("FIRESTORE_TOKEN", "").strip()
    if token:
        return token
    provider = os.environ.get("GCP_WIF_PROVIDER", "").strip()
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
    if not (provider and url and bearer):
        return ""
    # 1) GitHub'dan bu çalıştırmaya özel kimlik belgesi
    req = urllib.request.Request(url + "&audience=" + urllib.parse.quote(provider, safe=""),
                                 headers={"Authorization": "Bearer " + bearer})
    with urllib.request.urlopen(req, timeout=20) as resp:
        id_token = json.loads(resp.read())["value"]
    # 2) Google'da kısa ömürlü erişim belirtecine çevir
    out = post_json("https://sts.googleapis.com/v1/token", {
        "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
        "audience": provider,
        "scope": "https://www.googleapis.com/auth/datastore",
        "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
        "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
        "subjectToken": id_token,
    })
    return out["access_token"]


def main():
    project = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
    token = access_token() if project else ""
    if not token:
        print("Firestore kimliği yok; yayın atlandı.")
        return
    names = documents() if "--all" in sys.argv else changed(documents())
    base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents/public/"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name, path in names.items():
        if not path.exists():
            continue
        text = json.dumps(load(path, None), ensure_ascii=False, separators=(",", ":"))
        size = len(text.encode("utf-8"))
        if size > MAX_BYTES:
            sys.exit(f"{name}: {size} bayt, tek belgeye sığmıyor.")
        # json alanı dizinlenmez sayılır: 1500 bayttan uzun metinler sorgulanamaz, yalnızca okunur.
        try:
            post_json(base + name, {"fields": {"json": {"stringValue": text},
                                               "updatedAt": {"timestampValue": now}}},
                      method="PATCH", token=token)
        except urllib.error.HTTPError as exc:
            # İş burada durur ve veri commit edilmez; sonraki çalışma ikisini birlikte yeniden dener.
            sys.exit(f"public/{name} yazılamadı: HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:500]}")
        print(f"public/{name} yazıldı ({size} bayt)")
    if not names:
        print("Değişen dosya yok; Firestore'a yazılmadı.")


if __name__ == "__main__":
    main()
