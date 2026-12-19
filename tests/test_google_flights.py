"""Tests for the Google Flights Calendar adapter backed by SerpApi."""

import asyncio
from datetime import date

import pytest

from src.adapters.google_flights import (
    GoogleFlightsAdapter,
    _extract_calendar_fares,
    _search_google_round_trip_calendar,
)
from src.models import AppSettings, RouteConfig

TODAY = date(2026, 7, 8)


def _make_route(**overrides):
    defaults = dict(
        origin="EZE",
        destination="MTR",
        sources=["google_flights"],
        threshold_usd=650,
        trip_type="round_trip",
        depart_from="2027-01-20",
        depart_to="2027-01-25",
        scan_step_days=1,
    )
    defaults.update(overrides)
    return RouteConfig(**defaults)


def test_window_scans_between_from_and_to():
    route = _make_route(depart_from="2026-08-01", depart_to="2026-08-31")
    dates = GoogleFlightsAdapter._build_scan_dates(route, TODAY)
    assert dates[0] == date(2026, 8, 1)
    assert dates[-1] == date(2026, 8, 31)
    assert (dates[1] - dates[0]).days == 1


def test_window_start_in_past_is_clamped_to_tomorrow():
    route = _make_route(depart_from="2026-07-01", depart_to="2026-07-20")
    dates = GoogleFlightsAdapter._build_scan_dates(route, TODAY)
    assert dates[0] == date(2026, 7, 9)
    assert all(day > TODAY for day in dates)


def test_window_fully_in_past_yields_no_dates():
    route = _make_route(depart_from="2026-05-01", depart_to="2026-06-01")
    assert GoogleFlightsAdapter._build_scan_dates(route, TODAY) == []


def test_invalid_window_falls_back_to_classic_mode():
    route = _make_route(
        depart_from="not-a-date",
        depart_to="2026-08-31",
        months_ahead=2,
    )
    dates = GoogleFlightsAdapter._build_scan_dates(route, TODAY)
    assert dates
    assert dates[0] > TODAY
    assert (dates[-1] - TODAY).days <= 2 * 30


def test_classic_mode_respects_active_months():
    route = _make_route(
        months_ahead=6,
        active_months=[9, 10],
        depart_from=None,
        depart_to=None,
    )
    dates = GoogleFlightsAdapter._build_scan_dates(route, TODAY)
    assert dates
    assert all(day.month in (9, 10) for day in dates)


def test_classic_mode_without_active_months_scans_everything():
    route = _make_route(months_ahead=1, depart_from=None, depart_to=None)
    dates = GoogleFlightsAdapter._build_scan_dates(route, TODAY)
    assert dates[0] == date(2026, 7, 9)
    assert (dates[-1] - TODAY).days <= 30


def test_calendar_request_uses_one_query_for_date_window(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"search_metadata": {"status": "Success"}, "prices": []}

    def fake_get(url, *, params, timeout):
        captured.update(url=url, params=params, timeout=timeout)
        return FakeResponse()

    monkeypatch.setattr("src.adapters.google_flights.httpx.get", fake_get)
    payload = _search_google_round_trip_calendar(
        _make_route(),
        date(2027, 1, 20),
        date(2027, 1, 25),
        20,
        api_key="test-key",
    )

    assert payload["search_metadata"]["status"] == "Success"
    assert captured["url"] == "https://serpapi.com/search"
    assert captured["params"] == {
        "engine": "google_flights_calendar",
        "departure_id": "EZE",
        "arrival_id": "MTR",
        "type": "1",
        "date_range_start": "2027-01-20",
        "date_range_end": "2027-01-25",
        "round_trip_days": "20",
        "currency": "USD",
        "hl": "es",
        "gl": "co",
        "api_key": "test-key",
    }
    assert captured["timeout"] == 45


def test_calendar_rows_are_filtered_to_exact_dates_and_twenty_day_returns():
    payload = {
        "prices": [
            {"outbound_date": "2027-01-20", "return_date": "2027-02-09", "price": 612},
            {"outbound_date": "2027-01-21", "return_date": "2027-02-11", "price": 590},
            {"outbound_date": "2027-01-22", "return_date": "2027-02-11", "price": 0},
            {"outbound_date": "2027-01-26", "return_date": "2027-02-15", "price": 580},
            {"outbound_date": "bad-date", "return_date": "2027-02-09", "price": 550},
        ]
    }

    fares = _extract_calendar_fares(
        payload,
        _make_route(),
        {date(2027, 1, 20), date(2027, 1, 21), date(2027, 1, 22)},
        20,
    )
    assert fares == [
        {
            "departure_date": date(2027, 1, 20),
            "return_date": date(2027, 2, 9),
            "price": 612.0,
            "currency": "USD",
        }
    ]


def test_calendar_keeps_lowest_duplicate_price_for_same_date():
    payload = {
        "prices": [
            {"outbound_date": "2027-01-20", "return_date": "2027-02-09", "price": 630},
            {"outbound_date": "2027-01-20", "return_date": "2027-02-09", "price": 610},
        ]
    }
    fares = _extract_calendar_fares(
        payload, _make_route(), {date(2027, 1, 20)}, 20
    )
    assert len(fares) == 1
    assert fares[0]["price"] == 610


def test_adapter_queries_each_route_window_once_and_marks_stops_unknown(monkeypatch):
    monkeypatch.setenv("SERPAPI_API_KEY", "test-key")
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 19)

    monkeypatch.setattr("src.adapters.google_flights.date", FixedDate)
    calls = []

    def fake_search(route, start, end, return_days):
        calls.append((route.origin, start, end, return_days))
        return {
            "search_metadata": {"status": "Success"},
            "prices": [
                {"outbound_date": "2027-01-20", "return_date": "2027-02-09", "price": 612},
                {"outbound_date": "2027-01-21", "return_date": "2027-02-10", "price": 640},
            ],
        }

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(
        "src.adapters.google_flights._search_google_round_trip_calendar",
        fake_search,
    )
    monkeypatch.setattr("src.adapters.google_flights.asyncio.sleep", no_sleep)

    adapter = GoogleFlightsAdapter(
        AppSettings(
            trip_duration_min_days=20,
            trip_duration_max_days=20,
            delay_between_requests_seconds=0,
        )
    )
    results = asyncio.run(adapter.fetch_prices(_make_route()))

    assert calls == [("EZE", date(2027, 1, 20), date(2027, 1, 25), 20)]
    assert [result.price for result in results] == [612.0, 640.0]
    assert results[0].date == "2027-01-20 → 2027-02-09"
    assert results[0].currency == "USD"
    assert results[0].stops == -1


def test_calendar_response_error_is_reported_without_leaking_api_key(monkeypatch):
    class FakeResponse:
        status_code = 429
        text = "monthly search limit reached"

    monkeypatch.setattr(
        "src.adapters.google_flights.httpx.get",
        lambda *_args, **_kwargs: FakeResponse(),
    )
    with pytest.raises(RuntimeError, match="HTTP 429"):
        _search_google_round_trip_calendar(
            _make_route(),
            date(2027, 1, 20),
            date(2027, 1, 25),
            20,
            api_key="do-not-log-this",
        )


def test_one_way_routes_are_rejected():
    adapter = GoogleFlightsAdapter(AppSettings())
    result = asyncio.run(adapter.fetch_prices(_make_route(trip_type="one_way")))
    assert result == []
