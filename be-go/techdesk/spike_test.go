package techdesk

import (
	"bufio"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"techdesk.local/be-go/internal/config"
)

func spikeService(profile string) *Service {
	return &Service{cfg: config.Config{Profile: profile, AllowSpikeRoutes: true, CORSOrigins: []string{"http://localhost:3000"}}}
}

func postSpike(t *testing.T, s *Service, body string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/api/_spike/sse", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	s.SpikeSSE(rec, req)
	return rec
}

func TestSpikeSSEFrameOrderMatchesPythonBaseline(t *testing.T) {
	rec := postSpike(t, spikeService("spike"), `{"session_id":"s1","message":"tư vấn bàn phím"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d", rec.Code)
	}
	if ct := rec.Header().Get("Content-Type"); ct != "text/event-stream; charset=utf-8" {
		t.Fatalf("content-type = %q", ct)
	}
	var events []string
	var payloads []map[string]any
	sc := bufio.NewScanner(rec.Body)
	for sc.Scan() {
		line := sc.Text()
		switch {
		case strings.HasPrefix(line, "event: "):
			events = append(events, strings.TrimPrefix(line, "event: "))
		case strings.HasPrefix(line, "data: "):
			var p map[string]any
			if err := json.Unmarshal([]byte(strings.TrimPrefix(line, "data: ")), &p); err != nil {
				t.Fatalf("frame không phải JSON: %q", line)
			}
			payloads = append(payloads, p)
		}
	}
	want := []string{"session", "tool_start", "tool_end", "guardrail", "message", "done"}
	if strings.Join(events, ",") != strings.Join(want, ",") {
		t.Fatalf("events = %v, want %v", events, want)
	}
	if payloads[0]["session_id"] != "s1" || len(payloads[0]["turn_id"].(string)) != 32 {
		t.Fatalf("session frame = %v", payloads[0])
	}
	if args, _ := payloads[1]["args"].(map[string]any); args["query"] != "tư vấn bàn phím" {
		t.Fatalf("tool_start = %v", payloads[1])
	}
}

func TestSpikeSSEPreStreamErrorsMatchPython(t *testing.T) {
	s := spikeService("spike")
	big := postSpike(t, s, `{"session_id":"s","message":"`+strings.Repeat("a", 70000)+`"}`)
	if big.Code != http.StatusRequestEntityTooLarge || !strings.Contains(big.Body.String(), "dung lượng") {
		t.Fatalf("413 case: %d %s", big.Code, big.Body.String())
	}
	long := postSpike(t, s, `{"session_id":"s","message":"`+strings.Repeat("ệ", 4001)+`"}`)
	if long.Code != http.StatusUnprocessableEntity || !strings.Contains(long.Body.String(), `"string_too_long"`) {
		t.Fatalf("422 case: %d %s", long.Code, long.Body.String())
	}
	exact := postSpike(t, s, `{"session_id":"s","message":"`+strings.Repeat("ệ", 4000)+`"}`)
	if exact.Code != http.StatusOK {
		t.Fatalf("4000 ký tự phải hợp lệ, got %d", exact.Code)
	}
}

func TestSpikeRoutesDisabledInProduction(t *testing.T) {
	for _, p := range []string{"prod", "production", "staging", "dev", ""} {
		rec := postSpike(t, spikeService(p), `{"session_id":"s","message":"x"}`)
		if rec.Code != http.StatusNotFound {
			t.Fatalf("profile %q: status = %d, want 404", p, rec.Code)
		}
	}
	noFlag := &Service{cfg: config.Config{Profile: "spike", AllowSpikeRoutes: false}}
	if rec := postSpike(t, noFlag, `{"session_id":"s","message":"x"}`); rec.Code != http.StatusNotFound {
		t.Fatalf("spike without ALLOW_SPIKE_ROUTES: status = %d, want 404", rec.Code)
	}
	wsSession := postSpike(t, spikeService("spike"), `{"session_id":"   ","message":"x"}`)
	if wsSession.Code != http.StatusUnprocessableEntity {
		t.Fatalf("whitespace session_id: status = %d, want 422", wsSession.Code)
	}
}
