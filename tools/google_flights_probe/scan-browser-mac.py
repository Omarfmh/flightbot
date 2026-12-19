#!/usr/bin/env python3
"""Scan all configured Buenos Aires departure dates using local Google Flights WebKit.

The URL is generated with fast-flights' protobuf builder, but results are read
from the rendered Google Flights page (not fast-flights' fragile HTML parser).
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, timedelta
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from fast_flights import FlightQuery, Passengers, create_query
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

ORIGIN_GOOGLE = "/m/01ly5m"  # Buenos Aires city/metro, includes EZE and AEP
DESTINATION = "MTR"
START_DATE = date(2027, 1, 20)
END_DATE = date(2027, 1, 25)
TRIP_DAYS = 20
CURRENCY = "USD"
WAIT_AFTER_NAVIGATION_MS = 15000

TIME_RE = re.compile(r"^\d{1,2}:\d{2}\s*[AP]M$", re.I)
PRICE_RE = re.compile(r"(?:US\$|\$)\s*([0-9][0-9,]*(?:\.\d{2})?)")
ROUTE_RE = re.compile(r"\b([A-Z]{3})\s*[–—-]\s*([A-Z]{3})\b")
STOPS_RE = re.compile(r"\b(nonstop|\d+\s+stops?)\b", re.I)
DURATION_RE = re.compile(r"\b\d+\s*hr(?:s)?(?:\s+\d+\s*min)?\b", re.I)


def build_url(departure: date) -> str:
    returning = departure + timedelta(days=TRIP_DAYS)
    query = create_query(
        flights=[
            FlightQuery(
                date=departure.isoformat(),
                from_airport=ORIGIN_GOOGLE,
                to_airport=DESTINATION,
            ),
            FlightQuery(
                date=returning.isoformat(),
                from_airport=DESTINATION,
                to_airport=ORIGIN_GOOGLE,
            ),
        ],
        trip="round-trip",
        seat="economy",
        passengers=Passengers(adults=1),
        language="en",
        currency=CURRENCY,
    )
    parts = urlsplit(query.url())
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    params["gl"] = "ar"
    params["hl"] = "en"
    params["curr"] = CURRENCY
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), ""))


def parse_flights(body: str, departure: date) -> list[dict]:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    # A real card begins with "departure time" followed by a standalone dash.\n    # Arrival times can also look like HH:MM AM/PM, so do not treat them as card starts.\n    starts = [\n        i for i, line in enumerate(lines[:-1])\n        if TIME_RE.fullmatch(line) and lines[i + 1] in {"–", "—", "-"}\n    ]
    flights: list[dict] = []

    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        block = lines[start:end]
        block_text = "\n".join(block)

        route_match = ROUTE_RE.search(block_text)
        price_match = PRICE_RE.search(block_text)
        if not route_match or not price_match:
            continue

        origin, destination = route_match.groups()
        if destination != DESTINATION:
            continue

        price = float(price_match.group(1).replace(",", ""))
        if price <= 0:
            continue

        arrival_index = next(
            (i for i, line in enumerate(block) if re.fullmatch(r"\d{1,2}:\d{2}\s*[AP]M(?:\+\d+)?", line, re.I)),
            None,
        )
        airline = "Unknown"
        if arrival_index is not None and arrival_index + 1 < len(block):
            airline = block[arrival_index + 1].split("Operated by", 1)[0].strip() or "Unknown"

        stops_match = STOPS_RE.search(block_text)
        stops_text = stops_match.group(1).lower() if stops_match else ""
        stops = 0 if stops_text == "nonstop" else int(re.search(r"\d+", stops_text).group()) if stops_text else 0

        duration_match = DURATION_RE.search(block_text)
        flights.append({
            "source": "Google Flights",
            "departure_date": departure.isoformat(),
            "return_date": (departure + timedelta(days=TRIP_DAYS)).isoformat(),
            "origin": origin,
            "destination": destination,
            "airline": airline,
            "departure_time": block[0],
            "price": price,
            "currency": CURRENCY,
            "stops": stops,
            "duration": duration_match.group(0) if duration_match else None,
        })

    # Avoid duplicate cards if Google renders the same itinerary twice.
    unique: dict[tuple, dict] = {}
    for flight in flights:
        key = (
            flight["departure_date"],
            flight["origin"],
            flight["airline"],
            flight["departure_time"],
            flight["price"],
        )
        unique[key] = flight
    return list(unique.values())


def main() -> int:
    all_flights: list[dict] = []
    failures: list[dict] = []

    with sync_playwright() as playwright:
        browser = playwright.webkit.launch(headless=True)
        context = browser.new_context(
            locale="en-US",
            timezone_id="America/Argentina/Buenos_Aires",
            viewport={"width": 1440, "height": 1000},
        )
        page = context.new_page()

        departure = START_DATE
        while departure <= END_DATE:
            returning = departure + timedelta(days=TRIP_DAYS)
            url = build_url(departure)
            print(
                f"\nBuscando Buenos Aires → Montería: "
                f"{departure.isoformat()} a {returning.isoformat()}",
                flush=True,
            )

            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=90000)
                page.wait_for_timeout(WAIT_AFTER_NAVIGATION_MS)
                body = page.locator("body").inner_text(timeout=20000)

                date_loaded = (
                    departure.strftime("%b %-d").lower() in body.lower()
                    or departure.strftime("%B %-d").lower() in body.lower()
                )
                result_loaded = bool(re.search(r"\d+\s+results? returned|No flights", body, re.I))
                if response is None or response.status >= 400 or not result_loaded or not date_loaded:
                    failures.append({
                        "departure_date": departure.isoformat(),
                        "http_status": response.status if response else None,
                        "page_title": page.title(),
                        "body_sample": body[:1200],
                    })
                else:
                    found = parse_flights(body, departure)
                    print(f"Resultados visibles: {len(found)}", flush=True)
                    all_flights.extend(found)
                    if not found:
                        failures.append({
                            "departure_date": departure.isoformat(),
                            "http_status": response.status,
                            "page_title": page.title(),
                            "reason": "Google cargó resultados, pero el parser no reconoció tarjetas.",
                            "body_sample": body[:2000],
                        })
            except PlaywrightTimeoutError as exc:
                failures.append({
                    "departure_date": departure.isoformat(),
                    "reason": f"Timeout: {exc}",
                })
            except Exception as exc:
                failures.append({
                    "departure_date": departure.isoformat(),
                    "reason": repr(exc),
                })

            departure += timedelta(days=1)
            time.sleep(2)

        browser.close()

    all_flights.sort(key=lambda item: item["price"])
    summary = {
        "source": "Google Flights rendered in local WebKit",
        "route": "Buenos Aires → Montería (MTR)",
        "departure_window": f"{START_DATE.isoformat()} to {END_DATE.isoformat()}",
        "trip_duration_days": TRIP_DAYS,
        "currency": CURRENCY,
        "searches": (END_DATE - START_DATE).days + 1,
        "flights_found": len(all_flights),
        "cheapest_price": all_flights[0]["price"] if all_flights else None,
        "under_usd_650": [flight for flight in all_flights if flight["price"] <= 650],
        "flights": all_flights,
        "failures": failures,
    }
    print("\n=== RESULTADO FINAL ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if failures:
        return 2
    if not all_flights:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
