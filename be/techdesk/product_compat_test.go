package techdesk

import "testing"

// Trang chi tiết sản phẩm nhận nhãn tương thích của đúng SKU với từng loại máy (QA sheet TC-010).
func TestProductDeviceVerdicts(t *testing.T) {
	specs := map[string]any{"os_compat": []any{"macOS", "Windows"}, "host_port": "Thunderbolt 4 / USB4"}
	got := productDeviceVerdicts(specs)
	if len(got) < 4 {
		t.Fatalf("phải có nhãn cho mọi loại máy hỗ trợ, got %v", got)
	}
	by := map[string]string{}
	for _, v := range got {
		if v["label"] == "" || v["reason"] == "" {
			t.Fatalf("thiếu nhãn/lý do: %v", v)
		}
		by[v["key"].(string)] = v["status"].(string)
	}
	if by["macbook"] != "ok" || by["windows-usba"] != "no" {
		t.Fatalf("dock Thunderbolt: MacBook ok, máy chỉ USB-A không dùng được; got %v", by)
	}
}
