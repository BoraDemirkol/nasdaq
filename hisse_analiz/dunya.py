"""Borsayı etkileyebilecek dünya haberleri. dunya/<TARİH>.json dosyalarından okunur.

Haberler hisse puanını değiştirmez: etkileri geçmiş veriyle sınanamıyor. Raporda hangi sektörü
hangi yönde etkileyebilecekleri ve izlenecek tarihle birlikte gösterilir.
"""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

MAX_AGE_DAYS = 7
STALE_AFTER = timedelta(hours=2)
FIELDS = {"baslik", "ozet", "onem", "sektorler", "kaynaklar"}
DIRECTION = {-1: "olumsuz", 0: "karışık", 1: "olumlu"}


def load(folder: Path, today: date, sector_keys: set[str]) -> tuple[datetime, list[dict]] | None:
    """(son haber kontrolünün saati, olaylar). Son dosya bir haftadan eskiyse ya da hiç yoksa None."""
    dated = [(date.fromisoformat(p.stem), p) for p in folder.glob("*.json")]
    dated = [(d, p) for d, p in dated if 0 <= (today - d).days <= MAX_AGE_DAYS]
    if not dated:
        return None
    day, path = max(dated)
    note = json.loads(path.read_text(encoding="utf-8"))
    checked, events = datetime.fromisoformat(note["kontrol"]), note["olaylar"]
    if checked.tzinfo is None or checked.date() != day:
        raise ValueError(f"{path.name}: kontrol saati saat dilimli olmalı ve dosyanın gününe ait olmalı")
    for e in events:
        missing = FIELDS - set(e)
        if missing or not e["kaynaklar"]:
            raise ValueError(f"{path.name}: eksik alan {sorted(missing) or 'kaynak'}")
        unknown = set(e["sektorler"]) - sector_keys
        if unknown or not set(e["sektorler"].values()) <= set(DIRECTION):
            raise ValueError(f"{path.name}: hatalı sektör ya da yön, {e['baslik']}")
        if e.get("tur", "haber") not in ("haber", "söylenti"):
            raise ValueError(f"{path.name}: tür haber ya da söylenti olmalı, {e['baslik']}")
        if e.get("tur") == "söylenti" and not e.get("kim"):
            raise ValueError(f"{path.name}: söylentiyi kimin yazdığı eksik, {e['baslik']}")
        if e["onem"] not in (1, 2, 3):
            raise ValueError(f"{path.name}: önem 1-3 olmalı, {e['baslik']}")
    return checked, sorted(events, key=lambda e: -e["onem"])


def section(world, names: dict[str, str], now: datetime | None = None) -> list[str]:
    lines = ["## Dünya gündemi", ""]
    if world is None:
        return lines + ["Son 7 güne ait dünya haberi notu yok.", ""]
    checked, events = world
    if now and now - checked > STALE_AFTER:
        lines += [f"**Uyarı:** haberlere son bakış {checked:%Y-%m-%d %H.%M}. Sonraki olaylar burada yok.", ""]
    lines += [f"Haberlere son bakış: {checked:%Y-%m-%d %H.%M} (Türkiye). Hisse puanlarını değiştirmez; yönler beklentidir, kesin değildir.", ""]
    rumors = [e for e in events if e.get("tur") == "söylenti"]
    lines += _items([e for e in events if e not in rumors], names)
    if rumors:
        lines += ["", "### Söylentiler ve olasılığı artanlar", "",
                  "Doğrulanmamış bilgilerdir ve yanlış çıkabilir. Yalnızca bir söylentiye bakarak alım yapma.", ""]
        lines += _items(rumors, names)
    return lines + [""]


def _items(events: list[dict], names: dict[str, str]) -> list[str]:
    lines = []
    for e in events:
        links = ", ".join(f"[{i}]({u})" for i, u in enumerate(e["kaynaklar"], 1))
        effect = "; ".join(f"{names[k]} {DIRECTION[v]}" for k, v in e["sektorler"].items())
        watch = f" İzlenecek: {e['izle']}." if e.get("izle") else ""
        source = f" Kimden: {e['kim']}." if e.get("kim") else ""
        odds = f" Olasılık: {e['olasilik']}." if e.get("olasilik") else ""
        lines.append(f"- **{e['baslik']}** (önem {e['onem']}/3): {e['ozet']}{source}{odds}{watch}"
                     + (f" Olası etki: {effect}." if effect else "") + f" {links}")
    return lines
