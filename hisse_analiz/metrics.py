"""Bilanço ve fiyattan ölçütler. Hesaplanamayan ölçüt None kalır, tahmin edilmez."""
from datetime import timedelta

from .prices import Prices
from .sec import Financials

# ad -> (Türkçe etiket, yüksek mi iyi, biçim)
METRICS = {
    "pe": ("Fiyat/kazanç", False, "x"),
    "pb": ("Piyasa/defter değeri", False, "x"),
    "ev_sales": ("Firma değeri/satış", False, "x"),
    "fcf_yield": ("Serbest nakit getirisi", True, "%"),
    "rev_growth": ("Satış büyümesi (yıllık)", True, "%"),
    "op_margin": ("Faaliyet marjı", True, "%"),
    "roe": ("Özkaynak kârlılığı", True, "%"),
    "net_cash_ratio": ("Net nakit/piyasa değeri", True, "%"),
    "runway": ("Nakit ömrü (yıl)", True, "yıl"),
    "dilution": ("Hisse sayısı artışı", False, "%"),
    "momentum_6m": ("6 aylık getiri", True, "%"),
}
MAX_RUNWAY = 10.0


def _div(a, b):
    return a / b if a is not None and b else None


def compute(f: Financials, p: Prices, extra_shares: float = 0) -> dict:
    """`extra_shares`: borsada işlem görmeyen ama ortaklık payı olan hisse sınıfları."""
    split = p.split_factor_since(f.period_end) if f.period_end else 1.0
    cap = (f.shares * split + extra_shares) * p.last if f.shares else None
    liquid = f.cash + (f.short_investments or 0) if f.cash is not None else None
    net_cash = liquid - f.debt if None not in (liquid, f.debt) else None
    ev = cap - net_cash if cap is not None and net_cash is not None else None
    # Yatırım harcaması ayrı raporlanmamışsa sıfır saymak nakit akışını şişirir; boş bırakılır.
    fcf = f.operating_cash - f.capex if None not in (f.operating_cash, f.capex) else None
    burn_base = fcf if fcf is not None else f.operating_cash

    runway = None
    if burn_base is not None and liquid is not None:
        runway = MAX_RUNWAY if burn_base >= 0 else min(MAX_RUNWAY, liquid / -burn_base)

    past = p.on_or_before(p.days[-1] - timedelta(days=182))
    growth = _div(f.revenue, f.revenue_prior) if (f.revenue_prior or 0) > 0 else None
    change = _div(f.shares, f.shares_prior)
    return {
        "price": p.last, "price_date": p.days[-1].isoformat(), "market_cap": cap,
        "period_end": f.period_end.isoformat() if f.period_end else None,
        "loss_making": f.net_income is not None and f.net_income <= 0,
        "annualized_from_days": f.annualized_from_days,
        "restated": f.restated, "manual": f.manual,
        "one_off_profit": (f.net_income or 0) > 0 and f.operating_income is not None
                          and f.net_income > f.operating_income,
        "negative_equity": f.equity is not None and f.equity <= 0,
        "pe": _div(cap, f.net_income) if (f.net_income or 0) > 0 else None,
        "pb": _div(cap, f.equity) if (f.equity or 0) > 0 else None,
        "ev_sales": _div(ev, f.revenue) if (f.revenue or 0) > 0 else None,
        "fcf_yield": _div(fcf, cap),
        "rev_growth": growth - 1 if growth is not None else None,
        "op_margin": _div(f.operating_income, f.revenue) if (f.revenue or 0) > 0 else None,
        "roe": _div(f.net_income, f.equity) if (f.equity or 0) > 0 else None,
        "net_cash_ratio": _div(net_cash, cap),
        "runway": runway,
        "dilution": change - 1 if change is not None else None,
        "momentum_6m": p.last / past - 1 if past and p.days[0] <= p.days[-1] - timedelta(days=182) else None,
    }
