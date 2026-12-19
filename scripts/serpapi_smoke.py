"""Live smoke test for the configured SerpApi Google Flights calendar query."""

import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.adapters.google_flights import (
    _extract_calendar_fares,
    _search_google_round_trip_calendar,
)
from src.models import RouteConfig

START_DATE = date(2027, 1, 20)
END_DATE = date(2027, 1, 25)
RETURN_DAYS = 20
MIN_THRESHOLD_USD = 650
MAX_THRESHOLD_USD = 759


def main() -> int:
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        print("ERROR: falta el secret SERPAPI_API_KEY en GitHub Actions.")
        return 1

    expected_dates = {
        date.fromordinal(day)
        for day in range(START_DATE.toordinal(), END_DATE.toordinal() + 1)
    }
    total_fares = 0
    alert_candidates = 0

    for origin in ("EZE", "AEP"):
        route = RouteConfig(
            origin=origin,
            destination="MTR",
            sources=["google_flights"],
            min_threshold_usd=MIN_THRESHOLD_USD,
            threshold_usd=MAX_THRESHOLD_USD,
            trip_type="round_trip",
            depart_from=START_DATE.isoformat(),
            depart_to=END_DATE.isoformat(),
            scan_step_days=1,
        )
        print(
            f"\n=== Google Flights Calendar: {origin}->MTR; "
            f"{START_DATE}..{END_DATE}; return +{RETURN_DAYS} days; market=CO ===",
            flush=True,
        )
        payload = _search_google_round_trip_calendar(
            route,
            START_DATE,
            END_DATE,
            RETURN_DAYS,
            api_key=api_key,
        )
        fares = _extract_calendar_fares(
            payload,
            route,
            expected_dates,
            RETURN_DAYS,
        )
        print(f"Valid round-trip rows: {len(fares)}", flush=True)

        for fare in fares:
            within_threshold = MIN_THRESHOLD_USD <= fare["price"] <= MAX_THRESHOLD_USD
            if within_threshold:
                alert_candidates += 1
            print(
                f"{fare['departure_date']} → {fare['return_date']}: "
                f"USD {fare['price']:.2f}"
                + ("  [IN ALERT RANGE]" if within_threshold else ""),
                flush=True,
            )
        total_fares += len(fares)

    print(
        f"\nLive smoke test completed. Complete round-trip prices: {total_fares}; "
        f"prices in USD {MIN_THRESHOLD_USD}-{MAX_THRESHOLD_USD}: {alert_candidates}.",
        flush=True,
    )
    if total_fares != 12:
        print("ERROR: se esperaban 6 fechas por cada uno de los 2 orígenes.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
