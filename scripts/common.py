"""Betiklerin ortak yardımcıları: HTTP, JSON okuma/yazma, lig listesi."""
import gzip
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MATCHES_FILE = DATA / "matches.json"
ODDS_FILE = DATA / "odds.json"


def leagues():
    return json.loads((ROOT / "scripts" / "leagues.json").read_text(encoding="utf-8"))


def get_json(url, timeout=20, token=""):
    headers = {"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return json.loads(body), resp.headers


def post_json(url, body, timeout=20, method="POST", token=""):
    headers = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers=headers, method=method,
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def load(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save(path, obj):
    """Sadece içerik değiştiyse yazar; değişip değişmediğini döndürür.

    Dosyaya zaman damgası konmaz: veri aynıysa dosya da aynı kalır,
    böylece gereksiz commit ve yayın tetiklenmez.
    """
    text = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True
