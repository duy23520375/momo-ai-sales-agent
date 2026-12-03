package techdesk

import (
	"context"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"techdesk.local/be/api"
	"techdesk.local/be/internal/auth"
	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/guard"
	"techdesk.local/be/internal/store"
)

const (
	badLogin         = "Số điện thoại hoặc mật khẩu chưa đúng."
	phoneUnavailable = "Số điện thoại này đã được đăng ký hoặc đã phát sinh hồ sơ tại TechDesk. " +
		"Anh/chị vui lòng đăng nhập hoặc dùng số điện thoại khác nhé."
	sessionExpired = "Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại."
	jsonBodyLimit  = 1 << 20
)

var profileTextFields = []string{"address", "company", "tax_id", "device"}

// rateLimited ghi 429 nếu vượt hạn mức; trả true khi đã ghi response.
func (s *Service) rateLimited(w http.ResponseWriter, key guard.Key, budget int) bool {
	if e := s.limiter.Enforce(key, budget); e != nil {
		api.WriteDetailError(w, http.StatusTooManyRequests, e.Error(), map[string]string{"Retry-After": strconv.Itoa(e.Delay)})
		return true
	}
	return false
}

func (s *Service) clientIP(req *http.Request) string {
	return guard.ClientIP(req, s.cfg.ForwardedAllowIPs)
}

// authenticatedCustomer trả khách của Bearer token nếu token còn hạn và đúng mật khẩu hiện tại.
func (s *Service) authenticatedCustomer(ctx context.Context, db store.Querier, authorization string) (*store.Customer, string, error) {
	token := auth.BearerToken(authorization)
	if token == "" {
		return nil, "", nil
	}
	id, tag, ok := s.signer.ReadToken(token, time.Now())
	if !ok {
		return nil, "", nil
	}
	c, err := store.GetCustomer(ctx, db, id)
	if err != nil || c == nil {
		return nil, "", err
	}
	if c.PasswordHash == nil || !s.signer.TokenMatches(tag, *c.PasswordHash) {
		return nil, "", nil
	}
	return c, tag, nil
}

func (s *Service) currentCustomer(w http.ResponseWriter, req *http.Request) *store.Customer {
	c, _, err := s.authenticatedCustomer(req.Context(), s.store.Pool(), req.Header.Get("Authorization"))
	if err != nil {
		s.internalError(w, "current customer", err)
		return nil
	}
	if c == nil {
		api.WriteDetailError(w, http.StatusUnauthorized, sessionExpired, nil)
		return nil
	}
	return c
}

func (s *Service) authResponse(c *store.Customer) map[string]any {
	return map[string]any{
		"token":    s.signer.IssueToken(c.ID, *c.PasswordHash, time.Now()),
		"customer": c.Out(),
	}
}

func cleanProfileText(raw *string, maxLen int) string {
	return business.SanitizeSingleLine(derefStr(raw), maxLen, true)
}

