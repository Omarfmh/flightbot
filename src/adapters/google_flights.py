"""Google Flights price-calendar adapter backed by SerpApi.

The calendar endpoint returns round-trip prices for a complete departure-date
window in one request. This is substantially more quota-efficient than making
one Google Flights request per departure date.
"""

import asyncio
import logging
import os
from datetime import date, timedelta

import httpx

from src.adapters.base import BaseAdapter
from src.adapters.scan_dates import DEFAULT_DAYS_BETWEEN_SCANS, build_scan_dates
from src.models import AppSettings, PriceResult, RouteConfig

logger = logging.getLogger(__name__)

DAYS_BETWEEN_SCANS = DEFAULT_DAYS_BETWEEN_SCANS
SERPAPI_ENDPOINT = "https://serpapi.com/search"
REQUEST_TIMEOUT_SECONDS = 45
REQUEST_CURRENCY = "USD"
REQUEST_LANGUAGE = "es"
REQUEST_COUNTRY = "co"


def _search_google_round_trip_calendar(
    route: RouteConfig,
    start_date: date,
    end_date: date,
    return_days: int,
    api_key: str | None = None,
) -> dict:
    """Fetch Google Flights round-trip prices for every outbound date in a window."""
    key = api_key or os.getenv("SERPAPI_API_KEY")
    if not key:
        raise RuntimeError(
            "Falta SERPAPI_API_KEY. Configurá el secret SERPAPI_API_KEY en GitHub Actions."
        )

    params = {
        "engine": "google_flights_calendar",
        "departure_id": route.origin.upper(),
        "arrival_id": route.destination.upper(),
        "type": "1",
        "date_range_start": start_date.isoformat(),
        "date_range_end": end_date.isoformat(),
        "round_trip_days": str(return_days),
        "currency": REQUEST_CURRENCY,
        "hl": REQUEST_LANGUAGE,
        "gl": REQUEST_COUNTRY,
        "api_key": key,
    }

    response = httpx.get(
        SERPAPI_ENDPOINT,
        params=params,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code >= 400:
        # Do not include request.url here: SerpApi places the private key in its query.
        raise RuntimeError(
            f"SerpApi respondió HTTP {response.status_code}: {response.text[:300]}"
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("SerpApi devolvió una respuesta que no es JSON válido.") from exc

    if not isinstance(payload, dict):
        raise RuntimeError("SerpApi devolvió una estructura JSON inesperada.")

    api_error = payload.get("error")
    if api_error:
        raise RuntimeError(f"SerpApi rechazó la búsqueda: {api_error}")

    status = (payload.get("search_metadata") or {}).get("status")
    if status and str(status).lower() != "success":
        raise RuntimeError(f"SerpApi terminó con estado inesperado: {status}")

    return payload


def _extract_calendar_fares(
    payload: dict,
    route: RouteConfig,
    expected_dates: set[date],
    return_days: int,
) -> list[dict]:
    """Normalize only valid round-trip calendar rows for requested dates."""
    normalized_by_date: dict[date, dict] = {}

    for row in payload.get("prices") or []:
        if not isinstance(row, dict):
            continue

        try:
            departure = date.fromisoformat(str(row["outbound_date"]))
            returning = date.fromisoformat(str(row["return_date"]))
            price = float(row["price"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

        if departure not in expected_dates:
            continue
        if returning != departure + timedelta(days=return_days):
            continue
        if price <= 0:
            continue

        candidate = {
            "departure_date": departure,
            "return_date": returning,
            "price": price,
            "currency": REQUEST_CURRENCY,
        }
        current = normalized_by_date.get(departure)
        if current is None or price < current["price"]:
            normalized_by_date[departure] = candidate

    return [normalized_by_date[day] for day in sorted(normalized_by_date)]


class GoogleFlightsAdapter(BaseAdapter):
    """Adapter for Google Flights round-trip calendar prices via SerpApi."""

    @property
    def source_name(self) -> str:
        return "google_flights"

    @staticmethod
    def _build_scan_dates(route: RouteConfig, today: date) -> list[date]:
        """Build the list of departure dates to scan."""
        return build_scan_dates(route, today, DAYS_BETWEEN_SCANS)

    async def fetch_prices(self, route: RouteConfig) -> list[PriceResult]:
        """Fetch round-trip prices in one calendar request per trip duration."""
        if route.trip_type != "round_trip":
            logger.error(
                "Google Flights Calendar solo admite ida y vuelta; se omite %s→%s.",
                route.origin,
                route.destination,
            )
            return []

        dates_to_scan = self._build_scan_dates(route, date.today())
        if not dates_to_scan:
            logger.info(
                "Google Flights: no hay fechas futuras para %s→%s.",
                route.origin,
                route.destination,
            )
            return []

        if not os.getenv("SERPAPI_API_KEY"):
            raise RuntimeError(
                "Falta SERPAPI_API_KEY. Configurá el secret en Settings → Secrets and variables → Actions."
            )

        durations = range(
            self.settings.trip_duration_min_days,
            self.settings.trip_duration_max_days + 1,
        )
        expected_dates = set(dates_to_scan)
        results: list[PriceResult] = []

        logger.info(
            "Google Flights Calendar: %s→%s, %d fechas de salida y duración %d-%d días; "
            "una consulta por duración.",
            route.origin,
            route.destination,
            len(dates_to_scan),
            self.settings.trip_duration_min_days,
            self.settings.trip_duration_max_days,
        )

        for return_days in durations:
            payload = await asyncio.to_thread(
                _search_google_round_trip_calendar,
                route,
                min(dates_to_scan),
                max(dates_to_scan),
                return_days,
            )
            fares = _extract_calendar_fares(
                payload,
                route,
                expected_dates,
                return_days,
            )

            for fare in fares:
                results.append(
                    PriceResult(
                        source=self.source_name,
                        airline="Tarifa calendario Google Flights",
                        origin=route.origin,
                        destination=route.destination,
                        date=(
                            f"{fare['departure_date'].isoformat()} → "
                            f"{fare['return_date'].isoformat()}"
                        ),
                        price=fare["price"],
                        currency=fare["currency"],
                        # The calendar API returns prices, not flight details/stops.
                        stops=-1,
                    )
                )

            await asyncio.sleep(self.settings.delay_between_requests_seconds)

        results.sort(key=lambda item: item.price)
        logger.info(
            "Google Flights Calendar: %d precios completos de ida y vuelta para %s→%s.",
            len(results),
            route.origin,
            route.destination,
        )
        return results
