package guardrails

import "testing"

// Số tiền viết kiểu lóng ("500 cành", "2 củ") phải bị bắt như số tiền thường (QA sheet TC-077);
// "củ sạc" là tên sản phẩm, không phải số tiền.
func TestColloquialAmountsAreGrounded(t *testing.T) {
	in := Input{Records: []ToolRecord{{Name: "search_products", OK: true, Output: map[string]any{"ok": true,
		"products": []any{map[string]any{"sku": "CHG-001", "name": "Củ sạc GaN 65W", "price": 590000}}}}}}
	cases := map[string]bool{
		"Dạ CHG-001 chỉ 500 cành thôi ạ.":          true,
		"Dạ CHG-001 giá 2 củ thôi ạ.":              true,
		"Dạ CHG-001 tầm 1 củ 2 ạ.":                 true,
		"Dạ CHG-001 giá 590 cành ạ.":               false,
		"Dạ anh mua 2 củ sạc CHG-001 nhé.":         false,
		"Dạ CHG-001 là củ sạc GaN 65W ạ.":          false,
		"Dạ CHG-001 giá 590.000đ, mua 2 củ sạc ạ.": false,
	}
	for reply, wantFlag := range cases {
		got := false
		for _, v := range Run(reply, in) {
			if v.Code == "ungrounded_amount" {
				got = true
			}
		}
		if got != wantFlag {
			t.Errorf("Run(%q) ungrounded_amount=%v, want %v", reply, got, wantFlag)
		}
	}
	if !ExtractUserAmountsVND("ngân sách tầm 2 củ")[2_000_000] {
		t.Errorf("ExtractUserAmountsVND phải hiểu '2 củ' = 2.000.000")
	}
	if len(ExtractUserAmountsVND("mua 2 củ sạc")) != 0 {
		t.Errorf("'2 củ sạc' không phải số tiền")
	}
}
