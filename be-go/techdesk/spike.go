package techdesk

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"encore.dev/rlog"
	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"

	"techdesk.local/be-go/api"
	"techdesk.local/be-go/internal/agent"
	"techdesk.local/be-go/internal/orders"
	"techdesk.local/be-go/internal/payments"
	"techdesk.local/be-go/internal/retrieval"
)

const (
	streamErrorMessage = "Hệ thống đang tạm gián đoạn khi xử lý yêu cầu. " +
		"Anh/chị vui lòng bấm Thử lại sau giây lát ạ."
	maxSpikeFrameDelay = 2 * time.Second
)

func newTurnID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	return hex.EncodeToString(b[:])
}

func (s *Service) spikeGuard(w http.ResponseWriter) bool {
	if s.cfg.SpikeRoutesEnabled() {
		return true
	}
	api.WriteDetailError(w, http.StatusNotFound, "Not Found", nil)
	return false
}

// SpikeSSE chạy agent Eino với model giả qua đúng chuỗi frame của /api/chat/stream:
// session → tool_start → tool_end → guardrail → message → done. Lỗi trước khi mở stream trả
// HTTP/JSON như Python; `inter_frame_delay_ms` giãn cách frame để đo flush frame đầu.
//
//encore:api public raw method=POST path=/api/_spike/sse
func (s *Service) SpikeSSE(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	if !api.CheckDemoAccessCode(req, s.cfg.DemoAccessCode) {
		api.WriteDetailError(w, http.StatusUnauthorized, "Vui lòng nhập mã truy cập demo hợp lệ.", nil)
		return
	}
	raw, tooLarge, err := api.ReadBoundedBody(req, api.MaxChatBodyBytes)
	if tooLarge {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return
	}
	if err != nil {
		api.WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return
	}
	payload, verrs, _ := api.ParseAndValidateChatPayload(raw)
	if len(verrs) > 0 {
		api.WriteValidationError(w, verrs)
		return
	}
	delay := time.Duration(payload.InterFrameDelayMs) * time.Millisecond
	delay = time.Duration(math.Min(float64(delay), float64(maxSpikeFrameDelay)))

	sse, err := api.OpenSSE(w)
	if err != nil {
		return
	}
	ctx := req.Context()
	var mu sync.Mutex
	send := func(event string, data any) {
		mu.Lock()
		defer mu.Unlock()
		if ctx.Err() != nil {
			return
		}
		_ = sse.Send(event, data)
		if delay > 0 {
			select {
			case <-time.After(delay):
			case <-ctx.Done():
			}
		}
	}

	send("session", map[string]string{"session_id": payload.SessionID, "turn_id": newTurnID()})
	gate := agent.NewToolGate(agent.MaxToolCallsPerTurn, func(e agent.ToolEvent) {
		if e.Phase == "start" {
			var args map[string]any
			_ = json.Unmarshal([]byte(e.Arguments), &args)
			send("tool_start", map[string]any{"name": e.Name, "args": args})
			return
		}
		send("tool_end", map[string]any{"name": e.Name, "ok": e.OK, "summary": e.Summary})
	})
	model := &agent.ScriptedModel{
		ToolName: "search_products",
		ToolArgs: mustJSON(map[string]string{"query": payload.Message}),
		Reply:    "[MOCK-GO] Em tìm thấy: Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win) (KB-001)",
	}
	ag, err := agent.NewSpikeAgent(ctx, model, gate)
	var out *schema.Message
	if err == nil {
		out, err = ag.Generate(ctx, []*schema.Message{schema.UserMessage(payload.Message)})
	}
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			send("error", map[string]string{"message": streamErrorMessage})
			send("done", map[string]any{})
		}
		return
	}
	send("guardrail", map[string]any{"passed": true, "violations": []string{}, "retried": false})
	send("message", map[string]any{"text": out.Content, "artifacts": []any{}})
	send("done", map[string]any{})
}

func mustJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

type probeResponse struct {
	DBPingMs        int64    `json:"db_ping_ms"`
	PgvectorVersion string   `json:"pgvector_version"`
	EmbeddingDims   int      `json:"products_embedding_dims"`
	EmbedMs         int64    `json:"embed_ms"`
	EmbedDims       int      `json:"embed_dims"`
	SearchMs        int64    `json:"vector_search_ms"`
	TopSKUs         []string `json:"top_skus"`
	Error           string   `json:"error,omitempty"`
}

