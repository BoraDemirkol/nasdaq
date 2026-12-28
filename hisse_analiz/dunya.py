"""Borsayı etkileyebilecek dünya haberleri. dunya/<TARİH>.json dosyalarından okunur.

Haberler hisse puanını değiştirmez: etkileri geçmiş veriyle sınanamıyor. Raporda hangi sektörü
hangi yönde etkileyebilecekleri ve izlenecek tarihle birlikte gösterilir.
"""
import json
from datetime import date
from pathlib import Path

MAX_AGE_DAYS = 7
FIELDS = {"baslik", "ozet", "onem", "sektorler", "kaynaklar"}
DIRECTION = {-1: "olumsuz", 0: "karışık", 1: "olumlu"}


def load(folder: Path, today: date, sector_keys: set[str]) -> tuple[date, list[dict]] | None:
    """En son dosya; bir haftadan eskiyse ya da hiç yoksa None. Önemli olay önce gelir."""
    dated = [(date.fromisoformat(p.stem), p) for p in folder.glob("*.json")]
    dated = [(d, p) for d, p in dated if 0 <= (today - d).days <= MAX_AGE_DAYS]
    if not dated:
        return None
    day, path = max(dated)
    events = json.loads(path.read_text(encoding="utf-8"))
    for e in events:
        missing = FIELDS - set(e)
        if missing or not e["kaynaklar"]:
            raise ValueError(f"{path.name}: eksik alan {sorted(missing) or 'kaynak'}")
        unknown = set(e["sektorler"]) - sector_keys
        if unknown or not set(e["sektorler"].values()) <= set(DIRECTION):
            raise ValueError(f"{path.name}: hatalı sektör ya da yön, {e['baslik']}")
        if e["onem"] not in (1, 2, 3):
            raise ValueError(f"{path.name}: önem 1-3 olmalı, {e['baslik']}")
    return day, sorted(events, key=lambda e: -e["onem"])


def section(world, names: dict[str, str]) -> list[str]:
    lines = ["## Dünya gündemi", ""]
    if world is None:
        return lines + ["Son 7 güne ait dünya haberi notu yok.", ""]
    day, events = world
    lines += [f"{day.isoformat()} tarihli not. Hisse puanlarını değiştirmez; yönler beklentidir, kesin değildir.", ""]
    for e in events:
        links = ", ".join(f"[{i}]({u})" for i, u in enumerate(e["kaynaklar"], 1))
        effect = "; ".join(f"{names[k]} {DIRECTION[v]}" for k, v in e["sektorler"].items())
        watch = f" İzlenecek: {e['izle']}." if e.get("izle") else ""
        lines.append(f"- **{e['baslik']}** (önem {e['onem']}/3): {e['ozet']}{watch}"
                     + (f" Olası etki: {effect}." if effect else "") + f" {links}")
    return lines + [""]
