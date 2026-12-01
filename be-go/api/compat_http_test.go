package api

import (
	"net/http/httptest"
	"strings"
	"testing"
)

func TestParseAndValidateChatPayloadTrimsAndRejectsBlankSession(t *testing.T) {
	p, errs, err := ParseAndValidateChatPayload([]byte(`{"session_id":"  s-123  ","message":"xin chào"}`))
	if err != nil || len(errs) != 0 {
		t.Fatalf("unexpected errs=%+v err=%v", errs, err)
	}
	if p.SessionID != "s-123" {
		t.Fatalf("expected trimmed session_id 's-123', got %q", p.SessionID)
	}

	_, errsBlank, _ := ParseAndValidateChatPayload([]byte(`{"session_id":"   ","message":"xin chào"}`))
	if len(errsBlank) == 0 || errsBlank[0].Type != "string_too_short" {
		t.Fatalf("expected 422 string_too_short for whitespace session_id, got %+v", errsBlank)
	}
}

func TestCheckDemoAccessCodeConstantTime(t *testing.T) {
	req := httptest.NewRequest("POST", "/api/chat/stream", strings.NewReader("{}"))
	req.Header.Set("X-Demo-Access-Code", "demo-pass-1")
	if !CheckDemoAccessCode(req, "demo-pass-1") {
		t.Fatalf("expected valid demo code to pass")
	}
	if CheckDemoAccessCode(req, "demo-pass-2-longer") {
		t.Fatalf("expected wrong demo code to fail")
	}
}
