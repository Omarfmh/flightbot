import { Client, extractPayload, parseFlightRow } from "fli-js/search";

const url = "https://www.google.com/travel/flights/search?tfs=CBwQAhokEgoyMDI3LTAxLTIwag0IAhIJL20vMDFseTVtcgcIARIDTVRSGiQSCjIwMjctMDItMDlqBwgCEgNNVFJyDQgBEgkvbS8wMWx5NW1AAUgBcAGCAQsI____________AZgBAQ&curr=USD&gl=ar&hl=en";

try {
  const client = new Client();
  const response = await client.get(url);
  console.error("HTTP_STATUS:", response.status, response.statusText);
  console.error("HTML_BYTES:", Buffer.byteLength(response.text));
  console.error("HTML_HAS_TITLE:", response.text.includes("Google Flights"));

  const payload = extractPayload(response.text);
  if (payload == null) {
    console.error("DS1_NOT_FOUND: Google no devolvió el bloque ds:1");
    process.exit(2);
  }

  console.error("DS1_TOP_LEVEL_TYPE:", Array.isArray(payload) ? "array" : typeof payload);
  console.error("DS1_TOP_LEVEL_LENGTH:", Array.isArray(payload) ? payload.length : "n/a");
  if (!Array.isArray(payload)) {
    console.error("DS1_VALUE:", JSON.stringify(payload).slice(0, 3000));
    process.exit(2);
  }

  for (const index of [2, 3]) {
    const section = payload[index];
    console.error(
      `DS1_INDEX_${index}:`,
      Array.isArray(section) ? `array length=${section.length}` : String(section)
    );
    if (Array.isArray(section)) {
      const rows = Array.isArray(section[0]) ? section[0] : [];
      console.error(`DS1_INDEX_${index}_ROWS:`, rows.length);
      let parsed = 0;
      for (const row of rows) {
        try {
          parseFlightRow(row);
          parsed++;
        } catch {}
      }
      console.error(`DS1_INDEX_${index}_PARSED:`, parsed);
    }
  }

  console.log(JSON.stringify({
    source: "Google Flights",
    request: "exact browser-confirmed tfs URL",
    html_bytes: Buffer.byteLength(response.text),
    ds1_top_level_length: payload.length,
    outbound_rows: Array.isArray(payload[2]?.[0]) ? payload[2][0].length : 0,
    return_rows: Array.isArray(payload[3]?.[0]) ? payload[3][0].length : 0,
  }, null, 2));
} catch (error) {
  console.error("GOOGLE_FLIGHTS_ERROR:", error?.stack ?? String(error));
  process.exit(1);
}
