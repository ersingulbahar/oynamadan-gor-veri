# Oynamadan Gör - veri

"Oynamadan Gör" uygulamasının maç, oran ve popüler kupon verisini toplayan betikler ve zamanlanmış işler.
Uygulamanın kendisi bu depoda değildir.

## Ne yapar

| İş | Sıklık | Betikler |
|---|---|---|
| Sonuçlar ve oy sayımı | 10 dakikada bir | `fetch_matches.py`, `fetch_scores_fallback.py`, `build_popular.py` |
| Fikstür ve oranlar | Günde bir (05:15 UTC) | `fetch_matches.py`, `fetch_odds.py` |

Her çalışma değişen veriyi `data/` klasörüne ve Firestore'daki `public/…` belgelerine yazar, ardından
`check_health.py` ile veriyi denetler. Sorun varsa "Veri sorunu" başlıklı bir kayıt açılır (aynı sorun için en çok 6 saatte bir).

## Kaynaklar

- Fikstür ve sonuçlar: ESPN'in anahtarsız skor ucu (resmi bir API değildir).
- Yedek sonuç kaynakları, sırayla: API-Football (`API_FOOTBALL_KEY`), The Odds API sonuç ucu (`ODDS_API_KEY`).
  Yalnızca sonucu gelmesi gerekirken gelmemiş maç varken kullanılırlar.
- Oranlar: The Odds API (`ODDS_API_KEY`). Bahis sitelerinin ortalaması saklanır; hiçbir sitenin adı yer almaz.

Anahtarlar depo ayarlarındaki Actions secret'larında durur; kodda ve kayıtlarda yer almaz.
Firestore'a yazma, saklanan anahtar olmadan, GitHub'ın kısa ömürlü kimlik belgesiyle yapılır
(Workload Identity Federation; Google tarafı yalnızca bu deponun `main` dalını tanır).

## Sınama

```
python scripts/test_build_popular.py
python scripts/test_fetch_scores_fallback.py
```
