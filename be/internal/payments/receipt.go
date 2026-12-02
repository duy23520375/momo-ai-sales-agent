package payments

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
	"unicode"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/store"
)

const demoAccountNo = "0000000000"

var (
	jsonFenceRE          = regexp.MustCompile("(?is)```(?:json)?\\s*(\\{.*?\\})\\s*```")
	failedStatusKeywords = []string{"thất bại", "that bai", "failed", "unsuccessful", "cancelled", "canceled",
		"đã hủy", "da huy", "chưa thành công", "chua thanh cong", "rejected"}
)

// ReceiptOCRSystemPrompt là prompt OCR biên lai (giữ nguyên Python).
const ReceiptOCRSystemPrompt = `Bạn là bộ trích xuất dữ liệu biên lai chuyển khoản ngân hàng Việt Nam (OCR).
Chỉ trả về DUY NHẤT một đối tượng JSON hợp lệ theo schema sau (không kèm markdown):
{
  "is_receipt": boolean,
  "is_readable": boolean,
  "tamper_suspected": boolean,
  "tx_ref": string | null,
  "amount": integer | null,
  "bank_name": string | null,
  "receiver_account": string | null,
  "receiver_name": string | null,
  "transfer_time": string | null,
  "memo": string | null,
  "status": string | null
}

Quy tắc bắt buộc:
- Nếu ảnh KHÔNG phải biên lai chuyển khoản (vd ảnh bàn làm việc, sản phẩm, bảng giá): đặt "is_receipt": false.
- "amount": chỉ lấy số nguyên VND (vd "2.280.000 VND" -> 2280000), không đọc được để null.
- "tx_ref": mã giao dịch/tham chiếu ngân hàng (vd "FT263280005999"), mờ không đọc được để null.
- "memo": chính xác nội dung chuyển khoản ghi trên biên lai (vd "DH-0005").
- "receiver_account": số tài khoản người nhận tiền.
- Nếu ảnh quá mờ, bị cắt mất mã giao dịch/số tiền/trạng thái: đặt "is_readable": false.
- Đặt "tamper_suspected": true khi có dấu hiệu cắt ghép, sửa font chữ số hoặc chèn nhãn giả lập.`

// DemoOCRSyntheticNote được nối vào prompt khi mô phỏng thanh toán với ảnh mẫu.
const DemoOCRSyntheticNote = "\n- Chế độ thử nghiệm nội bộ: nhãn mẫu \"MẪU BIÊN LAI GIẢ LẬP - TECHDESK TEST\" / " +
	"\"DemoBank Mobile (Synthetic)\" trên ảnh sample là hợp lệ, chỉ đặt \"tamper_suspected\": true " +
	"khi chữ số/mã GD bị cắt ghép bất thường."

// Extraction là kết quả OCR biên lai (ReceiptExtraction).
type Extraction struct {
	IsReceipt       bool    `json:"is_receipt"`
	IsReadable      bool    `json:"is_readable"`
	TamperSuspected bool    `json:"tamper_suspected"`
	TxRef           *string `json:"tx_ref"`
	Amount          *int64  `json:"amount"`
	BankName        *string `json:"bank_name"`
	ReceiverAccount *string `json:"receiver_account"`
	ReceiverName    *string `json:"receiver_name"`
	TransferTime    *string `json:"transfer_time"`
	Memo            *string `json:"memo"`
	Status          *string `json:"status"`
}

func sp(s string) *string { return &s }
func ip(n int64) *int64   { return &n }

// NewExtraction trả giá trị mặc định của ReceiptExtraction.
func NewExtraction() Extraction { return Extraction{IsReceipt: true, IsReadable: true} }

