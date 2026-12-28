"""Türkçe Markdown raporu."""
from . import dunya, seans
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


def _change(value, unit="%") -> str:
    if value is None:
        return "yok"
    number = 100 * value if unit == "%" else value
    text = tr(f"{abs(number):.1f}" if unit == "%" else f"{abs(number):.2f}")
    sign = "" if not text.strip("0,") else "-" if number < 0 else "+"
    return f"{sign}%{text}" if unit == "%" else f"{sign}{text} puan"


def market_section(market) -> list[str]:
    lines = ["## Piyasa ortamı ve alım zamanı", ""]
    if market is None:
        return lines + ["Göstergeler bu taramada alınamadı.", ""]
    r, v = market
    level = lambda x, d=1: "yok" if x is None else tr(f"{x:,.{d}f}")
    if v is None:
        lines += ["Göstergelerden biri eksik olduğu için ortam değerlendirilmedi.", ""]
    else:
        lines += [f"**{v.name}.** {v.advice} Neden: {'; '.join(v.reasons)}.", ""]
    curve = None if r.y10 is None or r.y3m is None else r.y10 - r.y3m
    lines += ["| Gösterge | Şimdi | 6 aylık değişim | Karara etkisi |", "|---|---|---|---|",
              f"| VIX (korku endeksi) | {level(r.vix)} | | 30 ve üstü olumlu |",
              f"| Petrol, WTI ($) | {level(r.oil)} | {_change(r.oil_change)} | +%25 olumsuz, -%25 olumlu |",
              f"| Dolar endeksi | {level(r.dollar)} | {_change(r.dollar_change)} | +%5 olumsuz, -%5 olumlu |",
              f"| ABD 10 yıllık faiz (%) | {level(r.y10, 2)} | {_change(r.y10_change, 'puan')} | yalnızca bilgi |",
              f"| 10 yıl - 3 ay faiz farkı (puan) | {level(curve, 2)} | | yalnızca bilgi |",
              f"| Altın ($) | {level(r.gold, 0)} | {_change(r.gold_change)} | yalnızca bilgi |", "",
              "Bu bölüm hisse puanlarını değiştirmez, yalnızca alımın kaç parçaya bölüneceğini önerir.", ""]
    return lines


def render(day, sectors, sector_scores, results, errors, notes, market=None, world=None) -> str:
    lines = [f"# Hisse taraması, {day.isoformat()}", "", DISCLAIMER, "",
             *market_section(market), *dunya.section(world, {s.key: s.name for s in sectors}),
             "## Sektör sıralaması", "",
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


def session_report(now, sectors, markets, quotes, failed, strong, world, jump=None) -> str:
    """Gece ve açılış öncesi fiyatların özeti. `now` rapor saatidir (Türkiye)."""
    traded = {t: q for t, q in quotes.items() if q}
    move = lambda q: _change(q.change)
    lines = [f"# Açılış öncesi tarama, {now:%Y-%m-%d %H.%M} (Türkiye)", "",
             "Normal seans dışı fiyatların son kapanışa göre değişimi. Hacim düşüktür, açılışta yön dönebilir. "
             "Hisse puanlarını değiştirmez.", "", "| Piyasa | Şimdi | Değişim |", "|---|---|---|"]
    for t, name in seans.MARKETS.items():
        q = markets.get(t)
        lines.append(f"| {name} | " + (f"{tr(f'{q.last:,.1f}')} | {move(q)} |" if q else "yok | yok |"))
    if jump:
        start, end, change = jump
        lines += ["", f"Nasdaq 100 vadelisinin bugünkü en sert yarım saati: {start.astimezone(now.tzinfo):%H.%M}-"
                      f"{end.astimezone(now.tzinfo):%H.%M}, {_change(change)}."]
    lines += ["", "## Sektörler", "", "| Sektör | Ortanca değişim | İşlem gören |", "|---|---|---|"]
    lines += [f"| {name} | {_change(m)} | {n}/{total} |" for name, m, n, total in seans.sector_medians(sectors, quotes)]
    lines += ["", "## Güçlü adaylar", "", "| Hisse | Son kapanış ($) | Şimdi ($) | Değişim |", "|---|---|---|---|"]
    for t in strong:
        q = quotes.get(t)
        lines.append(f"| {t} | " + (f"{tr(f'{q.base:,.2f}')} | {tr(f'{q.last:,.2f}')} | {move(q)} |" if q
                                    else "| işlem yok | yok |"))
    ranked = sorted(traded, key=lambda t: traded[t].change)
    pick = lambda ts: ", ".join(f"{t} {move(traded[t])}" for t in ts) or "yok"
    lines += ["", "## En çok oynayanlar", "",
              f"- Düşenler: {pick([t for t in ranked[:8] if traded[t].change < 0])}",
              f"- Yükselenler: {pick([t for t in ranked[::-1][:8] if traded[t].change > 0])}", ""]
    lines += dunya.section(world, {s.key: s.name for s in sectors}, now)
    if failed:
        lines += ["## Fiyatı alınamayanlar", ""] + [f"- {t}: {e}" for t, e in failed.items()] + [""]
    return "\n".join(lines)
