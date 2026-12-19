import { chromium } from "playwright";

const url = "https://www.google.com/travel/flights/search?tfs=CBwQAhokEgoyMDI3LTAxLTIwag0IAhIJL20vMDFseTVtcgcIARIDTVRSGiQSCjIwMjctMDItMDlqBwgBEgNNVFJyDQgCEgkvbS8wMWx5NW1AAUgBcAGCAQsI____________AZgBAQ&curr=USD&gl=ar&hl=en";

const browser = await chromium.launch({
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});

try {
  const context = await browser.newContext({
    locale: "en-US",
    timezoneId: "America/Argentina/Buenos_Aires",
    viewport: { width: 1440, height: 1000 },
    userAgent: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  });
  const page = await context.newPage();
  const response = await page.goto(url, {
    waitUntil: "domcontentloaded",
    timeout: 90000,
  });
  await page.waitForTimeout(15000);

  const title = await page.title();
  const finalUrl = page.url();
  const body = await page.locator("body").innerText({ timeout: 20000 });
  const prices = [...new Set(body.match(/(?:US\$|\$)\s?[0-9][0-9,.]*/g) ?? [])].slice(0, 20);
  const hasDepartureDate = /\bjan(?:uary)?\s+20\b/i.test(body);
  const hasReturnDate = /\bfeb(?:ruary)?\s+9\b/i.test(body);
  const resultMarkers = [
    "Select departing flight",
    "Best departing flights",
    "Other departing flights",
    "No flights",
    "Sorry, we can't find",
  ].filter((marker) => body.toLowerCase().includes(marker.toLowerCase()));
  const searchLoaded = hasDepartureDate && hasReturnDate && resultMarkers.length > 0;

  console.log(JSON.stringify({
    http_status: response?.status() ?? null,
    final_url: finalUrl,
    title,
    body_chars: body.length,
    departure_date_visible: hasDepartureDate,
    return_date_visible: hasReturnDate,
    result_markers: resultMarkers,
    prices_found: prices,
    search_loaded: searchLoaded,
    body_sample: body.slice(0, 10000),
  }, null, 2));

  if (!searchLoaded) {
    console.error("GOOGLE_SEARCH_NOT_LOADED: Google returned the generic Flights landing page, not the requested Buenos Aires–Montería itinerary.");
    process.exitCode = 2;
  }
} catch (error) {
  console.error("CHROMIUM_ERROR:", error?.stack ?? String(error));
  process.exitCode = 1;
} finally {
  await browser.close();
}
