"""Türkçe Markdown raporu."""
from .metrics import METRICS
from .scoring import news_is_valid

DISCLAIMER = ("Bu rapor herkese açık verilerle yapılan bir sıralamadır, lisanslı yatırım danışmanlığı "
              "değildir. Puan yalnızca listedeki şirketleri birbirine göre sıralar; yüksek puan kazanç "
              "garantisi vermez.")


def tr(number: str) -> str:
    return number.replace(",", "_").replace(".", ",").replace("_", ".")


def fmt(name: str, value) -> str:
    if value is None:
        return "yok"
    kind = METRICS[name][2]
    if kind == "%":
        return tr(f"%{100 * value:.0f}") if value >= 0 else tr(f"-%{-100 * value:.0f}")
    if name == "runway":
        return "10+" if value >= 10 else tr(f"{value:.1f}")
    return tr(f"{value:.1f}")


def pe_text(m: dict) -> str:
    return "zararda" if m.get("loss_making") else fmt("pe", m.get("pe"))


def cap_text(value) -> str:
    return "yok" if value is None else tr(f"{value / 1e9:,.1f}")


def render(day, sectors, sector_scores, results, errors, notes) -> str:
    lines = [f"# Hisse taraması, {day.isoformat()}", "", DISCLAIMER, "", "## Sektör sıralaması", "",
             "| Sektör | Puan | Satış büyümesi | Faaliyet marjı | Firma değeri/satış | Fiyat/kazanç "
             "| Piyasa/defter | 6 aylık getiri | Zarar eden |",
             "|---|---|---|---|---|---|---|---|---|"]
    order = sorted(sectors, key=lambda s: -(sector_scores[s.key]["score"] or 0))
    for s in order:
        r = sector_scores[s.key]
        cells = [fmt(n, r["medians"].get(n)) for n in
                 ("rev_growth", "op_margin", "ev_sales", "pe", "pb", "momentum_6m")]
        score = "yok" if r["score"] is None else f"{r['score']:.0f}"
        lines.append(f"| {s.name} | {score} | " + " | ".join(cells) +
                     f" | {r['loss_making']}/{r['count']} |")
    lines += ["", "Değerler sektördeki şirketlerin ortancasıdır. Fiyat/kazanç yalnızca kâr edenleri kapsar.", ""]
    for s in order:
        lines += [f"## {s.name}", "",
                  "| Hisse | Puan | Sonuç | Piyasa değeri (milyar $) | Fiyat/kazanç | Piyasa/defter "
                  "| Satış büyümesi | Nakit ömrü (yıl) | 6 aylık getiri | Uyarılar |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in results[s.key]:
            m = r["metrics"]
            score = "yok" if r["score"] is None else f"{r['score']:.0f}"
            if r["news"]:
                score += f" (haber {r['news']:+.0f})"
            lines.append("| " + " | ".join([
                r["ticker"], score, r["label"], cap_text(m["market_cap"]), pe_text(m),
                fmt("pb", m["pb"]), fmt("rev_growth", m["rev_growth"]), fmt("runway", m["runway"]),
                fmt("momentum_6m", m["momentum_6m"]), ", ".join(r["flags"]) or "yok"]) + " |")
        lines.append("")
        for r in results[s.key]:
            note = notes.get(r["ticker"])
            if news_is_valid(note, day):
                links = ", ".join(f"[{i}]({u})" for i, u in enumerate(note["kaynaklar"], 1))
                lines.append(f"- **{r['ticker']}** haberleri ({note['tarih']}): {note['ozet']} {links}")
        lines.append("")
    if errors:
        lines += ["## Taranamayan hisseler", ""] + [f"- {t}: {e}" for t, e in errors.items()] + [""]
    return "\n".join(lines)
