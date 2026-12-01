package retrieval

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestEmbedderClientHealthAndValidation(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/health":
			_ = json.NewEncoder(w).Encode(map[string]any{
				"status": "ok",
				"dim":    384,
				"model":  "intfloat/multilingual-e5-small",
			})
		case "/embed":
			vec := make([]float64, 384)
			vec[0] = 1.0
			_ = json.NewEncoder(w).Encode(map[string]any{
				"dim":     384,
				"vectors": [][]float64{vec},
			})
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	c := NewClient(srv.URL, 384, 2*time.Second)
	if err := c.CheckHealth(context.Background()); err != nil {
		t.Fatalf("CheckHealth failed: %v", err)
	}

	vecs, err := c.Embed(context.Background(), []string{"bàn phím cơ macbook"}, "query")
	if err != nil {
		t.Fatalf("Embed failed: %v", err)
	}
	if len(vecs) != 1 || len(vecs[0]) != 384 || vecs[0][0] != 1.0 {
		t.Fatalf("unexpected vectors: len=%d", len(vecs))
	}

	tooMany := make([]string, 65)
	if _, err := c.Embed(context.Background(), tooMany, "passage"); err == nil {
		t.Fatalf("expected error for batch > 64")
	}

	if validQueryVector([]float32{float32(math.NaN()), 1.0}) != nil {
		t.Fatalf("expected NaN query vector to be rejected")
	}
	if validQueryVector([]float32{float32(math.Inf(1)), 1.0}) != nil {
		t.Fatalf("expected Inf query vector to be rejected")
	}
	if validQueryVector(nil) != nil {
		t.Fatalf("expected empty query vector to be rejected")
	}
}

var sqlParamRE = regexp.MustCompile(`\$(\d+)`)

func assertPlaceholdersMatchArgs(t *testing.T, label, sqlStr string, args []any) {
	t.Helper()
	matches := sqlParamRE.FindAllStringSubmatch(sqlStr, -1)
	seen := map[int]bool{}
	maxIdx := 0
	for _, m := range matches {
		idx, err := strconv.Atoi(m[1])
		if err != nil || idx < 1 {
			t.Fatalf("%s: invalid placeholder %q", label, m[0])
		}
		seen[idx] = true
		if idx > maxIdx {
			maxIdx = idx
		}
	}
	if maxIdx != len(args) {
		t.Fatalf("%s: max placeholder $%d != len(args) %d\nsql=%s", label, maxIdx, len(args), sqlStr)
	}
	for i := 1; i <= len(args); i++ {
		if !seen[i] {
			t.Fatalf("%s: missing placeholder $%d (len(args)=%d)\nsql=%s", label, i, len(args), sqlStr)
		}
	}
}

func TestBuildHybridSQLPlaceholdersAndIndexSubquery(t *testing.T) {
	vec := []float32{0.25, -0.5, 0.75}
	filters := (sqlFilter{}).with(`category ILIKE $? ESCAPE '\'`, "%keyboard%").with("price <= $?", int64(2_000_000))

	sqlBoth, argsBoth := buildHybridProductsSQL("bàn phím cơ", vec, filters, 5)
	assertPlaceholdersMatchArgs(t, "products-both", sqlBoth, argsBoth)
	if !strings.Contains(sqlBoth, "ORDER BY embedding <=> ($1::text)::vector LIMIT $2) v_top") {
		t.Fatalf("expected index-friendly vector LIMIT subquery, got: %s", sqlBoth)
	}

	sqlKwOnly, argsKwOnly := buildHybridProductsSQL("bàn phím cơ", nil, filters, 5)
	assertPlaceholdersMatchArgs(t, "products-kw-only", sqlKwOnly, argsKwOnly)
	if strings.Contains(sqlKwOnly, "embedding <=>") {
		t.Fatalf("unexpected vector clause in keyword-only fallback: %s", sqlKwOnly)
	}

	sqlEmpty, argsEmpty := buildHybridProductsSQL("", nil, filters, 5)
	assertPlaceholdersMatchArgs(t, "products-empty-q", sqlEmpty, argsEmpty)

	faqBoth, faqArgs := buildHybridFAQsSQL("bảo hành đổi trả", vec, 3)
	assertPlaceholdersMatchArgs(t, "faqs-both", faqBoth, faqArgs)
	if !strings.Contains(faqBoth, fmt.Sprintf("ORDER BY embedding <=> ($1::text)::vector LIMIT $2) v_top")) {
		t.Fatalf("expected FAQ index-friendly vector LIMIT subquery, got: %s", faqBoth)
	}

	faqFallback, faqFbArgs := buildHybridFAQsSQL("bảo hành đổi trả", nil, 3)
	assertPlaceholdersMatchArgs(t, "faqs-fallback", faqFallback, faqFbArgs)
}
