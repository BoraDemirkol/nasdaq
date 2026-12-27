"""Puanlama. Her puan 0-100 arası bir sıralamadır; kesin değer biçme değildir."""
from datetime import date
from statistics import median

from .metrics import METRICS

MIN_COVERAGE = 0.6
STRONG, WATCH = 65, 45
NEWS_POINTS = 5          # haber puanı -2..+2, yani en çok ±10
NEWS_MAX_AGE_DAYS = 14
# Sektörleri kendi aralarında karşılaştıran ortak ölçütler (eşit ağırlık).
SECTOR_METRICS = ("ev_sales", "rev_growth", "op_margin", "runway", "momentum_6m")


def percentile(value: float, pool: list[float], higher_better: bool) -> float:
    if len(pool) < 2:
        return 50.0
    below = sum(v < value for v in pool)
    ties = sum(v == value for v in pool) - 1
    rank = 100 * (below + ties / 2) / (len(pool) - 1)
    return rank if higher_better else 100 - rank


def metric_scores(rows: dict[str, dict], name: str) -> dict[str, float]:
    pool = [m[name] for m in rows.values() if m.get(name) is not None]
    out = {}
    for ticker, m in rows.items():
        if m.get(name) is not None:
            out[ticker] = percentile(m[name], pool, METRICS[name][1])
        elif (name == "pe" and m.get("loss_making")) or (name in ("pb", "roe") and m.get("negative_equity")):
            out[ticker] = 0.0   # veri eksik değil: şirket zararda ya da özkaynağı ekside
    return out


def news_is_valid(note: dict | None, today: date) -> bool:
    if not note or not note.get("kaynaklar"):
        return False
    return 0 <= (today - date.fromisoformat(note["tarih"])).days <= NEWS_MAX_AGE_DAYS


def news_adjustment(note: dict | None, today: date) -> float:
    if not news_is_valid(note, today):
        return 0.0
    return NEWS_POINTS * max(-2, min(2, note["puan"]))


def flags(m: dict) -> list[str]:
    out = []
    if m.get("loss_making"):
        out.append("zarar ediyor")
    if m.get("negative_equity"):
        out.append("özkaynağı ekside")
    if m.get("one_off_profit"):
        out.append("kârın bir kısmı faaliyet dışı, fiyat/kazanç yanıltabilir")
    if m.get("restated"):
        out.append("geçen yılın satışı yeniden düzenlendi, büyüme buna göre hesaplandı")
    if m.get("manual"):
        out.append(f"bilanço şirket açıklamasından elle girildi ({m['period_end']})")
    if m.get("annualized_from_days"):
        out.append(f"12 aylık veri yok, {m['annualized_from_days'] // 30} aydan yıllığa çevrildi")
    if m.get("loss_making") and m.get("runway") is not None and m["runway"] < 1.5:
        out.append("nakdi 18 aydan az yetiyor")
    if m.get("dilution") is not None and m["dilution"] > 0.10:
        out.append(f"hisse sayısı yılda %{100 * m['dilution']:.0f} arttı")
    if m.get("ev_sales") is not None and m["ev_sales"] > 30:
        out.append("satışlarına göre çok pahalı")
    if m.get("momentum_6m") is not None and m["momentum_6m"] < -0.3:
        out.append("6 ayda %30'dan fazla düştü")
    return out


def label(score: float | None, warnings: list[str]) -> str:
    if score is None:
        return "Veri yetersiz"
    if score >= STRONG:
        return "Güçlü aday, riskli" if "nakdi 18 aydan az yetiyor" in warnings else "Güçlü aday"
    return "İzle" if score >= WATCH else "Zayıf"


def score_sector(rows, weights, notes, today, events=None) -> list[dict]:
    scores = {name: metric_scores(rows, name) for name in weights}
    out = []
    for ticker, m in rows.items():
        parts = {n: s[ticker] for n, s in scores.items() if ticker in s}
        covered = sum(weights[n] for n in parts)
        base = None
        if covered / 100 >= MIN_COVERAGE:
            base = sum(weights[n] * v for n, v in parts.items()) / covered
        news = news_adjustment(notes.get(ticker), today)
        final = None if base is None else max(0.0, min(100.0, base + news))
        warn = flags(m)
        event = (events or {}).get(ticker)
        if event and today <= event["bitis"]:
            warn.append(event["metin"])
        out.append({"ticker": ticker, "score": final, "base": base, "news": news,
                    "coverage": covered / 100, "parts": parts, "flags": warn,
                    "label": label(final, warn), "metrics": m})
    return sorted(out, key=lambda r: (r["score"] is None, -(r["score"] or 0)))


def score_sectors(by_sector: dict[str, dict[str, dict]]) -> dict[str, dict]:
    everyone = {t: m for rows in by_sector.values() for t, m in rows.items()}
    scores = {n: metric_scores(everyone, n) for n in SECTOR_METRICS}
    out = {}
    for key, rows in by_sector.items():
        parts = {}
        for n in SECTOR_METRICS:
            values = [scores[n][t] for t in rows if t in scores[n]]
            if values:
                parts[n] = median(values)
        med = {n: median(v) for n in (*SECTOR_METRICS, "pe", "pb")
               if (v := [m[n] for m in rows.values() if m.get(n) is not None])}
        out[key] = {"score": sum(parts.values()) / len(parts) if parts else None,
                    "parts": parts, "medians": med,
                    "loss_making": sum(bool(m.get("loss_making")) for m in rows.values()),
                    "count": len(rows)}
    return out
