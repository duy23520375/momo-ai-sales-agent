package techdesk

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"encore.dev"

	"techdesk.local/be-go/api"
	"techdesk.local/be-go/internal/auth"
	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/payments"
	"techdesk.local/be-go/internal/store"
)

// paymentWebhookResponse giữ đúng thứ tự/giá trị mặc định của PaymentWebhookResponse.
type paymentWebhookResponse struct {
	OK            bool   `json:"ok"`
	Ignored       bool   `json:"ignored"`
	Duplicate     bool   `json:"duplicate"`
	TxRef         string `json:"tx_ref"`
	OrderCode     any    `json:"order_code"`
	OrderUpdated  bool   `json:"order_updated"`
	PaymentStatus any    `json:"payment_status"`
	OrderStatus   any    `json:"order_status"`
	RiskStatus    string `json:"risk_status"`
	ApprovalCode  any    `json:"approval_code"`
	Message       string `json:"message"`
}

func webhookResponse(r map[string]any) paymentWebhookResponse {
	str := func(k string) string { s, _ := r[k].(string); return s }
	b := func(k string) bool { v, _ := r[k].(bool); return v }
	return paymentWebhookResponse{OK: b("ok"), Ignored: b("ignored"), Duplicate: b("duplicate"), TxRef: str("tx_ref"),
		OrderCode: r["order_code"], OrderUpdated: b("order_updated"), PaymentStatus: r["payment_status"],
		OrderStatus: r["order_status"], RiskStatus: str("risk_status"), ApprovalCode: r["approval_code"], Message: str("message")}
}

func extractWebhookSecret(authorization string) string {
	raw := business.PyStrip(authorization)
	for _, prefix := range []string{"Apikey ", "apikey ", "APIKEY ", "Bearer ", "bearer "} {
		if strings.HasPrefix(raw, prefix) {
			return business.PyStrip(raw[len(prefix):])
		}
	}
	return ""
}

