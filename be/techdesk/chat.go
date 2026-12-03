package techdesk

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"sync"
	"time"

	"encore.dev"
	"encore.dev/rlog"
	"github.com/cloudwego/eino/schema"

	"techdesk.local/be/api"
	"techdesk.local/be/internal/agent"
	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/guard"
	"techdesk.local/be/internal/payments"
	"techdesk.local/be/internal/sessions"
	"techdesk.local/be/internal/store"
)

// sessionLock là mutex của một session_id kèm số lượt đang giữ/chờ.
type sessionLock struct {
	mu   sync.Mutex
	refs int
}

// sessionLocks tuần tự hóa các lượt cùng session_id (như _SESSION_LOCKS của Python). Mỗi phiên có
// mutex riêng nên phiên khác nhau không bao giờ chờ nhau; entry bị xóa khi refs về 0 nên không rò RAM.
var (
	sessionLocksMu sync.Mutex
	sessionLocks   = map[string]*sessionLock{}
)

func lockSession(id string) func() {
	sessionLocksMu.Lock()
	l := sessionLocks[id]
	if l == nil {
		l = &sessionLock{}
		sessionLocks[id] = l
	}
	l.refs++
	sessionLocksMu.Unlock()

	l.mu.Lock()
	var once sync.Once
	return func() {
		once.Do(func() {
			l.mu.Unlock()
			sessionLocksMu.Lock()
			l.refs--
			if l.refs == 0 {
				delete(sessionLocks, id)
			}
			sessionLocksMu.Unlock()
		})
	}
}

// activeSessionLocks trả số phiên đang có entry khóa (dùng trong test).
func activeSessionLocks() int {
	sessionLocksMu.Lock()
	defer sessionLocksMu.Unlock()
	return len(sessionLocks)
}

// receiptOCR port extract_receipt_from_image.
func (s *Service) receiptOCR(ctx context.Context, imageRef, dataURL string) payments.Extraction {
	ref := business.PyStrip(imageRef)
	if s.cfg.LLMModeEffective() == "mock" || payments.UseSampleExtraction(s.cfg.AllowPaymentSimulation, ref) {
		return payments.MockExtraction(ref, s.cfg.ShopAccountNo, s.cfg.ShopAccountName)
	}
	unreadable := payments.NewExtraction()
	unreadable.IsReadable = false
	ocr := s.llmConfig().ReceiptOCRModel()
	if ocr == nil {
		return unreadable
	}
	prompt := agent.ReceiptOCRSystemPrompt
	if (s.cfg.AllowPaymentSimulation && strings.HasPrefix(ref, "sample:")) || payments.IsFraudDemoSampleReceipt(ref) {
		prompt += agent.DemoOCRSyntheticNote
	}
	url := dataURL
	resp, err := ocr.Generate(ctx, []*schema.Message{
		schema.SystemMessage(prompt),
		{Role: schema.User, UserInputMultiContent: []schema.MessageInputPart{
			{Type: schema.ChatMessagePartTypeText, Text: "Trích xuất thông tin biên lai chuyển khoản từ ảnh đính kèm dưới đây thành JSON thuần."},
			{Type: schema.ChatMessagePartTypeImageURL, Image: &schema.MessageInputImage{MessagePartCommon: schema.MessagePartCommon{URL: &url}}},
		}},
	})
	if err != nil {
		rlog.Warn("vision receipt OCR failed", "image_ref", ref, "err", err)
		return unreadable
	}
	ex, err := payments.ParseOCRResponse(resp.Content)
	if err != nil {
		rlog.Warn("vision receipt OCR parse failed", "image_ref", ref)
		return unreadable
	}
	return ex
}

const streamErrorText = "Hệ thống đang tạm gián đoạn khi xử lý yêu cầu. Anh/chị vui lòng bấm Thử lại sau giây lát ạ."

