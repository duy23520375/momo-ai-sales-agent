package agent

import (
	"strings"
	"testing"
)

// Tạo phiếu ngoại lệ đổi trả thì câu trả lời phải nhắc chính sách 7 ngày (QA sheet TC-060).
func TestEnsureRefundPolicyNote(t *testing.T) {
	recs := []Record{{Name: "request_owner_approval", OK: true, Output: map[string]any{"ok": true, "code": "AP-0008", "approval": map[string]any{"approval_kind": "refund_exception"}}}}
	reply := "Dạ em đã gửi yêu cầu lên chủ shop với mã AP-0008 ạ."
	got := EnsureRefundPolicyNote(recs, reply)
	if !strings.HasPrefix(got, reply) || !strings.Contains(got, "7 ngày") {
		t.Fatalf("phải bổ sung chính sách 7 ngày, got %q", got)
	}
	withPolicy := "Dạ vì đơn đã quá mốc 7 ngày đổi mới 1-1, em đã gửi AP-0008 ạ."
	if EnsureRefundPolicyNote(recs, withPolicy) != withPolicy {
		t.Fatal("đã nhắc 7 ngày thì giữ nguyên")
	}
	other := []Record{{Name: "request_owner_approval", OK: true, Output: map[string]any{"ok": true, "approval_kind": "b2b_discount"}}}
	if EnsureRefundPolicyNote(other, reply) != reply || EnsureRefundPolicyNote(nil, reply) != reply {
		t.Fatal("không phải phiếu đổi trả thì không thêm")
	}
}
