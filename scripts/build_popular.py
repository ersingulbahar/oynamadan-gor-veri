"""Paylaşılan kuponları ve oy sayılarını Firestore'dan derleyip data/popular.json yazar.

Uygulama popüler listeyi bu tek dosyadan okur; binlerce kullanıcı veritabanını
tek tek sorgulamaz. Sayılar burada hesaplandığı için istemci onları değiştiremez.

Az okuma için artımlı çalışır: yalnızca son çalışmadan beri gelen kupon ve oylar
okunur, sayısı değişen kuponlar yeniden sayılır (sayım sorgusu ~1 okuma tutar).

Kimlik: yayın adımıyla aynı kısa ömürlü Google belirteci kullanılır (publish_firestore.access_token).
Veritabanında App Check zorunlu olduğu için kimliksiz okuma reddedilir; belirteçli sunucu
isteği App Check'ten muaftır. FIREBASE_PROJECT_ID tanımlı değilse adım atlanır.
"""
import os
import sys
import urllib.error
from datetime import datetime, timedelta, timezone

from common import DATA, get_json, load, post_json, save
from publish_firestore import access_token

POPULAR_FILE = DATA / "popular.json"
KEEP_DAYS = 7       # liste "bu hafta"yı gösterir
OVERLAP = 120       # saniye; imleçten biraz geriden okunur ki sınırdaki kayıt kaçmasın
PAGE = 300
REACTIONS = ("tutar", "yatar", "riskli")
MAX_STAKE = 1_000_000


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(text):
    # Firestore nanosaniye verebilir; Python 3.10 en fazla mikrosaniye okur.
    head, _, frac = text.rstrip("Z").partition(".")
    return datetime.strptime(head, "%Y-%m-%dT%H:%M:%S").replace(
        tzinfo=timezone.utc, microsecond=int((frac + "000000")[:6]))


def decode(value):
    """Firestore REST'in tipli değerini düz Python değerine çevirir."""
    kind, raw = next(iter(value.items()))
    if kind == "integerValue":
        return int(raw)
    if kind == "arrayValue":
        return [decode(v) for v in raw.get("values", [])]
    if kind == "mapValue":
        return {k: decode(v) for k, v in raw.get("fields", {}).items()}
    if kind == "nullValue":
        return None
    return raw  # string, double, boolean, timestamp


class Firestore:
    def __init__(self, project, key="", token=""):
        self.token = token
        self.base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents"
        self.suffix = f"?key={key}" if key else ""
        self.reads = 0

    def changed_since(self, collection, field, since, group=False):
        """field > since olan belgeleri eskiden yeniye, sayfa sayfa döndürür."""
        out, cursor = [], since
        while True:
            query = {
                "from": [{"collectionId": collection, "allDescendants": group}],
                "where": {"fieldFilter": {"field": {"fieldPath": field}, "op": "GREATER_THAN",
                                          "value": {"timestampValue": cursor}}},
                "orderBy": [{"field": {"fieldPath": field}, "direction": "ASCENDING"}],
                "limit": PAGE,
            }
            rows = post_json(f"{self.base}:runQuery{self.suffix}", {"structuredQuery": query}, token=self.token)
            docs = [r["document"] for r in rows if "document" in r]
            self.reads += max(1, len(docs))
            out += docs
            if len(docs) < PAGE:
                return out
            cursor = docs[-1]["fields"][field]["timestampValue"]

    def count(self, coupon_id, field, value):
        body = {"structuredAggregationQuery": {
            "structuredQuery": {
                "from": [{"collectionId": "votes"}],
                "where": {"fieldFilter": {"field": {"fieldPath": field}, "op": "EQUAL", "value": value}},
            },
            "aggregations": [{"alias": "n", "count": {}}],
        }}
        rows = post_json(f"{self.base}/coupons/{coupon_id}:runAggregationQuery{self.suffix}", body, token=self.token)
        self.reads += 1
        return int(rows[0]["result"]["aggregateFields"]["n"]["integerValue"])

    def coupon(self, coupon_id):
        try:
            doc, _ = get_json(f"{self.base}/coupons/{coupon_id}{self.suffix}", token=self.token)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # sahibi silmiş
                return None
            raise
        self.reads += 1
        return doc


