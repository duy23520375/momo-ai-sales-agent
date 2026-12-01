package techdesk

import (
	"crypto/hmac"
	"errors"
	"net/http"
	"time"

	"encore.dev"

	"techdesk.local/be-go/api"
	"techdesk.local/be-go/internal/approvals"
	"techdesk.local/be-go/internal/auth"
	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/sessions"
)

// ownerIdentity là Chủ shop đã xác thực.
type ownerIdentity struct {
	Username, Name, AuthMode string
}

// requireOwner port verify_owner_authorization; ghi lỗi và trả nil khi không hợp lệ.
func (s *Service) requireOwner(w http.ResponseWriter, req *http.Request) *ownerIdentity {
	header := req.Header.Get("Authorization")
	if header == "" {
		api.WriteDetailError(w, 401, "Vui lòng đăng nhập tài khoản Chủ shop để truy cập bàn điều hành.", nil)
		return nil
	}
	token := auth.BearerToken(header)
	if token == "" {
		api.WriteDetailError(w, 401, "Phiên quản trị không hợp lệ. Vui lòng đăng nhập lại.", nil)
		return nil
	}
	now := time.Now()
	if _, _, ok := s.signer.ReadToken(token, now); ok {
		api.WriteDetailError(w, 403, "Tài khoản khách hàng không có quyền truy cập bàn điều hành Chủ shop.", nil)
		return nil
	}
	mode, tag, ok := s.signer.ReadOwnerToken(token, now)
	if !ok {
		api.WriteDetailError(w, 401, "Phiên đăng nhập Chủ shop đã hết hạn hoặc không hợp lệ.", nil)
		return nil
	}
	enabled := s.cfg.IsOwnerPasswordConfigured()
	if mode == "demo" {
		enabled = s.cfg.OwnerDemoLoginEffective()
	}
	if !enabled {
		api.WriteDetailError(w, 401, "Chế độ đăng nhập này của Chủ shop đang tắt. Vui lòng đăng nhập lại.", nil)
		return nil
	}
	if !hmac.Equal([]byte(tag), []byte(s.signer.OwnerPasswordTag(s.cfg.OwnerPassword))) {
		api.WriteDetailError(w, 401, "Mật khẩu Chủ shop đã thay đổi, vui lòng đăng nhập lại.", nil)
		return nil
	}
	return &ownerIdentity{Username: s.cfg.OwnerUsername, Name: s.cfg.OwnerName, AuthMode: mode}
}

func (s *Service) sessionSettings() sessions.Settings {
	return sessions.Settings{
		Bank: business.ShopBank{BankID: s.cfg.ShopBankID, AccountNo: s.cfg.ShopAccountNo,
			AccountName: s.cfg.ShopAccountName, AllowDemo: s.cfg.AllowDemoVietQR},
		AllowPaymentSimulation: s.cfg.AllowPaymentSimulation,
	}
}

// writeDomainError ghi approvals.HTTPError hoặc 500.
func (s *Service) writeDomainError(w http.ResponseWriter, op string, err error) {
	var he *approvals.HTTPError
	if errors.As(err, &he) {
		api.WriteDetailError(w, he.Status, he.Detail, nil)
		return
	}
	s.internalError(w, op, err)
}

