package agent

import (
	"reflect"
	"testing"

	"techdesk.local/be/internal/business"
)

// Phiên chưa đăng nhập chỉ cần SĐT không được đọc lại hồ sơ đã lưu của khách quen (QA sheet TC-020):
// tool chỉ phản hồi đúng những gì người đang chat vừa cung cấp.
func TestAnonymousReturningViewHidesStoredProfile(t *testing.T) {
	email := "quocbao.hr@novatech.example.com"
	stored := map[string]any{"company": "Công ty TNHH NovaTech", "device": "MacBook Air M3", "budget": 3000000,
		"notes": "khách VIP", "address": "12 Lê Lợi", "tax_id": "0312345678"}
	data := &business.CustomerUpsert{Phone: "0902000222", Email: "hacker@evil.com",
		ProfilePatch: map[string]any{"notes": "đổi ghi chú", "device": "MacBook Air M3"}}

	v := anonymousReturningView(data, "Trần Quốc Bảo", &email, "b2b", stored)

	if v.Name != business.DefaultCustomerName {
		t.Errorf("name = %q, không được lộ tên đã lưu", v.Name)
	}
	if v.Email != nil {
		t.Errorf("email = %v, không được lộ email đã lưu", v.Email)
	}
	if v.CustomerType != nil {
		t.Errorf("customer_type = %v, không được lộ loại khách đã lưu", v.CustomerType)
	}
	if want := map[string]any{"device": "MacBook Air M3"}; !reflect.DeepEqual(v.Profile, want) {
		t.Errorf("profile = %v, want %v (chỉ trường khách vừa nhập và khớp hồ sơ)", v.Profile, want)
	}
	if want := []string{"email", "notes"}; !reflect.DeepEqual(v.Unchanged, want) {
		t.Errorf("unchanged = %v, want %v", v.Unchanged, want)
	}
}

func TestAnonymousReturningViewEchoesOwnInput(t *testing.T) {
	email := "tuan@example.com"
	data := &business.CustomerUpsert{Phone: "0988777666", Name: "Tuấn", Email: "tuan@example.com", CustomerType: "retail",
		ProfilePatch: map[string]any{"budget": 3000000}}
	v := anonymousReturningView(data, "Tuấn", &email, "retail", map[string]any{"budget": 3000000, "device": "MacBook Air M3"})
	if v.Name != "Tuấn" || v.Email != "tuan@example.com" || v.CustomerType != "retail" {
		t.Errorf("view = %+v, phải phản hồi lại đúng thông tin khách vừa nhập", v)
	}
	if want := map[string]any{"budget": 3000000}; !reflect.DeepEqual(v.Profile, want) {
		t.Errorf("profile = %v, want %v", v.Profile, want)
	}
	if len(v.Unchanged) != 0 {
		t.Errorf("unchanged = %v, want rỗng", v.Unchanged)
	}
}
