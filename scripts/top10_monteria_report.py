"""Compare the cheapest 20-day Buenos Aires-Colombia date combinations (Jan 15–31 departures) and notify Telegram.

Searches every departure date for MTR, MDE, CTG, and BAQ from both EZE and AEP.
The report ignores price thresholds and alert cooldowns, and includes the ten
cheapest round-trip calendar fares with live USD/COP conversion.
Google Flights Calendar returns date/price options, not individual itineraries.
"""
import asyncio
import logging
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from src.adapters.google_flights import GoogleFlightsAdapter
from src.config import load_config
from src.models import PriceResult
from src.notifier import _google_flights_search_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

FX_URL = "https://open.er-api.com/v6/latest/USD"
TOP_N = 10
DESTINATIONS = {"MTR": "Montería", "MDE": "Medellín", "CTG": "Cartagena", "BAQ": "Barranquilla"}
ORIGINS = {"EZE", "AEP"}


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


async def collect_fares() -> tuple[list[PriceResult], int]:
    routes, settings = load_config()
    adapter = GoogleFlightsAdapter(settings)
    all_fares: list[PriceResult] = []
    planned_combinations = 0

    for route in routes:
        if route.destination not in DESTINATIONS or route.origin not in ORIGINS:
            continue
        dates = adapter._build_scan_dates(route, date.today())
        planned_combinations += len(dates)
        try:
            fares = await adapter.fetch_prices(route)
        except (RuntimeError, httpx.HTTPError) as exc:
            # A calendar search can legitimately return no results for one airport pair.
            # Preserve the remaining route results instead of aborting the whole report.
            logger.warning("%s→%s: búsqueda sin resultados (%s). Se continúa con la siguiente ruta.", route.origin, route.destination, exc)
            continue
        logger.info("%s→%s: %d precios para %d fechas de salida", route.origin, route.destination, len(fares), len(dates))
        all_fares.extend(fares)

    if planned_combinations == 0:
        raise RuntimeError("La configuración no contiene fechas futuras para EZE/AEP→MTR/MDE/CTG/BAQ.")

    sorted_fares = sorted(all_fares, key=lambda fare: fare.price)
    return sorted_fares, planned_combinations


def format_report(
    fares: list[PriceResult],
    usd_cop: float,
    fx_updated: str,
    planned_combinations: int,
) -> str:
    selected = fares[:TOP_N]
    lines = [
        "Hola , soy nala y encontre estos vuelos para que me vengas a ver",
        "",
        "✈️ <b>BÚSQUEDA COMPARATIVA — BUENOS AIRES → COLOMBIA</b>",
        "Viaje redondo · duración exacta: 20 días.",
        "Salidas: 15–31 ene 2027 (última ida permitida: 31 ene) · regreso exactamente 20 días después (hasta 20 feb).",
        "Destinos comparados: Montería, Medellín, Cartagena y Barranquilla.",
        f"Combinaciones de fecha/aeropuerto evaluadas: {planned_combinations}.",
        "Aeropuertos de salida: EZE y AEP.",
        "",
        "📊 <b>MEJOR PRECIO ENCONTRADO POR DESTINO</b>",
        *[f"• {DESTINATIONS[dest]}: USD {min((f.price for f in fares if f.destination == dest), default=float('inf')):,.2f} · COP $ {round(min((f.price for f in fares if f.destination == dest), default=0) * usd_cop):,.0f}" if any(f.destination == dest for f in fares) else f"• {DESTINATIONS[dest]}: sin tarifas" for dest in DESTINATIONS],
        "",
        f"🏆 <b>LAS {min(TOP_N, len(selected))} COMBINACIONES MÁS BARATAS ENTRE LOS 4 DESTINOS</b>",
        "Ordenadas de menor a mayor precio:",
        "",
    ]
    for index, fare in enumerate(selected, start=1):
        cop = round(fare.price * usd_cop)
        marker = " 🏆 MÁS BARATA" if index == 1 else ""
        lines.extend([
            f"<b>{index}. {fare.origin} → {fare.destination} ({DESTINATIONS.get(fare.destination, fare.destination)}){marker}</b>",
            f"📅 Ida y vuelta: {fare.date}",
            f"💵 USD {fare.price:,.2f} · <b>COP $ {cop:,.0f}</b>",
            f'🔗 <a href="{_google_flights_search_url(fare)}">Ver opciones en Google Flights</a>',
            "",
        ])
    if not selected:
        lines.append("Google Flights no devolvió tarifas para las fechas configuradas.")
    lines.extend([
        f"💱 Conversión aplicada a todos los precios: 1 USD = COP $ {usd_cop:,.2f}",
        f"Actualización de tasa: {fx_updated}",
        "",
        "<i>Precios orientativos del calendario de Google Flights. No representan un itinerario individual confirmado. Verifica tarifa, escalas, equipaje y disponibilidad al abrir cada búsqueda.</i>",
    ])
    return "\n".join(lines)


async def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
    if not os.getenv("SERPAPI_API_KEY"):
        raise RuntimeError("Falta SERPAPI_API_KEY.")

    fares, planned_combinations = await collect_fares()
    if not fares:
        raise RuntimeError("No se obtuvieron precios de EZE/AEP→MTR/MDE/CTG/BAQ; no se envió un reporte vacío.")

    usd_cop, fx_updated = get_usd_cop_rate()
    message = format_report(fares, usd_cop, fx_updated, planned_combinations)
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

    logger.info(
        "Reporte enviado: %d combinaciones de fecha/aeropuerto planificadas; %d tarifas encontradas; %d incluidas.",
        planned_combinations,
        len(fares),
        min(len(fares), TOP_N),
    )
    for index, fare in enumerate(fares[:TOP_N], start=1):
        logger.info("%02d %s→%s %s | USD %.2f | COP %.0f", index, fare.origin, fare.destination, fare.date, fare.price, fare.price * usd_cop)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
