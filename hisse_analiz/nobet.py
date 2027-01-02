"""Ani olay nöbetçisi: piyasayı oynatan bir işaret görünce taramayı başlatır.

GitHub Actions her 15 dakikada bir çalıştırır (.github/workflows/nobet.yml); yalnızca standart kitaplığı kullanır.
Olayı önceden bilmez, çabuk fark ettirir. Fiyat eşikleri son 10 haftada haftada yaklaşık 8 alarm veriyordu.
"""
import gzip
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
FUTURES = "https://query1.finance.yahoo.com/v8/finance/chart/NQ=F?range=1d&interval=5m&includePrePost=true"
BACKUP = FUTURES.replace("NQ=F", "QQQ")
ODDS = "https://gamma-api.polymarket.com/events/keyset?closed=false&order=volume24hr&ascending=false&limit=100"
REDDIT = "https://apewisdom.io/api/v1.0/filter/all-stocks/page/1"
TRUMP = "https://www.trumpstruth.org/feed?limit=100"

MOVE_OPEN, MOVE_CLOSED = 0.010, 0.005     # Nasdaq 100 vadelisinin yarım saatlik hareketi; ABD seansı içinde, dışında
WITH_POST = 0.8                           # aynı dakikalarda Trump piyasayı ilgilendiren bir şey yazdıysa eşiğin bu kadarı yeter
WINDOW = timedelta(minutes=30)
ODDS_JUMP, ODDS_VOLUME = 0.15, 250_000    # bir saatte 15 puan; 24 saatlik hacim, dolar
REDDIT_MENTIONS, REDDIT_TIMES = 150, 4    # 24 saatteki anılma sayısı ve listenin geneline göre kat
# Sonuç önerilmiş ya da itirazdaysa fiyat yeni bir olayı değil, geçmiş bir olayın kurala uyup uymadığını yansıtabilir.
DISPUTED = {"proposed": " Bahse sonuç önerilmiş; fiyat eski bir olay hakkındaki kural kararını yansıtıyor olabilir.",
            "disputed": " Bahsin sonucu itirazda; fiyat eski bir olay hakkındaki kural tartışmasını yansıtıyor olabilir."}
GOSSIP = re.compile(r"\btweets?\b|\btruth social posts?\b|\baffairs?\b|\bdating\b|\bdivorce|\bpregnan", re.I)   # özel hayat ve paylaşım sayısı bahisleri piyasa haberi değildir
TOPICS = {"politics", "geopolitics", "world", "economy", "fed", "finance", "business", "tech", "ai"}
KEYWORDS = re.compile(r"tariff|china|taiwan|chip|semiconductor|nvidia|\bfed\b|federal reserve|interest rate|strike|"
                      r"missile|military|\bwar\b|iran|cuba|russia|sanction|\boil\b|stock market|ceasefire", re.I)
SETTLED = 0.03                            # olasılık buna ya da tersine inince olay gerçekleşmiş sayılır
QUIET = timedelta(hours=4)                # aynı işaret bu süre içinde yeniden alarm vermez
MAX_PER_DAY = 6                           # sert fiyat hareketi bu sınıra takılmaz
ALARM_PR = 1
MAX_LOOKBACK = timedelta(hours=3)
SAMPLE_GAP = timedelta(minutes=75)         # mum yokken Yahoo son fiyatı saatte bir yeniler
MAX_AGE = timedelta(minutes=45)            # bundan eski fiyat donmuş sayılır
DELAY = timedelta(minutes=20)              # Yahoo vadeli fiyatını yaklaşık 10 dakika geç verir, mumlar 5 dakikalıktır


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
        return gzip.decompress(body) if resp.headers.get("Content-Encoding") == "gzip" else body


def largest_move(payload: dict, since: datetime) -> tuple[datetime, float] | None:
    """`since`ten sonra biten yarım saatlik hareketlerin en büyüğü: (bitiş, değişim)."""
    r = payload["chart"]["result"][0]
    points = [(datetime.fromtimestamp(t, timezone.utc), c)
              for t, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []) if c]
    moves = [(t1, c1 / c0 - 1) for i, (t0, c0) in enumerate(points)
             for t1, c1 in points[i + 1:] if t1 - t0 <= WINDOW and t1 > since]
    return max(moves, key=lambda m: abs(m[1]), default=None)


def last_price_time(payload: dict) -> datetime:
    r = payload["chart"]["result"][0]
    closes = r["indicators"]["quote"][0].get("close") or []
    times = [t for t, c in zip(r.get("timestamp") or [], closes) if c]
    return datetime.fromtimestamp(times[-1] if times else 0, timezone.utc)


