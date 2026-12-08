from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from tap_openai_ads.streams import AdGroupInsightsStream, CampaignInsightsStream
from tap_openai_ads.tap import TapOpenAIAds

CONFIG = {"api_key": "test-key", "start_date": "2026-10-01"}
BASE = "https://api.ads.openai.com/v1"
YESTERDAY = (datetime.now(tz=timezone.utc).date() - timedelta(days=1)).isoformat()


def _insight(day: str) -> dict:
    return {
        "id": f"day={day}:entity_id=cmpn_1",
        "start_time": 1777075200,
        "end_time": 1777161600,
        "readable_time": day,
        "campaign_id": "cmpn_1",
        "campaign_name": "oaid-nl-uwc-serps-test",
        "impressions": 1200,
        "clicks": 36,
        "spend": 18.42,
    }


def _sync(requests_mock, capsys, state: dict | None = None) -> tuple[list[dict], list]:
    requests_mock.get(
        f"{BASE}/campaigns",
        json={
            "object": "list",
            "data": [{"id": "cmpn_1", "budget": {"daily_spend_limit_micros": 100000000}}],
            "has_more": False,
        },
    )
    requests_mock.get(
        f"{BASE}/ad_groups",
        json={
            "object": "list",
            "data": [{"id": "adgrp_1", "name": "Buyer general"}],
            "has_more": False,
        },
    )
    insights = requests_mock.get(
        f"{BASE}/ad_account/insights?aggregation_level=campaign",
        [
            {"json": {"data": [_insight("2026-10-21")], "last_id": "page_1", "has_more": True}},
            {"json": {"data": [_insight("2026-10-22")], "last_id": "page_2", "has_more": False}},
        ],
    )
    ad_group_insight = {
        **_insight("2026-10-21"),
        "ad_group_id": "adgrp_1",
        "ad_group_name": "Buyer general",
    }
    requests_mock.get(
        f"{BASE}/ad_account/insights?aggregation_level=ad_group",
        json={"data": [ad_group_insight], "has_more": False},
    )
    TapOpenAIAds(config=CONFIG, state=state).sync_all()
    messages = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    return messages, insights.request_history


def _records(messages: list[dict], stream: str) -> list[dict]:
    return [m["record"] for m in messages if m.get("stream") == stream and "record" in m]


def _query(request) -> dict[str, list[str]]:
    return parse_qs(urlparse(request.url).query)


def test_insights_request_paginates_and_authenticates(requests_mock, capsys):
    messages, requests = _sync(requests_mock, capsys)
    records = [
        m["record"] for m in messages if m.get("stream") == "campaign_insights" and "record" in m
    ]
    assert [r["readable_time"] for r in records] == ["2026-10-21", "2026-10-22"]
    assert records[0]["spend"] == 18.42
    campaign = next(
        m["record"] for m in messages if m.get("stream") == "campaigns" and "record" in m
    )
    assert campaign["budget"] == {"daily_spend_limit_micros": 100000000}

    first, second = requests
    assert first.headers["Authorization"] == "Bearer test-key"
    query = _query(first)
    assert query["fields[]"] == list(CampaignInsightsStream.fields)
    assert query["time_granularity"] == ["daily"]
    assert query["aggregation_level"] == ["campaign"]
    assert json.loads(query["time_ranges[]"][0]) == {
        "type": "date_range",
        "since": "2026-09-24",
        "until": YESTERDAY,
    }
    assert "after" not in query
    assert _query(second)["after"] == ["page_1"]

    bookmarks = [m["value"]["bookmarks"] for m in messages if m["type"] == "STATE"][-1]
    assert bookmarks["campaign_insights"]["replication_key_value"] == "2026-10-22"


def test_bookmark_rewinds_by_lookback(requests_mock, capsys):
    state = {
        "bookmarks": {
            "campaign_insights": {
                "replication_key": "readable_time",
                "replication_key_value": "2026-11-20",
            }
        }
    }
    _, requests = _sync(requests_mock, capsys, state)
    since = json.loads(_query(requests[0])["time_ranges[]"][0])["since"]
    assert since == "2026-11-13"


def test_ad_groups_carry_their_campaign(requests_mock, capsys):
    messages, _ = _sync(requests_mock, capsys)
    assert _records(messages, "ad_groups") == [
        {"id": "adgrp_1", "name": "Buyer general", "campaign_id": "cmpn_1"}
    ]
    ad_groups_request = next(r for r in requests_mock.request_history if r.path == "/v1/ad_groups")
    assert _query(ad_groups_request)["campaign_id"] == ["cmpn_1"]

    [record] = _records(messages, "ad_group_insights")
    assert (record["ad_group_id"], record["campaign_id"], record["spend"]) == (
        "adgrp_1",
        "cmpn_1",
        18.42,
    )
    ad_group_request = next(
        r
        for r in requests_mock.request_history
        if _query(r).get("aggregation_level") == ["ad_group"]
    )
    assert _query(ad_group_request)["fields[]"] == list(AdGroupInsightsStream.fields)