// ChatStream port POST /api/chat/stream.
//
//encore:api public raw method=POST path=/api/chat/stream
func (s *Service) ChatStream(w http.ResponseWriter, req *http.Request) {
	raw, ok := s.demoGate(w, req, "chat", s.cfg.ChatRatePerIP, guard.ChatBodyBytes)
	if !ok {
		return
	}
	payload, verrs, _ := api.ParseAndValidateChatPayload(raw)
	if len(verrs) > 0 {
		api.WriteValidationError(w, verrs)
		return
	}
	if s.rateLimited(w, guard.Key{Route: "chat", Scope: "session", Value: payload.SessionID}, s.cfg.ChatRatePerSession) {
		return
	}
	unlock := lockSession(payload.SessionID)
	defer unlock()

	ctx := req.Context()
	turnID := agent.NewHex(16)
	cust, tag, err := s.authenticatedCustomer(ctx, s.store.Pool(), req.Header.Get("Authorization"))
	if err != nil {
		cust, tag = nil, ""
	}
	var loggedIn *int64
	if cust != nil {
		loggedIn = &cust.ID
	}
	owner, ownerHasPwd, err := sessions.SessionOwner(ctx, s.store.Pool(), payload.SessionID)
	if err != nil {
		s.internalError(w, "chat session owner", err)
		return
	}
	if ownerHasPwd && owner != nil && (loggedIn == nil || *loggedIn != *owner) {
		api.WriteDetailError(w, http.StatusForbidden, "Phiên trò chuyện này thuộc về tài khoản khác, vui lòng mở phiên mới.", nil)
		return
	}
	imageRef := ""
	if payload.ImageRef != nil {
		imageRef = business.PyStrip(*payload.ImageRef)
	}
	if imageRef != "" && strings.HasPrefix(imageRef, "sample:bill_") && !payments.IsFraudDemoSampleReceipt(imageRef) && s.cfg.LLMModeEffective() == "live" && !s.cfg.AllowPaymentSimulation {
		api.WriteDetailError(w, http.StatusForbidden, "Ảnh biên lai mẫu chỉ dùng trên môi trường demo giả lập.", nil)
		return
	}
	if imageRef != "" && s.uploads.Resolve(imageRef) == nil {
		api.WriteDetailError(w, http.StatusNotFound, "Ảnh đính kèm không tồn tại hoặc đã hết hạn.", nil)
		return
	}
	display := business.PyStrip(payload.Message)
	if display == "" {
		display = "Nhờ shop xem giúp mình ảnh đính kèm này ạ."
	}
	var human *schema.Message
	if imageRef != "" {
		human = agent.HumanMessage(display, imageRef)
	} else {
		human = schema.UserMessage(payload.Message)
	}

	sse, err := api.OpenSSE(w)
	if err != nil {
		return
	}
	stopPing := make(chan struct{})
	pingDone := make(chan struct{})
	go func() {
		defer close(pingDone)
		sse.KeepAlive(stopPing, 15*time.Second)
	}()
	defer func() {
		close(stopPing)
		<-pingDone
	}()
	send := func(event string, data any) {
		if ctx.Err() == nil {
			_ = sse.Send(event, data)
		}
	}
	send("session", map[string]string{"session_id": payload.SessionID, "turn_id": turnID})

	fail := func(err error) {
		rlog.Error("unhandled error during chat stream", "session_id", payload.SessionID, "err", err)
		send("error", map[string]string{"message": streamErrorText})
		send("done", map[string]any{})
	}
	st, err := agent.LoadState(ctx, s.store.Pool(), payload.SessionID)
	if err != nil {
		fail(err)
		return
	}
	st.Messages = append(st.Messages, human)

	started := time.Now()
	type pending struct {
		id      string
		name    string
		args    map[string]any
		started time.Time
	}
	var pend []pending
	var completed []map[string]any
	var turnArts []map[string]any
	customerID := loggedIn
	var finalText string
	var guardPayload map[string]any
	ev := agent.Events{
		ToolStart: func(callID, name string, args map[string]any) {
			pend = append(pend, pending{callID, name, args, time.Now()})
			send("tool_start", map[string]any{"name": name, "args": args})
		},
		ToolEnd: func(rec agent.Record) {
			summary := agent.SummarizeToolOutput(rec.Name, rec.OK, rec.Output)
			send("tool_end", map[string]any{"name": rec.Name, "ok": rec.OK, "summary": summary})
			var p pending
			for i, x := range pend {
				if (rec.ToolCallID != "" && x.id == rec.ToolCallID) || (rec.ToolCallID == "" && x.name == rec.Name) {
					p = x
					pend = append(pend[:i], pend[i+1:]...)
					break
				}
			}
			dur := int64(0)
			if !p.started.IsZero() {
				dur = time.Since(p.started).Milliseconds()
			}
			args := p.args
			if args == nil {
				args = map[string]any{}
			}
			completed = append(completed, map[string]any{"name": rec.Name, "args": args, "ok": rec.OK, "summary": summary, "duration_ms": dur})
			if rec.OK && loggedIn == nil && rec.Output["returning"] == false {
				if c, ok := rec.Output["customer"].(map[string]any); ok {
					if id, ok := store.JSONInt(c["id"]); ok {
						customerID = &id
					}
				}
			}
			for _, a := range agent.ExtractToolArtifacts(rec.Name, rec.OK, rec.Output) {
				if key := agent.ArtifactDedupKey(a); key != "" {
					kept := turnArts[:0:0]
					for _, x := range turnArts {
						if agent.ArtifactDedupKey(x) != key {
							kept = append(kept, x)
						}
					}
					turnArts = kept
				}
				turnArts = append(turnArts, a)
			}
		},
		Final: func(text string, g map[string]any) {
			finalText, guardPayload = text, g
			send("guardrail", g)
			send("message", map[string]any{"text": text, "artifacts": nonNilArts(agent.FinalizeTurnArtifacts(turnArts, text))})
		},
	}
	id := agent.Identity{SessionID: payload.SessionID, CustomerID: loggedIn, PasswordTag: tag}
	result, err := s.runner.RunTurn(ctx, st, id, turnID, ev)
	finalArts := agent.FinalizeTurnArtifacts(turnArts, finalText)
	if err != nil {
		if result != nil && len(result.NewRecs) > 0 {
			recText := agent.InterruptedTurnRecoveryText(result.NewRecs)
			savedMsgs := append(append([]*schema.Message{}, result.NewMsgs...), schema.AssistantMessage(recText, nil))
			arts := make([]any, len(finalArts))
			for i, a := range finalArts {
				arts[i] = a
			}
			saveCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
			defer cancel()
			if perr := sessions.PersistTurn(saveCtx, s.store.Pool(), sessions.Turn{
				SessionID: payload.SessionID, TurnID: turnID, UserText: display, AssistantText: recText,
				UserImageRef: imageRef, LatencyMS: time.Since(started).Milliseconds(), ToolCalls: completed,
				Guardrail: map[string]any{"passed": true, "violations": []string{}, "retried": false},
				Artifacts: arts, CustomerID: customerID,
				Slots: agent.SessionSlotsPatch(result.NewRecs),
				Extra: map[string]any{"agent_messages": agent.EncodeMessages(savedMsgs), "tool_records": result.NewRecs,
					"model": nilIfEmpty(agent.TurnModel(savedMsgs))},
			}); perr != nil {
				rlog.Warn("failed to persist interrupted chat turn", "session_id", payload.SessionID, "err", perr)
			}
		}
		if errors.Is(err, context.Canceled) {
			return
		}
		if result != nil && agent.TurnCreatedOrder(result.NewRecs) {
			// Đơn đã tạo thành công rồi mới quá giờ/lỗi: khách phải thấy ngay xác nhận đơn và mã QR
			// (giống lịch sử đã lưu), không phải báo lỗi rồi tự bấm thử lại dễ đặt trùng.
			rlog.Warn("chat turn interrupted after order creation", "session_id", payload.SessionID, "err", err)
			send("guardrail", map[string]any{"passed": true, "violations": []string{}, "retried": false})
			send("message", map[string]any{"text": agent.InterruptedTurnRecoveryText(result.NewRecs),
				"artifacts": nonNilArts(finalArts)})
			send("done", map[string]any{})
			return
		}
		fail(err)
		return
	}
	if finalText != "" || len(finalArts) > 0 || guardPayload != nil {
		arts := make([]any, len(finalArts))
		for i, a := range finalArts {
			arts[i] = a
		}
		saveCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		if err := sessions.PersistTurn(saveCtx, s.store.Pool(), sessions.Turn{
			SessionID: payload.SessionID, TurnID: turnID, UserText: display, AssistantText: finalText,
			UserImageRef: imageRef, LatencyMS: time.Since(started).Milliseconds(), ToolCalls: completed,
			Guardrail: guardPayload, Artifacts: arts, CustomerID: customerID,
			Slots: agent.SessionSlotsPatch(result.NewRecs),
			Extra: map[string]any{"agent_messages": agent.EncodeMessages(result.NewMsgs), "tool_records": result.NewRecs,
				"model": nilIfEmpty(agent.TurnModel(result.NewMsgs))},
		}); err != nil {
			rlog.Warn("failed to persist chat turn", "session_id", payload.SessionID, "err", err)
		}
	}
	send("done", map[string]any{})
}

