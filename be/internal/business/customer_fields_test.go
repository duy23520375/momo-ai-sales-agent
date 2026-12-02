package business

import "testing"

// Chưa có SĐT vẫn chuẩn hóa được tên công ty/MST để ghi nhận vào phiên chat (QA sheet TC-032).
func TestPrepareCustomerFieldsWithoutPhone(t *testing.T) {
	company, tax := "Công ty TNHH Ánh Dương", "0312345678"
	up, errOut := PrepareCustomerFields(CustomerInput{Company: &company, TaxID: &tax})
	if errOut != nil {
		t.Fatalf("không được đòi SĐT: %v", errOut)
	}
	if up.ProfilePatch["company"] != company || up.ProfilePatch["tax_id"] != tax || up.CustomerType != "b2b" {
		t.Fatalf("got %+v", up)
	}
	bad := "abc"
	if _, errOut := PrepareCustomerFields(CustomerInput{Email: &bad}); errOut == nil || errOut["error"] != "INVALID_EMAIL" {
		t.Fatalf("email sai vẫn phải bị chặn, got %v", errOut)
	}
	if _, errOut := PrepareCustomerUpsert(CustomerInput{Company: &company}); errOut == nil || errOut["error"] != "MISSING_PHONE" {
		t.Fatalf("PrepareCustomerUpsert vẫn bắt buộc SĐT, got %v", errOut)
	}
}
