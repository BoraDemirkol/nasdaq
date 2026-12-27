"""Sektör listesini ve ağırlıkları okur, yazım hatalarını baştan yakalar."""
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

from .metrics import METRICS
from .sec import Financials

DEFAULT_PATH = Path(__file__).with_name("sektorler.yaml")


@dataclass(frozen=True)
class Sector:
    key: str
    name: str
    stocks: dict[str, int]
    weights: dict[str, float]
    extra_shares: dict[str, float]
    events: dict[str, dict]
    manual: dict[str, Financials]


def _manual(entry: dict) -> Financials:
    """Üç aylık bilançosu SEC veri tabanında olmayan şirket için elle girilen değerler."""
    entry = dict(entry)
    if not entry.pop("kaynak", None):
        raise ValueError("elle girilen bilançoda kaynak eksik")
    unknown = set(entry) - {f.name for f in fields(Financials)}
    if unknown or "period_end" not in entry:
        raise ValueError(f"elle girilen bilanço hatalı: {sorted(unknown) or 'period_end eksik'}")
    return Financials(**entry, manual=True)


def load_sectors(path: Path = DEFAULT_PATH) -> list[Sector]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["sektorler"]
    sectors = [Sector(k, v["ad"], v["hisseler"], v["agirliklar"],
                      v.get("ek_paylar", {}), v.get("notlar", {}),
                      {t: _manual(e) for t, e in v.get("elle_bilanco", {}).items()}) for k, v in raw.items()]
    seen: set[str] = set()
    for s in sectors:
        unknown = set(s.weights) - set(METRICS)
        if unknown:
            raise ValueError(f"{s.key}: bilinmeyen ölçüt {sorted(unknown)}")
        if sum(s.weights.values()) != 100:
            raise ValueError(f"{s.key}: ağırlıklar 100 etmiyor ({sum(s.weights.values())})")
        repeated = seen & set(s.stocks)
        if repeated:
            raise ValueError(f"{s.key}: iki sektörde birden var {sorted(repeated)}")
        seen |= set(s.stocks)
    return sectors
