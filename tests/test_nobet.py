import json
from datetime import datetime, timedelta, timezone

import pytest

from hisse_analiz import nobet
from hisse_analiz.config import load_sectors

NIGHT = datetime(2026, 12, 28, 7, 0, tzinfo=timezone.utc)    # New York'ta 02.00
DAY = datetime(2026, 12, 28, 16, 0, tzinfo=timezone.utc)     # New York'ta 11.00


def futures(start, closes):
    times = [int((start + timedelta(minutes=5 * i)).timestamp()) for i in range(len(closes))]
    return {"chart": {"result": [{"timestamp": times, "indicators": {"quote": [{"close": closes}]}}]}}


def test_night_move_alarms_and_day_needs_more():
    closes = [28058, 28040, 27987, 27940, 27911]
    night = nobet.largest_move(futures(NIGHT, closes), NIGHT)
    day = nobet.largest_move(futures(DAY, closes), DAY)
    assert "fiyat" in nobet.price_alarm(night, [])
    assert nobet.price_alarm(day, []) == {} and nobet.price_alarm(None, ["x"]) == {}


def test_move_already_checked_is_ignored_and_slow_drift_is_not_a_jump():
    closes = [100, 99, 99, 99, 99]
    assert nobet.largest_move(futures(NIGHT, closes), NIGHT + timedelta(hours=1)) is None
    drift = nobet.largest_move(futures(NIGHT, [100 - 0.05 * i for i in range(20)]), NIGHT)
    assert nobet.price_alarm(drift, []) == {}


def test_market_post_lowers_the_price_bar():
    move = (NIGHT, -0.0045)
    assert nobet.price_alarm(move, []) == {}
    assert "tariff" in nobet.price_alarm(move, ["New tariff on China"])["fiyat"]
    # 29 Aralık 2026: ABD açılışındaki sıradan %0,29'luk oynama bir paylaşıma denk gelip boşuna alarm vermişti.
    assert nobet.price_alarm((DAY, 0.0029), ["Iran is desperate to make a Deal"]) == {}
    assert nobet.price_alarm((NIGHT, -0.0026), ["prisoner swap"]) == {}


def test_feed_keeps_recent_market_posts():
    item = "<item><title>{}</title><description/><pubDate>{}</pubDate></item>"
    feed = ("<rss><channel>" + item.format("Strike on Cuba", "Mon, 28 Dec 2026 07:08:00 +0000")
            + item.format("Happy birthday", "Mon, 28 Dec 2026 07:09:00 +0000")
            + item.format("Tariff news", "Mon, 28 Dec 2026 07:10:00 +0000")
            + item.format("Tariff news", "Sun, 27 Dec 2026 07:08:00 +0000") + "</channel></rss>").encode()
    assert nobet.market_posts(feed, NIGHT) == ["(28.12 07:08 UTC) Strike on Cuba"]


def odds(tag="politics", jump=0.8, volume=9e6):
    return {"slug": "cuba", "tags": [{"slug": tag}], "markets": [
        {"question": "US strike?", "oneHourPriceChange": jump, "volume24hr": volume, "lastTradePrice": 0.97}]}


def test_odds_jump_needs_topic_size_and_volume():
    assert "%97" in nobet.odds_alarms(nobet.watched({"events": [odds(), odds(tag="nba")]}))["olasilik:cuba"]
    assert nobet.odds_alarms([odds(jump=0.05), odds(volume=1000)]) == {}
    with pytest.raises(ValueError):
        nobet.watched({"events": [odds(tag="nba")]})


def test_reddit_spike_only_for_listed_stocks():
    row = lambda t, now, before: {"ticker": t, "mentions": now, "mentions_24h_ago": before}
    ours = {"MU", "NVDA", "SNDK"}
    calm = [row("SPY", 1000, 1000), row("GME", 900, 10), row("NVDA", 200, 150), row("SNDK", 60, None)]
    assert set(nobet.reddit_alarms({"results": [*calm, row("MU", 400, 40)]}, ours)) == {"reddit:MU"}
    monday = [row("SPY", 1000, 200), row("NVDA", 600, 100), row("MU", 300, 60)]
    assert nobet.reddit_alarms({"results": monday}, ours) == {}


def test_repeats_and_daily_limit_are_silent():
    ago = lambda h: (NIGHT - timedelta(hours=h)).isoformat()
    assert nobet.fresh({"fiyat": "x"}, {"fiyat": ago(1)}, NIGHT) == {}
    assert nobet.fresh({"fiyat": "x"}, {"fiyat": ago(5)}, NIGHT)
    full = {str(h): ago(h) for h in range(2, 2 + 2 * nobet.MAX_PER_DAY, 2)}
    assert nobet.fresh({"yeni": "x", "fiyat": "y"}, full, NIGHT) == {"fiyat": "y"}


