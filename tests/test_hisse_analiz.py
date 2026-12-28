import json
from dataclasses import dataclass, replace
from pathlib import Path
from datetime import date, timedelta

import pytest

from hisse_analiz import dunya, macro, seans, sec
from hisse_analiz.config import load_sectors
from hisse_analiz.metrics import METRICS, compute
from hisse_analiz.prices import Prices, parse
from hisse_analiz.report import fmt, market_section
from hisse_analiz.scoring import (label, metric_scores, news_adjustment, percentile, score_sector,
                                  score_sectors)

END = date(2026, 9, 30)


@dataclass(frozen=True)
class Fact:
    concept: str
    numeric_value: float
    period_start: date | None
    period_end: date
    unit: str = "USD"
    filing_date: date = date(2026, 11, 1)
    form_type: str = "10-Q"


def flow(value, start, end, concept="Revenues", **kw):
    return Fact("us-gaap:" + concept, value, start, end, **kw)


def ytd_set(concept="Revenues"):
    return [flow(400, date(2025, 1, 1), date(2025, 12, 31), concept),
            flow(290, date(2025, 1, 1), date(2025, 9, 30), concept),
            flow(360, date(2026, 1, 1), END, concept)]


def prices(last=10.0, days=400, splits=()):
    start = date(2026, 12, 24) - timedelta(days=days)
    return Prices([start + timedelta(days=i) for i in range(days + 1)], [5.0] * days + [last], list(splits))


def fin(**kw):
    base = dict(period_end=END, revenue=200, revenue_prior=100, net_income=20, operating_income=30,
                operating_cash=25, capex=5, equity=50, cash=40, short_investments=10, debt=20,
                shares=10, shares_prior=8)
    return sec.Financials(**{**base, **kw})


# --- SEC verisi ---

def test_ttm_is_year_plus_ytd_minus_prior_ytd():
    assert sec.ttm_at(ytd_set(), END) == 400 + 360 - 290


def test_ttm_uses_latest_restatement():
    rows = ytd_set() + [flow(300, date(2025, 1, 1), date(2025, 9, 30), filing_date=date(2026, 11, 2))]
    assert sec.ttm_at(rows, END) == 400 + 360 - 300


def test_ttm_sums_four_quarters():
    starts = [date(2025, 10, 1), date(2026, 1, 1), date(2026, 4, 1), date(2026, 7, 1)]
    ends = [date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), END]
    assert sec.ttm_at([flow(i, s, e) for i, s, e in zip((1, 2, 3, 4), starts, ends)], END) == 10


def test_ttm_missing_quarter_is_none():
    assert sec.ttm_at([flow(5, date(2026, 7, 1), END)], END) is None


def test_year_ago_follows_53_week_calendar():
    # Micron: 3 Aralık 2026 çeyreğinin geçen yılki karşılığı 27 Kasım 2025'tir.
    rows = {"x": [flow(1, date(2025, 8, 29), date(2025, 11, 27))]}
    assert sec._year_ago(rows, date(2026, 12, 3)) == date(2025, 11, 27)


def test_annual_revenue_labelled_as_quarter_is_fixed():
    # L3Harris: yıllık 21.865, son çeyrek etiketiyle gelir.
    rows = [flow(16217, date(2025, 1, 4), date(2025, 10, 3)),
            flow(21865, date(2025, 10, 4), date(2026, 1, 2)),
            flow(17685, date(2026, 1, 3), date(2026, 10, 2))]
    fixed = sec._fix_mislabeled_years({"Revenues": rows})["Revenues"]
    assert sec.ttm_at(fixed, date(2026, 10, 2)) == 21865 + 17685 - 16217


def test_real_fourth_quarter_is_left_alone():
    rows = [flow(290, date(2025, 1, 1), date(2025, 9, 30)), flow(110, date(2025, 10, 1), date(2025, 12, 31))]
    assert sec._fix_mislabeled_years({"Revenues": list(rows)})["Revenues"] == rows


def test_share_count_reported_in_thousands_is_scaled():
    q = (date(2026, 7, 1), END)
    facts = [flow(-15_000_000, *q, "NetIncomeLoss"),
             flow(-0.08, *q, "EarningsPerShareDiluted", unit="USD per share")]
    assert sec._fix_share_units(181_311, facts, END) == 181_311_000
    assert sec._fix_share_units(181_311_000, facts, END) == 181_311_000


