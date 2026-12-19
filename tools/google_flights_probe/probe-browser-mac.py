#!/usr/bin/env python3
"""Open the known-good Google Flights search in a local macOS WebKit browser.

This is a diagnostic helper. It does not send credentials or modify the bot.
"""
import json
import re
import sys
from playwright.sync_api import sync_playwright

URL = (
    "https://www.google.com/travel/flights/search?"
    "tfs=CBwQAhokEgoyMDI3LTAxLTIwag0IAhIJL20vMDFseTVtcgcIARIDTVRSGiQSCjIwMjctMDItMDlqBwgBEgNNVFJyDQgCEgkvbS8wMWx5NW1AAUgBcAGCAQsI____________AZgBAQ"
    "&curr=USD&gl=ar&hl=en"
)

def snapshot(page):
    body = page.locator("body").inner_text(timeout=20000)
    prices = list(dict.fromkeys(re.findall(r"(?:US\\$|\\$)\\s?[0-9][0-9,.]*", body)))[:30]
    data = {
        "final_url": page.url,
        "title": page.title(),
        "body_chars": len(body),
        "departure_date_visible": bool(re.search(r"\\bjan(?:uary)?\\s+20\\b", body, re.I)),
        "return_date_visible": bool(re.search(r"\\bfeb(?:ruary)?\\s+9\\b", body, re.I)),
        "prices_found": prices,
        "body": body[:12000],
    }
    return data

def main():
    with sync_playwright() as p:
        # Playwright WebKit is the closest available browser engine to Safari.
        browser = p.webkit.launch(headless=False)
        context = browser.new_context(
            locale="en-US",
            timezone_id="America/Argentina/Buenos_Aires",
            viewport={"width": 1440, "height": 1000},
        )
        page = context.new_page()
        response = page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(15000)

        result = snapshot(page)
        result["http_status"] = response.status if response else None
        result["first_check"] = (
            "route_loaded"
            if result["departure_date_visible"] and result["return_date_visible"]
            else "not_confirmed"
        )
        print("\\n=== PRIMERA COMPROBACIÓN ===")
        print(json.dumps(result, ensure_ascii=False, indent=2))

        if result["first_check"] != "route_loaded":
            print(
                "\\nLa ventana del navegador sigue abierta. "
                "Mira si Google muestra el viaje; si pide aceptar algo o pulsar Buscar, "
                "hazlo y luego vuelve aquí y pulsa ENTER."
            )
            try:
                input()
            except EOFError:
                pass
            result = snapshot(page)
            result["http_status"] = response.status if response else None
            result["first_check"] = (
                "route_loaded"
                if result["departure_date_visible"] and result["return_date_visible"]
                else "not_confirmed"
            )
            print("\\n=== COMPROBACIÓN FINAL ===")
            print(json.dumps(result, ensure_ascii=False, indent=2))

        browser.close()
        if result["first_check"] != "route_loaded":
            return 2
        return 0

if __name__ == "__main__":
    sys.exit(main())
