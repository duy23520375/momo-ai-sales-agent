package orders

import "testing"

func TestAggregateItemsMergesDuplicatesAndCapsOverflow(t *testing.T) {
	got, err := AggregateItems([]map[string]any{
		{"sku": " kb-001 ", "qty": int64(2)},
		{"sku": "KB-001", "qty": int64(3)},
	})
	if err != nil || len(got) != 1 || got[0]["sku"] != "KB-001" || got[0]["qty"] != int64(5) {
		t.Fatalf("AggregateItems unexpected: got=%+v err=%v", got, err)
	}

	if _, err := AggregateItems([]map[string]any{{"sku": "KB-001", "qty": int64(1_000_001)}}); err == nil {
		t.Fatalf("expected error when qty > MaxLineQty")
	}
}