def test_extract_reads_all_fields():
    facts = ytd_set() + ytd_set("NetIncomeLoss") + [
        Fact("us-gaap:StockholdersEquity", 77, None, END),
        Fact("us-gaap:CashAndCashEquivalentsAtCarryingValue", 9, None, END),
        Fact("us-gaap:LongTermDebtNoncurrent", 5, None, END),
        Fact("us-gaap:LongTermDebtCurrent", 2, None, END),
        flow(10, date(2026, 7, 1), END, "WeightedAverageNumberOfDilutedSharesOutstanding", unit="shares"),
        flow(99, date(2026, 1, 1), END, "WeightedAverageNumberOfDilutedSharesOutstanding", unit="shares")]
    f = sec.extract(facts)
    assert (f.revenue, f.net_income, f.equity, f.cash, f.debt, f.shares) == (470, 470, 77, 9, 7, 10)
    assert f.annualized_from_days is None


def test_new_listing_is_annualized_and_marked():
    facts = [flow(273, date(2026, 1, 1), END, c) for c in ("Revenues", "NetIncomeLoss")]
    f = sec.extract(facts)
    assert f.revenue == pytest.approx(365)
    assert f.annualized_from_days == 273


def test_growth_never_mixes_two_concepts():
    groups = {"A": ytd_set(), "B": [flow(1, date(2024, 10, 1), date(2025, 9, 30))]}
    assert sec._growth_pair(groups, END, date(2025, 9, 30)) == (470, None, False)


# --- Ölçütler ---

def test_metrics_values():
    m = compute(fin(), prices())
    assert m["market_cap"] == 100
    assert m["pe"] == 5 and m["pb"] == 2
    assert m["ev_sales"] == pytest.approx((100 - 30) / 200)
    assert m["fcf_yield"] == pytest.approx(0.2)
    assert m["rev_growth"] == 1 and m["dilution"] == pytest.approx(0.25)
    assert m["momentum_6m"] == 1 and m["runway"] == 10


def test_loss_has_no_pe_and_runway_is_cash_over_burn():
    m = compute(fin(net_income=-5, operating_cash=-20, capex=5), prices())
    assert m["pe"] is None and m["loss_making"] and m["runway"] == 2


def test_missing_capex_leaves_free_cash_flow_empty():
    assert compute(fin(capex=None), prices())["fcf_yield"] is None


def test_split_after_report_adjusts_shares():
    p = prices(splits=[(date(2026, 11, 15), 4.0), (date(2026, 5, 1), 2.0)])
    assert compute(fin(), p)["market_cap"] == 400


def test_unlisted_share_classes_count_in_market_cap():
    assert compute(fin(), prices(), extra_shares=5)["market_cap"] == 150


def test_short_price_history_has_no_momentum():
    assert compute(fin(), prices(days=30))["momentum_6m"] is None


def test_parse_skips_empty_days():
    p = parse({"chart": {"result": [{"timestamp": [1798000000, 1798100000],
                                     "indicators": {"quote": [{"close": [None, 7.0]}]}}]}})
    assert p.closes == [7.0] and p.splits == []


# --- Puanlama ---

def test_percentile_direction_and_ties():
    assert percentile(3, [1, 2, 3], True) == 100
    assert percentile(3, [1, 2, 3], False) == 0
    assert percentile(1, [1, 1], True) == 50


def test_loss_scores_zero_on_pe_but_missing_data_is_skipped():
    rows = {"A": {"pe": 10}, "B": {"pe": None, "loss_making": True}, "C": {"pe": None}}
    assert metric_scores(rows, "pe") == {"A": 50.0, "B": 0.0}


def test_low_coverage_gets_no_score():
    r = score_sector({"A": {"pe": 5}, "B": {"pe": 9}}, {"pe": 50, "rev_growth": 50}, {}, END)
    assert all(x["score"] is None and x["label"] == "Veri yetersiz" for x in r)


def test_news_needs_sources_and_freshness():
    note = {"tarih": "2026-09-25", "puan": 9, "kaynaklar": ["https://example.com"]}
    assert news_adjustment(note, END) == 10
    assert news_adjustment({**note, "kaynaklar": []}, END) == 0
    assert news_adjustment({**note, "tarih": "2026-09-01"}, END) == 0


def test_label_marks_short_runway():
    assert label(80, []) == "Güçlü aday"
    assert label(80, ["nakdi 18 aydan az yetiyor"]) == "Güçlü aday, riskli"


