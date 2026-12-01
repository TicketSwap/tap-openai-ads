from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from singer_sdk.testing import SuiteConfig, get_tap_test_class

from tap_openai_ads.tap import TapOpenAIAds

SAMPLE_CONFIG = {
    "api_key": os.getenv("TAP_OPENAI_ADS_API_KEY"),
    "start_date": (datetime.now(tz=timezone.utc).date() - timedelta(days=7)).isoformat(),
}

TestTapOpenAIAds = get_tap_test_class(
    tap_class=TapOpenAIAds,
    config=SAMPLE_CONFIG,
    suite_config=SuiteConfig(max_records_limit=100, ignore_no_records=True),
)