def test_ticker_list_matches_the_config():
    assert nobet.tickers() == {t for s in load_sectors() for t in s.stocks}


def test_delayed_prices_between_two_runs_are_not_missed(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    # Önceki çalıştırma 15 dakika önceydi; sert hareketin fiyatı o sırada henüz yayımlanmamıştı.
    prices = futures(now - timedelta(minutes=30), [100, 100, 97])
    state = tmp_path / "durum.json"
    state.write_text(json.dumps({"son": (now - timedelta(minutes=15)).isoformat()}))
    replies = {nobet.FUTURES: json.dumps(prices), nobet.TRUMP: "<rss/>", nobet.REDDIT: '{"results": []}',
               nobet.ODDS: json.dumps({"events": [odds(jump=0)]})}
    fired = []
    monkeypatch.setattr(nobet, "get", lambda url: replies[url].encode())
    monkeypatch.setattr(nobet, "fire", fired.append)
    monkeypatch.setenv("NOBET_DURUM", str(state))
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.delenv("DENEME", raising=False)
    nobet.main()
    assert len(fired) == 1 and "Nasdaq" in fired[0]
    nobet.main()
    assert len(fired) == 1


def test_frozen_futures_fall_back_to_the_fund(monkeypatch):
    frozen, live = futures(NIGHT - timedelta(hours=2), [100, 100]), futures(NIGHT - timedelta(minutes=20), [100, 98])
    replies = {nobet.FUTURES: frozen, nobet.BACKUP: live}
    monkeypatch.setattr(nobet, "get", lambda url: json.dumps(replies[url]).encode())
    assert nobet.price_data(NIGHT) == live
    replies[nobet.FUTURES] = live
    replies[nobet.BACKUP] = None
    assert nobet.price_data(NIGHT) == live


def test_last_price_is_compared_between_runs_when_candles_are_missing():
    def quote(when, price):
        return {"chart": {"result": [{"meta": {"symbol": "NQ=F", "regularMarketTime": when, "regularMarketPrice": price}}]}}
    state = {}
    assert nobet.sampled_move(quote(1000, 100.0), state) is None
    assert nobet.sampled_move(quote(1000, 100.0), state) is None
    when, change = nobet.sampled_move(quote(4600, 99.0), state)
    assert when.timestamp() == 4600 and round(change, 4) == -0.01
    assert nobet.sampled_move(quote(14600, 90.0), state) is None


def test_follow_up_lists_only_alarmed_open_markets():
    events = [{"slug": "a", "markets": [{"question": "Q1", "lastTradePrice": 0.4}, {"question": "Q2", "closed": True}]},
              {"slug": "b", "markets": [{"question": "Q3", "lastTradePrice": 0.9}]}]
    assert nobet.follow_up(events, {"olasilik:a": "x"}) == ["Q1 %40"]


def test_disputed_market_is_marked_in_the_alarm():
    event = odds(jump=-0.84)
    plain = " ".join(nobet.odds_alarms([event]).values())
    event["markets"][0]["umaResolutionStatus"] = "disputed"
    assert "itirazda" not in plain and "itirazda" in " ".join(nobet.odds_alarms([event]).values())


def test_repeat_disputes_and_gossip_do_not_alarm():
    event = odds(jump=-0.3)
    assert nobet.odds_alarms([event], {"olasilik:cuba": "x"})
    event["markets"][0]["umaResolutionStatus"] = "proposed"
    assert nobet.odds_alarms([event]) and not nobet.odds_alarms([event], {"olasilik:cuba": "x"})
    event["markets"][0] |= {"umaResolutionStatus": None, "question": "Will 4 affairs be reported?"}
    assert not nobet.odds_alarms([event])


def test_tweet_count_bets_do_not_alarm():
    event = odds(jump=0.49)
    event["markets"][0]["question"] = "Will Elon Musk post 360-379 tweets from December 25 to January 1, 2027?"
    assert not nobet.odds_alarms([event])


def test_settled_odds_break_the_quiet_period():
    event = odds(jump=-0.37)
    event["markets"][0]["lastTradePrice"] = 0.17
    first = nobet.odds_alarms([event])
    sent = {k: NIGHT.isoformat() for k in first}
    event["markets"][0]["lastTradePrice"] = 0.004
    later = NIGHT + timedelta(minutes=15)
    second = nobet.fresh(nobet.odds_alarms([event], sent), sent, later)
    assert list(second) == ["olasilik:cuba:kesin"]
    sent |= {k: later.isoformat() for k in second}
    assert not nobet.fresh(nobet.odds_alarms([event], sent), sent, later + timedelta(minutes=15))