def test_event_note_expires():
    events = {"A": {"bitis": END, "metin": "birleşme"}}
    rows = {"A": {"pe": 5}, "B": {"pe": 9}}
    get = lambda day: {r["ticker"]: r for r in score_sector(rows, {"pe": 100}, {}, day, events)}["A"]["flags"]
    assert "birleşme" in get(END)
    assert "birleşme" not in get(END + timedelta(days=1))


def test_sector_scores_rank_better_sector_higher():
    good = {t: compute(fin(revenue=300 + i), prices()) for i, t in enumerate("AB")}
    bad = {t: compute(fin(revenue=101 + i, operating_income=1), prices()) for i, t in enumerate("CD")}
    s = score_sectors({"g": good, "b": bad})
    assert s["g"]["score"] > s["b"]["score"]


# --- Yapılandırma ve rapor ---

def test_config_is_valid():
    sectors = load_sectors()
    assert len(sectors) == 10
    assert all(set(s.weights) <= set(METRICS) for s in sectors)
    assert all(set(s.extra_shares) | set(s.events) <= set(s.stocks) for s in sectors)


def test_config_rejects_bad_weights(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("sektorler:\n  a: {ad: A, hisseler: {X: 1}, agirliklar: {pe: 90}}\n")
    with pytest.raises(ValueError, match="100"):
        load_sectors(p)


def test_turkish_number_format():
    assert fmt("pe", 15.17) == "15,2"
    assert fmt("rev_growth", -0.25) == "-%25"
    assert fmt("pe", None) == "yok"


def test_divested_business_does_not_inflate_growth():
    # Certara: 2025 yıllık satışı eski kapsamda, ara dönemler satılan iş kolu çıkarılmış halde.
    rows = [flow(418, date(2025, 1, 1), date(2025, 12, 31), filing_date=date(2026, 2, 26)),
            flow(312, date(2025, 1, 1), date(2025, 9, 30), filing_date=date(2025, 11, 5)),
            flow(275, date(2025, 1, 1), date(2025, 9, 30), filing_date=date(2026, 11, 5)),
            flow(282, date(2026, 1, 1), END, filing_date=date(2026, 11, 5))]
    f = sec.extract(rows + [flow(1, date(2026, 1, 1), END, "NetIncomeLoss")])
    assert f.restated
    assert f.revenue == pytest.approx(418 * 275 / 312 + 282 - 275)
    assert f.revenue / f.revenue_prior == pytest.approx(282 / 275)


def test_unchanged_prior_year_is_not_restated():
    rows = ytd_set() + [flow(290, date(2025, 1, 1), date(2025, 9, 30), filing_date=date(2025, 11, 5))]
    assert not sec.extract(rows + ytd_set("NetIncomeLoss")).restated


# --- Piyasa ortamı ---

def reading(**kw):
    return macro.Reading(**{**dict(vix=17, oil=70, oil_change=0.0, dollar=100, dollar_change=0.0), **kw})


@pytest.mark.parametrize("change, name", [
    ({}, "Nötr"), ({"vix": 30}, "Elverişli"), ({"vix": 29.9}, "Nötr"),
    ({"oil_change": 0.3}, "Temkinli"), ({"dollar_change": 0.05}, "Temkinli"),
    ({"oil_change": 0.3, "dollar_change": -0.06}, "Nötr"),
    ({"vix": 45, "oil_change": 0.3}, "Elverişli")])
def test_market_verdict(change, name):
    assert macro.judge(reading(**change)).name == name


def test_missing_indicator_gives_no_verdict():
    assert macro.judge(reading(oil_change=None)) is None


def test_yields_inform_but_do_not_decide():
    assert macro.judge(reading(y10=9, y10_change=4)) == macro.judge(reading())


def test_value_at_skips_negative_oil_and_stale_data():
    s = Prices([date(2020, 4, 17), date(2020, 4, 20)], [18.0, -37.0])
    assert macro.value_at(s, date(2020, 4, 20)) == 18.0
    assert macro.value_at(s, date(2020, 5, 20)) is None


def test_backtest_never_uses_future_readings():
    # Verdikt yalnızca o güne kadarki veriye bakar: sonradan gelen panik geçmişi değiştirmez.
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(600)]
    flat = Prices(days, [100.0] * 600)
    data = {k: flat for k in macro.SYMBOLS} | {"vix": Prices(days, [15.0] * 500 + [50.0] * 100)}
    result = macro.backtest(data, days[0])
    assert set(result) == {"Hepsi", "Nötr"}
    assert result["Nötr"]["episodes"] == 1 and result["Nötr"]["mean"] == 0


