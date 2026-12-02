package business

import (
	"regexp"
	"strings"
	"unicode"

	"golang.org/x/text/unicode/norm"
)

// Port is_explicit_user_confirmation (be/app/services/order_core.py): danh sách trắng cả câu để
// xác nhận khách thật sự chốt đơn. Giữ nguyên dấu tiếng Việt để "dừng" ≠ "đúng".

var confirmEmojis = []string{"👍", "👌", "✅"}

const (
	vnPrefix = `(?:(?:dạ|vâng|à\s+vâng|ừ|ừa|ờ|ok|oke|okê|okay|oki|okie|okela|okk|sure|` +
		`mình|anh|chị|em|tôi|bên\s+mình)\s+){0,2}`
	vnSuffix = `(?:\s+(?:đơn(?:\s+hàng)?|hàng|luôn|ngay|đi|nhé|nha|ạ|ơi|em|e|anh|chị|shop|bạn|` +
		`giúp|hộ|cho|mình|tôi|rồi|r|đó|này|nhanh|please|now)){0,5}`
	asciiPrefix = `(?:(?:ok|oke|okay|oki|okie|okela|okk|sure|minh|anh|chi|em|toi|ben\s+minh)\s+){0,2}`
	asciiSuffix = `(?:\s+(?:don(?:\s+hang)?|hang|luon|ngay|di|nhe|nha|oi|em|e|anh|chi|shop|` +
		`giup|ho|cho|minh|toi|roi|nay|nhanh|please|now)){0,5}`

	// Đuôi phương thức thanh toán đi kèm lời chốt ("… và tạo mã QR chuyển khoản", "… thanh toán COD khi nhận hàng").
	// Chỉ gồm từ ngữ thanh toán cố định, không chứa số lượng/địa chỉ nên không làm lời chốt mơ hồ hơn.
	vnPayment = `(?:(?:(?:tạo|gửi|xuất|lấy|cho)\s+)?(?:mã\s+)?(?:qr|vietqr)(?:\s+chuyển\s+khoản)?` +
		`|(?:thanh\s+toán|trả\s+tiền)(?:\s+(?:bằng|qua))?\s+(?:cod|tiền\s+mặt|chuyển\s+khoản|vietqr|qr)(?:\s+khi\s+nhận\s+hàng)?` +
		`|(?:thanh\s+toán|trả\s+tiền)\s+khi\s+nhận\s+hàng|cod(?:\s+khi\s+nhận\s+hàng)?)`
	vnPayTail    = `(?:\s+(?:và\s+)?` + vnPayment + `)?`
	asciiPayment = `(?:(?:(?:tao|gui|xuat|lay|cho)\s+)?(?:ma\s+)?(?:qr|vietqr)(?:\s+chuyen\s+khoan)?` +
		`|(?:thanh\s+toan|tra\s+tien)(?:\s+(?:bang|qua))?\s+(?:cod|tien\s+mat|chuyen\s+khoan|vietqr|qr)(?:\s+khi\s+nhan\s+hang)?` +
		`|(?:thanh\s+toan|tra\s+tien)\s+khi\s+nhan\s+hang|cod(?:\s+khi\s+nhan\s+hang)?)`
	asciiPayTail = `(?:\s+(?:va\s+)?` + asciiPayment + `)?`
)

