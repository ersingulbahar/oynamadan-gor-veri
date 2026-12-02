"""build_popular.py için ağsız sınama: python scripts/test_build_popular.py"""
from datetime import datetime, timezone

import build_popular as bp

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def ts(text):
    return {"timestampValue": text}


def coupon_doc(cid, created, picks=(("401", "home", 1.5), ("402", "draw", 3)), name="trabzonspor61", stake=None):
    values = [{"mapValue": {"fields": {
        "m": {"stringValue": m}, "p": {"stringValue": p},
        "o": {"integerValue": str(o)} if isinstance(o, int) else {"doubleValue": o},
    }}} for m, p, o in picks]
    doc = {"name": f"projects/x/databases/(default)/documents/coupons/{cid}", "fields": {
        "uid": {"stringValue": "u"}, "name": {"stringValue": name},
        "picks": {"arrayValue": {"values": values}}, "odds": {"doubleValue": 99.0},
        "createdAt": ts(created)}}
    if stake is not None:
        doc["fields"]["stake"] = {"integerValue": str(stake)}
    return doc


def vote_doc(cid, uid, updated):
    return {"name": f"projects/x/databases/(default)/documents/coupons/{cid}/votes/{uid}",
            "fields": {"updatedAt": ts(updated)}}


class FakeDb:
    def __init__(self, coupons, votes, counts):
        self.coupons, self.votes, self.counts, self.counted = coupons, votes, counts, []

    def changed_since(self, collection, field, since, group=False):
        docs = self.coupons if collection == "coupons" else self.votes
        return [d for d in docs if bp.iso(bp.parse_time(d["fields"][field]["timestampValue"])) > since]

    def count(self, cid, field, value):
        self.counted.append(cid)
        key = value.get("stringValue", field)
        return self.counts.get(cid, {}).get(key, 0)

    def coupon(self, cid):
        return next((d for d in self.coupons if d["name"].endswith("/" + cid)), None)


def main():
    db = FakeDb(
        coupons=[coupon_doc("a", "2026-11-30T10:00:00.5Z"), coupon_doc("b", "2026-11-30T11:00:00Z"),
                 coupon_doc("old", "2026-11-01T00:00:00Z"),
                 coupon_doc("bad", "2026-11-30T12:00:00Z", picks=(("401", "hack", 2.0),))],
        votes=[vote_doc("b", "u1", "2026-11-30T11:30:00.123456789Z"), vote_doc("gone", "u2", "2026-11-30T11:40:00Z")],
        counts={"b": {"like": 7, "copied": 2, "tutar": 3, "riskli": 1}},
    )
    out = bp.build(db, {}, NOW)
    ids = [c["id"] for c in out["coupons"]]
    assert ids == ["b", "a"], ids                       # puana göre sıralı; eski ve bozuk kupon yok
    b = out["coupons"][0]
    assert (b["likes"], b["copies"], b["tutar"], b["yatar"], b["riskli"]) == (7, 2, 3, 0, 1), b
    assert b["odds"] == 4.5, b                           # oran seçimlerden yeniden hesaplanır
    assert set(db.counted) == {"b"}, db.counted         # yalnızca oyu değişen kupon sayılır
    assert out["cursor"] == "2026-11-30T11:40:00.000000Z", out["cursor"]  # bozuk kupon imleci ilerletmez
    # Aynı kişinin iki kuponu bir kişi sayılır; tutarı olmayan eski kupon 0 sayılır.
    assert out["stats"]["401"] == {"home": 1, "draw": 0, "away": 0, "stake": 0}, out["stats"]

    # İstatistik: iki kişi, biri fikir değiştirmiş; tutarlar toplanır, sınır aşan tutar kırpılır.
    stat_db = FakeDb(coupons=[
        coupon_doc("s1", "2026-11-30T10:00:00Z", picks=(("9", "home", 2.0),), name="ali12", stake=100),
        coupon_doc("s2", "2026-11-30T10:05:00Z", picks=(("9", "away", 2.0),), name="ali12", stake=200),
        coupon_doc("s3", "2026-11-30T10:06:00Z", picks=(("9", "draw", 3.0),), name="veli34", stake=10 ** 9),
    ], votes=[], counts={})
    stats = bp.build(stat_db, {}, NOW)["stats"]
    assert stats == {"9": {"home": 0, "draw": 1, "away": 1, "stake": 300 + bp.MAX_STAKE}}, stats

    # Yeni bir şey yokken ikinci çalışma aynı içeriği üretir (gereksiz commit olmaz).
    db.counted.clear()
    again = bp.build(db, out, NOW)
    assert again == out, again
    assert not db.counted or set(db.counted) <= {"b"}

    # Sonradan gelen oy yalnızca o kuponu yeniden saydırır.
    db.votes.append(vote_doc("a", "u3", "2026-12-01T11:59:00Z"))
    db.counts["a"] = {"like": 50}
    db.counted.clear()
    third = bp.build(db, out, NOW)
    assert [c["id"] for c in third["coupons"]] == ["a", "b"], third
    assert set(db.counted) == {"a"}, db.counted
    print("tamam")


if __name__ == "__main__":
    main()