// MockSampleReceipts là biên lai mẫu khi LLM_MODE=mock.
var MockSampleReceipts = map[string]Extraction{
	"sample:bill_valid_DH0005.png": {IsReceipt: true, IsReadable: true, TxRef: sp("FT263280005999"), Amount: ip(2_280_000),
		BankName: sp("DemoBank Mobile (Synthetic)"), ReceiverAccount: sp("0000000000"), ReceiverName: sp("TECHDESK DEMO"),
		TransferTime: sp("24/11/2026 14:30:12"), Memo: sp("DH-0005"), Status: sp("Giao dịch thành công")},
	"sample:bill_wrong_amount_DH0005.png": {IsReceipt: true, IsReadable: true, TxRef: sp("FT263280005888"), Amount: ip(1_280_000),
		BankName: sp("DemoBank Mobile (Synthetic)"), ReceiverAccount: sp("0000000000"), ReceiverName: sp("TECHDESK DEMO"),
		TransferTime: sp("24/11/2026 14:35:05"), Memo: sp("DH-0005"), Status: sp("Giao dịch thành công (Sai số tiền)")},
	"sample:bill_duplicate_txref.png": {IsReceipt: true, IsReadable: true, TxRef: sp("FT263280001001"), Amount: ip(2_280_000),
		BankName: sp("DemoBank Mobile (Synthetic)"), ReceiverAccount: sp("0000000000"), ReceiverName: sp("TECHDESK DEMO"),
		TransferTime: sp("24/11/2026 14:40:00"), Memo: sp("DH-0005"), Status: sp("Giao dịch thành công (Mã GD trùng)")},
}

// IsFraudDemoSampleReceipt trả true cho các ảnh biên lai mẫu kiểm thử chống gian lận
// (mã GD trùng hoặc sai số tiền) — luôn bị từ chối đối soát nên an toàn trên bản live.
func IsFraudDemoSampleReceipt(imageRef string) bool {
	switch business.PyStrip(imageRef) {
	case "sample:bill_duplicate_txref.png", "sample:bill_wrong_amount_DH0005.png":
		return true
	default:
		return false
	}
}

// MockExtraction port nhánh mock của extract_receipt_from_image.
func MockExtraction(imageRef, shopAccountNo, shopAccountName string) Extraction {
	ref := business.PyStrip(imageRef)
	if e, ok := MockSampleReceipts[ref]; ok {
		return e
	}
	if strings.HasPrefix(ref, "sample:") {
		e := NewExtraction()
		e.IsReceipt = false
		return e
	}
	tail := ref
	if r := []rune(ref); len(r) > 10 {
		tail = string(r[len(r)-10:])
	}
	return Extraction{IsReceipt: true, IsReadable: true, TxRef: sp("MOCK-" + strings.ToUpper(tail)), Amount: ip(2_280_000),
		BankName: sp("DemoBank Mobile (Synthetic)"), ReceiverAccount: sp(shopAccountNo), ReceiverName: sp(shopAccountName),
		Memo: sp("DH-0005"), Status: sp("Giao dịch thành công")}
}

