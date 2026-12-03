package analytics

import (
	"strings"
	"testing"
	"time"
)

// Hỏi doanh thu theo trạng thái thanh toán phải tách đã thanh toán / chờ thanh toán / chờ rà soát (QA sheet TC-075).
func TestRevenueByPaymentStatus(t *testing.T) {
	now := time.Date(2026, 12, 3, 10, 0, 0, 0, time.UTC)
	day := time.Date(2026, 12, 2, 3, 0, 0, 0, time.UTC)
	orders := []Order{
		{PaymentStatus: "paid", OrderStatus: "confirmed", Total: 1_000_000, CreatedAt: day},
		{PaymentStatus: "paid", OrderStatus: "delivered", Total: 2_000_000, CreatedAt: day},
		{PaymentStatus: "pending", OrderStatus: "created", Total: 500_000, CreatedAt: day},
		{PaymentStatus: "review_required", OrderStatus: "created", Total: 700_000, CreatedAt: day},
		{PaymentStatus: "pending", OrderStatus: "cancelled", Total: 9_000_000, CreatedAt: day},
	}
	q := Parse("Thống kê doanh thu theo trạng thái thanh toán tháng này", now)
	if q.Intent != "revenue" || !q.ByPaymentStatus {
		t.Fatalf("Parse = %+v, cần intent revenue + ByPaymentStatus", q)
	}
	a := AnswerQuery(q, orders, nil, now)
	rows, _ := a.Table["rows"].([]any)
	if len(rows) != 3 {
		t.Fatalf("bảng phải có 3 dòng trạng thái, got %v", a.Table)
	}
	want := [][]any{{"Đã thanh toán", 2, "3.000.000₫"}, {"Chờ thanh toán", 1, "500.000₫"}, {"Chờ rà soát", 1, "700.000₫"}}
	for i, w := range want {
		r := rows[i].([]any)
		if r[0] != w[0] || r[1] != w[1] || r[2] != w[2] {
			t.Errorf("dòng %d = %v, want %v (đơn đã hủy không tính)", i, r, w)
		}
	}
	if !strings.Contains(a.Answer, "chờ thanh toán") {
		t.Errorf("answer phải nhắc phần chờ thanh toán: %q", a.Answer)
	}

	// Câu ghép doanh thu + bán chạy vẫn giữ phần tách trạng thái trong lời đáp.
	q2 := Parse("Thống kê doanh thu theo trạng thái thanh toán và top 5 sản phẩm bán chạy nhất", now)
	if q2.Intent != "overview" || !q2.ByPaymentStatus {
		t.Fatalf("Parse ghép = %+v", q2)
	}
	if a2 := AnswerQuery(q2, orders, nil, now); !strings.Contains(a2.Answer, "chờ thanh toán") {
		t.Errorf("overview phải nhắc phần chờ thanh toán: %q", a2.Answer)
	}
}