func nonNilArts(a []map[string]any) []map[string]any {
	if a == nil {
		return []map[string]any{}
	}
	return a
}

// ChatSessionHistory port GET /api/chat/sessions/{session_id}.
//
//encore:api public raw method=GET path=/api/chat/sessions/:session_id
func (s *Service) ChatSessionHistory(w http.ResponseWriter, req *http.Request) {
	s.chatHistory(w, req, encore.CurrentRequest().PathParams.Get("session_id"))
}

func (s *Service) chatHistory(w http.ResponseWriter, req *http.Request, sessionID string) {
	id := business.PyStrip(sessionID)
	if id == "" || len([]rune(id)) > 128 {
		api.WriteDetailError(w, 422, "session_id không hợp lệ.", nil)
		return
	}
	ctx := req.Context()
	owner, hasPwd, err := sessions.SessionOwner(ctx, s.store.Pool(), id)
	if err != nil {
		s.internalError(w, "chat history session owner", err)
		return
	}
	if hasPwd && owner != nil {
		cust, _, _ := s.authenticatedCustomer(ctx, s.store.Pool(), req.Header.Get("Authorization"))
		if cust == nil || cust.ID != *owner {
			api.WriteDetailError(w, 403, "Phiên trò chuyện này thuộc về tài khoản khác.", nil)
			return
		}
	}
	hist, err := sessions.LoadHistory(ctx, s.store.Pool(), s.sessionSettings(), id)
	if err != nil {
		s.internalError(w, "chat history", err)
		return
	}
	api.WriteJSON(w, http.StatusOK, hist)
}

// nilIfEmpty lưu null thay vì chuỗi rỗng (vd mock không có tên model).
func nilIfEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}