func derefStr(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// cleanEmail trả (email|nil, lỗi 422).
func cleanEmail(raw *string) (*string, *api.ErrStatus) {
	email := business.PyStrip(derefStr(raw))
	if email == "" {
		return nil, nil
	}
	if !business.EmailRE.MatchString(email) {
		return nil, api.HTTPError(http.StatusUnprocessableEntity, "Email chưa đúng định dạng.")
	}
	return &email, nil
}

var registerFields = []api.Field{
	{Name: "name", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 120},
	{Name: "phone", Kind: api.KindStr, Required: true, MinLen: 9, MaxLen: 20},
	{Name: "password", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 256},
	{Name: "email", Kind: api.KindStr, Nullable: true, MaxLen: 255},
	{Name: "address", Kind: api.KindStr, Nullable: true, MaxLen: 500},
}

// Register port POST /api/auth/register.
//
//encore:api public raw method=POST path=/api/auth/register
func (s *Service) Register(w http.ResponseWriter, req *http.Request) {
	if s.rateLimited(w, guard.Key{Route: "auth", Scope: "ip", Value: s.clientIP(req)}, s.cfg.AuthRatePerIP) {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, registerFields)
	if !ok {
		return
	}
	name := cleanProfileText(body.Str("name"), 120)
	if name == "" {
		api.WriteDetailError(w, 422, "Vui lòng nhập họ tên.", nil)
		return
	}
	phone := business.NormalizeVNPhone(body.StrOr("phone", ""))
	if phone == "" {
		api.WriteDetailError(w, 422, "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).", nil)
		return
	}
	password := body.StrOr("password", "")
	if msg := auth.ValidatePassword(password); msg != "" {
		api.WriteDetailError(w, 422, msg, nil)
		return
	}
	email, herr := cleanEmail(body.Str("email"))
	if herr != nil {
		herr.Write(w)
		return
	}
	address := cleanProfileText(body.Str("address"), 500)
	if s.rateLimited(w, guard.Key{Route: "auth", Scope: "phone", Value: phone}, s.cfg.AuthRatePerIP) {
		return
	}
	hash, err := auth.HashPassword(password)
	if err != nil {
		s.internalError(w, "hash password", err)
		return
	}
	profile := map[string]any{}
	if address != "" {
		profile["address"] = address
	}
	c := &store.Customer{Name: name, Phone: phone, Email: email, CustomerType: "retail", Profile: profile, PasswordHash: &hash}
	err = pgx.BeginFunc(req.Context(), s.store.Pool(), func(tx pgx.Tx) error {
		existing, err := store.GetCustomerByPhone(req.Context(), tx, phone, true)
		if err != nil {
			return err
		}
		if existing != nil {
			return api.HTTPError(http.StatusConflict, phoneUnavailable)
		}
		return store.InsertCustomer(req.Context(), tx, c)
	})
	var herr2 *api.ErrStatus
	var pgErr *pgconn.PgError
	switch {
	case errors.As(err, &herr2):
		herr2.Write(w)
		return
	case errors.As(err, &pgErr) && pgErr.Code == "23505":
		api.WriteDetailError(w, http.StatusConflict, phoneUnavailable, nil)
		return
	case err != nil:
		s.internalError(w, "register", err)
		return
	}
	api.WriteJSON(w, http.StatusCreated, s.authResponse(c))
}

var loginFields = []api.Field{
	{Name: "phone", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 20},
	{Name: "password", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 256},
}

// Login port POST /api/auth/login.
//
//encore:api public raw method=POST path=/api/auth/login
func (s *Service) Login(w http.ResponseWriter, req *http.Request) {
	if s.rateLimited(w, guard.Key{Route: "auth", Scope: "ip", Value: s.clientIP(req)}, s.cfg.AuthRatePerIP) {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, loginFields)
	if !ok {
		return
	}
	var c *store.Customer
	if phone := business.NormalizeVNPhone(body.StrOr("phone", "")); phone != "" {
		var err error
		if c, err = store.GetCustomerByPhone(req.Context(), s.store.Pool(), phone, false); err != nil {
			s.internalError(w, "login", err)
			return
		}
	}
	stored := ""
	if c != nil && c.PasswordHash != nil {
		stored = *c.PasswordHash
	}
	check := stored
	if check == "" {
		check = s.dummyHash
	}
	if !auth.VerifyPassword(body.StrOr("password", ""), check) || stored == "" {
		api.WriteDetailError(w, http.StatusUnauthorized, badLogin, nil)
		return
	}
	api.WriteJSON(w, http.StatusOK, s.authResponse(c))
}

// GetMe port GET /api/auth/me.
//
//encore:api public raw method=GET path=/api/auth/me
func (s *Service) GetMe(w http.ResponseWriter, req *http.Request) {
	if c := s.currentCustomer(w, req); c != nil {
		api.WriteJSON(w, http.StatusOK, c.Out())
	}
}

var profileUpdateFields = []api.Field{
	{Name: "name", Kind: api.KindStr, Nullable: true, MaxLen: 120},
	{Name: "email", Kind: api.KindStr, Nullable: true, MaxLen: 255},
	{Name: "address", Kind: api.KindStr, Nullable: true, MaxLen: 500},
	{Name: "customer_type", Kind: api.KindStr, Nullable: true, MaxLen: 32},
	{Name: "company", Kind: api.KindStr, Nullable: true, MaxLen: 255},
	{Name: "tax_id", Kind: api.KindStr, Nullable: true, MaxLen: 32},
	{Name: "device", Kind: api.KindStr, Nullable: true, MaxLen: 255},
}

// UpdateMe port PATCH /api/auth/me.
//
//encore:api public raw method=PATCH path=/api/auth/me
func (s *Service) UpdateMe(w http.ResponseWriter, req *http.Request) {
	c := s.currentCustomer(w, req)
	if c == nil {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, profileUpdateFields)
	if !ok {
		return
	}
	if raw := body.Str("name"); raw != nil {
		name := cleanProfileText(raw, 120)
		if name == "" {
			api.WriteDetailError(w, 422, "Họ tên không được để trống.", nil)
			return
		}
		c.Name = name
	}
	if raw := body.Str("email"); raw != nil {
		email, herr := cleanEmail(raw)
		if herr != nil {
			herr.Write(w)
			return
		}
		c.Email = email
	}
	if raw := body.Str("customer_type"); raw != nil {
		ctype, ok := business.NormalizeCustomerType(raw)
		if !ok {
			api.WriteDetailError(w, 422, "Loại khách hàng chỉ gồm cá nhân hoặc doanh nghiệp.", nil)
			return
		}
		if ctype == "" {
			ctype = "retail"
		}
		c.CustomerType = ctype
	}
	for _, field := range profileTextFields {
		raw := body.Str(field)
		if raw == nil {
			continue
		}
		if v := cleanProfileText(raw, 500); v != "" {
			c.Profile[field] = v
		} else {
			delete(c.Profile, field)
		}
	}
	if err := store.UpdateCustomer(req.Context(), s.store.Pool(), c); err != nil {
		s.internalError(w, "update me", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, c.Out())
}

var changePasswordFields = []api.Field{
	{Name: "current_password", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 256},
	{Name: "new_password", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 256},
}

// ChangePassword port POST /api/auth/me/password.
//
//encore:api public raw method=POST path=/api/auth/me/password
func (s *Service) ChangePassword(w http.ResponseWriter, req *http.Request) {
	if s.rateLimited(w, guard.Key{Route: "auth", Scope: "ip", Value: s.clientIP(req)}, s.cfg.AuthRatePerIP) {
		return
	}
	c := s.currentCustomer(w, req)
	if c == nil {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, changePasswordFields)
	if !ok {
		return
	}
	if !auth.VerifyPassword(body.StrOr("current_password", ""), derefStr(c.PasswordHash)) {
		api.WriteDetailError(w, http.StatusBadRequest, "Mật khẩu hiện tại chưa đúng.", nil)
		return
	}
	newPassword := body.StrOr("new_password", "")
	if msg := auth.ValidatePassword(newPassword); msg != "" {
		api.WriteDetailError(w, 422, msg, nil)
		return
	}
	hash, err := auth.HashPassword(newPassword)
	if err != nil {
		s.internalError(w, "hash password", err)
		return
	}
	c.PasswordHash = &hash
	if err := store.UpdateCustomer(req.Context(), s.store.Pool(), c); err != nil {
		s.internalError(w, "change password", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, s.authResponse(c))
}

// MySessions GET /api/auth/me/sessions: các phiên chat đã gắn với tài khoản đang đăng nhập (mới nhất trước),
// để khách mở lại đúng lịch sử tin nhắn + artifact từ trang tài khoản.
//
//encore:api public raw method=GET path=/api/auth/me/sessions
func (s *Service) MySessions(w http.ResponseWriter, req *http.Request) {
	c := s.currentCustomer(w, req)
	if c == nil {
		return
	}
	rows, err := s.store.Pool().Query(req.Context(), `SELECT s.id, s.updated_at,
		(SELECT count(*) FROM chat_messages m WHERE m.session_id = s.id AND m.role = 'user'),
		coalesce((SELECT m.content FROM chat_messages m WHERE m.session_id = s.id AND m.role = 'user' ORDER BY m.id ASC LIMIT 1), ''),
		coalesce((SELECT m.content FROM chat_messages m WHERE m.session_id = s.id AND m.role = 'assistant' ORDER BY m.id DESC LIMIT 1), ''),
		coalesce((SELECT array_agg(DISTINCT a->>'order_code') FROM chat_messages m,
			jsonb_array_elements(CASE WHEN jsonb_typeof(m.trace->'artifacts') = 'array' THEN m.trace->'artifacts' ELSE '[]'::jsonb END) a
			WHERE m.session_id = s.id AND a->>'type' = 'order' AND a->>'order_code' IS NOT NULL), '{}')
		FROM chat_sessions s WHERE s.customer_id = $1 ORDER BY s.updated_at DESC LIMIT 20`, c.ID)
	if err != nil {
		s.internalError(w, "my sessions", err)
		return
	}
	defer rows.Close()
	items := []any{}
	for rows.Next() {
		var id, first, last string
		var updated time.Time
		var turns int64
		var codes []string
		if err := rows.Scan(&id, &updated, &turns, &first, &last, &codes); err != nil {
			s.internalError(w, "my sessions scan", err)
			return
		}
		if turns == 0 {
			continue
		}
		if codes == nil {
			codes = []string{}
		}
		items = append(items, map[string]any{"session_id": id, "title": sessionPreview(first, 80),
			"last_message": sessionPreview(last, 140), "turn_count": turns, "order_codes": codes, "updated_at": store.PyISO(updated)})
	}
	if err := rows.Err(); err != nil {
		s.internalError(w, "my sessions rows", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{"items": items})
}

// sessionPreview bỏ thẻ ảnh nội bộ và dấu markdown, gộp khoảng trắng và cắt gọn theo số ký tự.
func sessionPreview(text string, limit int) string {
	if i := strings.Index(text, "[ĐÍNH KÈM ẢNH"); i >= 0 {
		text = text[:i]
	}
	text = strings.NewReplacer("**", "", "__", "", "`", "").Replace(text)
	text = strings.Join(strings.Fields(text), " ")
	if text == "" {
		return "(Ảnh đính kèm)"
	}
	if r := []rune(text); len(r) > limit {
		return strings.TrimSpace(string(r[:limit])) + "…"
	}
	return text
}

// MyOrders port GET /api/auth/me/orders.
//
//encore:api public raw method=GET path=/api/auth/me/orders
func (s *Service) MyOrders(w http.ResponseWriter, req *http.Request) {
	c := s.currentCustomer(w, req)
	if c == nil {
		return
	}
	orders, err := store.ListCustomerOrders(req.Context(), s.store.Pool(), c.ID, 20)
	if err != nil {
		s.internalError(w, "my orders", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{"items": orders})
}
