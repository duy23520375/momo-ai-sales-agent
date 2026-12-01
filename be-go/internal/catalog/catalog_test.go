package catalog

import (
	"reflect"
	"testing"

	"techdesk.local/be-go/internal/store"
)

func TestNormalizeProductSKU(t *testing.T) {
	cases := map[string]string{
		"KB-001": "KB-001", "kb001": "KB-001", " hub-003 ": "HUB-003", "DH-001": "", "AP-123": "",
		"KB-0011": "", "abcde-001": "", "": "", "KB 001": "",
	}
	for in, want := range cases {
		if got := NormalizeProductSKU(in); got != want {
			t.Errorf("NormalizeProductSKU(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestProductSKUsIn(t *testing.T) {
	got := ProductSKUsIn("so sánh kb001 với MS-002, đơn DH-123 và KB-001")
	if !reflect.DeepEqual(got, []string{"KB-001", "MS-002"}) {
		t.Fatalf("got %v", got)
	}
}

func TestNormalizeCategoryFilter(t *testing.T) {
	cases := map[string]string{
		"keyboard": "Bàn phím cơ", "Bàn phím": "Bàn phím cơ", "ĐÈN MÀN HÌNH": "Phụ kiện bàn làm việc",
		"  ": "", "Tai nghe": "Tai nghe", "lạ": "lạ",
	}
	for in, want := range cases {
		if got := NormalizeCategoryFilter(in); got != want {
			t.Errorf("NormalizeCategoryFilter(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestEscapeILike(t *testing.T) {
	if got := EscapeILike(`50%_\`); got != `50\%\_\\` {
		t.Fatalf("got %q", got)
	}
}

func TestDeviceFromText(t *testing.T) {
	cases := map[string]string{
		"MacBook Air M2": "macbook", "iPad Pro": "ipad", "Dell XPS": "windows-usbc",
		"laptop chỉ có USB-A": "windows-usba", "không có usb-c": "windows-usba", "máy bàn": "",
		"": "",
	}
	for in, want := range cases {
		if got := DeviceFromText(in); got != want {
			t.Errorf("DeviceFromText(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestCheckProductDistinguishesIntFromFloat(t *testing.T) {
	mac, _ := DeviceByKey("macbook")
	specs := store.DecodeObject([]byte(`{"power_w": 65, "ports": ["USB-C PD"]}`))
	if v := CheckProduct(specs, mac); v.Status != "ok" || v.Reason != "Sạc nhanh PD 65W cho máy" {
		t.Fatalf("int power: %+v", v)
	}
	// Python: isinstance(65.0, int) là False → rơi xuống nhánh cuối.
	specs = store.DecodeObject([]byte(`{"power_w": 65.0, "ports": ["USB-C PD"]}`))
	if v := CheckProduct(specs, mac); v.Status != "neutral" {
		t.Fatalf("float power: %+v", v)
	}
}

func TestCheckProductUSBAAdapterSuggestion(t *testing.T) {
	mac, _ := DeviceByKey("macbook")
	specs := store.DecodeObject([]byte(`{"connection": ["2.4GHz receiver"]}`))
	v := CheckProduct(specs, mac)
	if v.Status != "warn" || v.SuggestSKU != USBAAdapterSKU {
		t.Fatalf("got %+v", v)
	}
	ipad, _ := DeviceByKey("ipad")
	specs = store.DecodeObject([]byte(`{"os_compat": ["Windows"], "connection": ["Bluetooth 5.1"]}`))
	if v := CheckProduct(specs, ipad); v.Status != "warn" {
		t.Fatalf("ipad bluetooth: %+v", v)
	}
}
