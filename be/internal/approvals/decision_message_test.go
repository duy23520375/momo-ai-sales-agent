package approvals

import (
	"strings"
	"testing"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/store"
)

func draftTicket(status string) *store.Ticket {
	return &store.Ticket{Code: "AP-0005", Kind: "approval", Status: status, Payload: map[string]any{
		"approval_kind": "b2b_discount", "requested_discount_pct": int64(15), "approved_discount_pct": int64(15),
		"draft_items": map[string]any{"KB-001": int64(15)}}}
}

func draftQuoteFor(approved *int64) map[string]any {
	p := map[string]business.ProductLike{"KB-001": {SKU: "KB-001", Name: "KeyFlow K2 Pro", Price: 1890000, Stock: 17,
		WholesaleMinQty: 10, WholesaleDiscountPct: 5}}
	return business.ComputeQuote(p, []business.QuoteItem{{SKU: "KB-001", Qty: int64(15)}}, nil, approved).AsMap()
}

// Báo giá nháp hợp lệ (không cảnh báo) phải được gửi kèm khi chủ shop duyệt/từ chối (QA sheet TC-056/TC-057).
func TestDraftDecisionMessageIncludesQuote(t *testing.T) {
	pct := int64(15)
	text, arts := ComposeDecisionMessage(draftTicket("approved"), nil, true, draftQuoteFor(&pct), nil)
	if strings.Contains(text, "tồn kho") || len(arts) < 2 || arts[1]["type"] != "quote" {
		t.Fatalf("duyệt giỏ nháp: text=%q arts=%v, phải kèm báo giá mới và không nói tồn kho thay đổi", text, arts)
	}
	text, arts = ComposeDecisionMessage(draftTicket("rejected"), nil, true, draftQuoteFor(nil), nil)
	if len(arts) < 2 || arts[1]["type"] != "quote" || !strings.Contains(text, "ưu đãi sỉ tự động") {
		t.Fatalf("từ chối giỏ nháp: text=%q arts=%v, phải kèm báo giá giá sỉ tự động", text, arts)
	}
}

func TestTruthyEmptyStringSlice(t *testing.T) {
	if store.Truthy([]string{}) || !store.Truthy([]string{"OUT_OF_STOCK:KB-001"}) {
		t.Fatal("Truthy phải coi []string rỗng là false, có phần tử là true")
	}
	if store.Truthy(0) || !store.Truthy(3) {
		t.Fatal("Truthy phải coi int 0 là false")
	}
}
