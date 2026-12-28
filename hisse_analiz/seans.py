"""Gece ve açılış öncesi (ya da kapanış sonrası) fiyatların son kapanışa göre değişimi.

Bu fiyatlar düşük hacimle oluşur ve açılışta tersine dönebilir; hisse puanını değiştirmez.
"""
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=1d&interval=5m&includePrePost=true"
JUMP_WINDOW = timedelta(minutes=30)
MARKETS = {"ES=F": "S&P 500 vadeli", "NQ=F": "Nasdaq 100 vadeli", "^VIX": "VIX", "BZ=F": "Petrol, Brent",
           "DX-Y.NYB": "Dolar endeksi", "GC=F": "Altın", "^N225": "Japonya, Nikkei", "^KS11": "Güney Kore, KOSPI",
           "^HSI": "Hong Kong, Hang Seng", "^STOXX50E": "Avrupa, Euro Stoxx 50"}


@dataclass(frozen=True)
class Quote:
    last: float
    base: float      # son normal seans kapanışı; vadeli ve endekste önceki kapanış
    when: datetime

    @property
    def change(self) -> float:
        return self.last / self.base - 1


def parse(payload: dict, is_stock: bool) -> Quote | None:
    """Hissede normal seans kapanışından sonra işlem yoksa None döner."""
    r = payload["chart"]["result"][0]
    meta = r["meta"]
    if not is_stock:
        base = meta.get("previousClose") or meta.get("chartPreviousClose")
        if not base:
            return None
        return Quote(meta["regularMarketPrice"], base,
                     datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc))
    closes = r["indicators"]["quote"][0].get("close") or []
    after = [(t, c) for t, c in zip(r.get("timestamp") or [], closes)
             if c is not None and t > meta["regularMarketTime"]]
    if not after:
        return None
    t, price = after[-1]
    return Quote(price, meta["regularMarketPrice"], datetime.fromtimestamp(t, timezone.utc))


def _download(ticker: str) -> dict:
    req = urllib.request.Request(URL.format(urllib.parse.quote(ticker)), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch(ticker: str) -> Quote | None:
    return parse(_download(ticker), ticker not in MARKETS)


def sharpest_move(payload: dict) -> tuple[datetime, datetime, float] | None:
    """Günün en sert yarım saatlik hareketi: (başlangıç, bitiş, değişim). O saatte çıkan haberi aramak içindir."""
    r = payload["chart"]["result"][0]
    closes = r["indicators"]["quote"][0].get("close") or []
    points = [(datetime.fromtimestamp(t, timezone.utc), c) for t, c in zip(r.get("timestamp") or [], closes) if c]
    moves = [(t0, t1, c1 / c0 - 1) for i, (t0, c0) in enumerate(points)
             for t1, c1 in points[i + 1:] if t1 - t0 <= JUMP_WINDOW]
    return max(moves, key=lambda m: abs(m[2]), default=None)


def fetch_sharpest_move() -> tuple[datetime, datetime, float] | None:
    return sharpest_move(_download("NQ=F"))


def fetch_all(tickers: list[str]) -> tuple[dict[str, Quote | None], dict[str, str]]:
    def one(t):
        try:
            return t, fetch(t), None
        except Exception as exc:
            return t, None, f"{type(exc).__name__}: {exc}"
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(one, tickers))
    return {t: q for t, q, e in rows if not e}, {t: e for t, _, e in rows if e}


def sector_medians(sectors, quotes) -> list[tuple[str, float, int, int]]:
    """(sektör, ortanca değişim, işlem gören, toplam), en çok düşenden başlayarak."""
    out = []
    for s in sectors:
        moves = [q.change for t in s.stocks if (q := quotes.get(t))]
        if moves:
            out.append((s.name, median(moves), len(moves), len(s.stocks)))
    return sorted(out, key=lambda r: r[1])
