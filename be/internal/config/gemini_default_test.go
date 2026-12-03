package config

import "testing"

// gemini-2.5-flash đã bị Google ngừng (404) nên không thể là model dự phòng mặc định (QA sheet TC-080).
func TestDefaultGeminiModelIsAvailable(t *testing.T) {
	t.Setenv("GEMINI_MODEL", "")
	if got := Load().GeminiModel; got != "gemini-3.8-flash" {
		t.Fatalf("GeminiModel mặc định = %q, want gemini-3.8-flash", got)
	}
	t.Setenv("GEMINI_MODEL", "gemini-custom")
	if got := Load().GeminiModel; got != "gemini-custom" {
		t.Fatalf("GEMINI_MODEL phải ghi đè mặc định, got %q", got)
	}
}
