"""Komutlar: `tara` rapor yazar, `izle` önerileri QQQ ile karşılaştırır, `piyasa` alım hızını önerir, `sina` göstergeleri dener,
`gece` normal seans dışı fiyatlara bakar."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import dunya, macro, prices, seans, sec
from .config import load_sectors
from .metrics import compute
from .report import fmt, market_section, render, session_report
from .scoring import score_sector, score_sectors

MAX_STALE_DAYS = 200
MAX_PRICE_AGE_DAYS = 7


def load_notes(folder: Path) -> dict[str, dict]:
    notes = {}
    for path in sorted(folder.glob("*.json")):
        note = json.loads(path.read_text(encoding="utf-8"))
        missing = {"sembol", "tarih", "puan", "ozet", "kaynaklar"} - set(note)
        if missing:
            raise ValueError(f"{path.name}: eksik alan {sorted(missing)}")
        notes[note["sembol"]] = note
    return notes


def scan_one(item):
    ticker, cik, extra_shares, manual = item
    try:
        financials = manual or sec.fetch(cik)
        if financials.period_end is None:
            return ticker, None, "SEC'de kullanılabilir bilanço yok"
        if (date.today() - financials.period_end).days > MAX_STALE_DAYS:
            return ticker, None, f"son bilanço çok eski ({financials.period_end})"
        price = prices.fetch(ticker)
        if (date.today() - price.days[-1]).days > MAX_PRICE_AGE_DAYS:
            return ticker, None, f"güncel fiyat yok, son işlem {price.days[-1]}"
        return ticker, compute(financials, price, extra_shares), None
    except Exception as exc:  # tek hisse hatası taramayı durdurmaz, raporda görünür
        return ticker, None, f"{type(exc).__name__}: {exc}"


def read_market(today: date):
    """Gösterge kaynağı çalışmazsa hisse raporu yine çıkar, bölüm eksik diye işaretlenir."""
    try:
        reading = macro.read(macro.fetch(), today)
        return reading, macro.judge(reading)
    except Exception as exc:
        print(f"Piyasa göstergeleri alınamadı: {type(exc).__name__}: {exc}")
        return None


def market_json(market):
    if market is None:
        return None
    reading, verdict = market
    return {"degerler": asdict(reading), "ortam": asdict(verdict) if verdict else None}


def piyasa(args) -> None:
    print("\n".join(market_section(read_market(date.today()))))


def sina(args) -> None:
    data = macro.fetch("max")
    for since in (date(2000, 1, 1), date(2010, 1, 1)):
        print(f"{since.year} sonrası, QQQ'nun sonraki 6 ayı:")
        for name, r in macro.backtest(data, since).items():
            print(f"  {name:10} ortalama {fmt('momentum_6m', r['mean']):>5}, artı biten {fmt('momentum_6m', r['win'])}, "
                  f"{r['days']} gün, {r['episodes']} ayrı dönem")


def tara(args) -> None:
    sectors = [s for s in load_sectors() if not args.sektor or s.key in args.sektor]
    if not sectors:
        raise SystemExit("Böyle bir sektör yok. Seçenekler: " + ", ".join(s.key for s in load_sectors()))
    notes = load_notes(Path(args.haberler))
    items = [(t, cik, s.extra_shares.get(t, 0), s.manual.get(t)) for s in sectors for t, cik in s.stocks.items()]
    with ThreadPoolExecutor(4) as pool:   # SEC sınırı saniyede 10 istek
        scanned = {t: (m, e) for t, m, e in pool.map(scan_one, items)}
    errors = {t: e for t, (m, e) in scanned.items() if e}
    rows = {s.key: {t: scanned[t][0] for t in s.stocks if scanned[t][0]} for s in sectors}
    today = date.today()
    results = {s.key: score_sector(rows[s.key], s.weights, notes, today, s.events) for s in sectors}
    totals = score_sectors(rows)
    market = read_market(today)
    world = dunya.load(Path(args.dunya), today, {s.key for s in load_sectors()})
    out = Path(args.cikti)
    out.mkdir(parents=True, exist_ok=True)
    report = out / f"{today}.md"
    report.write_text(render(today, sectors, totals, results, errors, notes, market, world), encoding="utf-8")
    (out / f"{today}.json").write_text(json.dumps(
        {"tarih": today.isoformat(), "piyasa": market_json(market), "sektorler": totals, "hisseler": results, "hatalar": errors},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(items) - len(errors)}/{len(items)} hisse tarandı. Rapor: {report}")


def gece(args) -> None:
    sectors = load_sectors()
    now = datetime.now(ZoneInfo("Europe/Istanbul"))
    files = sorted(Path(args.cikti).glob("*.json"))
    strong = []
    if files:
        rows = [r for v in json.loads(files[-1].read_text(encoding="utf-8"))["hisseler"].values() for r in v]
        strong = [r["ticker"] for r in sorted(rows, key=lambda r: -(r["score"] or 0))
                  if r["label"].startswith("Güçlü aday")]
    markets, failed = seans.fetch_all(list(seans.MARKETS))
    quotes, failed_stocks = seans.fetch_all([t for s in sectors for t in s.stocks])
    try:
        jump = seans.fetch_sharpest_move()
    except Exception as exc:
        jump, failed["NQ=F gün içi"] = None, f"{type(exc).__name__}: {exc}"
    world = dunya.load(Path(args.dunya), now.date(), {s.key for s in sectors})
    out = Path(args.cikti) / "gece"
    out.mkdir(parents=True, exist_ok=True)
    report = out / f"{now:%Y-%m-%d}.md"
    report.write_text(session_report(now, sectors, markets, quotes, failed | failed_stocks, strong, world, jump),
                      encoding="utf-8")
    print(f"{sum(q is not None for q in quotes.values())}/{len(quotes)} hissede seans dışı işlem var. Rapor: {report}")


def izle(args) -> None:
    files = sorted(Path(args.cikti).glob("*.json"))
    if not files:
        raise SystemExit("Önce `hisse-analiz tara` çalıştır.")
    bench = prices.fetch("QQQ")
    cache = {}
    for path in files:
        snap = json.loads(path.read_text(encoding="utf-8"))
        day = date.fromisoformat(snap["tarih"])
        picks = [r["ticker"] for rows in snap["hisseler"].values() for r in rows
                 if r["label"].startswith("Güçlü aday")]
        returns = []
        for t in picks:
            p = cache.setdefault(t, None) or prices.fetch(t)
            cache[t] = p
            start = p.on_or_before(day)
            if start:
                returns.append(p.last / start - 1)
        base = bench.on_or_before(day)
        if returns and base:
            mean = sum(returns) / len(returns)
            print(f"{day}: {len(returns)} güçlü aday ortalama {fmt('momentum_6m', mean)}, "
                  f"QQQ {fmt('momentum_6m', bench.last / base - 1)}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="hisse-analiz", description=__doc__)
    sub = parser.add_subparsers(required=True)
    t = sub.add_parser("tara", help="hisseleri puanla ve rapor yaz")
    t.add_argument("--sektor", nargs="*", help="yalnızca bu sektörler")
    t.add_argument("--haberler", default="haberler", help="haber notlarının klasörü")
    t.set_defaults(run=tara)
    i = sub.add_parser("izle", help="geçmiş güçlü adayların getirisini QQQ ile karşılaştır")
    i.set_defaults(run=izle)
    sub.add_parser("piyasa", help="VIX, petrol, dolar ve faizle alım hızını öner").set_defaults(run=piyasa)
    sub.add_parser("sina", help="piyasa göstergelerini geçmiş veriyle sına").set_defaults(run=sina)
    g = sub.add_parser("gece", help="gece ve açılış öncesi fiyatların özetini yaz")
    g.set_defaults(run=gece)
    for p in (t, g):
        p.add_argument("--dunya", default="dunya", help="dünya haberi notlarının klasörü")
    for p in (t, i, g):
        p.add_argument("--cikti", default="raporlar", help="rapor klasörü")
    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
