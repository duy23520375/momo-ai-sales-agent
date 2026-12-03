package agent

import (
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"
)

// EmpathyOpening là câu đồng cảm mặc định khi khách báo sản phẩm đã mua gặp sự cố mà câu trả lời chưa mở đầu bằng nó.
const EmpathyOpening = "Dạ em rất tiếc về sự bất tiện anh/chị đang gặp phải ạ. "

var (
	// Khách báo sự cố với sản phẩm đã mua/đơn đã giao (đầu vào đã FoldText).
	complaintRE = regexp.MustCompile(`\b(bi loi|loi phan cung|bi hong|hu hong|liet|khong nhan|mat ket noi|chap chon|` +
		`khong hoat dong|khong len|bi ket|ket phim|giao thieu|bi thieu|thieu mat|bi vo|bi nut|buc minh|that vong)\b`)
	// Câu hỏi tư vấn trước khi mua ("dùng lâu có hay hỏng không") không phải phàn nàn.
	presaleRE = regexp.MustCompile(`\b(co hay|hay bi|co de|co bi .{0,40}khong|dung lau|truoc khi mua|bao hanh may|bao hanh bao lau)\b`)
	// Lời đồng cảm đã có trong câu mở đầu.
	empathyRE   = regexp.MustCompile(`\b(xin loi|rat tiec|that tiec|thong cam|chia se voi|hieu cam giac|bat tien|lam phien)\b`)
	leadingDaRE = regexp.MustCompile(`^(?i)dạ[,\s]+`)
)

// EnsureEmpathyOpening thêm lời đồng cảm vào đầu câu trả lời khi khách đang báo lỗi/hỏng/thiếu hàng
// mà câu đầu tiên của trợ lý chưa có (prompt đã yêu cầu nhưng LLM không phải lần nào cũng tuân thủ).
func EnsureEmpathyOpening(userText, reply string) string {
	user := FoldText(userText)
	if strings.TrimSpace(reply) == "" || !complaintRE.MatchString(user) || presaleRE.MatchString(user) {
		return reply
	}
	first := reply
	if i := strings.IndexAny(reply, ".!?\n"); i >= 0 {
		first = reply[:i]
	}
	if empathyRE.MatchString(FoldText(first)) {
		return reply
	}
	rest := leadingDaRE.ReplaceAllString(strings.TrimSpace(reply), "")
	if r, size := utf8.DecodeRuneInString(rest); size > 0 {
		rest = string(unicode.ToUpper(r)) + rest[size:]
	}
	return EmpathyOpening + rest
}
