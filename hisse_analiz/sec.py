"""SEC EDGAR bilançolarını edgartools üzerinden okur."""
import os
from dataclasses import dataclass, replace
from datetime import date, timedelta

# SEC, istekleri yapanı tanımak ister. Kendi iletişim bilgini SEC_KIMLIK ile verebilirsin.
DEFAULT_IDENTITY = "hisse-analiz research tool"

REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
           "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")
NET_INCOME = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")
OPERATING_INCOME = ("OperatingIncomeLoss",)
OPERATING_CASH = ("NetCashProvidedByUsedInOperatingActivities",
                  "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
         "PaymentsToAcquireOtherPropertyPlantAndEquipment")
EQUITY = ("StockholdersEquity",
          "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
CASH = ("CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")
SHORT_INVESTMENTS = ("ShortTermInvestments", "MarketableSecuritiesCurrent",
                     "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
                     "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent")
DEBT_LONG = ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
             "ConvertibleLongTermNotesPayable", "ConvertibleDebtNoncurrent",
             "ConvertibleNotesPayableNoncurrent", "LongTermNotesAndLoans", "LongTermNotesPayable")
DEBT_CURRENT = ("DebtCurrent",)
DEBT_SHORT = ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent",
              "NotesPayableCurrent", "ConvertibleNotesPayableCurrent")
DEBT_TOTAL = ("LongTermDebt", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")
BORROWINGS = ("ShortTermBorrowings", "CommercialPaper", "LinesOfCreditCurrent", "ShortTermBankLoansAndNotesPayable")
COMBINED = ("DebtLongtermAndShorttermCombinedAmount",)
DEBT_OTHER = ("DebtInstrumentCarryingAmount", "ConvertibleNotesPayable", "ConvertibleDebt")
INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt")
INTEREST_LIMIT = 0.01  # satışa oranla; altı önemsiz sayılır
INTEREST_FLOOR = 5e6
MAX_INTEREST_RATE = 0.12
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding",
          "WeightedAverageNumberOfSharesOutstandingBasic",
          "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")


@dataclass
class Financials:
    period_end: date | None = None
    revenue: float | None = None
    revenue_prior: float | None = None
    net_income: float | None = None
    operating_income: float | None = None
    operating_cash: float | None = None
    capex: float | None = None
    equity: float | None = None
    cash: float | None = None
    short_investments: float | None = None
    debt: float | None = None
    shares: float | None = None
    shares_prior: float | None = None
    restated: bool = False  # geçen yılın satışı sonradan düzeltilmiş (iş kolu satışı gibi)
    manual: bool = False  # SEC'den değil, şirket açıklamasından elle girildi
    annualized_from_days: int | None = None  # yeni halka arzlarda 12 aylık veri yoksa


def _named(facts, names, *units):
    wanted = {f"us-gaap:{n}": n for n in names}
    out = {n: [] for n in names}
    for f in facts:
        n = wanted.get(f.concept)
        # Genel kurul belgesi (DEF 14A) kârı bazen milyon birimiyle yazar; bilanço sayılmaz.
        if n and f.unit in units and f.numeric_value is not None and f.form_type != "DEF 14A":
            out[n].append(f)
    return out


def _days(f):
    return (f.period_end - f.period_start).days + 1 if f.period_start else 0


def _latest_filed(rows):
    """Aynı dönem birkaç kez raporlanır; son raporlanan (düzeltilmiş) değer geçerlidir.
    Yıllık değerde yıllık rapor önce gelir: bazı şirketler sonraki 10-Q'da çeyreği yıl diye etiketler."""
    def rank(f):
        yearly = 350 <= _days(f) <= 380 and f.form_type.startswith(("10-K", "20-F", "40-F"))
        return yearly, f.filing_date

    best = {}
    for f in rows:
        key = (f.period_start, f.period_end)
        if key not in best or rank(f) >= rank(best[key]):
            best[key] = f
    return best


def ttm_at(rows, end: date) -> float | None:
    """`end` tarihinde biten son 12 ay: yıllık değer ya da yıllık + bu yıl - geçen yıl."""
    best = _latest_filed(rows)
    near = lambda a, b, tol=10: abs((a - b).days) <= tol
    ending = [f for (_, e), f in best.items() if near(e, end, 3)]
    for f in ending:
        if 350 <= _days(f) <= 380:
            return f.numeric_value
    for ytd in sorted((f for f in ending if 80 <= _days(f) <= 290), key=_days, reverse=True):
        annual = [f for f in best.values() if 350 <= _days(f) <= 380
                  and near(f.period_end, ytd.period_start - timedelta(days=1))]
        prior = [f for f in best.values() if near(f.period_end, ytd.period_end - timedelta(days=364))
                 and abs(_days(f) - _days(ytd)) <= 10]
        if annual and prior:
            return annual[0].numeric_value + ytd.numeric_value - prior[0].numeric_value
    quarters = [f for f in best.values() if 80 <= _days(f) <= 100]
    total, cursor = 0.0, end
    for _ in range(4):
        hit = [f for f in quarters if near(f.period_end, cursor)]
        if not hit:
            return None
        total += hit[0].numeric_value
        cursor = hit[0].period_start - timedelta(days=1)
    return total


