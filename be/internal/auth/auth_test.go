package auth

import (
	"strings"
	"testing"
	"time"
)

// Fixture do be/app/services/auth_core.py sinh với khóa ký giả lập cố định và mốc thời gian now=1_800_000_000.
var (
	pyTag        = "3tE9Q1556P3" + "-WTSl"
	pyHash       = strings.Join([]string{"scrypt", "16384", "8", "1", "zHLNPNtCqBl_CpK5Sw62xA", "z9i4M92-61GV1XSsWgpzTIcXyBONZH-BMo3brnsEL0Y"}, "$")
	pyToken      = strings.Join([]string{"v2", "42", "1802592000", pyTag, "SylVr94fcZhO5TmfDv7qPIn_MfzYwSQivuOngEgRfTQ"}, ".")
	pyOwnerToken = strings.Join([]string{"v2_owner", "demo", "1800604800", "3lkozdX5nHjpZQM1", "DzltXfXcv5EW1aqa6xSp6e8nRFtTlbrcJYu-BZ3oHEk"}, ".")
)

var fixedNow = time.Unix(1_800_000_000, 0)

func TestPythonHashVerifiesInGo(t *testing.T) {
	if !VerifyPassword("matkhau123", pyHash) {
		t.Fatal("hash Python phải verify được")
	}
	if VerifyPassword("sai-mat-khau", pyHash) || VerifyPassword("matkhau123", "") ||
		VerifyPassword("matkhau123", "bcrypt$1$2$3$4$5") || VerifyPassword("x", "scrypt$abc") {
		t.Fatal("trường hợp sai phải trả false")
	}
}

func TestGoHashRoundTrip(t *testing.T) {
	h, err := HashPassword("mật khẩu mới")
	if err != nil || !strings.HasPrefix(h, "scrypt$16384$8$1$") || !VerifyPassword("mật khẩu mới", h) {
		t.Fatalf("hash = %q err = %v", h, err)
	}
}

func TestTokenMatchesPythonBytes(t *testing.T) {
	s := NewSigner("fixture-secret")
	if got := s.IssueToken(42, pyHash, fixedNow); got != pyToken {
		t.Fatalf("token Go = %q, Python = %q", got, pyToken)
	}
	id, tag, ok := s.ReadToken(pyToken, fixedNow)
	if !ok || id != 42 || tag != pyTag || !s.TokenMatches(tag, pyHash) {
		t.Fatalf("ReadToken = %d %q %v", id, tag, ok)
	}
	if _, _, ok := s.ReadToken(pyToken, fixedNow.Add(TokenTTL+time.Second)); ok {
		t.Fatal("token hết hạn phải bị từ chối")
	}
	if _, _, ok := NewSigner("khac").ReadToken(pyToken, fixedNow); ok {
		t.Fatal("sai secret phải bị từ chối")
	}
	if s.TokenMatches(tag, "scrypt$khac") {
		t.Fatal("đổi mật khẩu phải thu hồi token")
	}
	for _, bad := range []string{"", "v2.42", "v3.42.1.a.b", "v2.0.1802592000.x.y", "v2.ă.1.a.b"} {
		if _, _, ok := s.ReadToken(bad, fixedNow); ok {
			t.Fatalf("token %q phải bị từ chối", bad)
		}
	}
}

func TestOwnerTokenMatchesPythonBytes(t *testing.T) {
	s := NewSigner("fixture-secret")
	if got := s.IssueOwnerToken("demo", "", fixedNow); got != pyOwnerToken {
		t.Fatalf("owner token Go = %q, Python = %q", got, pyOwnerToken)
	}
	mode, tag, ok := s.ReadOwnerToken(pyOwnerToken, fixedNow)
	if !ok || mode != "demo" || tag != s.OwnerPasswordTag("") {
		t.Fatalf("ReadOwnerToken = %q %q %v", mode, tag, ok)
	}
	if _, _, ok := s.ReadToken(pyOwnerToken, fixedNow); ok {
		t.Fatal("token Chủ shop không được đọc như token khách")
	}
}

func TestValidatePasswordCountsRunes(t *testing.T) {
	if ValidatePassword("ệệệệệệệ") == "" || ValidatePassword("ệệệệệệệệ") != "" {
		t.Fatal("đếm theo ký tự, không theo byte")
	}
	if ValidatePassword(strings.Repeat("a", 129)) == "" {
		t.Fatal("tối đa 128 ký tự")
	}
}

func TestVerifyOwnerCredentials(t *testing.T) {
	if !VerifyOwnerCredentials(" 0909000999 ", "pw", "0909000999", " pw ") {
		t.Fatal("phải khớp sau trim")
	}
	if VerifyOwnerCredentials("0909000999", "pw", "0909000999", "") {
		t.Fatal("chưa cấu hình mật khẩu thì luôn từ chối")
	}
}