func digitsOnly(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func (s *Service) isShopAccount(accountNumber, subAccount string) bool {
	shop := digitsOnly(s.cfg.ShopAccountNo)
	if shop == "" || shop == "0000000000" {
		return true
	}
	cands := map[string]bool{}
	for _, c := range []string{digitsOnly(accountNumber), digitsOnly(subAccount)} {
		if c != "" {
			cands[c] = true
		}
	}
	return len(cands) == 0 || cands[shop]
}

var sepayFields = []api.Field{
	{Name: "id", Kind: api.KindIntOrStr, Nullable: true, NoBool: true, BoolLabel: "id cannot be boolean"},
	{Name: "gateway", Kind: api.KindStr, Nullable: true},
	{Name: "transactionDate", Kind: api.KindStr, Nullable: true},
	{Name: "accountNumber", Kind: api.KindStr, Nullable: true},
	{Name: "code", Kind: api.KindStr, Nullable: true},
	{Name: "content", Kind: api.KindStr},
	{Name: "transferType", Kind: api.KindStr},
	{Name: "transferAmount", Kind: api.KindInt, Required: true, NoBool: true, BoolLabel: "transferAmount must be an integer"},
	{Name: "accumulated", Kind: api.KindInt, Nullable: true},
	{Name: "subAccount", Kind: api.KindStr, Nullable: true},
	{Name: "referenceCode", Kind: api.KindStr, Nullable: true},
	{Name: "description", Kind: api.KindStr, Nullable: true},
}

// SepayWebhook port POST /api/webhooks/sepay.
//
//encore:api public raw method=POST path=/api/webhooks/sepay
func (s *Service) SepayWebhook(w http.ResponseWriter, req *http.Request) {
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, sepayFields)
	if !ok {
		return
	}
	expected := business.PyStrip(s.cfg.PaymentWebhookAPIKey)
	if expected == "" {
		api.WriteDetailError(w, http.StatusServiceUnavailable, "Máy chủ chưa cấu hình PAYMENT_WEBHOOK_API_KEY cho cổng Webhook.", nil)
		return
	}
	provided := extractWebhookSecret(req.Header.Get("Authorization"))
	if provided == "" || !auth.ConstantTimeSecretEqual(provided, expected) {
		api.WriteDetailError(w, http.StatusUnauthorized, "Webhook API key không hợp lệ.", nil)
		return
	}
	idStr := ""
	if v, ok := body["id"]; ok && v != nil {
		idStr = business.PyStr(v)
	}
	ref := body.StrOr("referenceCode", "")
	fallbackRef := idStr
	if fallbackRef == "" {
		fallbackRef = ref
	}
	ignored := func(msg string) {
		api.WriteJSON(w, http.StatusOK, paymentWebhookResponse{OK: true, Ignored: true, TxRef: fallbackRef,
			RiskStatus: "ignored", Message: msg})
	}
	if strings.ToLower(business.PyStrip(body.StrOr("transferType", "in"))) != "in" {
		ignored("Bỏ qua biến động tiền ra (transferType != 'in').")
		return
	}
	amount := *body.Int("transferAmount")
	if amount <= 0 {
		ignored("Bỏ qua giao dịch có số tiền không dương.")
		return
	}
	if !s.isShopAccount(body.StrOr("accountNumber", ""), body.StrOr("subAccount", "")) {
		ignored("Bỏ qua giao dịch vào tài khoản ngân hàng khác tài khoản nhận tiền của shop.")
		return
	}
	var txRef string
	switch {
	case business.PyStrip(idStr) != "":
		txRef = "SEPAY-" + business.PyStrip(idStr)
	case business.PyStrip(ref) != "":
		txRef = "SEPAY-REF-" + business.PyStrip(ref)
	default:
		api.WriteDetailError(w, http.StatusUnprocessableEntity, "Thiếu định danh giao dịch (id/referenceCode).", nil)
		return
	}
	var parts []string
	for _, p := range []string{body.StrOr("content", ""), body.StrOr("description", "")} {
		if business.PyStrip(p) != "" {
			parts = append(parts, business.PyStrip(p))
		}
	}
	if business.PyStrip(idStr) != "" && ref != "" {
		if rc := business.PyStrip(ref); rc != "" && !strings.Contains(strings.Join(parts, " "), rc) {
			parts = append(parts, "[REF:"+rc+"]")
		}
	}
	result, err := payments.ReconcileIncomingTransfer(req.Context(), s.store.Pool(), txRef, amount,
		strings.Join(parts, " "), body.StrOr("code", ""))
	if err != nil {
		s.internalError(w, "sepay webhook", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, webhookResponse(result))
}

// sessionOwnsOrderArtifact: phiên chat đã nhận artifact order/qr của đơn này.
func sessionOwnsOrderArtifact(ctx context.Context, db store.Querier, sessionID, orderCode string, caseInsensitive bool) (bool, error) {
	sid := business.PyStrip(sessionID)
	if sid == "" || len([]rune(sid)) > 128 {
		return false, nil
	}
	cmp := "a->>'order_code' = $2"
	if caseInsensitive {
		cmp = "upper(a->>'order_code') = upper($2)"
	}
	var found bool
	err := db.QueryRow(ctx, `SELECT EXISTS (
		SELECT 1 FROM chat_messages m,
		LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(m.trace->'artifacts') = 'array'
			THEN m.trace->'artifacts' ELSE '[]'::jsonb END) a
		WHERE m.session_id = $1 AND m.role = 'assistant' AND jsonb_typeof(a) = 'object'
		AND a->>'type' IN ('order', 'qr', 'vietqr') AND `+cmp+`)`, sid, orderCode).Scan(&found)
	return found, err
}

// OrderPaymentStatus port GET /api/orders/{order_code}/payment-status.
//
//encore:api public raw method=GET path=/api/orders/:order_code/payment-status
func (s *Service) OrderPaymentStatus(w http.ResponseWriter, req *http.Request) {
	s.orderPaymentStatus(w, req, encore.CurrentRequest().PathParams.Get("order_code"))
}

func (s *Service) orderPaymentStatus(w http.ResponseWriter, req *http.Request, orderCode string) {
	var errs api.Errs
	sid, present := api.QueryString(req, &errs, "session_id", 128)
	if !present {
		errs.Add(api.Missing("query", "session_id"))
	} else {
		api.CheckLen(&errs, sid, 1, 0, "query", "session_id")
	}
	if errs.Write(w) {
		return
	}
	code := business.NormalizeOrderCode(orderCode)
	if code == "" {
		api.WriteDetailError(w, http.StatusNotFound, "Không tìm thấy đơn hàng.", nil)
		return
	}
	ctx := req.Context()
	owns, err := sessionOwnsOrderArtifact(ctx, s.store.Pool(), sid, code, false)
	if err != nil {
		s.internalError(w, "payment status", err)
		return
	}
	if !owns {
		api.WriteDetailError(w, http.StatusNotFound, "Không tìm thấy đơn hàng trong phiên này.", nil)
		return
	}
	o, err := store.GetOrderByCode(ctx, s.store.Pool(), code)
	if err != nil {
		s.internalError(w, "payment status", err)
		return
	}
	if o == nil {
		api.WriteDetailError(w, http.StatusNotFound, "Không tìm thấy đơn hàng.", nil)
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{
		"order_code": o.OrderCode, "order_status": o.OrderStatus, "payment_status": o.PaymentStatus,
		"payment_method": o.PaymentMethod, "total": o.Total, "discount": o.Discount,
		"allow_simulation": s.cfg.AllowPaymentSimulation,
	})
}

var simulateFields = []api.Field{
	{Name: "session_id", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 128},
	{Name: "amount", Kind: api.KindInt, Nullable: true, Gt: api.I64(0), NoBool: true, BoolLabel: "amount must be an integer"},
	{Name: "content", Kind: api.KindStr, Nullable: true, MaxLen: 500},
}

// SimulatePayment port POST /api/orders/{order_code}/simulate-payment.
//
//encore:api public raw method=POST path=/api/orders/:order_code/simulate-payment
func (s *Service) SimulatePayment(w http.ResponseWriter, req *http.Request) {
	s.simulatePayment(w, req, encore.CurrentRequest().PathParams.Get("order_code"))
}

func (s *Service) simulatePayment(w http.ResponseWriter, req *http.Request, orderCode string) {
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, simulateFields)
	if !ok {
		return
	}
	if !s.cfg.AllowPaymentSimulation {
		api.WriteDetailError(w, http.StatusForbidden, "Chế độ giả lập thanh toán đang tắt trên môi trường này.", nil)
		return
	}
	code := business.NormalizeOrderCode(orderCode)
	if code == "" {
		api.WriteDetailError(w, http.StatusNotFound, "Mã đơn hàng không hợp lệ.", nil)
		return
	}
	ctx := req.Context()
	owns, err := sessionOwnsOrderArtifact(ctx, s.store.Pool(), body.StrOr("session_id", ""), code, false)
	if err != nil {
		s.internalError(w, "simulate payment", err)
		return
	}
	if !owns {
		api.WriteDetailError(w, http.StatusNotFound, "Không tìm thấy đơn hàng trong phiên này.", nil)
		return
	}
	o, err := store.GetOrderByCode(ctx, s.store.Pool(), code)
	if err != nil {
		s.internalError(w, "simulate payment", err)
		return
	}
	if o == nil {
		api.WriteDetailError(w, http.StatusNotFound, fmt.Sprintf("Không tìm thấy đơn hàng %s.", code), nil)
		return
	}
	amount := o.Total
	if a := body.Int("amount"); a != nil {
		amount = *a
	}
	var rnd [5]byte
	_, _ = rand.Read(rnd[:])
	txRef := fmt.Sprintf("SIM-%s-%s", code, strings.ToUpper(hex.EncodeToString(rnd[:])))
	content := "CHUYEN KHOAN " + code
	if c := body.Str("content"); c != nil && business.PyStrip(*c) != "" {
		content = business.PyStrip(*c)
	}
	result, err := payments.ReconcileIncomingTransfer(ctx, s.store.Pool(), txRef, amount, content, code)
	var terr *payments.TransferError
	if errors.As(err, &terr) {
		s.internalError(w, "simulate payment", err)
		return
	}
	if err != nil {
		s.internalError(w, "simulate payment", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, webhookResponse(result))
}