// ListApprovals port GET /api/approvals.
//
//encore:api public raw method=GET path=/api/approvals
func (s *Service) ListApprovals(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	status, hasStatus := api.QueryString(req, &errs, "status", 0)
	kind, hasKind := api.QueryString(req, &errs, "approval_kind", 0)
	limit := api.QueryInt(req, &errs, "limit", 20, api.I64(1), api.I64(100))
	if errs.Write(w) {
		return
	}
	var sp, kp *string
	if hasStatus {
		sp = &status
	}
	if hasKind {
		kp = &kind
	}
	res, err := approvals.List(req.Context(), s.store.Pool(), sp, kp, limit)
	if err != nil {
		s.writeDomainError(w, "list approvals", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, res)
}

var decisionFields = []api.Field{
	{Name: "reviewer_note", Kind: api.KindStr, Nullable: true, MaxLen: 1000},
	{Name: "approved_discount_pct", Kind: api.KindInt, Nullable: true, Ge: api.I64(1), Le: api.I64(50), NoBool: true,
		BoolLabel: "approved_discount_pct must be an integer percentage"},
	{Name: "assign_order_code", Kind: api.KindStr, Nullable: true, MaxLen: 32},
}

// readDecision đọc body tùy chọn ApprovalDecisionRequest | None.
func readDecision(w http.ResponseWriter, req *http.Request) (*approvals.DecisionInput, bool) {
	raw, tooLarge, err := api.ReadBoundedBody(req, jsonBodyLimit)
	if tooLarge || err != nil {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return nil, false
	}
	if len(raw) == 0 || string(raw) == "null" {
		return nil, true
	}
	body, errs := api.ParseBody(raw, decisionFields)
	if errs.Write(w) {
		return nil, false
	}
	return &approvals.DecisionInput{ReviewerNote: body.Str("reviewer_note"),
		ApprovedDiscountPct: body.Int("approved_discount_pct"), AssignOrderCode: body.Str("assign_order_code")}, true
}

func (s *Service) decide(w http.ResponseWriter, req *http.Request, code, decision string) {
	if s.requireOwner(w, req) == nil {
		return
	}
	in, ok := readDecision(w, req)
	if !ok {
		return
	}
	res, _, err := approvals.Decide(req.Context(), s.store.Pool(), s.sessionSettings(), code, decision, in)
	if err != nil {
		s.writeDomainError(w, "decide approval", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, res)
}

// ApproveRequest port POST /api/approvals/{code}/approve.
//
//encore:api public raw method=POST path=/api/approvals/:code/approve
func (s *Service) ApproveRequest(w http.ResponseWriter, req *http.Request) {
	s.decide(w, req, encore.CurrentRequest().PathParams.Get("code"), "approved")
}

// RejectRequest port POST /api/approvals/{code}/reject.
//
//encore:api public raw method=POST path=/api/approvals/:code/reject
func (s *Service) RejectRequest(w http.ResponseWriter, req *http.Request) {
	s.decide(w, req, encore.CurrentRequest().PathParams.Get("code"), "rejected")
}

var approvalWebhookFields = []api.Field{
	{Name: "code", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 32},
	{Name: "decision", Kind: api.KindStr, Nullable: true, Literals: []string{"approved", "rejected"}},
	{Name: "approved_discount_pct", Kind: api.KindInt, Nullable: true, Ge: api.I64(1), Le: api.I64(50), NoBool: true,
		BoolLabel: "approved_discount_pct must be an integer percentage"},
	{Name: "reviewer_note", Kind: api.KindStr, Nullable: true, MaxLen: 1000},
	{Name: "assign_order_code", Kind: api.KindStr, Nullable: true, MaxLen: 32},
}

// ApprovalDecidedWebhook port POST /api/webhooks/approval-decided.
//
//encore:api public raw method=POST path=/api/webhooks/approval-decided
func (s *Service) ApprovalDecidedWebhook(w http.ResponseWriter, req *http.Request) {
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, approvalWebhookFields)
	if !ok {
		return
	}
	expected := business.PyStrip(s.cfg.ApprovalWebhookAPIKey)
	if expected == "" {
		api.WriteDetailError(w, 503, "Máy chủ chưa cấu hình APPROVAL_WEBHOOK_API_KEY cho webhook duyệt phiếu.", nil)
		return
	}
	provided := extractWebhookSecret(req.Header.Get("Authorization"))
	if provided == "" || !auth.ConstantTimeSecretEqual(provided, expected) {
		api.WriteDetailError(w, 401, "Webhook API key không hợp lệ.", nil)
		return
	}
	in := &approvals.DecisionInput{ReviewerNote: body.Str("reviewer_note"),
		ApprovedDiscountPct: body.Int("approved_discount_pct"), AssignOrderCode: body.Str("assign_order_code")}
	res, err := approvals.WebhookDecided(req.Context(), s.store.Pool(), s.sessionSettings(), body.StrOr("code", ""),
		body.Str("decision"), in)
	if err != nil {
		s.writeDomainError(w, "approval webhook", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, res)
}