var (
	vnStrongRE = regexp.MustCompile(`^(?:thôi\s+)?` + vnPrefix + `(?:` +
		`chốt(?:\s+đơn(?:\s+hàng)?)?` +
		`|xác\s+nhận(?:\s+(?:đặt\s+đơn|chốt\s+đơn|đặt\s+hàng|đơn(?:\s+hàng)?))?` +
		`|đồng\s+ý(?:\s+(?:đặt\s+đơn|chốt\s+đơn|đặt\s+hàng|mua))?` +
		`|đặt(?:\s+(?:đơn(?:\s+hàng)?|hàng|luôn|đi|ngay|giúp|hộ|cho))` +
		`|lên\s+đơn(?:\s+hàng)?` +
		`|tạo\s+đơn(?:\s+hàng)?` +
		`|làm\s+đơn(?:\s+hàng)?` +
		`|mua(?:\s+(?:luôn|ngay|đi))?` +
		`|lấy(?:\s+(?:luôn|ngay|đi))` +
		`|(?:gửi|xuất)\s+(?:mã\s+)?(?:qr|vietqr)` +
		`|tiến\s+hành|triển|confirm(?:ed)?|go\s+ahead|proceed` +
		`)` + vnSuffix + vnPayTail + vnSuffix + `$`)
	vnAffirmRE = regexp.MustCompile(`^(?:` +
		`(?:(?:dạ|vâng|ừ|ừa|ok|oke|okê|okay|oki|okie|okela|okk)\s+)?` +
		`(?:dạ|vâng|ừ|ừa|uk|uh|uhm|ok(?:\s+(?:ok|rồi|r))?|oke|okê|okay|oki|okie|okela|okk|sure|` +
		`yes|yep|yeah|đúng(?:\s+(?:rồi|r))?|chuẩn(?:\s+(?:rồi|r))?|` +
		`được(?:\s+(?:rồi|r))?|đc(?:\s+(?:rồi|r))?|duyệt(?:\s+luôn)?)` +
		`(?:\s+(?:em|e|anh|chị|shop|bạn|nhé|nha|ạ|ơi|đi|luôn|nhanh|rồi|r|đó|please)){0,3}` +
		`)$`)
	vnSecondaryRE = regexp.MustCompile(`^(?:(?:mình|anh|chị|em|tôi)\s+)?` +
		`(?:chuyển\s+khoản|quét\s+(?:mã\s+)?qr|vietqr|` + vnPayment + `|` +
		`cảm\s+ơn(?:\s+(?:em|shop|anh|chị|bạn|nhiều|ạ|nhé|nha)){0,2}|` +
		`thanks?(?:\s+you)?|tks)` +
		`(?:\s+(?:nhé|nha|ạ|em|shop)){0,2}$`)
	asciiStrongRE = regexp.MustCompile(`^` + asciiPrefix + `(?:` +
		`chot(?:\s+don(?:\s+hang)?)?` +
		`|xac\s+nhan(?:\s+(?:dat\s+don|chot\s+don|dat\s+hang|don(?:\s+hang)?))?` +
		`|dong\s+y(?:\s+(?:dat\s+don|chot\s+don|dat\s+hang|mua))?` +
		`|dat(?:\s+(?:don(?:\s+hang)?|hang|luon|di|ngay|giup|ho|cho))` +
		`|len\s+don(?:\s+hang)?` +
		`|tao\s+don(?:\s+hang)?` +
		`|lam\s+don(?:\s+hang)?` +
		`|mua(?:\s+(?:luon|ngay|di))?` +
		`|lay(?:\s+(?:luon|ngay|di))` +
		`|(?:gui|xuat)\s+(?:ma\s+)?(?:qr|vietqr)` +
		`|tien\s+hanh|trien|confirm(?:ed)?|go\s+ahead|proceed` +
		`)` + asciiSuffix + asciiPayTail + asciiSuffix + `$`)
	asciiAffirmRE = regexp.MustCompile(`^(?:` +
		`(?:(?:ok|oke|okay|oki|okie|okela|okk)\s+)?` +
		`(?:uk|uh|uhm|ok(?:\s+(?:ok|roi|r))?|oke|okay|oki|okie|okela|okk|sure|` +
		`yes|yep|yeah|dung\s+(?:roi|r)|chuan(?:\s+(?:roi|r))?|` +
		`duoc(?:\s+(?:roi|r))?|dc(?:\s+(?:roi|r))?|duyet(?:\s+luon)?)` +
		`(?:\s+(?:em|e|anh|chi|shop|nhe|nha|oi|di|luon|nhanh|roi|r|please)){0,3}` +
		`)$`)
	asciiSecondaryRE = regexp.MustCompile(`^(?:(?:minh|anh|chi|em|toi)\s+)?` +
		`(?:chuyen\s+khoan|quet\s+(?:ma\s+)?qr|vietqr|` + asciiPayment + `|` +
		`cam\s+on(?:\s+(?:em|shop|anh|chi|nhieu|nhe|nha)){0,2}|` +
		`thanks?(?:\s+you)?|tks)` +
		`(?:\s+(?:nhe|nha|em|shop)){0,2}$`)
	clauseSplitRE = regexp.MustCompile(`[,.\n!;:/\-]+`)
	apostropheRE  = regexp.MustCompile(`['’]`)
)

