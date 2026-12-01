package config

import "testing"

func TestParseDotEnvAndRewriteLocalDevURLs(t *testing.T) {
	raw := "\ufeff# comment\n\nDATABASE_URL=postgresql+asyncpg://app:app@db:5432/sales\n" +
		"export GLM_API_KEY=\"secret-key-1\"\nSHOP_NAME='TechDesk Demo'\nEMPTY=\n"
	parsed := ParseDotEnv(raw)
	if parsed["DATABASE_URL"] != "postgresql+asyncpg://app:app@db:5432/sales" {
		t.Fatalf("unexpected DATABASE_URL: %q", parsed["DATABASE_URL"])
	}
	if parsed["GLM_API_KEY"] != "secret-key-1" || parsed["SHOP_NAME"] != "TechDesk Demo" {
		t.Fatalf("unexpected parsed values: %+v", parsed)
	}
	if _, ok := parsed["EMPTY"]; !ok || parsed["EMPTY"] != "" {
		t.Fatalf("expected EMPTY key with blank value, got %+v", parsed)
	}

	db, emb := RewriteLocalDevURLs("postgresql+asyncpg://app:app@db:5432/sales", "http://embedder:8000", "")
	if db != "postgresql+asyncpg://app:app@127.0.0.1:5433/sales" {
		t.Fatalf("db rewrite = %q", db)
	}
	if emb != "http://127.0.0.1:8001" {
		t.Fatalf("embed rewrite = %q", emb)
	}

	// Host cloud (Neon/Render) giữ nguyên tuyệt đối.
	cloudDB := "postgresql://user:pw@ep-pooler.neon.tech/neondb?sslmode=require"
	cloudEmb := "https://embed.example.com"
	gotDB, gotEmb := RewriteLocalDevURLs(cloudDB, cloudEmb, "5433")
	if gotDB != cloudDB || gotEmb != cloudEmb {
		t.Fatalf("cloud URLs must remain untouched: %q / %q", gotDB, gotEmb)
	}
}