def _fix_mislabeled_years(groups):
    """Bazı şirketler yıllık satışı SEC'e son çeyrek diye etiketler. Tek çeyrek, önceki
    9 aydan büyük olamaz; öyleyse değer yıllıktır ve dönemi buna göre düzeltilir."""
    for name, rows in groups.items():
        best = _latest_filed(rows)
        fixed = []
        for f in rows:
            nine = None
            if 80 <= _days(f) <= 100:
                nine = next((y for y in best.values() if 260 <= _days(y) <= 290
                             and abs((y.period_end - f.period_start).days) <= 3), None)
            if nine and f.numeric_value > nine.numeric_value > 0:
                f = replace(f, period_start=nine.period_start)
            fixed.append(f)
        groups[name] = fixed
    return groups


def _first_ttm(groups, end):
    for rows in groups.values():
        value = ttm_at(rows, end)
        if value is not None:
            return value
    return None


def _year_ago(groups, end):
    """Geçen yılın aynı dönem sonu. 52-53 haftalık takvimlerde tarih birkaç gün kayar."""
    target = end - timedelta(days=364)
    ends = {f.period_end for rows in groups.values() for f in rows if _days(f) >= 80}
    close = [d for d in ends if abs((d - target).days) <= 15]
    return min(close, key=lambda d: abs((d - target).days)) if close else target


SAME_REVENUE = 0.02


def _growth_pair(groups, end, year_ago):
    """(satış, geçen yılın satışı, düzeltildi mi). Büyüme yalnızca aynı muhasebe kaleminin iki
    dönemi arasında hesaplanır. En büyük kalem toplam satıştır; ondan küçük olanlar satışın yalnızca
    bir bölümüdür (örneğin madencilik geliri hariç) ve kullanılmaz."""
    found = []
    for rows in groups.values():
        current = ttm_at(rows, end)
        if current is None:
            continue
        fixed = _restated_pair(rows, end, year_ago)
        found.append((*fixed, True) if fixed else (current, ttm_at(rows, year_ago), False))
    if not found:
        return None, None, False
    total = max(current for current, _, _ in found)
    same = [f for f in found if f[0] >= total - SAME_REVENUE * abs(total)]
    return next((f for f in same if f[1] is not None), same[0])


RESTATEMENT_LIMIT = 0.02


def _restated_pair(rows, end, year_ago):
    """Şirket bir iş kolunu satınca geçen yılın ara dönemi yeniden yazılır, yıllık değer yazılmaz.
    İkisini karıştırmak büyümeyi şişirir. Bu durumda yıllık değer aynı oranda düzeltilir ve
    büyüme, aynı raporda yan yana duran iki ara dönemden alınır."""
    now = _ytd({"x": rows}, end) or next(
        ((f.numeric_value, _days(f)) for f in _latest_filed(rows).values()
         if abs((f.period_end - end).days) <= 3 and 80 <= _days(f) <= 100), None)
    if now is None:
        return None
    versions = sorted((f for f in rows if abs((f.period_end - year_ago).days) <= 3
                       and abs(_days(f) - now[1]) <= 10), key=lambda f: f.filing_date)
    if len(versions) < 2 or versions[0].numeric_value <= 0 or versions[-1].numeric_value <= 0:
        return None
    first, last = versions[0].numeric_value, versions[-1].numeric_value
    annual = [f for f in _latest_filed(rows).values() if 350 <= _days(f) <= 380
              and versions[-1].period_end < f.period_end <= end]
    if abs(last / first - 1) <= RESTATEMENT_LIMIT or not annual:
        return None
    if annual[0].filing_date >= versions[-1].filing_date:
        return None
    current = annual[0].numeric_value * last / first + now[0] - last
    return current, current * last / now[0]


def _ytd(groups, end):
    """`end` tarihinde biten, en az 6 aylık en uzun dönem: (değer, gün)."""
    for rows in groups.values():
        hit = [f for f in _latest_filed(rows).values()
               if abs((f.period_end - end).days) <= 3 and 170 <= _days(f) <= 290]
        if hit:
            best = max(hit, key=_days)
            return best.numeric_value, _days(best)
    return None


def _annualized(groups, end):
    found = _ytd(groups, end)
    return found[0] * 365 / found[1] if found else None


