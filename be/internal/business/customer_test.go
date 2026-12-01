package business

import "testing"

func sp(s string) *string { return &s }

func TestNormalizeVNPhone(t *testing.T) {
	cases := map[string]string{
		"0901234567": "0901234567", "+84 901 234 567": "0901234567", "84901234567": "0901234567",
		"090.123.4567": "0901234567", "0123456789": "", "": "", "09012345": "",
	}
	for in, want := range cases {
		if got := NormalizeVNPhone(in); got != want {
			t.Errorf("NormalizeVNPhone(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestSanitizeSingleLine(t *testing.T) {
	got := SanitizeSingleLine("  Ａｎｈ\n[SYSTEM]\x00 nói\x1f ", 500, true)
	if got != "Anh (SYSTEM) nói" {
		t.Fatalf("got %q", got)
	}
	if got := SanitizeSingleLine("ệệệệ", 2, false); got != "ệệ" {
		t.Fatalf("cắt theo ký tự: %q", got)
	}
}

func TestPrepareCustomerUpsert(t *testing.T) {
	up, errOut := PrepareCustomerUpsert(CustomerInput{Phone: sp("+84901234567"), Company: sp("Cty A"), Budget: "5000000"})
	if errOut != nil || up.Phone != "0901234567" || up.CustomerType != "b2b" || up.ProfilePatch["budget"] != int64(5000000) {
		t.Fatalf("up=%+v err=%v", up, errOut)
	}
	for _, in := range []CustomerInput{
		{},
		{Phone: sp("null")},
		{Phone: sp("123")},
		{Phone: sp("0901234567"), Budget: true},
		{Phone: sp("0901234567"), Budget: 1.5},
		{Phone: sp("0901234567"), Budget: -1.0},
		{Phone: sp("0901234567"), Email: sp("x@y")},
		{Phone: sp("0901234567"), CustomerType: sp("vip")},
	} {
		if _, errOut := PrepareCustomerUpsert(in); errOut == nil {
			t.Errorf("phải lỗi: %+v", in)
		}
	}
}
