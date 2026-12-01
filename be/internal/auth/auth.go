// Package auth port be/app/services/auth_core.py và owner_auth.py: băm scrypt, token khách
// hàng `v2` và token Chủ shop `v2_owner` ký HMAC-SHA256. Định dạng giữ nguyên để token và
// password_hash do Python tạo vẫn dùng được với Go (và ngược lại) khi cùng AUTH_SECRET.
package auth

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"fmt"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/scrypt"
)

const (
	PasswordMinLength     = 8
	PasswordMaxLength     = 128
	TokenTTL              = 30 * 24 * time.Hour
	OwnerTokenTTL         = 7 * 24 * time.Hour
	tokenVersion          = "v2"
	ownerTokenVersion     = "v2_owner"
	passwordTagLength     = 16
	scryptN, scryptR      = 1 << 14, 8
	scryptP, scryptKeyLen = 1, 32
)

var b64 = base64.URLEncoding.WithPadding(base64.NoPadding)

// Signer giữ khóa ký HMAC. Không cấu hình AUTH_SECRET thì dùng khóa ngẫu nhiên theo tiến
// trình như Python (token mất hiệu lực khi khởi động lại).
type Signer struct {
	secret []byte
}

var (
	ephemeralOnce sync.Once
	ephemeralKey  []byte
)

// NewSigner tạo Signer từ AUTH_SECRET (đã trim); rỗng → khóa ngẫu nhiên dùng chung tiến trình.
func NewSigner(authSecret string) *Signer {
	clean := strings.TrimSpace(authSecret)
	if clean != "" {
		return &Signer{secret: []byte(clean)}
	}
	ephemeralOnce.Do(func() {
		ephemeralKey = make([]byte, 32)
		_, _ = rand.Read(ephemeralKey)
	})
	return &Signer{secret: ephemeralKey}
}

func (s *Signer) sign(payload string) string {
	mac := hmac.New(sha256.New, s.secret)
	mac.Write([]byte(payload))
	return b64.EncodeToString(mac.Sum(nil))
}

// PasswordTag là dấu vân tay ngắn của password_hash, không làm lộ chính hash.
func (s *Signer) PasswordTag(passwordHash string) string {
	return s.sign("pwd:" + passwordHash)[:passwordTagLength]
}

// ValidatePassword trả thông báo lỗi tiếng Việt hoặc "" nếu hợp lệ (đếm theo ký tự).
func ValidatePassword(password string) string {
	n := utf8.RuneCountInString(password)
	if n < PasswordMinLength {
		return fmt.Sprintf("Mật khẩu cần tối thiểu %d ký tự.", PasswordMinLength)
	}
	if n > PasswordMaxLength {
		return fmt.Sprintf("Mật khẩu tối đa %d ký tự.", PasswordMaxLength)
	}
	return ""
}

// HashPassword băm scrypt theo định dạng `scrypt$N$r$p$salt$digest` (base64url không padding).
func HashPassword(password string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	digest, err := scrypt.Key([]byte(password), salt, scryptN, scryptR, scryptP, scryptKeyLen)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("scrypt$%d$%d$%d$%s$%s", scryptN, scryptR, scryptP,
		b64.EncodeToString(salt), b64.EncodeToString(digest)), nil
}

func b64decode(text string) ([]byte, error) {
	// Python: urlsafe_b64decode(text + "=" * pad) chấp nhận cả chuỗi có padding.
	return base64.URLEncoding.DecodeString(text + strings.Repeat("=", (4-len(text)%4)%4))
}

// VerifyPassword kiểm mật khẩu với hash đã lưu; sai định dạng → false.
func VerifyPassword(password, stored string) bool {
	if stored == "" {
		return false
	}
	parts := strings.Split(stored, "$")
	if len(parts) != 6 || parts[0] != "scrypt" {
		return false
	}
	n, err1 := strconv.Atoi(parts[1])
	r, err2 := strconv.Atoi(parts[2])
	p, err3 := strconv.Atoi(parts[3])
	if err1 != nil || err2 != nil || err3 != nil || n <= 1 || n&(n-1) != 0 || r <= 0 || p <= 0 {
		return false
	}
	salt, err := b64decode(parts[4])
	if err != nil {
		return false
	}
	expected, err := b64decode(parts[5])
	if err != nil || len(expected) == 0 {
		return false
	}
	actual, err := scrypt.Key([]byte(password), salt, n, r, p, len(expected))
	if err != nil {
		return false
	}
	return subtle.ConstantTimeCompare(actual, expected) == 1
}

func isASCII(s string) bool {
	for i := 0; i < len(s); i++ {
		if s[i] >= 0x80 {
			return false
		}
	}
	return true
}