def price_data(now: datetime) -> dict:
    """Vadeli fiyatları; Yahoo'da donduysa seans dışı saatlerde de işlem gören QQQ fonu."""
    futures = json.loads(get(FUTURES))
    if now - last_price_time(futures) <= MAX_AGE:
        return futures
    backup = json.loads(get(BACKUP))
    if now - last_price_time(backup) <= MAX_AGE:
        print("Vadeli fiyatı eski, QQQ kullanıldı")
        return backup
    print("Vadeli ve QQQ mumları eski, yalnızca son fiyat karşılaştırılıyor")
    return futures


def sampled_move(payload: dict, state: dict) -> tuple[datetime, float] | None:
    """Mum gelmediğinde son fiyatı önceki çalıştırmalarda görülenle karşılaştır; son fiyatı `state`e yazar."""
    meta = payload["chart"]["result"][0].get("meta") or {}
    if meta.get("symbol") != "NQ=F" or not meta.get("regularMarketPrice"):
        return None
    when, price = int(meta["regularMarketTime"]), float(meta["regularMarketPrice"])
    before = state.get("ornek")
    if before and when <= before[0]:
        return None
    state["ornek"] = [when, price]
    if not before or when - before[0] > SAMPLE_GAP.total_seconds():
        return None
    return datetime.fromtimestamp(when, timezone.utc), price / before[1] - 1


def futures_move(now: datetime, since: datetime, state: dict) -> tuple[datetime, float] | None:
    data = price_data(now)
    sampled = sampled_move(data, state)
    return largest_move(data, since) if now - last_price_time(data) <= MAX_AGE else sampled


def threshold(when: datetime) -> float:
    ny = when.astimezone(NEW_YORK)
    return MOVE_OPEN if ny.weekday() < 5 and time(9, 30) <= ny.time() < time(16) else MOVE_CLOSED


def market_posts(feed: bytes, since: datetime) -> list[str]:
    """`since`ten sonraki paylaşımlar; aynı metnin yeniden paylaşımı yeni haber değildir, sayılmaz."""
    items = []
    for item in ET.fromstring(feed).iter("item"):
        text = re.sub(r"<[^>]+>", " ", f"{item.findtext('title') or ''} {item.findtext('description') or ''}")
        items.append((parsedate_to_datetime(item.findtext("pubDate")), " ".join(text.split())[:300]))
    old = {text for when, text in items if when <= since}
    return [f"({when.astimezone(timezone.utc):%d.%m %H:%M} UTC) {text}" for when, text in items
            if when > since and text not in old and KEYWORDS.search(text)]


def price_alarm(move, posts: list[str]) -> dict[str, str]:
    if not move:
        return {}
    when, change = move
    if abs(change) < threshold(when) and not (posts and abs(change) >= WITH_POST * threshold(when)):
        return {}
    text = f"Nasdaq 100 vadelisi {when:%H:%M} UTC'ye kadar yarım-bir saatte %{100 * change:+.2f} oynadı."
    return {"fiyat": text + (f" Aynı dakikalarda Trump paylaşımı: {posts[0]}" if posts else "")}


def watched(payload: dict) -> list[dict]:
    """Siyaset ve ekonomi olayları. Hiç yoksa veri biçimi değişmiştir; sessizce boş geçme."""
    events = [e for e in payload["events"] if TOPICS & {t.get("slug") for t in e.get("tags") or []}]
    if not events:
        raise ValueError(f"{len(payload['events'])} olayın hiçbiri izlenen konularda değil")
    return events


def odds_alarms(events: list[dict], sent: dict[str, str] = {}) -> dict[str, str]:
    """Sonucu önerilmiş ya da itirazdaki bir bahis, olayı son iki günde bildirildiyse yeniden alarm vermez."""
    out = {}
    for e in events:
        for m in e.get("markets") or []:
            if GOSSIP.search(m["question"]) or (m.get("umaResolutionStatus") in DISPUTED and f"olasilik:{e.get('slug')}" in sent):
                continue
            jump = float(m.get("oneHourPriceChange") or 0)
            if abs(jump) >= ODDS_JUMP and float(m.get("volume24hr") or 0) >= ODDS_VOLUME:
                now = float(m.get("lastTradePrice") or 0)
                # Olay gerçekleşince ilk düşüş için başlayan sessizlik süresi kesin sonucu gizlemesin.
                settled = not m.get("umaResolutionStatus") and not SETTLED <= now <= 1 - SETTLED
                out[f"olasilik:{e.get('slug')}" + (":kesin" if settled else "")] = (f"Polymarket, \"{m['question']}\": bir saatte "
                                                    f"{100 * jump:+.0f} puan, şimdi %{100 * now:.0f}." + DISPUTED.get(m.get("umaResolutionStatus"), ""))
    return out


def follow_up(events: list[dict], sent: dict[str, str]) -> list[str]:
    """Son iki günde alarm vermiş olayların güncel olasılıkları; günlüğe yazılır, alarm vermez."""
    return [f"{m['question']} %{100 * float(m.get('lastTradePrice') or 0):.0f}"
            for e in events if f"olasilik:{e.get('slug')}" in sent or f"olasilik:{e.get('slug')}:kesin" in sent
            for m in e.get("markets") or [] if not m.get("closed") and not GOSSIP.search(m["question"])]


