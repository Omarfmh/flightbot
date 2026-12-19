import {
  Airport,
  FlightSearchFilters,
  FlightSegment,
  SearchFlights,
  SeatType,
  TripType,
} from "fli-js";

const [originCode, destinationCode, departureDate, returnDate] = process.argv.slice(2);
if (!originCode || !destinationCode || !departureDate || !returnDate) {
  console.error("Usage: node probe.mjs ORIGIN DESTINATION DEPARTURE_DATE RETURN_DATE");
  process.exit(1);
}

const origin = Airport[originCode];
const destination = Airport[destinationCode];
if (!origin || !destination) {
  console.error(`Unknown airport code: ${!origin ? originCode : destinationCode}`);
  process.exit(1);
}

const filters = new FlightSearchFilters({
  trip_type: TripType.ROUND_TRIP,
  passenger_info: {
    adults: 1,
    children: 0,
    infants_in_seat: 0,
    infants_on_lap: 0,
  },
  flight_segments: [
    new FlightSegment({
      departure_airport: [[[origin, 0]]],
      arrival_airport: [[[destination, 0]]],
      travel_date: departureDate,
    }),
    new FlightSegment({
      departure_airport: [[[destination, 0]]],
      arrival_airport: [[[origin, 0]]],
      travel_date: returnDate,
    }),
  ],
  seat_type: SeatType.ECONOMY,
});

function compactFlight(flight) {
  return {
    price: flight.price,
    currency: flight.currency,
    duration_minutes: flight.duration,
    stops: flight.stops,
    legs: flight.legs.map((leg) => ({
      airline: leg.airline,
      flight_number: leg.flight_number,
      from: leg.departure_airport,
      to: leg.arrival_airport,
      departure: leg.departure_datetime.toISOString(),
      arrival: leg.arrival_datetime.toISOString(),
    })),
  };
}

try {
  const search = new SearchFlights();
  const results = await search.search(filters, {
    currency: "USD",
    language: "en",
    country: "AR",
    topN: 5,
  });

  if (!results?.length) {
    console.error("GOOGLE_FLIGHTS_EMPTY: la página no devolvió itinerarios parseables.");
    process.exit(2);
  }

  const roundTrips = results.map((item) =>
    Array.isArray(item) ? item.map(compactFlight) : [compactFlight(item)]
  );

  console.log(JSON.stringify({
    source: "Google Flights",
    origin: originCode,
    destination: destinationCode,
    departure: departureDate,
    return: returnDate,
    round_trips_found: roundTrips.length,
    round_trips: roundTrips,
  }, null, 2));
} catch (error) {
  console.error("GOOGLE_FLIGHTS_ERROR:", error?.stack ?? String(error));
  process.exit(1);
}
