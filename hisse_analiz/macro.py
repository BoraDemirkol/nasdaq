"""Piyasa ortamı: VIX, petrol, dolar ve tahvil faizleriyle alımın hızını önerir.

Puana yalnızca hem 2000'den hem 2010'dan bu yana QQQ'nun sonraki 6 ayında aynı yönde fark
yaratan göstergeler girer (`hisse-analiz sina` bunu yeniden hesaplar). Tahvil faizi, vade farkı ve
altın bilgi olarak gösterilir: faizde iki dönemde tutarlı bir etki bulunmadı.
"""
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean

from . import prices
from .prices import Prices

SYMBOLS = {"vix": "^VIX", "oil": "CL=F", "dollar": "DX-Y.NYB", "y10": "^TNX", "y3m": "^IRX",
           "gold": "GC=F", "qqq": "QQQ"}
HALF_YEAR = timedelta(days=182)
MAX_AGE_DAYS = 7
HORIZON = 126   # işlem günü, yaklaşık 6 ay

VIX_PANIC = 30
OIL_MOVE, DOLLAR_MOVE = 0.25, 0.05


@dataclass(frozen=True)
class Reading:
    vix: float | None
    oil: float | None
    oil_change: float | None
    dollar: float | None
    dollar_change: float | None
    y10: float | None = None
    y10_change: float | None = None
    y3m: float | None = None
    gold: float | None = None
    gold_change: float | None = None


@dataclass(frozen=True)
class Verdict:
    points: int
    name: str
    advice: str
    reasons: tuple[str, ...]


def value_at(series: Prices, day: date) -> float | None:
    """`day` günündeki son pozitif değer; bir haftadan eskiyse yok sayılır."""
    i = bisect_right(series.days, day) - 1
    while i >= 0 and series.closes[i] <= 0:   # petrol 20 Nisan 2020'de eksiye düştü
        i -= 1
    if i < 0 or (day - series.days[i]).days > MAX_AGE_DAYS:
        return None
    return series.closes[i]


def read(data: dict[str, Prices], day: date) -> Reading:
    now = {k: value_at(data[k], day) if k in data else None for k in SYMBOLS}
    old = {k: value_at(data[k], day - HALF_YEAR) if k in data else None for k in SYMBOLS}
    change = lambda k: now[k] / old[k] - 1 if now[k] and old[k] else None
    y10_change = now["y10"] - old["y10"] if now["y10"] and old["y10"] else None
    return Reading(now["vix"], now["oil"], change("oil"), now["dollar"], change("dollar"),
                   now["y10"], y10_change, now["y3m"], now["gold"], change("gold"))


def judge(r: Reading) -> Verdict | None:
    if None in (r.vix, r.oil_change, r.dollar_change):
        return None
    points, reasons = 0, []
    if r.vix >= VIX_PANIC:
        points += 2
        reasons.append("korku endeksi çok yüksek; geçmişte bu dönemlerde alanlar ortalamadan fazla kazandı")
    if r.oil_change >= OIL_MOVE:
        points -= 1
        reasons.append("petrol 6 ayda sert yükseldi")
    elif r.oil_change <= -OIL_MOVE:
        points += 1
        reasons.append("petrol 6 ayda sert düştü")
    if r.dollar_change >= DOLLAR_MOVE:
        points -= 1
        reasons.append("dolar 6 ayda belirgin güçlendi")
    elif r.dollar_change <= -DOLLAR_MOVE:
        points += 1
        reasons.append("dolar 6 ayda belirgin zayıfladı")
    if points > 0:
        name, advice = "Elverişli", "Ayırdığın tutarı 2 parçada, birer ay arayla kullan."
    elif points < 0:
        name, advice = "Temkinli", "Ayırdığın tutarı 6 aylık eşit parçaya böl."
    else:
        name, advice = "Nötr", "Ayırdığın tutarı 3 aylık eşit parçaya böl."
    return Verdict(points, name, advice, tuple(reasons) or ("hiçbir gösterge eşiğini aşmadı",))


def fetch(span: str = "2y") -> dict[str, Prices]:
    with ThreadPoolExecutor(4) as pool:
        return dict(zip(SYMBOLS, pool.map(lambda s: prices.fetch(s, span), SYMBOLS.values())))


def backtest(data: dict[str, Prices], since: date) -> dict[str, dict]:
    """Her ortamda QQQ'nun sonraki 6 aylık getirisi. Temettü hariçtir."""
    qqq = data["qqq"]
    found: dict[str, list[tuple[int, float]]] = {"Hepsi": []}
    for i in range(len(qqq.days) - HORIZON):
        verdict = judge(read(data, qqq.days[i])) if qqq.days[i] >= since else None
        if verdict:
            later = qqq.closes[i + HORIZON] / qqq.closes[i] - 1
            found["Hepsi"].append((i, later))
            found.setdefault(verdict.name, []).append((i, later))
    out = {}
    for name, rows in found.items():
        if not rows:
            continue
        # Arka arkaya günler aynı olayı sayar; gerçek kanıt ayrı dönem sayısı kadardır.
        episodes = 1 + sum(b[0] - a[0] > 63 for a, b in zip(rows, rows[1:]))
        out[name] = {"days": len(rows), "episodes": episodes, "mean": mean(r for _, r in rows),
                     "win": mean(r > 0 for _, r in rows)}
    return out
