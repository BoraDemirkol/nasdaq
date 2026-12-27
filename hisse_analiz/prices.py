"""Yahoo Finance günlük kapanışları. Kişisel kullanım içindir."""
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1={}&period2={}&interval=1d&events=split"


@dataclass
class Prices:
    days: list[date]
    closes: list[float]
    splits: list[tuple[date, float]] = field(default_factory=list)

    @property
    def last(self) -> float:
        return self.closes[-1]

    def on_or_before(self, day: date) -> float | None:
        found = None
        for d, c in zip(self.days, self.closes):
            if d > day:
                break
            found = c
        return found

    def split_factor_since(self, day: date) -> float:
        """Bilanço tarihinden sonraki bölünmeler; hisse sayısını güncel fiyata uydurur."""
        factor = 1.0
        for d, ratio in self.splits:
            if d > day:
                factor *= ratio
        return factor


def parse(payload: dict) -> Prices:
    r = payload["chart"]["result"][0]
    to_day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).date()
    rows = [(to_day(t), c) for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"])
            if c is not None]
    splits = [(to_day(s["date"]), s["numerator"] / s["denominator"])
              for s in r.get("events", {}).get("splits", {}).values()]
    return Prices([d for d, _ in rows], [c for _, c in rows], sorted(splits))


def fetch(ticker: str, span: str = "2y") -> Prices:
    now = int(time.time())
    start = 0 if span == "max" else now - 2 * 366 * 86400
    url = URL.format(urllib.parse.quote(ticker), start, now)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return parse(json.load(resp))
