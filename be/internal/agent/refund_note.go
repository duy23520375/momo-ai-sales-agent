package agent

import "strings"

// RefundPolicyNote tóm tắt chính sách đổi trả theo FAQ của shop (be/data/faqs.json).
const RefundPolicyNote = "Theo chính sách, shop đổi mới 1-1 trong 7 ngày đầu nếu lỗi phần cứng; quá mốc 7 ngày thì cần chủ shop xét duyệt ngoại lệ ạ."

// EnsureRefundPolicyNote bổ sung câu nhắc chính sách khi lượt vừa tạo phiếu ngoại lệ đổi trả (refund_exception)
// mà câu trả lời chưa nhắc mốc 7 ngày (prompt đã yêu cầu nhưng LLM không phải lần nào cũng tuân thủ).
func EnsureRefundPolicyNote(records []Record, reply string) string {
	if strings.TrimSpace(reply) == "" || strings.Contains(reply, "7 ngày") {
		return reply
	}
	for _, r := range records {
		if r.Name != "request_owner_approval" || !r.OK {
			continue
		}
		kind, _ := r.Output["approval_kind"].(string)
		if a, ok := r.Output["approval"].(map[string]any); ok && kind == "" {
			kind, _ = a["approval_kind"].(string)
		}
		if kind == "refund_exception" {
			return strings.TrimRight(reply, " \n") + "\n\n" + RefundPolicyNote
		}
	}
	return reply
}