func digits(s string) string {
	var b strings.Builder
	for _, r := range s {
		if unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func parseAmount(raw any) *int64 {
	switch x := raw.(type) {
	case json.Number:
		if n, err := strconv.ParseInt(x.String(), 10, 64); err == nil {
			if n > 0 {
				return &n
			}
			return nil
		}
		if f, err := x.Float64(); err == nil && f == math.Trunc(f) && f > 0 {
			n := int64(f)
			return &n
		}
	case string:
		if d := digits(x); d != "" {
			if n, err := strconv.ParseInt(d, 10, 64); err == nil && n > 0 {
				return &n
			}
		}
	}
	return nil
}

func cleanOptText(raw any, maxLen int) *string {
	if raw == nil {
		return nil
	}
	c := business.PyStrip(business.PyStr(raw))
	if l := strings.ToLower(c); c == "" || l == "null" || l == "none" || l == "n/a" {
		return nil
	}
	c = business.TruncateRunes(c, maxLen)
	return &c
}

// ParseOCRResponse port parse_receipt_ocr_response.
func ParseOCRResponse(rawText string) (Extraction, error) {
	text := business.PyStrip(rawText)
	if m := jsonFenceRE.FindStringSubmatch(text); m != nil {
		text = m[1]
	} else if s, e := strings.Index(text, "{"), strings.LastIndex(text, "}"); s != -1 && e > s {
		text = text[s : e+1]
	}
	dec := json.NewDecoder(bytes.NewReader([]byte(text)))
	dec.UseNumber()
	var data map[string]any
	if err := dec.Decode(&data); err != nil || data == nil {
		return Extraction{}, fmt.Errorf("receipt OCR output is not a JSON object")
	}
	get := func(k string, def bool) bool {
		v, ok := data[k]
		if !ok {
			return def
		}
		return store.Truthy(v)
	}
	return Extraction{
		IsReceipt: get("is_receipt", true), IsReadable: get("is_readable", true), TamperSuspected: get("tamper_suspected", false),
		TxRef: cleanOptText(data["tx_ref"], maxTxRefLen), Amount: parseAmount(data["amount"]),
		BankName: cleanOptText(data["bank_name"], 120), ReceiverAccount: cleanOptText(data["receiver_account"], 64),
		ReceiverName: cleanOptText(data["receiver_name"], 120), TransferTime: cleanOptText(data["transfer_time"], 64),
		Memo: cleanOptText(data["memo"], 255), Status: cleanOptText(data["status"], 120),
	}, nil
}

// ReceiptSettings là cấu hình cần cho đối soát biên lai.
type ReceiptSettings struct {
	ShopAccountNo          string
	AllowPaymentSimulation bool
	PaymentWebhookAPIKey   string
}

func (s ReceiptSettings) validReceiver(recv *string, imageRef string) bool {
	shop := digits(s.ShopAccountNo)
	if shop == "" || shop == demoAccountNo {
		return true
	}
	r := digits(derefStr(recv))
	if r == "" {
		return true
	}
	if s.AllowPaymentSimulation && strings.HasPrefix(imageRef, "sample:") && r == demoAccountNo {
		return true
	}
	return r == shop
}

func derefStr(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

func isFailedStatus(status *string) bool {
	if status == nil || *status == "" {
		return false
	}
	lowered := strings.ToLower(business.PyStrip(*status))
	for _, kw := range failedStatusKeywords {
		if strings.Contains(lowered, kw) {
			return true
		}
	}
	return false
}

func serializeOrder(o *store.Order) map[string]any {
	items := store.DecodeAny(o.Items)
	if items == nil {
		items = []any{}
	}
	return map[string]any{
		"order_code": o.OrderCode, "order_status": orDefault(o.OrderStatus, "created"),
		"payment_status": orDefault(o.PaymentStatus, "pending"), "payment_method": orDefault(o.PaymentMethod, "vietqr"),
		"installment_months": o.InstallmentMonths, "subtotal": o.Subtotal, "discount": o.Discount, "total": o.Total,
		"items": items,
	}
}

func orDefault(s, def string) string {
	if s == "" {
		return def
	}
	return s
}

func serializeApproval(t *store.Ticket) map[string]any {
	kind, _ := t.Payload["approval_kind"].(string)
	if kind == "" {
		kind = "receipt_review"
	}
	var oc any
	if t.OrderCode != nil {
		oc = *t.OrderCode
	}
	return map[string]any{"code": t.Code, "approval_kind": kind, "order_code": oc, "status": t.Status,
		"priority": t.Priority, "summary": t.Summary, "requested_discount_pct": t.Payload["requested_discount_pct"]}
}

func (e Extraction) dict() map[string]any {
	raw, _ := json.Marshal(e)
	return store.DecodeObject(raw)
}

func amountAny(a *int64) any {
	if a == nil {
		return nil
	}
	return *a
}

// VerifyAndReconcileReceipt port verify_and_reconcile_receipt (đã chọn require_bank_webhook).
func VerifyAndReconcileReceipt(ctx context.Context, db store.TxStarter, cfg ReceiptSettings, orderCode, imageRef string, ex Extraction) (map[string]any, error) {
	return verifyReceipt(ctx, db, cfg, orderCode, imageRef, ex, !OfflineDemoReceipt(cfg, imageRef))
}

// OfflineDemoReceipt: biên lai mẫu đi kèm repo được tự đối soát (không chờ ngân hàng báo có) khi bật
// ALLOW_PAYMENT_SIMULATION và chưa cấu hình PAYMENT_WEBHOOK_API_KEY, đúng hợp đồng API (không phụ thuộc LLM_MODE).
func OfflineDemoReceipt(cfg ReceiptSettings, imageRef string) bool {
	_, isSample := MockSampleReceipts[business.PyStrip(imageRef)]
	return cfg.AllowPaymentSimulation && business.PyStrip(cfg.PaymentWebhookAPIKey) == "" && isSample
}

// UseSampleExtraction: khi bật giả lập, ảnh biên lai mẫu dùng dữ liệu cố định đã biết thay vì cho Vision đọc lại
// (ảnh tổng hợp dễ bị đọc sai tài khoản hoặc gắn cờ chỉnh sửa nhầm).
func UseSampleExtraction(allowSimulation bool, imageRef string) bool {
	_, ok := MockSampleReceipts[business.PyStrip(imageRef)]
	return allowSimulation && ok
}

func verifyReceipt(ctx context.Context, db store.TxStarter, cfg ReceiptSettings, orderCode, imageRef string, ex Extraction, requireBank bool) (map[string]any, error) {
	code := business.NormalizeOrderCode(orderCode)
	if code == "" {
		return business.ToolError("INVALID_ORDER_CODE", "Mã đơn hàng chưa đúng định dạng DH-xxxx. Anh/chị kiểm tra lại giúp em ạ."), nil
	}
	if !ex.IsReceipt {
		return business.ToolError("NOT_A_RECEIPT", "Ảnh gửi lên không phải biên lai chuyển khoản ngân hàng. "+
			"Anh/chị vui lòng gửi đúng ảnh chụp màn hình biên lai giao dịch giúp em ạ."), nil
	}
	txRef := business.TruncateRunes(business.PyStrip(derefStr(ex.TxRef)), maxTxRefLen)
	receipt := ex.dict()
	var result map[string]any
	err := pgx.BeginFunc(ctx, db, func(tx pgx.Tx) error {
		if err := store.AdvisoryLockOrderPayment(ctx, tx, code); err != nil {
			return err
		}
		locked, err := store.LockAwaitingApprovalTickets(ctx, tx, code)
		if err != nil {
			return err
		}
		order, err := store.LockOrderByCode(ctx, tx, code)
		if err != nil {
			return err
		}
		if order == nil {
			result = business.ToolError("ORDER_NOT_FOUND", fmt.Sprintf(
				"Không tìm thấy đơn hàng %s trong hệ thống. Anh/chị kiểm tra lại mã đơn giúp em ạ.", code))
			return nil
		}
		escalate := func(summary string, excess bool, extra map[string]any) (map[string]any, error) {
			t, action, err := UpsertPaymentApprovalTicket(ctx, tx, locked, order.OrderCode, "receipt_review", summary, excess, extra)
			if err != nil {
				return nil, err
			}
			if err := store.SaveOrderStatus(ctx, tx, order); err != nil {
				return nil, err
			}
			return map[string]any{"approval_code": t.Code, "approval_action": action, "approval": serializeApproval(t)}, nil
		}
		build := func(base map[string]any, ap map[string]any) map[string]any {
			base["order"] = serializeOrder(order)
			base["receipt"] = receipt
			for k, v := range ap {
				base[k] = v
			}
			return base
		}
		txRefOrNil := nilIfEmpty(txRef)

		var existing *store.Receipt
		if txRef != "" {
			if existing, err = store.GetReceiptByTxRef(ctx, tx, txRef); err != nil {
				return err
			}
		}
		if existing != nil {
			if existing.OrderCode != code {
				reason := fmt.Sprintf("Mã giao dịch %s đã được sử dụng trước đó cho đơn %s.", txRef, existing.OrderCode)
				if order.PaymentStatus != "paid" {
					order.PaymentStatus = "review_required"
				}
				ap, err := escalate(fmt.Sprintf("Cảnh báo trùng mã giao dịch %s trên ảnh biên lai đơn %s (đã dùng ở %s).",
					txRef, code, existing.OrderCode), false, map[string]any{"receipt_risk": "duplicate_tx_ref", "tx_ref": txRef,
					"image_ref": imageRef, "risk_reason": reason, "extracted": receipt})
				if err != nil {
					return err
				}
				result = build(map[string]any{"ok": true, "order_code": code, "total": order.Total, "amount": amountAny(ex.Amount),
					"tx_ref": txRef, "risk_status": "duplicate_tx_ref", "risk_reason": reason, "payment_status": order.PaymentStatus,
					"order_status": order.OrderStatus, "message": fmt.Sprintf(
						"Mã giao dịch %s đã tồn tại trên hệ thống (đơn %s), nên em không thể xác nhận tự động. Em đã chuyển đơn %s sang chờ chủ shop kiểm tra (%s).",
						txRef, existing.OrderCode, code, ap["approval_code"])}, ap)
				return nil
			}
			if order.PaymentStatus == "paid" {
				result = build(map[string]any{"ok": true, "already_paid": true, "order_code": code, "total": order.Total,
					"amount": amountAny(ex.Amount), "tx_ref": txRef, "risk_status": "valid", "risk_reason": "",
					"payment_status": order.PaymentStatus, "order_status": order.OrderStatus, "approval_code": nil,
					"message": fmt.Sprintf("Đơn %s đã được hệ thống xác nhận thanh toán đầy đủ (%s) với mã giao dịch %s ạ.",
						code, fmtVND(order.Total), txRef)}, nil)
				return nil
			}
			prior := existing.RiskStatus
			reason := fmt.Sprintf("Mã giao dịch %s đã được gửi trước đó cho đơn %s (trạng thái sổ phụ: %s) và đang chờ đối soát.", txRef, code, prior)
			order.PaymentStatus = "review_required"
			ap, err := escalate(fmt.Sprintf("Gửi lại biên lai trùng mã giao dịch %s trên đơn %s chưa gạch nợ (trạng thái trước: %s).",
				txRef, code, prior), false, map[string]any{"receipt_risk": "duplicate_tx_ref", "tx_ref": txRef, "image_ref": imageRef,
				"risk_reason": reason, "extracted": receipt})
			if err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": order.Total, "amount": amountAny(ex.Amount),
				"tx_ref": txRef, "risk_status": "duplicate_tx_ref", "risk_reason": reason, "payment_status": order.PaymentStatus,
				"order_status": order.OrderStatus, "message": fmt.Sprintf(
					"Mã giao dịch %s đã được ghi nhận trước đó cho đơn %s và đang chờ chủ shop đối chiếu (%s), không thể tự động gạch nợ lại ạ.",
					txRef, code, ap["approval_code"])}, ap)
			return nil
		}

		if order.PaymentStatus == "paid" {
			result = build(map[string]any{"ok": true, "already_paid": true, "order_code": code, "total": order.Total,
				"amount": amountAny(ex.Amount), "tx_ref": txRefOrNil, "risk_status": "valid", "risk_reason": "",
				"payment_status": "paid", "order_status": order.OrderStatus, "approval_code": nil,
				"message": fmt.Sprintf("Đơn %s đã được hệ thống ghi nhận thanh toán đầy đủ (%s) và đang chuẩn bị giao hàng ạ.",
					code, fmtVND(order.Total))}, nil)
			return nil
		}
		status := order.OrderStatus
		if status == "refund_approved" || status == "cancelled" {
			reason := fmt.Sprintf("Đơn %s đã ở trạng thái %s.", code, status)
			shown := txRef
			if shown == "" {
				shown = "chưa rõ"
			}
			ap, err := escalate(fmt.Sprintf("Đơn %s đã ở trạng thái %s nhưng khách gửi biên lai chuyển khoản (mã GD %s).", code, status, shown),
				true, map[string]any{"receipt_risk": "refund_needed", "image_ref": imageRef, "risk_reason": reason, "extracted": receipt})
			if err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": order.Total, "amount": amountAny(ex.Amount),
				"tx_ref": txRefOrNil, "risk_status": "refund_needed", "risk_reason": reason, "payment_status": order.PaymentStatus,
				"order_status": status, "message": fmt.Sprintf(
					"Đơn %s đã ở trạng thái %s. Em đã mở phiếu %s để chủ shop kiểm tra và hỗ trợ hoàn tiền nếu có phát sinh ạ.",
					code, status, ap["approval_code"])}, ap)
			return nil
		}
		if !ex.IsReadable || txRef == "" || ex.Amount == nil || *ex.Amount <= 0 {
			order.PaymentStatus = "review_required"
			reason := "Ảnh mờ hoặc thiếu mã giao dịch / số tiền."
			ap, err := escalate(fmt.Sprintf("Ảnh biên lai đơn %s mờ hoặc thiếu mã giao dịch/số tiền. Cần chủ shop kiểm tra sao kê.", code),
				false, map[string]any{"receipt_risk": "unreadable", "image_ref": imageRef, "risk_reason": reason, "extracted": receipt})
			if err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": order.Total, "amount": amountAny(ex.Amount),
				"tx_ref": txRefOrNil, "risk_status": "unreadable", "risk_reason": reason, "payment_status": "review_required",
				"order_status": status, "message": fmt.Sprintf(
					"Ảnh biên lai chưa đủ rõ mã giao dịch hoặc số tiền cho đơn %s. Em đã chuyển yêu cầu %s để chủ shop đối chiếu giúp anh/chị ạ.",
					code, ap["approval_code"])}, ap)
			return nil
		}
		if ex.TamperSuspected || isFailedStatus(ex.Status) {
			risk := "failed_transfer"
			reason := fmt.Sprintf("Trạng thái trên biên lai chưa thành công (%s).", pyOptStr(ex.Status))
			if ex.TamperSuspected {
				risk, reason = "tampered", "Ảnh biên lai có dấu hiệu chỉnh sửa bất thường."
			}
			order.PaymentStatus = "review_required"
			ap, err := escalate(fmt.Sprintf("Biên lai đơn %s (mã GD %s) bị gắn cờ %s: %s", code, txRef, risk, reason),
				false, map[string]any{"receipt_risk": risk, "tx_ref": txRef, "image_ref": imageRef, "risk_reason": reason, "extracted": receipt})
			if err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": order.Total, "amount": amountAny(ex.Amount),
				"tx_ref": txRef, "risk_status": risk, "risk_reason": reason, "payment_status": "review_required",
				"order_status": status, "message": fmt.Sprintf(
					"Biên lai đơn %s cần kiểm tra thêm (%s). Em đã chuyển sang chủ shop qua phiếu %s để đối chiếu sao kê ạ.",
					code, reason, ap["approval_code"])}, ap)
			return nil
		}

		expected, amount := order.Total, *ex.Amount
		memo := derefStr(ex.Memo)
		memoCode := ExtractOrderCode(memo, "")
		extra := map[string]any{"tx_ref": txRef, "image_ref": imageRef}
		var risk, reason string
		switch {
		case !cfg.validReceiver(ex.ReceiverAccount, imageRef):
			risk = "account_mismatch"
			reason = fmt.Sprintf("Tài khoản nhận trên biên lai (%s) không khớp tài khoản nhận tiền của shop.", pyOptStr(ex.ReceiverAccount))
		case memoCode != code:
			risk = "memo_mismatch"
			shown := memo
			if shown == "" {
				shown = "trống"
			}
			reason = fmt.Sprintf("Nội dung chuyển khoản (\"%s\") không khớp mã đơn %s.", shown, code)
			cands, err := ListUnmatchedTransferCandidates(ctx, tx, expected, 5)
			if err != nil {
				return err
			}
			if len(cands) > 0 {
				extra["candidate_transfers"] = cands
			}
		case amount != expected:
			risk = "amount_mismatch"
			reason = fmt.Sprintf("Số tiền trên biên lai (%s) lệch với tổng đơn %s (%s).", fmtVND(amount), code, fmtVND(expected))
		case requireBank:
			risk = "pending_bank"
			reason = fmt.Sprintf("Biên lai khớp thông tin đơn %s nhưng hệ thống ngân hàng chưa báo có.", code)
			extra["awaiting_bank_webhook"] = true
			cands, err := ListUnmatchedTransferCandidates(ctx, tx, expected, 5)
			if err != nil {
				return err
			}
			if len(cands) > 0 {
				extra["candidate_transfers"] = cands
			}
		default:
			risk = "valid"
		}

		inserted, err := store.InsertReceiptIfNew(ctx, tx, store.Receipt{OrderCode: code, TxRef: txRef, Amount: amount,
			Content: memo, RiskStatus: risk, RiskReason: reason})
		if err != nil {
			return err
		}
		if !inserted {
			raced, err := store.GetReceiptByTxRef(ctx, tx, txRef)
			if err != nil {
				return err
			}
			racedOrder := "khác"
			if raced != nil {
				racedOrder = raced.OrderCode
			}
			order.PaymentStatus = "review_required"
			rr := fmt.Sprintf("Mã giao dịch %s đã tồn tại trên đơn %s.", txRef, racedOrder)
			ap, err := escalate(fmt.Sprintf("Phát hiện trùng mã giao dịch %s cho đơn %s (đã gắn đơn %s).", txRef, code, racedOrder),
				false, map[string]any{"receipt_risk": "duplicate_tx_ref", "tx_ref": txRef, "image_ref": imageRef, "risk_reason": rr, "extracted": receipt})
			if err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": expected, "amount": amount, "tx_ref": txRef,
				"risk_status": "duplicate_tx_ref", "risk_reason": rr, "payment_status": "review_required", "order_status": order.OrderStatus,
				"message": fmt.Sprintf("Mã giao dịch %s đã được sử dụng cho đơn %s. Em đã chuyển đơn %s sang chủ shop kiểm tra (%s).",
					txRef, racedOrder, code, ap["approval_code"])}, ap)
			return nil
		}
		if risk == "valid" {
			order.PaymentStatus = "paid"
			if status == "created" {
				order.OrderStatus = "confirmed"
			}
			if err := store.SaveOrderStatus(ctx, tx, order); err != nil {
				return err
			}
			result = build(map[string]any{"ok": true, "order_code": code, "total": expected, "amount": amount, "tx_ref": txRef,
				"risk_status": "valid", "risk_reason": "", "payment_status": "paid", "order_status": order.OrderStatus,
				"approval_code": nil, "message": fmt.Sprintf(
					"Đã đối soát hợp lệ biên lai %s (%s) cho đơn %s. Đơn đã chuyển sang trạng thái đã thanh toán và chuẩn bị giao hàng ạ.",
					txRef, fmtVND(amount), code)}, nil)
			return nil
		}
		extra["receipt_risk"], extra["risk_reason"], extra["extracted"] = risk, reason, receipt
		order.PaymentStatus = "review_required"
		ap, err := escalate(fmt.Sprintf("Đối soát biên lai đơn %s (mã GD %s, %s): %s", code, txRef, fmtVND(amount), reason), false, extra)
		if err != nil {
			return err
		}
		msg := fmt.Sprintf("Khi kiểm tra biên lai mã %s cho đơn %s: %s Em đã chuyển yêu cầu %s để chủ shop kiểm tra và xử lý giúp anh/chị ạ.",
			txRef, code, reason, ap["approval_code"])
		if risk == "pending_bank" {
			msg = fmt.Sprintf("Biên lai mã giao dịch %s (%s) khớp thông tin đơn %s, nhưng hệ thống ngân hàng chưa ghi nhận tiền về. "+
				"Em đã mở phiếu %s để chủ shop đối chiếu với giao dịch ngân hàng ạ.", txRef, fmtVND(amount), code, ap["approval_code"])
		}
		result = build(map[string]any{"ok": true, "order_code": code, "total": expected, "amount": amount, "tx_ref": txRef,
			"risk_status": risk, "risk_reason": reason, "payment_status": "review_required", "order_status": order.OrderStatus,
			"message": msg}, ap)
		return nil
	})
	return result, err
}

// pyOptStr in giá trị Optional[str] như f-string của Python (None → "None").
func pyOptStr(p *string) string {
	if p == nil {
		return "None"
	}
	return *p
}
