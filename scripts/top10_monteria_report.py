"""Send the ten cheapest Monteria round-trip calendar fares to Telegram.

This report deliberately ignores configured price thresholds and alert cooldowns.
Google Flights Calendar returns date/price options, not individual itineraries.
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datetime import date
from urllib.parse import urlencode

import httpx

from src.adapters.google_flights import GoogleFlightsAdapter
from src.config import load_config
from src.models import PriceResult
from src.notifier import _google_flights_search_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

FX_URL = "https://open.er-api.com/v6/latest/USD"
TOP_N = 10


def get_usd_cop_rate() -> tuple[float, str]:
    """Get a fresh USD/COP conversion rate from the public ExchangeRate-API endpoint."""
    response = httpx.get(FX_URL, timeout=20.0)
    response.raise_for_status()
    payload = response.json()
    if payload.get("result") != "success":
        raise RuntimeError(f"FX API returned an unexpected response: {payload.get('result')}")
    rate = float(payload["rates"]["COP"])
    if rate <= 0:
        raise RuntimeError("FX API returned an invalid USD/COP rate.")
    return rate, str(payload.get("time_last_update_utc", "actualización no informada"))


async def collect_fares():
    routes, settings = load_config()
    adapter = GoogleFlightsAdapter(settings)
    all_fares = []
    for route in routes:
        if route.destination != "MTR" or route.origin not in {"EZE", "AEP"}:
            continue
        fares = await adapter.fetch_prices(route)
        logger.info("%s→%s: %d precios", route.origin, route.destination, len(fares))
        all_fares.extend(fares)
    return sorted(all_fares, key=lambda fare: fare.price)


def format_report(fares: list[PriceResult], usd_cop: float, fx_updated: str) -> str:
    selected = fares[:TOP_N]
    lines = [
        "Hola , soy nala y encontre estos vuelos para que me vengas a ver",
        "",
        "✈️ <b>TOP 10 — Buenos Aires → Montería</b>",
        "Ordenados del menor precio al mayor.",
        "Viaje redondo · regreso 20 días después de la salida.",
        "",
    ]
    for index, fare in enumerate(selected, start=1):
        cop = round(fare.price * usd_cop)
        lines.extend([
            f"<b>{index}. {fare.origin} → MTR</b>",
            f"📅 {fare.date}",
            f"💵 USD {fare.price:,.0f} · <b>COP $ {cop:,.0f}</b>",
            f'🔗 <a href="{_google_flights_search_url(fare)}">Ver opciones en Google Flights</a>',
            "",
        ])
    if not selected:
        lines.append("Google Flights no devolvió tarifas para las fechas configuradas.")
    lines.extend([
        f"💱 Conversión: 1 USD = COP $ {usd_cop:,.2f}",
        f"Actualización de tasa: {fx_updated}",
        "",
        "<i>Precios orientativos del calendario de Google Flights. Confirma tarifa, equipaje y disponibilidad al abrir el itinerario.</i>",
    ])
    return "\n".join(lines)


async def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
    if not os.getenv("SERPAPI_API_KEY"):
        raise RuntimeError("Falta SERPAPI_API_KEY.")

    fares = await collect_fares()
    if not fares:
        raise RuntimeError("No se obtuvieron precios de EZE/AEP→MTR; no se envió un reporte vacío.")
    usd_cop, fx_updated = get_usd_cop_rate()
    message = format_report(fares, usd_cop, fx_updated)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    response = httpx.post(
        url,
        json={"chat_id": chat_id, "text": message, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=25.0,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram rejected the report: {body}")
    logger.info("Reporte enviado: %d tarifas disponibles; %d incluidas.", len(fares), min(len(fares), TOP_N))
    for index, fare in enumerate(fares[:TOP_N], start=1):
        logger.info("%02d %s→MTR %s USD %.2f", index, fare.origin, fare.date, fare.price)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