def to_coupon(doc):
    f = {k: decode(v) for k, v in doc["fields"].items()}
    picks = [{"m": str(p["m"]), "p": p["p"], "o": float(p["o"])} for p in f["picks"]]
    if not picks or any(p["p"] not in ("home", "draw", "away") for p in picks):
        raise ValueError("geçersiz seçim")
    odds = 1.0
    for p in picks:
        odds *= p["o"]
    try:  # sanal tutar; eski sürümler göndermez
        stake = max(0, min(int(f.get("stake", 0)), MAX_STAKE))
    except (TypeError, ValueError):
        stake = 0
    return {"id": doc["name"].rsplit("/", 1)[1], "name": str(f["name"]), "picks": picks,
            "odds": round(odds, 2), "stake": stake, "createdAt": iso(parse_time(f["createdAt"])),
            "likes": 0, "tutar": 0, "yatar": 0, "riskli": 0, "copies": 0}


def match_stats(coupons):
    """Maç başına: her sonucu kaç kişi oynadı ve o maçı içeren kuponlara toplam kaç sanal para yazıldı.

    Aynı kişinin aynı maça birden çok kuponu bir kişi sayılır (son kuponundaki seçimiyle).
    """
    people, stakes = {}, {}
    for c in sorted(coupons, key=lambda c: (c["createdAt"], c["id"])):
        for m in {p["m"]: p for p in c["picks"]}.values():
            people.setdefault(m["m"], {})[c["name"]] = m["p"]
            stakes[m["m"]] = stakes.get(m["m"], 0) + c.get("stake", 0)
    out = {}
    for mid in sorted(people):
        picks = list(people[mid].values())
        out[mid] = {"home": picks.count("home"), "draw": picks.count("draw"),
                    "away": picks.count("away"), "stake": stakes[mid]}
    return out


def score(c):
    return c["likes"] + c["tutar"] + c["yatar"] + c["riskli"] + 2 * c["copies"]


def build(db, state, now):
    """state: önceki popular.json içeriği. Yeni içeriği döndürür."""
    week_ago = iso(now - timedelta(days=KEEP_DAYS))
    cursor = state.get("cursor") or week_ago
    since = iso(max(parse_time(cursor) - timedelta(seconds=OVERLAP), parse_time(week_ago)))
    coupons = {c["id"]: c for c in state.get("coupons", [])}
    newest = cursor

    for doc in db.changed_since("coupons", "createdAt", since):
        try:
            c = to_coupon(doc)
        except Exception as exc:
            print(f"ATLANDI kupon {doc.get('name')}: {exc}", file=sys.stderr)
            continue
        coupons.setdefault(c["id"], c)
        newest = max(newest, c["createdAt"])

    touched = set()
    for doc in db.changed_since("votes", "updatedAt", since, group=True):
        touched.add(doc["name"].split("/")[-3])  # .../coupons/{id}/votes/{uid}
        newest = max(newest, iso(parse_time(doc["fields"]["updatedAt"]["timestampValue"])))

    for cid in sorted(touched):
        if cid not in coupons:
            doc = db.coupon(cid)
            if doc is None:
                continue
            try:
                coupons[cid] = to_coupon(doc)
            except Exception as exc:
                print(f"ATLANDI kupon {cid}: {exc}", file=sys.stderr)
                continue
        c = coupons[cid]
        c["likes"] = db.count(cid, "like", {"booleanValue": True})
        c["copies"] = db.count(cid, "copied", {"booleanValue": True})
        for r in REACTIONS:
            c[r] = db.count(cid, "reaction", {"stringValue": r})

    kept = sorted((c for c in coupons.values() if c["createdAt"] >= week_ago),
                  key=lambda c: (-score(c), c["createdAt"], c["id"]))
    return {"cursor": newest, "coupons": kept, "stats": match_stats(kept)}


def main():
    project = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
    if not project:
        print("FIREBASE_PROJECT_ID tanımlı değil; popüler liste atlandı.")
        return
    token = access_token()
    if not token:
        if os.environ.get("GITHUB_ACTIONS"):
            sys.exit("Firestore kimliği alınamadı; popüler liste derlenemedi.")
        print("Firestore kimliği yok; kimliksiz okunuyor (App Check zorunluysa reddedilir).")
    db = Firestore(project, os.environ.get("FIREBASE_API_KEY", "").strip(), token)
    state = load(POPULAR_FILE, {})
    result = build(db, state, datetime.now(timezone.utc))
    changed = save(POPULAR_FILE, result)
    print(f"{len(result['coupons'])} kupon, {db.reads} okuma, "
          f"dosya {'güncellendi' if changed else 'aynı'}")


if __name__ == "__main__":
    main()
