package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/maxmwang/goflights"
)

const maxOutboundOptions = 5

type PriceOption struct {
	Name  string  `json:"name"`
	Price float64 `json:"price"`
	Stops int     `json:"stops"`
}

type Output struct {
	Origin      string        `json:"origin"`
	Destination string        `json:"destination"`
	Departure   string        `json:"departure"`
	Return      string        `json:"return"`
	Options     []PriceOption `json:"options"`
}

type diagnosticTransport struct {
	base http.RoundTripper
}

func (t diagnosticTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	resp, err := t.base.RoundTrip(req)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Google Flights HTTP error: %v\n", err)
		return nil, err
	}

	// Inspect a bounded copy of the HTML and put the bytes back so goflights
	// receives the exact same response. Never print the page or query values:
	// only structural markers, title and response metadata are logged.
	body, readErr := io.ReadAll(io.LimitReader(resp.Body, 16<<20))
	_ = resp.Body.Close()
	resp.Body = io.NopCloser(bytes.NewReader(body))

	contentType := resp.Header.Get("Content-Type")
	title := htmlTitle(body)
	lowerBody := strings.ToLower(string(body))
	fmt.Fprintf(
		os.Stderr,
		"Google Flights HTTP diagnóstico: status=%s; content-type=%q; bytes=%d; endpoint=%s; title=%q; markers={ds1:%t, af_init:%t, captcha:%t, unusual_traffic:%t, consent:%t, sgsync:%t}; read_error=%v\n",
		resp.Status,
		contentType,
		len(body),
		safeEndpoint(req),
		title,
		strings.Contains(lowerBody, "ds:1"),
		strings.Contains(lowerBody, "af_initdatacallback"),
		strings.Contains(lowerBody, "captcha"),
		strings.Contains(lowerBody, "unusual traffic"),
		strings.Contains(lowerBody, "consent.google"),
		strings.Contains(strings.ToLower(req.URL.Path), "sgsync"),
		readErr,
	)
	if strings.Contains(lowerBody, "ds:1") {
		fmt.Fprintf(os.Stderr, "Google Flights ds:1 estructura: %s\n", inspectDS1(body))
		fmt.Fprintf(os.Stderr, "Google Flights bloques AF_initData: %s\n", scanDataBlocks(body))
	}
	return resp, nil
}

func safeEndpoint(req *http.Request) string {
	if req == nil || req.URL == nil {
		return "<URL no disponible>"
	}
	// Deliberately omit all query values, including nested redirect URLs,
	// signatures and the encoded flight-search token.
	if req.URL.RawQuery != "" {
		return req.URL.Scheme + "://" + req.URL.Host + req.URL.Path + "?[query-values-omitted]"
	}
	return req.URL.Scheme + "://" + req.URL.Host + req.URL.Path
}

func htmlTitle(body []byte) string {
	lower := strings.ToLower(string(body))
	start := strings.Index(lower, "<title")
	if start < 0 {
		return ""
	}
	startTagEnd := strings.Index(lower[start:], ">")
	if startTagEnd < 0 {
		return ""
	}
	start += startTagEnd + 1
	end := strings.Index(lower[start:], "</title>")
	if end < 0 {
		return ""
	}
	title := strings.Join(strings.Fields(string(body[start:start+end])), " ")
	if len(title) > 160 {
		title = title[:160]
	}
	return title
}

func jsonKind(raw json.RawMessage) string {
	value := strings.TrimSpace(string(raw))
	if value == "" {
		return "missing"
	}
	switch value[0] {
	case '[':
		return "array"
	case '{':
		return "object"
	case '"':
		return "string"
	case 'n':
		return "null"
	case 't', 'f':
		return "boolean"
	default:
		return "number"
	}
}