// SpikeProbe kiểm tra sâu đường dữ liệu Go: pgx + pgvector (cột 384d) + Embedder + truy vấn vector.
//
//encore:api public raw method=GET path=/api/_spike/probe
func (s *Service) SpikeProbe(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	ctx := req.Context()
	var resp probeResponse
	fail := func(err error) {
		rlog.Warn("spike probe check failed", "err", err)
		resp.Error = "probe check failed"
		api.WriteJSON(w, http.StatusServiceUnavailable, resp)
	}
	t := time.Now()
	if err := s.store.Ping(ctx); err != nil {
		fail(err)
		return
	}
	resp.DBPingMs = time.Since(t).Milliseconds()
	ver, dims, err := s.store.VectorInfo(ctx)
	if err != nil {
		fail(err)
		return
	}
	resp.PgvectorVersion, resp.EmbeddingDims = ver, dims

	q := req.URL.Query().Get("q")
	if q == "" {
		q = "bàn phím cơ cho macbook"
	}
	t = time.Now()
	vecs, err := s.embed.Embed(ctx, []string{q}, "query")
	if err != nil {
		fail(err)
		return
	}
	resp.EmbedMs, resp.EmbedDims = time.Since(t).Milliseconds(), len(vecs[0])
	t = time.Now()
	resp.TopSKUs, err = s.store.NearestProductSKUs(ctx, vecs[0], 3)
	if err != nil {
		fail(err)
		return
	}
	resp.SearchMs = time.Since(t).Milliseconds()
	api.WriteJSON(w, http.StatusOK, resp)
}

