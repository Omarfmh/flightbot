import { chromium } from "playwright";

const url = "https://www.google.com/travel/flights/search?tfs=CBwQAhokEgoyMDI3LTAxLTIwag0IAhIJL20vMDFseTVtcgcIARIDTVRSGiQSCjIwMjctMDItMDlqBwgCEgNNVFJyDQgBEgkvbS8wMWx5NW1AAUgBcAGCAQsI____________AZgBAQ&curr=USD&gl=ar&hl=en";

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
  const prices = [...new Set(body.match(/(?:US\\$|\\$)\\s?[0-9][0-9,.]*/g) ?? [])].slice(0, 20);
  const markers = [
    "Select departing flight",
    "Best departing flights",
    "Other departing flights",
    "No flights",
    "Sorry, we can't find",
    "unusual traffic",
    "Before you continue",
    "Flights",
  ].filter((marker) => body.toLowerCase().includes(marker.toLowerCase()));

  console.log(JSON.stringify({
    http_status: response?.status() ?? null,
    final_url: finalUrl,
    title,
    body_chars: body.length,
    prices_found: prices,
    markers,
    body_sample: body.slice(0, 10000),
  }, null, 2));

  if (body.length < 500 || markers.length === 0) {
    console.error("BROWSER_PAGE_NOT_RENDERED: no usable Google Flights content detected");
    process.exitCode = 2;
  }
} catch (error) {
  console.error("CHROMIUM_ERROR:", error?.stack ?? String(error));
  process.exitCode = 1;
} finally {
  await browser.close();
}
