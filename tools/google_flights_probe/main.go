package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/maxmwang/goflights"
)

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

	searchURL, urlErr := req.URL()
	if urlErr != nil {
		fmt.Fprintln(os.Stderr, "Error construyendo URL:", urlErr)
		os.Exit(1)
	}
	fmt.Fprintln(os.Stderr, "GOOGLE_FLIGHTS_URL:", searchURL.String())
	probeURL := *searchURL
	probeURL.Path = "/travel/flights/search"
	fmt.Fprintln(os.Stderr, "GOOGLE_FLIGHTS_PROBE_URL:", probeURL.String())

	// Diagnóstico separado: comprueba qué HTML entrega Google al runner.
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodGet, probeURL.String(), nil)
	if err != nil {
		fmt.Fprintln(os.Stderr, "Error creando petición HTTP:", err)
		os.Exit(1)
	}
	httpReq.Header.Set("User-Agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
	httpReq.Header.Set("Accept-Language", "en-US,en;q=0.9")
	resp, err := http.DefaultClient.Do(httpReq)
	if err != nil {
		fmt.Fprintln(os.Stderr, "Error HTTP Google:", err)
		os.Exit(1)
	}
	body, readErr := io.ReadAll(io.LimitReader(resp.Body, 16<<20))
	resp.Body.Close()
	if readErr != nil {
		fmt.Fprintln(os.Stderr, "Error leyendo HTML:", readErr)
		os.Exit(1)
	}
	page := string(body)
	fmt.Fprintln(os.Stderr, "HTTP_STATUS:", resp.Status)
	fmt.Fprintln(os.Stderr, "CONTENT_TYPE:", resp.Header.Get("Content-Type"))
	fmt.Fprintln(os.Stderr, "HTML_BYTES:", len(body))
	fmt.Fprintln(os.Stderr, "HAS_DS1:", strings.Contains(page, "key: 'ds:1'"))
	fmt.Fprintln(os.Stderr, "HAS_AF_INIT:", strings.Contains(page, "AF_initDataCallback"))
	fmt.Fprintln(os.Stderr, "HAS_CONSENT:", strings.Contains(strings.ToLower(page), "consent"))
	fmt.Fprintln(os.Stderr, "HAS_CAPTCHA:", strings.Contains(strings.ToLower(page), "captcha"))
	if i := strings.Index(page, "key: 'ds:1'"); i >= 0 {
		start := i
		if start > 250 { start -= 250 }
		end := i + 1800
		if end > len(page) { end = len(page) }
		fmt.Fprintln(os.Stderr, "DS1_CONTEXT:", strings.ReplaceAll(page[start:end], "\\n", " "))
	}
	if i := strings.Index(strings.ToLower(page), "captcha"); i >= 0 {
		start := i - 250
		if start < 0 { start = 0 }
		end := i + 500
		if end > len(page) { end = len(page) }
		fmt.Fprintln(os.Stderr, "CAPTCHA_CONTEXT:", strings.ReplaceAll(page[start:end], "\\n", " "))
	}
	if i := strings.Index(strings.ToLower(page), "<title"); i >= 0 {
		end := strings.Index(page[i:], "</title>")
		if end >= 0 {
			fmt.Fprintln(os.Stderr, "HTML_TITLE:", strings.TrimSpace(page[i:i+end+8]))
		}
	}

	departures, err := req.Execute(ctx)
	if err != nil && !errors.Is(err, goflights.ErrPartialResults) && !errors.Is(err, goflights.ErrNoFlights) {
		fmt.Fprintln(os.Stderr, "Error buscando ida:", err)
		os.Exit(1)
	}

	if len(departures) == 0 {
		fmt.Fprintln(os.Stderr, "IDA_SIN_RESULTADOS; error devuelto por libreria:", err)
		os.Exit(2)
	}

	outbound.SelectOption(departures[0])
	returns, err := req.Execute(ctx)
	if err != nil && !errors.Is(err, goflights.ErrPartialResults) && !errors.Is(err, goflights.ErrNoFlights) {
		fmt.Fprintln(os.Stderr, "Error buscando regreso:", err)
		os.Exit(1)
	}

	result := Output{
		Origin: origin, Destination: destination,
		Departure: departureDate, Return: returnDate,
		Outbound: departures, Returns: returns,
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