def test_market_section_formats_and_survives_outage():
    text = "\n".join(market_section((reading(y10=5.03, y10_change=0.66, y3m=4.33), macro.judge(reading()))))
    assert "**Nötr.**" in text and "| 5,03 | +0,66 puan |" in text and "| %0,0 |" in text and "| 0,70 |" in text
    assert "alınamadı" in "\n".join(market_section(None))


def test_proxy_statement_is_not_a_filing_of_record():
    # Arista: DEF 14A yıllık kârı 3.511 dolar diye yazar, 10-K 3,5 milyar dolar.
    facts = [flow(3511, date(2025, 1, 1), date(2025, 12, 31), form_type="DEF 14A")]
    assert sec._named(facts, ("Revenues",), "USD")["Revenues"] == []


def test_annual_report_beats_quarter_mislabelled_as_year():
    # Comfort Systems: Nisan 2026 10-Q'su, 2025'in ilk çeyreğini bütün yıl diye etiketler.
    rows = [flow(9101, date(2025, 1, 1), date(2025, 12, 31), form_type="10-K", filing_date=date(2026, 2, 19)),
            flow(1831, date(2025, 1, 1), date(2025, 12, 31), filing_date=date(2026, 4, 23))]
    assert sec.ttm_at(rows, date(2025, 12, 31)) == 9101


def test_partial_revenue_line_gives_no_growth():
    # IREN: madencilik geliri 2026'da ayrı kaleme taşındı, kalan kalem toplam satış değildir.
    year, prior = (date(2025, 10, 1), END), (date(2024, 10, 1), date(2025, 9, 30))
    groups = {"toplam": [flow(700, *year)], "bolum": [flow(200, *year), flow(7, *prior)]}
    assert sec._growth_pair(groups, END, date(2025, 9, 30)) == (700, None, False)


def test_capex_may_switch_lines_between_reports():
    facts = [f for c in ("NetIncomeLoss", "Revenues") for f in ytd_set(c)]
    annual, *interim = ytd_set("PaymentsToAcquirePropertyPlantAndEquipment")
    facts += interim + [flow(400, annual.period_start, annual.period_end, "PaymentsToAcquireProductiveAssets")]
    assert sec.extract(facts).capex == 470


def test_manual_financials_need_a_source_and_are_flagged():
    from hisse_analiz.config import _manual
    entry = {"period_end": END, "revenue": 200, "kaynak": "şirket açıklaması"}
    m = compute(_manual(entry), prices())
    assert any("elle girildi" in w for w in score_sector({"A": m}, {"pe": 100}, {}, END)[0]["flags"])
    with pytest.raises(ValueError):
        _manual({"period_end": END, "revenue": 200})


def test_largest_revenue_line_is_the_total():
    # NetApp: "Revenues" yalnızca bir bölümdür, müşteri sözleşmesi geliri toplamdır.
    year, prior = (date(2025, 10, 1), END), (date(2024, 10, 1), date(2025, 9, 30))
    groups = {"bolum": [flow(70, *year)], "toplam": [flow(80, *year), flow(64, *prior)]}
    assert sec._growth_pair(groups, END, date(2025, 9, 30)) == (80, 64, False)


def test_unreported_debt_with_interest_stays_unknown():
    # Oracle ve CoreWeave borcu farklı kalemle yazar; sıfır saymak şirketi nakit zengini gösterir.
    scale = lambda rows: [replace(f, numeric_value=f.numeric_value * 1e6) for f in rows]
    facts = [f for c in ("NetIncomeLoss", "Revenues") for f in scale(ytd_set(c))]
    assert sec.extract(facts).debt == 0
    paying = facts + scale(ytd_set("InterestExpense"))
    assert sec.extract(paying).debt is None
    assert compute(sec.extract(paying), prices())["net_cash_ratio"] is None
    known = sec.extract(paying + [flow(9e9, None, END, "LongTermNotesAndLoans")])
    assert known.debt == 9e9


def test_combined_debt_line_is_not_counted_twice():
    facts = [f for c in ("NetIncomeLoss", "Revenues") for f in ytd_set(c)]
    facts.append(flow(100, None, END, "LongTermDebtNoncurrent"))
    combined = lambda v: flow(v, None, END, "DebtLongtermAndShorttermCombinedAmount")
    assert sec.extract(facts + [combined(101)]).debt == 100
    assert sec.extract(facts + [combined(80)]).debt == 180