// SpikeRAG trả kết quả search_products/search_faqs thô để đối chiếu top-k với Python (K2).
//
//encore:api public raw method=GET path=/api/_spike/rag
func (s *Service) SpikeRAG(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	q := req.URL.Query()
	var maxPrice *int64
	if raw := q.Get("max_price"); raw != "" {
		if n, err := strconv.ParseInt(raw, 10, 64); err == nil {
			maxPrice = &n
		}
	}
	if q.Get("kind") == "faq" {
		hits, err := retrieval.SearchFAQs(req.Context(), s.store.Pool(), s.embed, q.Get("q"), 3)
		if err != nil {
			s.internalError(w, "spike rag faq", err)
			return
		}
		api.WriteJSON(w, http.StatusOK, hits)
		return
	}
	hits, err := retrieval.SearchProducts(req.Context(), s.store.Pool(), s.embed, q.Get("q"),
		q.Get("category"), maxPrice, 5)
	if err != nil {
		s.internalError(w, "spike rag", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, hits)
}

// SpikeOrder gọi thẳng orders.Create (chưa có Agent) để đối chiếu K4 với order_core Python.
//
//encore:api public raw method=POST path=/api/_spike/order
func (s *Service) SpikeOrder(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	raw, tooLarge, err := api.ReadBoundedBody(req, jsonBodyLimit)
	if tooLarge {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return
	}
	if err != nil {
		api.WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return
	}
	var in struct {
		Name                       string           `json:"name"`
		Phone                      string           `json:"phone"`
		Address                    string           `json:"address"`
		Items                      []map[string]any `json:"items"`
		InstallmentMonths          *int64           `json:"installment_months"`
		ConfirmedByUser            bool             `json:"confirmed_by_user"`
		AuthenticatedCustomerID    *int64           `json:"authenticated_customer_id"`
		ChatSessionID              string           `json:"chat_session_id"`
		ConfirmedQuoteTotal        *int64           `json:"confirmed_quote_total"`
		ConfirmedQuoteApprovalCode string           `json:"confirmed_quote_approval_code"`
		PaymentMethodJSON          string           `json:"payment_method"`
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&in); err != nil {
		api.WriteDetailError(w, 422, "JSON decode error", nil)
		return
	}
	res, err := orders.Create(req.Context(), s.store.Pool(), s.sessionSettings().Bank, orders.Input{
		Name: in.Name, Phone: in.Phone, Address: in.Address, PaymentMethod: in.PaymentMethodJSON, Items: in.Items,
		InstallmentMonths: in.InstallmentMonths, ConfirmedByUser: in.ConfirmedByUser,
		AuthenticatedCustomerID: in.AuthenticatedCustomerID, ChatSessionID: in.ChatSessionID,
		ConfirmedQuoteTotal: in.ConfirmedQuoteTotal, ConfirmedQuoteApprovalCode: in.ConfirmedQuoteApprovalCode,
	})
	if err != nil {
		s.internalError(w, "spike order", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, res)
}

// SpikeReceipt gọi payments.VerifyAndReconcileReceipt với kết quả OCR cho sẵn.
//
//encore:api public raw method=POST path=/api/_spike/receipt
func (s *Service) SpikeReceipt(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	raw, tooLarge, err := api.ReadBoundedBody(req, jsonBodyLimit)
	if tooLarge {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return
	}
	if err != nil {
		api.WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return
	}
	var in struct {
		OrderCode string              `json:"order_code"`
		ImageRef  string              `json:"image_ref"`
		Extracted payments.Extraction `json:"extracted"`
	}
	if err := json.Unmarshal(raw, &in); err != nil {
		api.WriteDetailError(w, 422, "JSON decode error", nil)
		return
	}
	res, err := payments.VerifyAndReconcileReceipt(req.Context(), s.store.Pool(), payments.ReceiptSettings{
		ShopAccountNo: s.cfg.ShopAccountNo, MockMode: s.cfg.LLMModeEffective() == "mock",
		AllowPaymentSimulation: s.cfg.AllowPaymentSimulation, PaymentWebhookAPIKey: s.cfg.PaymentWebhookAPIKey,
	}, in.OrderCode, in.ImageRef, in.Extracted)
	if err != nil {
		s.internalError(w, "spike receipt", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, res)
}

// scriptedModel trả lần lượt các bước kịch bản (đối chiếu luồng chốt đơn với graph Python).
type scriptedModel struct {
	mu    sync.Mutex
	steps []scriptStep
}

type scriptStep struct {
	Text      string `json:"text"`
	ToolCalls []struct {
		Name string         `json:"name"`
		Args map[string]any `json:"args"`
	} `json:"tool_calls"`
}

func (m *scriptedModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}
func (m *scriptedModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}
func (m *scriptedModel) Generate(context.Context, []*schema.Message, ...model.Option) (*schema.Message, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if len(m.steps) == 0 {
		return schema.AssistantMessage("[SCRIPT] hết kịch bản", nil), nil
	}
	st := m.steps[0]
	m.steps = m.steps[1:]
	msg := schema.AssistantMessage(st.Text, nil)
	for i, tc := range st.ToolCalls {
		raw, _ := json.Marshal(tc.Args)
		msg.ToolCalls = append(msg.ToolCalls, schema.ToolCall{ID: fmt.Sprintf("call_%s_%d", newTurnID()[:8], i), Type: "function",
			Function: schema.FunctionCall{Name: tc.Name, Arguments: string(raw)}})
	}
	return msg, nil
}

type lockedScriptState struct {
	mu sync.Mutex
	st agent.State
}

const maxScriptedSessions = 128

var (
	scriptedMu    sync.Mutex
	scriptedOrder []string
	scriptedMap   = map[string]*lockedScriptState{}
)

func getScriptedState(sessionID string) *lockedScriptState {
	scriptedMu.Lock()
	defer scriptedMu.Unlock()
	if entry, ok := scriptedMap[sessionID]; ok {
		return entry
	}
	if len(scriptedOrder) >= maxScriptedSessions {
		evict := scriptedOrder[0]
		scriptedOrder = scriptedOrder[1:]
		delete(scriptedMap, evict)
	}
	entry := &lockedScriptState{}
	scriptedMap[sessionID] = entry
	scriptedOrder = append(scriptedOrder, sessionID)
	return entry
}

// SpikeScripted chạy một lượt Agent với model kịch bản; trạng thái phiên giữ giới hạn trong bộ nhớ và khóa theo phiên.
//
//encore:api public raw method=POST path=/api/_spike/scripted
func (s *Service) SpikeScripted(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	raw, tooLarge, err := api.ReadBoundedBody(req, jsonBodyLimit)
	if tooLarge {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return
	}
	if err != nil {
		api.WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return
	}
	var in struct {
		SessionID string       `json:"session_id"`
		Message   string       `json:"message"`
		Script    []scriptStep `json:"script"`
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&in); err != nil {
		api.WriteDetailError(w, 422, "JSON decode error", nil)
		return
	}
	sid := strings.TrimSpace(in.SessionID)
	if sid == "" {
		api.WriteDetailError(w, 422, "session_id không được để trống", nil)
		return
	}
	m := &scriptedModel{steps: in.Script}
	r := *s.runner
	r.Text, r.Vision = m, m
	entry := getScriptedState(sid)
	entry.mu.Lock()
	defer entry.mu.Unlock()
	entry.st.Messages = append(entry.st.Messages, schema.UserMessage(in.Message))
	turnID := newTurnID()
	res, err := r.RunTurn(req.Context(), &entry.st, agent.Identity{SessionID: sid}, turnID, agent.Events{})
	if err != nil {
		s.internalError(w, "spike scripted", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{"text": res.Text, "guardrail": res.Guardrail, "records": res.NewRecs})
}
