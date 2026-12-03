"""Günlük veri raporu: son 24 saatte maç, oran ve sonuç verisi güncellendi mi?

Kullanım: python scripts/gunluk_rapor.py [--saat 24] [--veri ../oynamadan-gor-veri]
Aynı dosya veri deposunda rapor/gunluk_rapor.py olarak da durur; oradaki "Günlük rapor" işi her gün çalıştırır
ve çıktıyı "rapor" etiketli, kapalı bir kayıt olarak bırakır.
Kaynaklar: veri deposunun (herkese açık) yerel kopyasındaki origin/main geçmişi ve
GitHub'ın anahtarsız Actions/Issues uçları. Hiçbir şeyi değiştirmez; yalnızca `git fetch` yapar.
Saatler Türkiye saatiyle (TSİ, UTC+3) yazılır.
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

DEPO = "ersingulbahar/oynamadan-gor-veri"
TSI = timezone(timedelta(hours=3))
GEC_SONUC = timedelta(hours=3)  # başlamasından bu kadar sonra hâlâ bitmemiş maç "sonucu gecikmiş" sayılır


def git(veri, *args):
    return subprocess.run(["git", "-C", veri, *args], capture_output=True, text=True, encoding="utf-8").stdout


def dosya(veri, commit, yol):
    metin = git(veri, "show", "%s:%s" % (commit, yol))
    return json.loads(metin) if metin.strip() else {}


def api(yol):
    basliklar = {"Accept": "application/vnd.github+json", "User-Agent": "gunluk-rapor"}
    if os.environ.get("GITHUB_TOKEN"):  # Actions içinde: anahtarsız isteklerin saatlik sınırına takılmamak için
        basliklar["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    istek = urllib.request.Request("https://api.github.com/repos/%s/%s" % (DEPO, yol), headers=basliklar)
    with urllib.request.urlopen(istek, timeout=30) as yanit:
        return json.load(yanit)


def zaman(metin):
    return datetime.fromisoformat(metin.replace("Z", "+00:00"))


def saat(an):
    return an.astimezone(TSI).strftime("%d.%m %H:%M")


def calismalar(baslangic):
    """Pencere içindeki Actions çalışmaları (yeni olandan eskiye)."""
    hepsi, sayfa = [], 1
    while sayfa <= 6:
        veri = api("actions/runs?per_page=100&page=%d&created=%%3E%s" % (sayfa, baslangic.strftime("%Y-%m-%dT%H:%M:%SZ")))
        parca = veri.get("workflow_runs", [])
        hepsi += parca
        if len(parca) < 100:
            break
        sayfa += 1
    return hepsi


def is_ozeti(ad, liste, simdi, beklenen_dk=None):
    satirlar = ["### %s" % ad]
    if not liste:
        return satirlar + ["- **Hiç çalışmadı.**", ""]
    biten = [c for c in liste if c["status"] == "completed"]
    basarili = [c for c in biten if c["conclusion"] == "success"]
    hatali = [c for c in biten if c["conclusion"] not in ("success", "skipped", "cancelled")]
    anlar = sorted(zaman(c["created_at"]) for c in liste)
    satirlar.append("- %d kez çalıştı: %d başarılı, %d hatalı. İlk %s, son %s."
                    % (len(liste), len(basarili), len(hatali), saat(anlar[0]), saat(anlar[-1])))
    if beklenen_dk:
        aralar = [(b - a).total_seconds() / 60 for a, b in zip(anlar, anlar[1:])] + [(simdi - anlar[-1]).total_seconds() / 60]
        en_uzun = max(aralar)
        not_ = " (beklenen %d dk)" % beklenen_dk if en_uzun > beklenen_dk * 2.5 else ""
        satirlar.append("- İki çalışma arasındaki en uzun boşluk: %d dk%s." % (round(en_uzun), not_))
    for c in hatali[:5]:
        satirlar.append("- Hatalı: %s, %s" % (saat(zaman(c["created_at"])), c["html_url"]))
    return satirlar + [""]


def rapor(veri, saat_sayisi):
    simdi = datetime.now(timezone.utc)
    baslangic = simdi - timedelta(hours=saat_sayisi)
    git(veri, "fetch", "-q", "origin", "main")
    if git(veri, "rev-parse", "--is-shallow-repository").strip() == "true":
        git(veri, "fetch", "-q", "--unshallow", "origin", "main")  # sığ kopyada geçmiş yoktur; rapor geçmişe bakar

    # Pencere içindeki veri kayıtları (eskiden yeniye) ve her birinin değiştirdiği dosyalar.
    kayitlar = []
    cikti = git(veri, "log", "origin/main", "--since=%s" % baslangic.isoformat(), "--reverse",
                "--name-only", "--format=@%H|%cI|%s", "--", "data")
    for satir in cikti.splitlines():
        if satir.startswith("@"):
            h, an, konu = satir[1:].split("|", 2)
            kayitlar.append({"h": h, "an": zaman(an), "konu": konu, "dosyalar": set()})
        elif satir.strip() and kayitlar:
            kayitlar[-1]["dosyalar"].add(satir.strip())
    onceki = git(veri, "rev-list", "-1", "--before=%s" % baslangic.isoformat(), "origin/main").strip()

    eski = {m["id"]: m for m in dosya(veri, onceki, "data/matches.json").get("matches", [])} if onceki else {}
    yeni = {m["id"]: m for m in dosya(veri, "origin/main", "data/matches.json").get("matches", [])}
    oranlar = dosya(veri, "origin/main", "data/odds.json").get("odds", {})
    eski_oranlar = dosya(veri, onceki, "data/odds.json").get("odds", {}) if onceki else {}
    populer = dosya(veri, "origin/main", "data/popular.json")

    eklenen = [m for i, m in yeni.items() if i not in eski]
    cikan = [m for i, m in eski.items() if i not in yeni]
    biten = [m for i, m in yeni.items() if m.get("status") == "finished" and eski.get(i, {}).get("status") != "finished" and i in eski]
    gelecek = [m for m in yeni.values() if m.get("status") == "scheduled" and zaman(m["kickoff"]) > simdi]
    canli = [m for m in yeni.values() if m.get("status") == "live"]
    geciken = [m for m in yeni.values() if m.get("status") != "finished" and zaman(m["kickoff"]) + GEC_SONUC < simdi]
    oranli = [m for m in gelecek if m["id"] in oranlar]
    oran_degisen = sum(1 for i, o in oranlar.items() if eski_oranlar.get(i) != o)

    fikstur = [k for k in kayitlar if k["konu"].startswith("Fikstür")]
    mac_kayit = [k for k in kayitlar if "data/matches.json" in k["dosyalar"]]
    populer_kayit = [k for k in kayitlar if "data/popular.json" in k["dosyalar"]]

    try:
        tum = calismalar(baslangic)
        sorunlar = [s for s in api("issues?state=open&per_page=20") if "pull_request" not in s
                    and not any(e["name"] == "rapor" for e in s.get("labels", []))]  # raporun kendi kayıtları sorun değildir
        api_hata = None
    except Exception as hata:  # ağ yoksa ya da istek sınırı dolduysa raporun kalanı yine yazılır
        tum, sorunlar, api_hata = [], [], str(hata)
    gunluk = [c for c in tum if c["path"].endswith("gunluk.yml")]
    sonuc = [c for c in tum if c["path"].endswith("veri.yml")]

    s = ["# Oynamadan Gör günlük veri raporu", "",
         "%s – %s (TSİ), son %d saat" % (saat(baslangic), saat(simdi), saat_sayisi), ""]

    uyarilar = []
    if not fikstur and saat_sayisi >= 24:
        uyarilar.append("Fikstür ve oranlar bu sürede **güncellenmedi**.")
    if geciken:
        uyarilar.append("%d maçın sonucu gecikmiş (başlayalı 3 saati geçti, hâlâ bitmedi)." % len(geciken))
    if sorunlar:
        uyarilar.append("%d açık sorun kaydı var." % len(sorunlar))
    anlar = sorted(zaman(c["created_at"]) for c in sonuc)
    if anlar:
        bosluk = max([(y - x).total_seconds() / 60 for x, y in zip(anlar, anlar[1:])] + [(simdi - anlar[-1]).total_seconds() / 60])
        if bosluk > 30:
            uyarilar.append("Sonuç işi bir ara %d dakika çalışmadı (beklenen 10 dk)." % round(bosluk))
    elif not api_hata:
        uyarilar.append("Sonuç işi bu sürede **hiç çalışmadı**.")
    hatali = [c for c in tum if c["status"] == "completed" and c["conclusion"] not in ("success", "skipped", "cancelled")]
    if hatali:
        uyarilar.append("%d çalışma hatayla bitti." % len(hatali))
    if api_hata:
        uyarilar.append("GitHub'dan çalışma listesi alınamadı: %s" % api_hata)
    s += ["## Özet", ""]
    s += ["- " + u for u in uyarilar] if uyarilar else ["- Sorun görünmüyor."]
    s += [""]

    s += ["## Maçlar ve oranlar (günde bir)", ""]
    if fikstur:
        s.append("- Güncellendi: %s." % ", ".join(saat(k["an"]) for k in fikstur))
    else:
        s.append("- Bu sürede fikstür kaydı yok.")
    s.append("- Listede %d maç var: %d oynanacak, %d canlı, %d bitmiş." %
             (len(yeni), len(gelecek), len(canli), sum(1 for m in yeni.values() if m.get("status") == "finished")))
    s.append("- Oynanacak %d maçın %d tanesinde oran var." % (len(gelecek), len(oranli)))
    if eski:
        s.append("- Yeni gelen maç: %d. Listeden çıkan: %d. Oranı değişen ya da yeni gelen maç: %d." %
                 (len(eklenen), len(cikan), oran_degisen))
    else:
        s.append("- Dönemin başında kayıtlı veri yok; yeni gelen/çıkan karşılaştırması yapılamadı.")
    s.append("")

    s += ["## Sonuçlar (10 dakikada bir)", ""]
    s.append("- Maç verisi %d kez değişti%s." % (len(mac_kayit), (", son değişiklik %s" % saat(mac_kayit[-1]["an"])) if mac_kayit else ""))
    s.append("- Sonuçlanan maç: %d." % len(biten))
    for m in sorted(biten, key=lambda m: m["kickoff"])[:25]:
        s.append("  - %s %s–%s %s (%s)" % (m["home"], m.get("homeScore"), m.get("awayScore"), m["away"], m["league"]))
    for m in geciken[:10]:
        s.append("  - Sonucu gecikmiş: %s – %s, başlama %s" % (m["home"], m["away"], saat(zaman(m["kickoff"]))))
    s.append("")

    s += ["## Popüler kuponlar", ""]
    s.append("- Liste %d kez güncellendi. Şu an %d kupon, %d maçta istatistik var." %
             (len(populer_kayit), len(populer.get("coupons", [])), len(populer.get("stats", {}))))
    s.append("")

    s += ["## Zamanlanmış işler", ""]
    s += is_ozeti("Fikstür ve oranlar", gunluk, simdi)
    s += is_ozeti("Sonuçlar ve oylar", sonuc, simdi, beklenen_dk=10)
    if sorunlar:
        s += ["### Açık sorun kayıtları"] + ["- %s (%s) %s" % (x["title"], saat(zaman(x["created_at"])), x["html_url"]) for x in sorunlar] + [""]
    return "\n".join(s)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--saat", type=int, default=24)
    burasi = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--veri", default=os.path.join(burasi, "..", "..", "oynamadan-gor-veri"))
    a = ap.parse_args()
    if os.path.isfile(os.path.join(burasi, "..", "data", "matches.json")):
        a.veri = os.path.join(burasi, "..")  # betik veri deposunun içinden çalışıyor
    if not os.path.isdir(os.path.join(a.veri, ".git")):
        # Yerel kopya yoksa (örneğin bulutta çalışırken) herkese açık depo geçici bir klasöre alınır.
        import tempfile
        a.veri = os.path.join(tempfile.gettempdir(), "oynamadan-gor-veri")
        if not os.path.isdir(os.path.join(a.veri, ".git")):
            subprocess.run(["git", "clone", "-q", "https://github.com/%s.git" % DEPO, a.veri], check=True)
    sys.stdout.reconfigure(encoding="utf-8")
    print(rapor(a.veri, a.saat))
