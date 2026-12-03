package techdesk

import (
	"testing"

	"techdesk.local/be/internal/store"
)

// SKU sắp hết/hết hàng phải luôn có gợi ý thay thế: ưu tiên cạnh REPLACES của đồ thị, không có thì lấy
// sản phẩm cùng nhóm còn hàng, giá gần nhất (QA sheet TC-072).
func TestInventoryReplacements(t *testing.T) {
	all := []store.Product{
		{SKU: "MS-005", Name: "Trackpad", Category: "Chuột máy tính", Price: 1950000, Stock: 3},
		{SKU: "MS-001", Name: "Master 3S", Category: "Chuột máy tính", Price: 2150000, Stock: 20},
		{SKU: "MS-003", Name: "Pebble", Category: "Chuột máy tính", Price: 490000, Stock: 30},
		{SKU: "MS-004", Name: "Hết hàng", Category: "Chuột máy tính", Price: 1900000, Stock: 0},
		{SKU: "MS-002", Name: "Lift", Category: "Chuột máy tính", Price: 1500000, Stock: 9},
		{SKU: "KB-001", Name: "K2", Category: "Bàn phím cơ", Price: 1950000, Stock: 50},
		{SKU: "CHG-002", Name: "GaN cũ", Category: "Sạc & Nguồn", Price: 1190000, Stock: 0},
		{SKU: "CHG-003", Name: "GaN mới", Category: "Sạc & Nguồn", Price: 1290000, Stock: 16},
		{SKU: "CHG-001", Name: "GaN 65W", Category: "Sạc & Nguồn", Price: 590000, Stock: 40},
	}
	bySKU := map[string]store.Product{}
	for _, p := range all {
		bySKU[p.SKU] = p
	}
	repl := map[string][]string{"CHG-002": {"CHG-003"}}

	skus := func(h []any) []string {
		var out []string
		for _, x := range h {
			out = append(out, x.(map[string]any)["sku"].(string))
		}
		return out
	}
	if got := skus(inventoryReplacements(bySKU["CHG-002"], repl, bySKU, all)); len(got) != 1 || got[0] != "CHG-003" {
		t.Fatalf("có cạnh REPLACES thì dùng đồ thị, got %v", got)
	}
	got := skus(inventoryReplacements(bySKU["MS-005"], repl, bySKU, all))
	if len(got) != 2 || got[0] != "MS-001" || got[1] != "MS-002" {
		t.Fatalf("không có cạnh thì lấy 2 mã cùng nhóm còn hàng gần giá nhất, got %v", got)
	}
}
