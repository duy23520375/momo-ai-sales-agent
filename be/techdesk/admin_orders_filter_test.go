package techdesk

import (
	"strings"
	"testing"
)

// Lọc theo trạng thái thanh toán phải đếm giống ô tổng quan: bỏ đơn đã hủy/hoàn (QA sheet TC-071).
func TestAdminOrderPaymentFilterMatchesOverview(t *testing.T) {
	where, args, ok := adminOrderPaymentFilter("Pending", nil)
	if !ok || len(args) != 1 || args[0] != "pending" {
		t.Fatalf("pending filter args=%v ok=%v", args, ok)
	}
	joined := strings.Join(where, " AND ")
	if !strings.Contains(joined, "o.payment_status = $1") || !strings.Contains(joined, "'cancelled','refund_approved'") {
		t.Fatalf("pending filter phải loại đơn đã hủy/hoàn như overview, got %q", joined)
	}
	if _, _, ok := adminOrderPaymentFilter("unknown", nil); ok {
		t.Fatal("trạng thái lạ phải bị từ chối")
	}
	if where, args, ok := adminOrderPaymentFilter("  ", nil); !ok || len(where) != 0 || len(args) != 0 {
		t.Fatal("không lọc khi để trống")
	}
}
