"""One-time resend of the 12 previously observed Monteria fares.

This is a historical resend: it deliberately does not query prices again,
does not write alert state, and does not mark the fares as newly discovered.
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models import PriceResult
from src.notifier import send_alert

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# Prices recovered from the successful Google Flights calendar smoke test
# on 2026-12-19 at 17:31 UTC. Each return date is exactly 20 days later.
CAPTURED_AT = "2026-12-19T17:31:27+00:00"
PREVIOUS_FARES = [
    ("EZE", "2027-01-20 → 2027-02-09", 1021.00),
    ("EZE", "2027-01-21 → 2027-02-10", 1187.00),
    ("EZE", "2027-01-22 → 2027-02-11", 1022.00),
    ("EZE", "2027-01-23 → 2027-02-12", 919.00),
    ("EZE", "2027-01-24 → 2027-02-13", 1114.00),
    ("EZE", "2027-01-25 → 2027-02-14", 1038.00),
    ("AEP", "2027-01-20 → 2027-02-09", 1021.00),
    ("AEP", "2027-01-21 → 2027-02-10", 1070.00),
    ("AEP", "2027-01-22 → 2027-02-11", 939.00),
    ("AEP", "2027-01-23 → 2027-02-12", 919.00),
    ("AEP", "2027-01-24 → 2027-02-13", 1009.00),
    ("AEP", "2027-01-25 → 2027-02-14", 1026.00),
]


async def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
        return 1

    sent = 0
    failed = []

    for index, (origin, dates, price) in enumerate(PREVIOUS_FARES):
        result = PriceResult(
            source="google_flights",
            airline="Tarifa calendario Google Flights",
            origin=origin,
            destination="MTR",
            date=dates,
            price=price,
            currency="USD",
            stops=-1,
            fetched_at=CAPTURED_AT,
            tags=["HistoricalResend"],
        )

        if await send_alert(token, chat_id, result):
            sent += 1
            print(f"REENVIADA {sent}/12: {result.route_key} — {result.display_price}")
        else:
            failed.append(result.route_key)
            print(f"ERROR al reenviar: {result.route_key}")

        # Telegram recommends no more than one message per second to a chat.
        if index < len(PREVIOUS_FARES) - 1:
            await asyncio.sleep(1.2)

    print(f"Resumen del reenvío: {sent}/12 enviadas; {len(failed)} fallidas.")
    if failed:
        print("Fallidas: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