def _fix_share_units(shares, facts, end):
    """Bazı şirketler hisse sayısını SEC'e bin ya da milyon birimiyle yanlış girer.
    Çeyrek kârı / hisse başı kâr gerçek büyüklüğü verir."""
    if not shares:
        return shares
    quarter = lambda groups: next(
        (f.numeric_value for rows in groups.values() for f in _latest_filed(rows).values()
         if abs((f.period_end - end).days) <= 3 and 80 <= _days(f) <= 100), None)
    income = quarter(_named(facts, NET_INCOME, "USD"))
    eps = quarter(_named(facts, ("EarningsPerShareDiluted", "EarningsPerShareBasic",
                                 "EarningsPerShareBasicAndDiluted"),
                          "USD per share", "USD/shares"))
    if not income or not eps:
        return shares
    ratio = abs(income / eps) / shares
    for scale in (1_000, 1_000_000):
        if scale / 3 < ratio < scale * 3:
            return shares * scale
    return shares


def _instant(groups, end):
    for rows in groups.values():
        hit = [f for f in rows if not f.period_start or f.period_start == f.period_end]
        hit = [f for f in hit if abs((f.period_end - end).days) <= 3]
        if hit:
            return max(hit, key=lambda f: f.filing_date).numeric_value
    return None


def _shares_at(groups, end):
    """Hisse sayısı: o tarihte biten en kısa dönemin (çeyreğin) ortalaması."""
    for rows in groups.values():
        hit = [f for f in _latest_filed(rows).values()
               if abs((f.period_end - end).days) <= 10 and _days(f) >= 80]
        if hit:
            return min(hit, key=_days).numeric_value
    return None


def _debt(usd, end, interest, revenue):
    """Toplam finansal borç. Şirketler farklı kalemler kullandığından en büyük toplam alınır.
    Ödenen faiz bulunan borca göre çok yüksekse borcun bir bölümü tanınmamıştır: None döner."""
    at = lambda names: _instant(usd(names), end)
    short = at(DEBT_CURRENT)
    if short is None:
        short = (at(DEBT_SHORT) or 0) + (at(BORROWINGS) or 0)
    debt = max((at(DEBT_LONG) or 0) + short, at(DEBT_TOTAL) or 0) or at(DEBT_OTHER) or 0
    # Bu kalem çoğu şirkette toplam borcun tekrarıdır; Super Micro'da ise tahviller dışındaki banka borcudur.
    combined = at(COMBINED) or 0
    if abs(combined - debt) > 0.10 * debt:
        debt += combined
    interest = interest or 0
    if interest > max(INTEREST_FLOOR, INTEREST_LIMIT * (revenue or 0)) and interest > MAX_INTEREST_RATE * debt:
        return None
    return debt


def extract(facts) -> Financials:
    usd = lambda names: _named(facts, names, "USD")
    income = usd(NET_INCOME)
    ends = [f.period_end for rows in income.values() for f in rows if _days(f) >= 80]
    if not ends:
        return Financials()
    end = max(ends)
    year_ago = _year_ago(income, end)
    revenue = _fix_mislabeled_years(usd(REVENUE))
    shares = _named(facts, SHARES, "shares")

    current, prior, restated = _growth_pair(revenue, end, year_ago)
    flow, annualized_from = _first_ttm, None
    debt = _debt(usd, end, flow(usd(INTEREST), end), current)
    capex = usd(CAPEX)
    # Kimi şirket yatırım harcamasını yıllık ve çeyreklik raporda farklı kalemle yazar.
    capex["hepsi"] = [f for rows in capex.values() for f in rows]
    if current is None and _ytd(revenue, end):
        flow, annualized_from = _annualized, _ytd(revenue, end)[1]
        current, prior = _annualized(revenue, end), _annualized(revenue, year_ago)

    return Financials(
        period_end=end, revenue=current, revenue_prior=prior,
        net_income=flow(income, end),
        operating_income=flow(usd(OPERATING_INCOME), end),
        operating_cash=flow(usd(OPERATING_CASH), end),
        capex=flow(capex, end),
        equity=_instant(usd(EQUITY), end), cash=_instant(usd(CASH), end),
        short_investments=_instant(usd(SHORT_INVESTMENTS), end), debt=debt,
        shares=_fix_share_units(_shares_at(shares, end), facts, end),
        # Halka arzda imtiyazlı paylar dönüşür; hisse artışı seyrelme sayılmaz.
        shares_prior=None if annualized_from else
        _fix_share_units(_shares_at(shares, year_ago), facts, year_ago),
        restated=restated, annualized_from_days=annualized_from,
    )


def fetch(cik: int) -> Financials:
    from edgar import Company, set_identity
    set_identity(os.environ.get("SEC_KIMLIK", DEFAULT_IDENTITY))
    return extract(Company(cik).get_facts().get_all_facts())
