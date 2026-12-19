package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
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
		Origin:      origin,
		Destination: destination,
		Departure:   departureDate,
		Return:      returnDate,
		Outbound:    departures,
		Returns:     returns,
	}

	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