// IssueToken cấp token khách hàng `v2.<id>.<exp>.<pwd_tag>.<sig>`.
func (s *Signer) IssueToken(customerID int64, passwordHash string, now time.Time) string {
	expires := now.Add(TokenTTL).Unix()
	payload := fmt.Sprintf("%s.%d.%d.%s", tokenVersion, customerID, expires, s.PasswordTag(passwordHash))
	return payload + "." + s.sign(payload)
}

// ReadToken trả (customer_id, password_tag, true) nếu chữ ký đúng và còn hạn. Người gọi phải
// đối chiếu tag với password_hash hiện tại bằng TokenMatches.
func (s *Signer) ReadToken(token string, now time.Time) (int64, string, bool) {
	cleaned := strings.TrimSpace(token)
	if cleaned == "" || !isASCII(cleaned) {
		return 0, "", false
	}
	parts := strings.Split(cleaned, ".")
	if len(parts) != 5 || parts[0] != tokenVersion {
		return 0, "", false
	}
	payload := strings.Join(parts[:4], ".")
	if !hmac.Equal([]byte(parts[4]), []byte(s.sign(payload))) {
		return 0, "", false
	}
	id, err1 := strconv.ParseInt(parts[1], 10, 64)
	exp, err2 := strconv.ParseInt(parts[2], 10, 64)
	if err1 != nil || err2 != nil || id <= 0 || float64(exp) < float64(now.UnixNano())/1e9 {
		return 0, "", false
	}
	return id, parts[3], true
}

// TokenMatches: token chỉ còn hiệu lực khi tài khoản còn mật khẩu và chưa đổi từ lúc cấp.
func (s *Signer) TokenMatches(tag, passwordHash string) bool {
	if passwordHash == "" || tag == "" || !isASCII(tag) {
		return false
	}
	return hmac.Equal([]byte(tag), []byte(s.PasswordTag(passwordHash)))
}

// BearerToken tách token từ header `Authorization: Bearer <token>`; "" nếu sai định dạng.
func BearerToken(authorization string) string {
	scheme, token, _ := strings.Cut(strings.TrimSpace(authorization), " ")
	if !strings.EqualFold(scheme, "bearer") || strings.TrimSpace(token) == "" {
		return ""
	}
	return token
}

// OwnerPasswordTag là tag của OWNER_PASSWORD hiện tại (đổi mật khẩu → token cũ hết hiệu lực).
func (s *Signer) OwnerPasswordTag(ownerPassword string) string {
	return s.PasswordTag("owner:" + strings.TrimSpace(ownerPassword))
}

// IssueOwnerToken cấp token Chủ shop `v2_owner.<mode>.<exp>.<tag>.<sig>`.
func (s *Signer) IssueOwnerToken(mode, ownerPassword string, now time.Time) string {
	if mode != "demo" {
		mode = "password"
	}
	expires := now.Add(OwnerTokenTTL).Unix()
	payload := fmt.Sprintf("%s.%s.%d.%s", ownerTokenVersion, mode, expires, s.OwnerPasswordTag(ownerPassword))
	return payload + "." + s.sign(payload)
}

// ReadOwnerToken trả (mode, tag, true) nếu chữ ký và hạn hợp lệ.
func (s *Signer) ReadOwnerToken(token string, now time.Time) (string, string, bool) {
	cleaned := strings.TrimSpace(token)
	if cleaned == "" || !isASCII(cleaned) {
		return "", "", false
	}
	parts := strings.Split(cleaned, ".")
	if len(parts) != 5 || parts[0] != ownerTokenVersion {
		return "", "", false
	}
	mode := parts[1]
	if mode != "password" && mode != "demo" {
		return "", "", false
	}
	if !hmac.Equal([]byte(parts[4]), []byte(s.sign(strings.Join(parts[:4], ".")))) {
		return "", "", false
	}
	exp, err := strconv.ParseInt(parts[2], 10, 64)
	if err != nil || float64(exp) < float64(now.UnixNano())/1e9 {
		return "", "", false
	}
	return mode, parts[3], true
}

// ConstantTimeSecretEqual so khớp hằng thời gian trên SHA-256 digest để không lộ độ dài secret qua timing.
func ConstantTimeSecretEqual(a, b string) bool {
	ha := sha256.Sum256([]byte(a))
	hb := sha256.Sum256([]byte(b))
	return subtle.ConstantTimeCompare(ha[:], hb[:]) == 1
}

// VerifyOwnerCredentials so khớp hằng thời gian tên đăng nhập và mật khẩu Chủ shop.
func VerifyOwnerCredentials(username, password, expectedUser, expectedPassword string) bool {
	u := strings.TrimSpace(username)
	eu := strings.TrimSpace(expectedUser)
	ep := strings.TrimSpace(expectedPassword)
	if u == "" || eu == "" || password == "" || ep == "" {
		return false
	}
	userOK := ConstantTimeSecretEqual(u, eu)
	pwdOK := ConstantTimeSecretEqual(password, ep)
	return userOK && pwdOK
}
