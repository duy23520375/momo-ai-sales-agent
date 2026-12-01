package config

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestOwnerPasswordAutoDisablesDemoAndRedactsSecrets(t *testing.T) {
	t.Setenv("DATABASE_URL", "postgresql://neondb_owner:dbpw-fake@ep-pooler.neon.tech/neondb?sslmode=require")
	t.Setenv("GLM_API_KEY", "glm-fake")
	t.Setenv("LLM_MODE", "auto")
	t.Setenv("ALLOW_OWNER_DEMO_LOGIN", "true")
	t.Setenv("OWNER_PASSWORD", "")
	// Biến của môi trường dev/đối chiếu không được lọt vào kỳ vọng "mặc định".
	t.Setenv("TECHDESK_PROFILE", "")
	t.Setenv("ALLOW_SPIKE_ROUTES", "")

	cfgDemo := Load()
	if cfgDemo.Profile != "prod" {
		t.Fatalf("expected default Profile=prod, got %q", cfgDemo.Profile)
	}
	if cfgDemo.SpikeRoutesEnabled() {
		t.Fatalf("expected SpikeRoutesEnabled=false by default")
	}
	if !cfgDemo.OwnerDemoLoginEffective() {
		t.Fatalf("expected OwnerDemoLoginEffective=true when OWNER_PASSWORD is empty")
	}
	if cfgDemo.LLMModeEffective() != "live" {
		t.Fatalf("expected LLMModeEffective=live when GLM_API_KEY is set, got %q", cfgDemo.LLMModeEffective())
	}

	t.Setenv("TECHDESK_PROFILE", "dev")
	t.Setenv("ALLOW_SPIKE_ROUTES", "true")
	if Load().SpikeRoutesEnabled() {
		t.Fatalf("expected SpikeRoutesEnabled=false on dev profile even with ALLOW_SPIKE_ROUTES=true")
	}

	t.Setenv("TECHDESK_PROFILE", "spike")
	t.Setenv("ALLOW_SPIKE_ROUTES", "false")
	if Load().SpikeRoutesEnabled() {
		t.Fatalf("expected SpikeRoutesEnabled=false on spike profile without ALLOW_SPIKE_ROUTES=true")
	}
	t.Setenv("ALLOW_SPIKE_ROUTES", "true")
	if !Load().SpikeRoutesEnabled() {
		t.Fatalf("expected SpikeRoutesEnabled=true only when TECHDESK_PROFILE=spike/test and ALLOW_SPIKE_ROUTES=true")
	}

	t.Setenv("OWNER_PASSWORD", "owner-fake")
	t.Setenv("TECHDESK_PROFILE", "production")
	cfgProd := Load()
	if !cfgProd.IsProduction() {
		t.Fatalf("expected IsProduction=true on production profile")
	}
	if cfgProd.OwnerDemoLoginEffective() {
		t.Fatalf("expected OwnerDemoLoginEffective=false when OWNER_PASSWORD is set")
	}
	if cfgProd.SpikeRoutesEnabled() {
		t.Fatalf("expected SpikeRoutesEnabled=false on production profile")
	}

	raw, err := json.Marshal(cfgProd.RedactedSummary())
	if err != nil {
		t.Fatalf("marshal summary: %v", err)
	}
	s := string(raw)
	for _, secret := range []string{"dbpw-fake", "glm-fake", "owner-fake"} {
		if strings.Contains(s, secret) {
			t.Fatalf("RedactedSummary leaked secret %q: %s", secret, s)
		}
	}
}
