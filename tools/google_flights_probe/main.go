package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"time"

	"github.com/maxmwang/goflights"
)

// googleFlightsHeaders reproduces the browser headers used by the current
// Google Flights search-page transport. A bare HTTP 200 is not sufficient:
// Google can return the page shell without the inline ds:1 flight payload.
func googleFlightsHeaders() http.Header {
	h := make(http.Header)
	h.Set("User-Agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
	h.Set("Accept-Language", "en-US,en;q=0.9")
	h.Set("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8")
	h.Set("Sec-CH-UA", `"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"`)
	h.Set("Sec-CH-UA-Mobile", "?0")
	h.Set("Sec-CH-UA-Platform", `"macOS"`)
	h.Set("Sec-Fetch-Dest", "document")
	h.Set("Sec-Fetch-Mode", "navigate")
	h.Set("Sec-Fetch-Site", "none")
	h.Set("Sec-Fetch-User", "?1")
	h.Set("Upgrade-Insecure-Requests", "1")

	// Google uses SOCS for consent state. This accepted-consent value is
	// public and is scoped to requests sent to Google.
	h.Set("Cookie", "SOCS=CAISNQgQEitib3FfaWRlbnRpdHlmcm9udGVuZHVpc2VydmVyXzIwMjQwMzE3LjA5X3AwGgJlbiADGgYIgLC_rwY")
	return h
}

type Output struct {
	Origin      string                   `json:"origin"`
	Destination string                   `json:"destination"`
	Departure   string                   `json:"departure"`
	Return      string                   `json:"return"`
	Outbound    []goflights.FlightOption `json:"outbound"`
	Returns     []goflights.FlightOption `json:"returns"`
}

func main() {
	if len(os.Args) != 5 {
		fmt.Fprintln(os.Stderr, "Uso: probe ORIGEN DESTINO IDA VUELTA")
		os.Exit(1)
	}

	origin, destination := os.Args[1], os.Args[2]
	departureDate, returnDate := os.Args[3], os.Args[4]

	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()

	outbound := goflights.NewFlightInfo().
		DepartureDateStr(departureDate).
		From(origin).
		To(destination)

	inbound := goflights.NewFlightInfo().
		DepartureDateStr(returnDate).
		From(destination).
		To(origin)

	req := goflights.NewRequest().
		Adults(1).
		Currency("USD").
		Language("en").
		Region("AR").
		TripType(goflights.TripTypeRoundTrip).
		Flights(outbound, inbound)

	searchURL, err := req.URL()
	if err != nil {
		fmt.Fprintln(os.Stderr, "Error construyendo URL:", err)
		os.Exit(1)
	}
	fmt.Fprintln(os.Stderr, "GOOGLE_FLIGHTS_URL:", searchURL.String())
	fmt.Fprintln(os.Stderr, "HTTP_HEADERS: Chrome 131 + SOCS consent")
	fmt.Fprintln(os.Stderr, "SEARCH_TRANSPORT: Request.ExecuteWith (same URL and parser)")

	// Important: ExecuteWith sends the same headers and then parses the
	// response from this exact Request. Do not make a separate diagnostic
	// request and then accidentally execute a different URL via Execute.
	headers := googleFlightsHeaders()
	departures, err := req.ExecuteWith(ctx, &http.Client{Timeout: 90 * time.Second}, headers)
	if err != nil && !errors.Is(err, goflights.ErrPartialResults) && !errors.Is(err, goflights.ErrNoFlights) {
		fmt.Fprintln(os.Stderr, "Error buscando ida en Google Flights:", err)
		os.Exit(1)
	}

	if len(departures) == 0 {
		fmt.Fprintln(os.Stderr, "IDA_SIN_RESULTADOS; respuesta de Google:", err)
		os.Exit(2)
	}

	outbound.SelectOption(departures[0])
	returns, err := req.ExecuteWith(ctx, &http.Client{Timeout: 90 * time.Second}, headers)
	if err != nil && !errors.Is(err, goflights.ErrPartialResults) && !errors.Is(err, goflights.ErrNoFlights) {
		fmt.Fprintln(os.Stderr, "Error buscando regreso en Google Flights:", err)
		os.Exit(1)
	}

	result := Output{
		Origin: origin, Destination: destination,
		Departure: departureDate, Return: returnDate,
		Outbound: departures, Returns: returns,
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		fmt.Fprintln(os.Stderr, "Error escribiendo resultados:", err)
		os.Exit(1)
	}
}
