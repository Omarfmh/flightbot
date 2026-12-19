"""Tests for Google Flights links included in Telegram alerts."""

import html
from urllib.parse import parse_qs, urlparse

from src.models import PriceResult
from src.notifier import _format_message, _google_flights_search_url


def _make_result(**overrides):
    values = {
        "source": "google_flights",
        "airline": "Tarifa calendario Google Flights",
        "origin": "EZE",
        "destination": "MTR",
        "date": "2027-01-23 → 2027-02-12",
        "price": 919,
        "currency": "USD",
        "stops": -1,
    }
    values.update(overrides)
    return PriceResult(**values)


def test_google_flights_url_contains_exact_round_trip_route_and_dates():
    url = _google_flights_search_url(_make_result())
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "www.google.com"
    assert parsed.path == "/travel/flights/search"
    assert params["q"] == [
        "Round trip flights from EZE to MTR on 2027-01-23 returning 2027-02-12"
    ]
    assert params["curr"] == ["USD"]
    assert params["hl"] == ["es"]
    assert params["gl"] == ["co"]


def test_telegram_alert_contains_clickable_google_flights_link():
    message = _format_message(_make_result())

    assert '<a href="https://www.google.com/travel/flights/search?' in message
    assert "Ver opciones y comprar en Google Flights</a>" in message
    assert "&amp;curr=USD" in message
    assert "&amp;hl=es" in message

    href = message.split('<a href="', 1)[1].split('"', 1)[0]
    params = parse_qs(urlparse(html.unescape(href)).query)
    assert params["q"][0].endswith("on 2027-01-23 returning 2027-02-12")


def test_link_is_omitted_when_alert_has_no_round_trip_return_date():
    result = _make_result(date="2027-01-23")
    assert _google_flights_search_url(result) is None
    assert "<a href=" not in _format_message(result)


def test_link_is_omitted_when_return_date_is_invalid():
    assert _google_flights_search_url(
        _make_result(date="2027-01-23 → not-a-date")
    ) is None


def test_telegram_alert_starts_with_nala_greeting():
    message = _format_message(_make_result())

    assert message.startswith(
        "Hola , soy nala y encontre estos vuelos para que me vengas a ver"
    )
    assert message.index("Hola , soy nala") < message.index("ALERTA DE PRECIO")
    assert message.index("Hola , soy nala") < message.index("Ver opciones y comprar")


def test_historical_resend_is_marked_in_message():
    result = _make_result(tags=["HistoricalResend"])
    message = _format_message(result)

    assert message.startswith(
        "Hola , soy nala y encontre estos vuelos para que me vengas a ver"
    )
    assert "↩️ Reenvío de alerta anterior" in message