def reddit_alarms(payload: dict, tickers: set[str]) -> dict[str, str]:
    """Hafta sonundan sonra bütün hisseler daha çok anılır; bu yüzden artış listenin toplam artışıyla karşılaştırılır."""
    rows = [(r["ticker"], int(r["mentions"] or 0), int(r.get("mentions_24h_ago") or 0)) for r in payload["results"]]
    overall = max(1.0, sum(now for _, now, _ in rows) / max(1, sum(before for *_, before in rows)))
    out = {}
    for ticker, now, before in rows:
        if ticker in tickers and now >= REDDIT_MENTIONS and now >= REDDIT_TIMES * overall * max(before, 1):
            out[f"reddit:{ticker}"] = f"Reddit'te {ticker} 24 saatte {now} kez anıldı, önceki 24 saatte {before}."
    return out


def fresh(alarms: dict[str, str], sent: dict[str, str], now: datetime) -> dict[str, str]:
    """Yakın zamanda bildirilenleri ve günlük sınırı aşanları ayıkla."""
    times = [datetime.fromisoformat(t) for t in sent.values()]
    if len({t for t in times if now - t < timedelta(days=1)}) >= MAX_PER_DAY:
        alarms = {k: v for k, v in alarms.items() if k == "fiyat" or k.endswith(":kesin")}
    return {k: v for k, v in alarms.items() if k not in sent or now - datetime.fromisoformat(sent[k]) >= QUIET}


def tickers() -> set[str]:
    """sektorler.yaml'daki hisseler; nöbetçi paket kurmadan çalışsın diye YAML kitaplığı kullanılmaz."""
    text = (Path(__file__).parent / "sektorler.yaml").read_text(encoding="utf-8")
    return set(re.findall(r"\b([A-Z][A-Z.\-]{0,5}):\s*\d{3,}", text))


def fire(text: str) -> None:
    """Alarm kanalı olan çekme isteğine yorum yaz; taramayı o yorum başlatır."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/issues/{ALARM_PR}/comments",
        data=json.dumps({"body": text}).encode(),
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        resp.read()


def main() -> None:
    now = datetime.now(timezone.utc)
    path = Path(os.environ.get("NOBET_DURUM", "nobet-durum.json"))
    state = json.loads(path.read_text()) if path.exists() else {}
    since = max(datetime.fromisoformat(state["son"]) if "son" in state else now - WINDOW, now - MAX_LOOKBACK)

    failed = []

    def attempt(name, action, default):
        try:
            result = action()
            print(f"{name}: tamam")
            return result
        except Exception as exc:
            failed.append(name)
            print(f"::warning::{name} okunamadı: {type(exc).__name__}: {exc}")
            return default

    posts = attempt("Trump paylaşımları", lambda: market_posts(get(TRUMP), since - DELAY - WINDOW), [])
    move = attempt("Vadeli", lambda: futures_move(now, since - DELAY, state), None)
    alarms = price_alarm(move, posts)
    events = attempt("Polymarket", lambda: watched(json.loads(get(ODDS))), [])
    alarms |= odds_alarms(events, state.get("bildirilen", {}))
    for line in follow_up(events, state.get("bildirilen", {})):
        print("Takip:", line)
    alarms |= attempt("Reddit", lambda: reddit_alarms(json.loads(get(REDDIT)), tickers()), {})
    print(f"En sert hareket: {move and f'{100 * move[1]:+.2f}%'}; ilgili paylaşım: {len(posts)}; işaret: {alarms or 'yok'}")

    if os.environ.get("DENEME") == "true":
        alarms = {f"deneme:{now.isoformat()}": "Bu bir denemedir, tarama yapma; yalnızca bağlantının çalıştığını bildir."}
    sent = state.get("bildirilen", {})
    new = fresh(alarms, sent, now)
    if new and os.environ.get("GITHUB_TOKEN"):
        fire("Nöbetçi alarmı:\n" + "\n".join(f"- {v}" for v in new.values()))
        sent |= {k: now.isoformat() for k in new if not k.startswith("deneme")}
        print(f"Alarm gönderildi: {len(new)} işaret")
    elif new:
        print("::warning::GITHUB_TOKEN yok, alarm gönderilmedi")
    recent = {k: t for k, t in sent.items() if now - datetime.fromisoformat(t) < timedelta(days=2)}
    # Vadeli okunamadıysa aralığı kapatma ki sonraki çalıştırma aradaki hareketi de görsün.
    seen = state.get("son", since.isoformat()) if "Vadeli" in failed else now.isoformat()
    path.write_text(json.dumps({"son": seen, "bildirilen": recent, "ornek": state.get("ornek")}))
    if len(failed) == 4:
        sys.exit("Hiçbir kaynak okunamadı")


if __name__ == "__main__":
    main()