// pyWordChar khớp \w của Python (Unicode): chữ, số, gạch dưới.
func pyWordChar(r rune) bool {
	return r == '_' || unicode.IsLetter(r) || unicode.IsDigit(r) || unicode.In(r, unicode.Nl, unicode.No)
}

func hasDisallowedChar(s string) bool {
	for _, r := range s {
		if pyWordChar(r) || PyIsSpace(r) || strings.ContainsRune(",.\n!;:/'’-", r) {
			continue
		}
		return true
	}
	return false
}

// isRepeatLetter khớp lớp ký tự [a-zà-ỹđ] của Python.
func isRepeatLetter(r rune) bool {
	return (r >= 'a' && r <= 'z') || (r >= 'à' && r <= 'ỹ') || r == 'đ'
}

// collapseRepeats thay chuỗi ≥3 chữ cái giống nhau liền nhau bằng 1 chữ (thay backreference).
func collapseRepeats(s string) string {
	runes := []rune(s)
	var out []rune
	for i := 0; i < len(runes); {
		j := i + 1
		for j < len(runes) && runes[j] == runes[i] {
			j++
		}
		if isRepeatLetter(runes[i]) && j-i >= 3 {
			out = append(out, runes[i])
		} else {
			out = append(out, runes[i:j]...)
		}
		i = j
	}
	return string(out)
}

// IsExplicitUserConfirmation trả true khi cả tin nhắn là lời chốt đơn rõ ràng.
func IsExplicitUserConfirmation(text string) bool {
	raw := norm.NFKC.String(PyStrip(text))
	if raw == "" || strings.ContainsAny(raw, "?？") {
		return false
	}
	hasEmoji := false
	stripped := raw
	for _, e := range confirmEmojis {
		if strings.Contains(raw, e) {
			hasEmoji = true
		}
		stripped = strings.ReplaceAll(stripped, e, " ")
	}
	if hasDisallowedChar(stripped) {
		return false
	}
	normalized := collapseRepeats(strings.ToLower(stripped))
	hasDiacritics := false
	for _, r := range normalized {
		if r > 127 {
			hasDiacritics = true
			break
		}
	}
	var clauses []string
	for _, c := range clauseSplitRE.Split(normalized, -1) {
		c = strings.Join(PyFields(apostropheRE.ReplaceAllString(c, " ")), " ")
		if c != "" {
			clauses = append(clauses, c)
		}
	}
	if len(clauses) == 0 {
		return hasEmoji
	}
	if len(clauses) > 3 {
		return false
	}
	strong, affirm, secondary := asciiStrongRE, asciiAffirmRE, asciiSecondaryRE
	if hasDiacritics {
		strong, affirm, secondary = vnStrongRE, vnAffirmRE, vnSecondaryRE
	}
	var hasStrong, hasAffirm, hasSecondary bool
	for _, c := range clauses {
		switch {
		case strong.MatchString(c):
			hasStrong = true
		case affirm.MatchString(c):
			hasAffirm = true
		case secondary.MatchString(c):
			hasSecondary = true
		default:
			return false
		}
	}
	if hasSecondary && !hasStrong {
		return false
	}
	return hasStrong || hasAffirm || hasEmoji
}