# --- Seans dışı fiyatlar ve dünya haberleri ---

def chart(times, closes, **meta):
    meta = {"regularMarketPrice": 100.0, "regularMarketTime": 1000, **meta}
    return {"chart": {"result": [{"meta": meta, "timestamp": times,
                                  "indicators": {"quote": [{"close": closes}]}}]}}


def test_session_quote_uses_last_trade_after_close():
    q = seans.parse(chart([900, 1100, 1200, 1300], [98.0, 97.0, 95.0, None]), True)
    assert (q.last, q.base) == (95.0, 100.0) and q.change == pytest.approx(-0.05)


def test_stock_without_session_trade_has_no_quote():
    assert seans.parse(chart([900, 1000], [98.0, 100.0]), True) is None


def test_index_compares_with_previous_close():
    q = seans.parse(chart([], [], previousClose=80.0), False)
    assert q.change == pytest.approx(0.25)


def world_file(folder, day, **kw):
    event = {"baslik": "olay", "ozet": "özet", "onem": 2, "sektorler": {"uzay": -1}, "kaynaklar": ["https://x"], **kw}
    (folder / f"{day}.json").write_text(json.dumps(
        {"kontrol": f"{day}T12:00:00+03:00", "olaylar": [event, {**event, "baslik": "büyük", "onem": 3}]}))


def test_world_news_expires_and_sorts_by_importance(tmp_path):
    world_file(tmp_path, "2026-12-28")
    day, events = dunya.load(tmp_path, date(2027, 1, 4), {"uzay"})
    assert [e["baslik"] for e in events] == ["büyük", "olay"]
    assert any("Uzay olumsuz" in line for line in dunya.section((day, events), {"uzay": "Uzay"}))
    assert dunya.load(tmp_path, date(2027, 1, 5), {"uzay"}) is None


@pytest.mark.parametrize("bad", [{"kaynaklar": []}, {"sektorler": {"yok": 1}}, {"sektorler": {"uzay": 5}}, {"onem": 9},
                                 {"tur": "söylenti"}, {"tur": "dedikodu"}])
def test_world_news_rejects_bad_entries(tmp_path, bad):
    world_file(tmp_path, "2026-12-28", **bad)
    with pytest.raises(ValueError):
        dunya.load(tmp_path, date(2026, 12, 28), {"uzay"})


def test_old_news_check_is_flagged(tmp_path):
    world_file(tmp_path, "2026-12-28")
    world = dunya.load(tmp_path, date(2026, 12, 28), {"uzay"})
    text = lambda hours: "\n".join(dunya.section(world, {"uzay": "Uzay"}, world[0] + timedelta(hours=hours)))
    assert "Uyarı" not in text(1) and "Uyarı" in text(3)


def test_sharpest_move_finds_the_half_hour():
    t0 = 1_800_000_000
    payload = chart([t0, t0 + 1800, t0 + 3600, t0 + 7200], [100.0, 99.8, 98.8, 97.0])
    start, end, change = seans.sharpest_move(payload)
    assert (start.timestamp(), end.timestamp()) == (t0 + 1800, t0 + 3600) and change == pytest.approx(98.8 / 99.8 - 1)
    assert seans.sharpest_move(chart([], [])) is None


def test_rumors_are_listed_apart_with_their_origin(tmp_path):
    world_file(tmp_path, "2026-12-28", tur="söylenti", kim="Reuters", olasilik="%89, geçen hafta %85")
    path = tmp_path / "2026-12-28.json"
    note = json.loads(path.read_text())
    note["olaylar"][1] = {k: v for k, v in note["olaylar"][1].items() if k not in ("tur", "kim", "olasilik")}
    path.write_text(json.dumps(note))
    text = "\n".join(dunya.section(dunya.load(tmp_path, date(2026, 12, 28), {"uzay"}), {"uzay": "Uzay"}))
    news, rumors = text.split("### Söylentiler")
    assert "büyük" in news and "**olay**" not in news
    assert "**olay**" in rumors and "Kimden: Reuters. Olasılık: %89" in rumors


def test_notes_in_the_repository_are_valid(tmp_path):
    keys = {s.key for s in load_sectors()}
    for path in (Path(__file__).parent.parent / "dunya").glob("*.json"):
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        assert dunya.load(tmp_path, date.fromisoformat(path.stem), keys)
