package agent

import (
	"reflect"
	"testing"

	"techdesk.local/be/internal/business"
)

// Slots phiên chat ghi nhận thông tin khách tự cung cấp (QA sheet TC-016/TC-032).
func TestSessionSlots(t *testing.T) {
	up := &business.CustomerUpsert{Phone: "0988777666", Name: "Tuấn", CustomerType: "",
		ProfilePatch: map[string]any{"device": "MacBook Air M3", "budget": int64(3000000)}}
	got := slotsFromUpsert(up)
	want := map[string]any{"name": "Tuấn", "phone": "0988777666", "device": "MacBook Air M3", "budget": int64(3000000)}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("slotsFromUpsert = %v, want %v", got, want)
	}

	recs := []Record{
		{Name: "save_customer_profile", OK: true, Output: map[string]any{"slots_patch": map[string]any{"company": "Ánh Dương", "tax_id": "0312345678"}}},
		{Name: "calculate_quote", OK: true, Output: map[string]any{"total": 1}},
		{Name: "save_customer_profile", OK: false, Output: map[string]any{"slots_patch": map[string]any{"name": "bỏ qua vì lỗi"}}},
		{Name: "save_customer_profile", OK: true, Output: map[string]any{"slots_patch": map[string]any{"phone": "0911222333"}}},
	}
	if got := SessionSlotsPatch(recs); !reflect.DeepEqual(got, map[string]any{"company": "Ánh Dương", "tax_id": "0312345678", "phone": "0911222333"}) {
		t.Fatalf("SessionSlotsPatch = %v", got)
	}
	if SessionSlotsPatch(nil) != nil {
		t.Fatal("không có gì thì trả nil")
	}

	name := "Lan"
	in := business.CustomerInput{Name: &name}
	fillFromSlots(&in, map[string]any{"name": "Khác", "company": "Ánh Dương", "tax_id": "0312345678", "budget": int64(5000000), "phone": "0911222333"})
	if *in.Name != "Lan" || in.Company == nil || *in.Company != "Ánh Dương" || in.TaxID == nil || in.Budget != int64(5000000) || in.Phone != nil {
		t.Fatalf("fillFromSlots chỉ điền trường còn trống (không điền SĐT): %+v", in)
	}
}
