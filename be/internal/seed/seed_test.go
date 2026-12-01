package seed

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestBuildProductPassageAndDataFilesPresent(t *testing.T) {
	got := BuildProductPassage("KeyFlow K2", "Bàn phím cơ", "KeyFlow", "Gõ êm", map[string]any{"layout": "75%"})
	if !strings.Contains(got, "KeyFlow K2 | Bàn phím cơ | KeyFlow | Gõ êm |") || !strings.Contains(got, `"layout":"75%"`) {
		t.Fatalf("unexpected passage: %q", got)
	}

	dataDir := filepath.Join("..", "..", "data")
	prods, err := loadJSON[productRow](dataDir, "products.json")
	if err != nil || len(prods) != 50 {
		t.Fatalf("expected 50 products in be/data/products.json, got len=%d err=%v", len(prods), err)
	}
	faqs, err := loadJSON[faqRow](dataDir, "faqs.json")
	if err != nil || len(faqs) == 0 {
		t.Fatalf("expected FAQs in be/data/faqs.json, got len=%d err=%v", len(faqs), err)
	}
	if _, err := os.Stat(filepath.Join(dataDir, "edges.json")); err != nil {
		t.Fatalf("expected edges.json: %v", err)
	}
}