// jsonShape reports only JSON types, array lengths and object key names.
// Scalar values are never included, so booking tokens and fares stay private.
func jsonShape(raw json.RawMessage, depth int) string {
	kind := jsonKind(raw)
	if depth <= 0 {
		return kind
	}
	switch kind {
	case "array":
		var items []json.RawMessage
		if json.Unmarshal(raw, &items) != nil {
			return "array[invalid]"
		}
		parts := make([]string, 0, 3)
		for i := 0; i < len(items) && i < 3; i++ {
			parts = append(parts, fmt.Sprintf("%d:%s", i, jsonShape(items[i], depth-1)))
		}
		if len(items) > 3 {
			parts = append(parts, "...")
		}
		return fmt.Sprintf("array[%d]{%s}", len(items), strings.Join(parts, ","))
	case "object":
		var fields map[string]json.RawMessage
		if json.Unmarshal(raw, &fields) != nil {
			return "object[invalid]"
		}
		keys := make([]string, 0, len(fields))
		for key := range fields {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		parts := make([]string, 0, 4)
		for i, key := range keys {
			if i == 4 {
				parts = append(parts, "...")
				break
			}
			parts = append(parts, fmt.Sprintf("%s:%s", key, jsonShape(fields[key], depth-1)))
		}
		return fmt.Sprintf("object{%s}", strings.Join(parts, ","))
	default:
		return kind
	}
}

// scanTokenCandidates walks JSON (including JSON arrays embedded inside strings)
// and reports only the location and encoding metadata of long base64-like values.
// It never logs the token or any raw booking data.
func scanTokenCandidates(raw json.RawMessage, path string, depth int, nodes *int, out *[]string) {
	if depth < 0 || *nodes >= 20000 { return }
	*nodes++
	switch jsonKind(raw) {
	case "array":
		var items []json.RawMessage
		if json.Unmarshal(raw, &items) != nil { return }
		for i, item := range items {
			scanTokenCandidates(item, fmt.Sprintf("%s[%d]", path, i), depth-1, nodes, out)
		}
	case "object":
		var fields map[string]json.RawMessage
		if json.Unmarshal(raw, &fields) != nil { return }
		keys := make([]string, 0, len(fields))
		for key := range fields { keys = append(keys, key) }
		sort.Strings(keys)
		for _, key := range keys {
			scanTokenCandidates(fields[key], path+"."+key, depth-1, nodes, out)
		}
	case "string":
		var value string
		if json.Unmarshal(raw, &value) != nil { return }
		if len(value) >= 40 {
			decoded, stdErr := base64.StdEncoding.DecodeString(value)
			if stdErr != nil { decoded, stdErr = base64.RawStdEncoding.DecodeString(value) }
			if stdErr != nil { decoded, stdErr = base64.RawURLEncoding.DecodeString(value) }
			if stdErr == nil {
				*out = append(*out, fmt.Sprintf("%s(len=%d,decoded=%d)", path, len(value), len(decoded)))
			}
		}
		// Some Google records serialise another JSON array into a string.
		trimmed := strings.TrimSpace(value)
		if depth > 0 && (strings.HasPrefix(trimmed, "[") || strings.HasPrefix(trimmed, "{")) {
			scanTokenCandidates(json.RawMessage(trimmed), path+"<embedded-json>", depth-1, nodes, out)
		}
	}
}

type wireFields struct {
	varints map[int][]uint64
	bytes   map[int][][]byte
}

// parseWireFields reads only the protobuf wire types used by Google's booking token.
// Unknown scalar fields are skipped safely; field contents are never logged.
func parseWireFields(data []byte) (*wireFields, error) {
	fields := &wireFields{varints: make(map[int][]uint64), bytes: make(map[int][][]byte)}
	for offset := 0; offset < len(data); {
		key, n := binary.Uvarint(data[offset:])
		if n <= 0 { return nil, fmt.Errorf("protobuf: invalid field key") }
		offset += n
		fieldNumber, wireType := int(key>>3), int(key&7)
		if fieldNumber <= 0 { return nil, fmt.Errorf("protobuf: invalid field number") }
		switch wireType {
		case 0:
			value, size := binary.Uvarint(data[offset:])
			if size <= 0 { return nil, fmt.Errorf("protobuf: invalid varint field %d", fieldNumber) }
			offset += size
			fields.varints[fieldNumber] = append(fields.varints[fieldNumber], value)
		case 1:
			if offset+8 > len(data) { return nil, fmt.Errorf("protobuf: truncated fixed64 field %d", fieldNumber) }
			offset += 8
		case 2:
			length, size := binary.Uvarint(data[offset:])
			if size <= 0 { return nil, fmt.Errorf("protobuf: invalid length field %d", fieldNumber) }
			offset += size
			if length > uint64(len(data)-offset) { return nil, fmt.Errorf("protobuf: truncated bytes field %d", fieldNumber) }
			end := offset + int(length)
			fields.bytes[fieldNumber] = append(fields.bytes[fieldNumber], data[offset:end])
			offset = end
		case 5:
			if offset+4 > len(data) { return nil, fmt.Errorf("protobuf: truncated fixed32 field %d", fieldNumber) }
			offset += 4
		default:
			return nil, fmt.Errorf("protobuf: unsupported wire type %d", wireType)
		}
	}
	return fields, nil
}

func firstWireString(fields *wireFields, number int) string {
	if fields == nil || len(fields.bytes[number]) == 0 { return "" }
	return string(fields.bytes[number][0])
}

func firstWireVarint(fields *wireFields, number int) uint64 {
	if fields == nil || len(fields.varints[number]) == 0 { return 0 }
	return fields.varints[number][0]
}

// decodeGoogleBookingToken validates and converts a base64 Google booking token
// into the exported goflights option model. It supports the current nested page
// layout without relying on goflights' older ds:1 positional indexes.
func wireFieldSummary(fields *wireFields) string {
	if fields == nil { return "none" }
	keys := make([]int, 0, len(fields.varints)+len(fields.bytes))
	seen := make(map[int]bool)
	for key := range fields.varints { keys = append(keys, key); seen[key] = true }
	for key := range fields.bytes { if !seen[key] { keys = append(keys, key) } }
	sort.Ints(keys)
	parts := make([]string, 0, len(keys))
	for _, key := range keys {
		parts = append(parts, fmt.Sprintf("%d:v%d,b%d", key, len(fields.varints[key]), len(fields.bytes[key])))
	}
	return strings.Join(parts, ",")
}

func decodeGoogleBookingTokenDetailed(encoded string) (goflights.FlightOption, bool, string) {
	var zero goflights.FlightOption
	// Booking tokens are substantially longer than ordinary page labels and codes.
	// Ignore short Base64-compatible UI strings before attempting protobuf parsing.
	if len(encoded) < 40 { return zero, false, "short-string" }
	var decoded []byte
	var decodeErr error
	encoding := "standard"
	for _, candidate := range []struct{name string; enc *base64.Encoding}{
		{"standard", base64.StdEncoding},
		{"raw-standard", base64.RawStdEncoding},
		{"url", base64.URLEncoding},
		{"raw-url", base64.RawURLEncoding},
	} {
		decoded, decodeErr = candidate.enc.DecodeString(encoded)
		if decodeErr == nil { encoding = candidate.name; break }
	}
	if decodeErr != nil || len(decoded) == 0 { return zero, false, "base64-invalid" }

	booking, err := parseWireFields(decoded)
	if err != nil { return zero, false, "wire-invalid:" + err.Error() }
	currency := firstWireString(booking, 2)
	fareValues := booking.bytes[3]
	tripValues := booking.bytes[4]
	if currency == "" || len(fareValues) == 0 || len(tripValues) == 0 {
		return zero, false, "top-fields[" + wireFieldSummary(booking) + "]/" + encoding
	}

	fare, err := parseWireFields(fareValues[0])
	if err != nil { return zero, false, "fare-wire-invalid" }
	amount := firstWireVarint(fare, 1)
	if amount == 0 { return zero, false, "fare-fields[" + wireFieldSummary(fare) + "]" }

	trip, err := parseWireFields(tripValues[0])
	if err != nil { return zero, false, "trip-wire-invalid" }
	option := goflights.FlightOption{
		DecimalDigits: int(firstWireVarint(booking, 1)),
		Price: int64(amount),
		Currency: currency,
		Segments: make([]goflights.FlightSegment, 0),
	}
	for _, sliceRaw := range trip.bytes[1] {
		slice, err := parseWireFields(sliceRaw)
		if err != nil { return zero, false, "slice-wire-invalid" }
		for _, segmentRaw := range slice.bytes[1] {
			segment, err := parseWireFields(segmentRaw)
			if err != nil { return zero, false, "segment-wire-invalid" }
			departure, err := time.Parse(time.RFC3339, firstWireString(segment, 2))
			if err != nil { return zero, false, "segment-departure-invalid" }
			arrival, err := time.Parse(time.RFC3339, firstWireString(segment, 4))
			if err != nil || !arrival.After(departure) { return zero, false, "segment-arrival-invalid" }
			flight := goflights.FlightSegment{
				FromAirport: firstWireString(segment, 1),
				DepartureTime: departure,
				ToAirport: firstWireString(segment, 3),
				ArrivalTime: arrival,
				Airline: firstWireString(segment, 5),
				FlightNumber: firstWireString(segment, 6),
				TicketingAirline: firstWireString(segment, 7),
				TicketingFlightNumber: firstWireString(segment, 8),
				Aircraft: firstWireString(segment, 10),
			}
			if flight.FromAirport == "" || flight.ToAirport == "" || flight.Airline == "" || flight.FlightNumber == "" {
				return zero, false, "segment-required-fields[" + wireFieldSummary(segment) + "]"
			}
			option.Segments = append(option.Segments, flight)
		}
	}
	if len(option.Segments) == 0 { return zero, false, "trip-has-no-segments" }
	return option, true, "valid/" + encoding
}

var tokenDecodeRejections = make(map[string]int)

func decodeGoogleBookingToken(encoded string) (goflights.FlightOption, bool) {
	option, ok, reason := decodeGoogleBookingTokenDetailed(encoded)
	if !ok { tokenDecodeRejections[reason]++ }
	return option, ok
}


func collectBookingOptions(raw json.RawMessage, depth int, nodes *int, seen map[string]bool, out *[]goflights.FlightOption) {
	if depth < 0 || *nodes >= 20000 { return }
	*nodes++
	switch jsonKind(raw) {
	case "array":
		var items []json.RawMessage
		if json.Unmarshal(raw, &items) != nil { return }
		for _, item := range items { collectBookingOptions(item, depth-1, nodes, seen, out) }
	case "object":
		var fields map[string]json.RawMessage
		if json.Unmarshal(raw, &fields) != nil { return }
		for _, item := range fields { collectBookingOptions(item, depth-1, nodes, seen, out) }
	case "string":
		var value string
		if json.Unmarshal(raw, &value) != nil { return }
		if !seen[value] {
			if option, ok := decodeGoogleBookingToken(value); ok {
				seen[value] = true
				*out = append(*out, option)
			}
		}
		trimmed := strings.TrimSpace(value)
		if depth > 0 && (strings.HasPrefix(trimmed, "[") || strings.HasPrefix(trimmed, "{")) {
			collectBookingOptions(json.RawMessage(trimmed), depth-1, nodes, seen, out)
		}
	}
}

// executeGoogleSearch makes the same request as goflights but decodes booking
// tokens recursively. Google moved the itinerary tokens below ds:1 in its current
// response; the library's old top-level indexes therefore return an empty list.
func executeGoogleSearch(ctx context.Context, req *goflights.Request, client *http.Client) ([]goflights.FlightOption, error) {
	u, err := req.URL()
	if err != nil { return nil, err }
	logRequest("GOOGLE", req)
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil { return nil, err }
	// This is a real, current desktop browser UA, rather than the package's stale Chrome 126 default.
	httpReq.Header.Set("User-Agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
	httpReq.Header.Set("Accept-Language", "en-US,en;q=0.9")
	resp, err := client.Do(httpReq)
	if err != nil { return nil, fmt.Errorf("Google Flights request: %w", err) }
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK { return nil, fmt.Errorf("Google Flights returned %s", resp.Status) }
	body, err := io.ReadAll(io.LimitReader(resp.Body, 16<<20))
	if err != nil { return nil, fmt.Errorf("read Google Flights response: %w", err) }

	top, err := ds1JSON(body)
	if err != nil { return nil, err }
	options := make([]goflights.FlightOption, 0)
	nodes := 0
	seen := make(map[string]bool)
	for _, item := range top {
		collectBookingOptions(item, 12, &nodes, seen, &options)
	}
	rejectionSummary := make([]string, 0, len(tokenDecodeRejections))
	for reason, count := range tokenDecodeRejections { rejectionSummary = append(rejectionSummary, fmt.Sprintf("%s:%d", reason, count)) }
	sort.Strings(rejectionSummary)
	if len(rejectionSummary) > 12 { rejectionSummary = rejectionSummary[:12] }
	fmt.Fprintf(os.Stderr, "Google Flights parser actualizado: nodos=%d; tokens válidos=%d; rechazos=[%s]\\n", nodes, len(options), strings.Join(rejectionSummary, ";"))
	if len(options) == 0 {
		status := "no informado"
		if len(top) > 0 && jsonKind(top[0]) == "number" {
			status = strings.TrimSpace(string(top[0]))
		}
		return nil, fmt.Errorf("%w (Google status=%s; no se decodificaron booking tokens)", goflights.ErrNoFlights, status)
	}
	return options, nil
}

func jsonArrayEnd(value string) int {
	if len(value) == 0 || value[0] != '[' {
		return 0
	}
	depth := 0
	inString, escaped := false, false
	for i := 0; i < len(value); i++ {
		ch := value[i]
		if inString {
			switch {
			case escaped:
				escaped = false
			case ch == '\\':
				escaped = true
			case ch == '"':
				inString = false
			}
			continue
		}
		switch ch {
		case '"':
			inString = true
		case '[':
			depth++
		case ']':
			depth--
			if depth == 0 {
				return i + 1
			}
		}
	}
	return 0
}

func ds1JSON(body []byte) ([]json.RawMessage, error) {
	page := string(body)
	anchor := "key: 'ds:1'"
	index := strings.Index(page, anchor)
	if index < 0 {
		return nil, fmt.Errorf("no ds:1 anchor")
	}
	rest := page[index:]
	dataIndex := strings.Index(rest, "data:")
	if dataIndex < 0 {
		return nil, fmt.Errorf("ds:1 has no data field")
	}
	rest = strings.TrimLeft(rest[dataIndex+len("data:"):], " \t\r\n")
	length := jsonArrayEnd(rest)
	if length == 0 {
		return nil, fmt.Errorf("ds:1 data is not a complete JSON array")
	}
	var top []json.RawMessage
	if err := json.Unmarshal([]byte(rest[:length]), &top); err != nil {
		return nil, fmt.Errorf("decode ds:1 array: %w", err)
	}
	return top, nil
}

func inspectSection(raw json.RawMessage) (recordCount, recordFields int, tokenKind string, tokenLength int, tokenBase64 bool) {
	var section []json.RawMessage
	if err := json.Unmarshal(raw, &section); err != nil || len(section) == 0 {
		return 0, 0, "missing", 0, false
	}
	var records []json.RawMessage
	if err := json.Unmarshal(section[0], &records); err != nil {
		return 0, 0, "invalid", 0, false
	}
	if len(records) == 0 {
		return 0, 0, "no-records", 0, false
	}

	var fields []json.RawMessage
	if err := json.Unmarshal(records[0], &fields); err != nil {
		return len(records), 0, "invalid-record", 0, false
	}
	if len(fields) <= 8 {
		return len(records), len(fields), "index-8-missing", 0, false
	}
	tokenRaw := fields[8]
	tokenKind = jsonKind(tokenRaw)
	if tokenKind != "string" {
		return len(records), len(fields), tokenKind, 0, false
	}

	var serialised string
	if err := json.Unmarshal(tokenRaw, &serialised); err != nil {
		return len(records), len(fields), "invalid-string", 0, false
	}
	var wrapper []json.RawMessage
	if err := json.Unmarshal([]byte(serialised), &wrapper); err != nil || len(wrapper) == 0 {
		return len(records), len(fields), "invalid-wrapper", len(serialised), false
	}
	var token string
	if err := json.Unmarshal(wrapper[0], &token); err != nil {
		return len(records), len(fields), "wrapper-token-not-string", len(serialised), false
	}
	_, err := base64.StdEncoding.DecodeString(token)
	return len(records), len(fields), "string", len(token), err == nil
}

func scanDataBlocks(body []byte) string {
	page := string(body)
	position := 0
	blocks := make([]string, 0)
	seen := make(map[string]bool)

	for position < len(page) {
		rel := strings.Index(page[position:], "key: '")
		if rel < 0 {
			break
		}
		start := position + rel + len("key: '")
		endRel := strings.Index(page[start:], "'")
		if endRel < 0 {
			break
		}
		end := start + endRel
		key := page[start:end]
		position = end + 1

		if seen[key] {
			continue
		}
		seen[key] = true

		rest := page[position:]
		nextKey := strings.Index(rest, "key: '")
		if nextKey >= 0 {
			rest = rest[:nextKey]
		}
		dataIndex := strings.Index(rest, "data:")
		if dataIndex < 0 {
			blocks = append(blocks, key+"(no-data)")
			continue
		}
		data := strings.TrimLeft(rest[dataIndex+len("data:"):], " \t\r\n")
		arrayLength := jsonArrayEnd(data)
		if arrayLength == 0 {
			blocks = append(blocks, key+"(non-array)")
			continue
		}
		var top []json.RawMessage
		if err := json.Unmarshal([]byte(data[:arrayLength]), &top); err != nil {
			blocks = append(blocks, key+"(invalid-json)")
			continue
		}
		if key == "ds:0" || key == "ds:1" {
			candidatePaths := make([]string, 0)
			nodes := 0
			for i, item := range top {
				scanTokenCandidates(item, fmt.Sprintf("%s[%d]", key, i), 10, &nodes, &candidatePaths)
			}
			if len(candidatePaths) > 20 { candidatePaths = candidatePaths[:20] }
			fmt.Fprintf(os.Stderr, "Google Flights %s tokens posibles: nodos=%d; candidatos=%d; rutas=[%s]\\n", key, nodes, len(candidatePaths), strings.Join(candidatePaths, ","))
		}
		if key == "ds:0" {
			shapes := make([]string, 0, len(top))
			for i := 0; i < len(top) && i < 8; i++ {
				shapes = append(shapes, fmt.Sprintf("%d:%s", i, jsonShape(top[i], 4)))
			}
			bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64 := 0, 0, "missing", 0, false
			otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64 := 0, 0, "missing", 0, false
			if len(top) > 2 {
				bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64 = inspectSection(top[2])
			}
			if len(top) > 3 {
				otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64 = inspectSection(top[3])
			}
			blocks = append(blocks, fmt.Sprintf(
				"%s(top=%d; shape=[%s]; section2={records:%d,fields:%d,token:%s,len:%d,b64:%t}; section3={records:%d,fields:%d,token:%s,len:%d,b64:%t})",
				key, len(top), strings.Join(shapes, "; "),
				bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64,
				otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64,
			))
		} else {
			blocks = append(blocks, fmt.Sprintf("%s(top=%d)", key, len(top)))
		}
		if len(blocks) >= 40 {
			blocks = append(blocks, "...")
			break
		}
	}
	return strings.Join(blocks, ", ")
}

func inspectDS1(body []byte) string {
	top, err := ds1JSON(body)
	if err != nil {
		return err.Error()
	}
	statusKind := "missing"
	statusValue := "missing"
	if len(top) > 0 {
		statusKind = jsonKind(top[0])
		if statusKind == "number" { statusValue = strings.TrimSpace(string(top[0])) }
	}
	bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64 := 0, 0, "missing", 0, false
	otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64 := 0, 0, "missing", 0, false
	if len(top) > 2 {
		bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64 = inspectSection(top[2])
	}
	if len(top) > 3 {
		otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64 = inspectSection(top[3])
	}
	shapes := make([]string, 0, 3)
	for i := 0; i < len(top) && i < 4; i++ {
		shapes = append(shapes, fmt.Sprintf("%d:%s", i, jsonShape(top[i], 7)))
	}
	candidatePaths := make([]string, 0)
	nodes := 0
	for i, item := range top {
		scanTokenCandidates(item, fmt.Sprintf("ds:1[%d]", i), 10, &nodes, &candidatePaths)
	}
	if len(candidatePaths) > 20 { candidatePaths = candidatePaths[:20] }
	return fmt.Sprintf(
		"top_fields=%d; top_shape=[%s]; status_type=%s; status_value=%s; token_candidates=%d; token_paths=[%s]; best_records=%d; best_record_fields=%d; best_token={type:%s,length:%d,base64:%t}; other_records=%d; other_record_fields=%d; other_token={type:%s,length:%d,base64:%t}",
		len(top), strings.Join(shapes, "; "), statusKind, statusValue, len(candidatePaths), strings.Join(candidatePaths, ","),
		bestCount, bestFields, bestTokenKind, bestTokenLength, bestBase64,
		otherCount, otherFields, otherTokenKind, otherTokenLength, otherBase64,
	)
}

func newDiagnosticClient() *http.Client {
	base := http.DefaultTransport
	return &http.Client{
		Timeout: 2 * time.Minute,
		Transport: diagnosticTransport{base: base},
	}
}

func logRequest(label string, req *goflights.Request) {
	u, err := req.URL()
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: no se pudo construir URL: %v\n", label, err)
		return
	}
	fmt.Fprintf(os.Stderr, "%s: consulta %s\n", label, safeEndpoint(&http.Request{URL: u}))
}

func logSearchResult(label string, options []goflights.FlightOption, err error) {
	switch {
	case errors.Is(err, goflights.ErrNoFlights):
		fmt.Fprintf(os.Stderr, "%s: Google reportó búsqueda rechazada/sin vuelos: %v\n", label, err)
	case errors.Is(err, goflights.ErrPartialResults):
		fmt.Fprintf(os.Stderr, "%s: Google devolvió resultados parciales: %v\n", label, err)
	case err != nil:
		fmt.Fprintf(os.Stderr, "%s: error de consulta/decodificación: %v\n", label, err)
	}

	fmt.Fprintf(os.Stderr, "%s: opciones recibidas=%d\n", label, len(options))
	for i, option := range options {
		fmt.Fprintf(
			os.Stderr,
			"%s: opción %d; precio_menor_unidad=%d; divisa=%s; decimales=%d; segmentos=%d\n",
			label,
			i+1,
			option.Price,
			option.Currency,
			option.DecimalDigits,
			len(option.Segments),
		)
		for j, segment := range option.Segments {
			fmt.Fprintf(
				os.Stderr,
				"%s: opción %d segmento %d: %s %s %s→%s (%s→%s)\n",
				label,
				i+1,
				j+1,
				segment.Airline,
				segment.FlightNumber,
				segment.FromAirport,
				segment.ToAirport,
				segment.DepartureTime.Format(time.RFC3339),
				segment.ArrivalTime.Format(time.RFC3339),
			)
		}
	}
}

func newRequest(origin, destination, departureDate, returnDate string) (*goflights.Request, *goflights.FlightInfo) {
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

	return req, outbound
}

func acceptable(err error) bool {
	return err == nil || errors.Is(err, goflights.ErrPartialResults)
}

func airlineNames(outbound, inbound goflights.FlightOption) string {
	seen := make(map[string]bool)
	names := make([]string, 0)
	for _, option := range []goflights.FlightOption{outbound, inbound} {
		for _, segment := range option.Segments {
			if segment.Airline != "" && !seen[segment.Airline] {
				seen[segment.Airline] = true
				names = append(names, segment.Airline)
			}
		}
	}
	return strings.Join(names, ", ")
}

func main() {
	if len(os.Args) != 5 {
		fmt.Fprintln(os.Stderr, "Uso: probe ORIGEN DESTINO IDA VUELTA")
		os.Exit(1)
	}

	origin, destination := os.Args[1], os.Args[2]
	departureDate, returnDate := os.Args[3], os.Args[4]

	if _, err := time.Parse("2006-01-02", departureDate); err != nil {
		fmt.Fprintln(os.Stderr, "Fecha de ida inválida:", err)
		os.Exit(1)
	}
	if _, err := time.Parse("2006-01-02", returnDate); err != nil {
		fmt.Fprintln(os.Stderr, "Fecha de vuelta inválida:", err)
		os.Exit(1)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()

	firstRequest, _ := newRequest(origin, destination, departureDate, returnDate)
	logRequest("IDA", firstRequest)
	departures, err := executeGoogleSearch(ctx, firstRequest, newDiagnosticClient())
	logSearchResult("IDA", departures, err)
	if !acceptable(err) && !errors.Is(err, goflights.ErrNoFlights) {
		fmt.Fprintln(os.Stderr, "Error buscando vuelos de ida:", err)
		os.Exit(1)
	}

	sort.SliceStable(departures, func(i, j int) bool {
		return departures[i].Price < departures[j].Price
	})
	if len(departures) > maxOutboundOptions {
		departures = departures[:maxOutboundOptions]
	}

	output := Output{
		Origin: origin, Destination: destination,
		Departure: departureDate, Return: returnDate,
		Options: make([]PriceOption, 0),
	}

	for i, selectedDeparture := range departures {
		if err := ctx.Err(); err != nil {
			fmt.Fprintln(os.Stderr, "Tiempo agotado:", err)
			break
		}

		req, outbound := newRequest(origin, destination, departureDate, returnDate)
		outbound.SelectOption(selectedDeparture)
		label := fmt.Sprintf("VUELTA tras ida %d", i+1)
		logRequest(label, req)
		returns, err := executeGoogleSearch(ctx, req, newDiagnosticClient())
		logSearchResult(label, returns, err)
		if !acceptable(err) && !errors.Is(err, goflights.ErrNoFlights) {
			fmt.Fprintln(os.Stderr, "Error buscando vuelos de regreso:", err)
			continue
		}

		for _, selectedReturn := range returns {
			if selectedReturn.Price <= 0 {
				continue
			}
			stops := len(selectedDeparture.Segments) - 1 + len(selectedReturn.Segments) - 1
			if stops < 0 {
				stops = 0
			}
			output.Options = append(output.Options, PriceOption{
				Name: airlineNames(selectedDeparture, selectedReturn),
				Price: float64(selectedReturn.Price) / math.Pow10(selectedReturn.DecimalDigits),
				Stops: stops,
			})
		}
	}

	fmt.Fprintf(os.Stderr, "RESUMEN: opciones de ida consideradas=%d; tarifas completas de ida y vuelta=%d\n", len(departures), len(output.Options))
	if err := json.NewEncoder(os.Stdout).Encode(output); err != nil {
		fmt.Fprintln(os.Stderr, "Error generando JSON:", err)
		os.Exit(1)
	}
}
