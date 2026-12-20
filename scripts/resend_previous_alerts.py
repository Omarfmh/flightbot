"""One-time resend of the sub-USD 700 Monteria fare captured in the alert history.

This is a historical resend: it does not query prices or modify alert state.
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

# Fare captured from Google Flights Calendar on 2026-12-20.
# AEP → MTR, round trip, exactly 20 days.
CAPTURED_AT = "2026-12-20T16:14:26+00:00"
FARES = [
    ("AEP", "2027-02-25 → 2027-03-17", 651.00),
]


async def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
        return 1

    sent = 0
    failed = []

    for origin, dates, price in FARES:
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
            print(f"REENVIADA: {result.route_key} — {result.display_price}")
        else:
            failed.append(result.route_key)
            print(f"ERROR al reenviar: {result.route_key}")

    print(f"Resumen del reenvío: {sent}/{len(FARES)} enviadas; {len(failed)} fallidas.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
