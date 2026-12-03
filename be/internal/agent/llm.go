package agent

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

// ChatModel là model Eino có gọi tool (GLM, Gemini, mock).
type ChatModel = model.ToolCallingChatModel

// ---- OpenAI-compatible (GLM Z.AI, Gemini OpenAI endpoint) ----

// OpenAICompat gọi /chat/completions theo chuẩn OpenAI. GLM dùng base_url Z.AI; Gemini dùng
// endpoint tương thích OpenAI của Google. Tương đương ChatOpenAI/ChatGoogleGenerativeAI của Python.
type OpenAICompat struct {
	BaseURL     string
	APIKey      string
	Model       string
	Temperature float64
	MaxTokens   int
	Timeout     time.Duration
	MaxRetries  int
	ExtraBody   map[string]any
	Client      *http.Client
	tools       []*schema.ToolInfo
}

var _ model.ToolCallingChatModel = (*OpenAICompat)(nil)

// ModelName trả tên model để ghi vào trace (model nào thật sự trả lời lượt chat).
func (m *OpenAICompat) ModelName() string { return m.Model }

// WithTools trả bản sao gắn tool (không đổi model gốc).
func (m *OpenAICompat) WithTools(tools []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	cp := *m
	cp.tools = tools
	return &cp, nil
}

// Stream không dùng: Agent chỉ phát câu trả lời đã qua Guardrail.
func (m *OpenAICompat) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

type oaMessage struct {
	Role       string       `json:"role"`
	Content    any          `json:"content"`
	ToolCalls  []oaToolCall `json:"tool_calls,omitempty"`
	ToolCallID string       `json:"tool_call_id,omitempty"`
	Name       string       `json:"name,omitempty"`
}

type oaToolCall struct {
	ID       string `json:"id"`
	Type     string `json:"type"`
	Function struct {
		Name      string `json:"name"`
		Arguments string `json:"arguments"`
	} `json:"function"`
	ExtraContent map[string]any `json:"extra_content,omitempty"`
}

func toOpenAI(msgs []*schema.Message) []oaMessage {
	out := make([]oaMessage, 0, len(msgs))
	for _, m := range msgs {
		om := oaMessage{Role: string(m.Role), Content: m.Content}
		if len(m.UserInputMultiContent) > 0 {
			var parts []map[string]any
			for _, p := range m.UserInputMultiContent {
				switch p.Type {
				case schema.ChatMessagePartTypeText:
					parts = append(parts, map[string]any{"type": "text", "text": p.Text})
				case schema.ChatMessagePartTypeImageURL:
					if p.Image != nil && p.Image.URL != nil {
						parts = append(parts, map[string]any{"type": "image_url", "image_url": map[string]any{"url": *p.Image.URL}})
					}
				}
			}
			om.Content = parts
		}
		if m.Role == schema.Assistant && len(m.ToolCalls) > 0 {
			for _, tc := range m.ToolCalls {
				var c oaToolCall
				c.ID, c.Type = tc.ID, "function"
				c.Function.Name, c.Function.Arguments = tc.Function.Name, tc.Function.Arguments
				if ec, ok := tc.Extra["extra_content"].(map[string]any); ok && len(ec) > 0 {
					c.ExtraContent = ec
				}
				om.ToolCalls = append(om.ToolCalls, c)
			}
			if m.Content == "" {
				om.Content = nil
			}
		}
		if m.Role == schema.Tool {
			om.ToolCallID = m.ToolCallID
		}
		out = append(out, om)
	}
	return out
}

type oaResponse struct {
	Choices []struct {
		Message struct {
			Content   any          `json:"content"`
			ToolCalls []oaToolCall `json:"tool_calls"`
		} `json:"message"`
	} `json:"choices"`
}

// RetryableError đánh dấu lỗi có thể thử lại/chuyển model dự phòng.
type RetryableError struct{ Err error }

func (e *RetryableError) Error() string { return e.Err.Error() }
func (e *RetryableError) Unwrap() error { return e.Err }

// Generate gọi model một lần (kèm retry như max_retries của LangChain cho 408/409/429/5xx/mạng).
func (m *OpenAICompat) Generate(ctx context.Context, in []*schema.Message, _ ...model.Option) (*schema.Message, error) {
	body := map[string]any{"model": m.Model, "messages": toOpenAI(in), "temperature": m.Temperature}
	if m.MaxTokens > 0 {
		body["max_tokens"] = m.MaxTokens
	}
	if len(m.tools) > 0 {
		var tools []map[string]any
		for _, t := range m.tools {
			params, _ := t.ParamsOneOf.ToJSONSchema()
			tools = append(tools, map[string]any{"type": "function", "function": map[string]any{
				"name": t.Name, "description": t.Desc, "parameters": params}})
		}
		body["tools"] = tools
	}
	for k, v := range m.ExtraBody {
		body[k] = v
	}
	raw, _ := json.Marshal(body)
	var lastErr error
	for attempt := 0; attempt <= m.MaxRetries; attempt++ {
		if attempt > 0 {
			select {
			case <-time.After(time.Duration(attempt) * 500 * time.Millisecond):
			case <-ctx.Done():
				return nil, ctx.Err()
			}
		}
		msg, err := m.once(ctx, raw)
		if err == nil {
			return msg, nil
		}
		lastErr = err
		var re *RetryableError
		if !errors.As(err, &re) {
			return nil, err
		}
	}
	return nil, lastErr
}

var defaultLLMHTTPClient = &http.Client{
	Transport: &http.Transport{
		Proxy:                 http.ProxyFromEnvironment,
		MaxIdleConns:          64,
		MaxIdleConnsPerHost:   16,
		IdleConnTimeout:       90 * time.Second,
		TLSHandshakeTimeout:   10 * time.Second,
		ExpectContinueTimeout: 1 * time.Second,
	},
}

func (m *OpenAICompat) once(ctx context.Context, raw []byte) (*schema.Message, error) {
	cctx, cancel := context.WithTimeout(ctx, m.Timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(cctx, http.MethodPost, strings.TrimRight(m.BaseURL, "/")+"/chat/completions", bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+m.APIKey)
	client := m.Client
	if client == nil {
		client = defaultLLMHTTPClient
	}
	resp, err := client.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, &RetryableError{err}
	}
	defer resp.Body.Close()
	data, _ := io.ReadAll(io.LimitReader(resp.Body, 8<<20))
	if resp.StatusCode >= 400 {
		snippet := strings.TrimSpace(string(data))
		if len(snippet) > 300 {
			snippet = snippet[:300]
		}
		if m.APIKey != "" {
			snippet = strings.ReplaceAll(snippet, m.APIKey, "[REDACTED]")
		}
		slog.Warn("llm provider returned error", "model", m.Model, "status", resp.StatusCode, "detail", snippet)
		e := fmt.Errorf("%s HTTP %d", m.Model, resp.StatusCode)
		if resp.StatusCode == 408 || resp.StatusCode == 409 || resp.StatusCode == 429 || resp.StatusCode >= 500 {
			return nil, &RetryableError{e}
		}
		return nil, e
	}
	var out oaResponse
	if err := json.Unmarshal(data, &out); err != nil || len(out.Choices) == 0 {
		return nil, fmt.Errorf("%s: phản hồi không hợp lệ", m.Model)
	}
	c := out.Choices[0].Message
	msg := &schema.Message{Role: schema.Assistant, Content: ExtractText(c.Content)}
	for _, tc := range c.ToolCalls {
		var extra map[string]any
		if len(tc.ExtraContent) > 0 {
			extra = map[string]any{"extra_content": tc.ExtraContent}
		}
		msg.ToolCalls = append(msg.ToolCalls, schema.ToolCall{ID: tc.ID, Type: "function",
			Function: schema.FunctionCall{Name: tc.Function.Name, Arguments: tc.Function.Arguments}, Extra: extra})
	}
	return msg, nil
}

// ExtractText port _extract_text: nối các khối text của content dạng list.
func ExtractText(content any) string {
	switch c := content.(type) {
	case nil:
		return ""
	case string:
		return c
	case []any:
		var parts []string
		for _, it := range c {
			switch x := it.(type) {
			case map[string]any:
				if x["type"] == "text" {
					parts = append(parts, fmt.Sprint(valueOr(x["text"], "")))
				}
			case string:
				parts = append(parts, x)
			}
		}
		return strings.Join(parts, "\n")
	}
	return fmt.Sprint(content)
}

// ---- Chuỗi dự phòng (with_fallbacks) ----

const defaultFallbackCooldown = 45 * time.Second

var fallbackInitMu sync.Mutex

type fallbackState struct {
	mu            sync.Mutex
	cooldownUntil []time.Time
}

// Fallback thử lần lượt từng model, chuyển model kế khi lỗi (như Runnable.with_fallbacks)
// và tạm ngắt model vừa lỗi trong một khoảng Cooldown để các lượt/bước kế bỏ qua độ trễ retry.
type Fallback struct {
	Models   []model.ToolCallingChatModel
	Cooldown time.Duration
	state    *fallbackState
}

func (f *Fallback) ensureState() *fallbackState {
	fallbackInitMu.Lock()
	defer fallbackInitMu.Unlock()
	if f.state == nil {
		f.state = &fallbackState{}
	}
	return f.state
}

func (f *Fallback) cooldownDuration() time.Duration {
	if f.Cooldown > 0 {
		return f.Cooldown
	}
	return defaultFallbackCooldown
}

func (f *Fallback) isCooledDown(idx int, now time.Time) bool {
	st := f.ensureState()
	st.mu.Lock()
	defer st.mu.Unlock()
	return idx >= 0 && idx < len(st.cooldownUntil) && now.Before(st.cooldownUntil[idx])
}

func (f *Fallback) markCooldown(idx int, until time.Time) {
	st := f.ensureState()
	st.mu.Lock()
	defer st.mu.Unlock()
	if idx < 0 {
		return
	}
	if len(st.cooldownUntil) <= idx {
		grown := make([]time.Time, idx+1)
		copy(grown, st.cooldownUntil)
		st.cooldownUntil = grown
	}
	st.cooldownUntil[idx] = until
}

func (f *Fallback) clearCooldown(idx int) {
	st := f.ensureState()
	st.mu.Lock()
	defer st.mu.Unlock()
	if idx >= 0 && idx < len(st.cooldownUntil) {
		st.cooldownUntil[idx] = time.Time{}
	}
}

// WithTools gắn tool cho mọi model trong chuỗi, giữ nguyên trạng thái circuit breaker.
func (f *Fallback) WithTools(tools []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	out := &Fallback{Cooldown: f.Cooldown, state: f.ensureState()}
	for _, m := range f.Models {
		mm, err := m.WithTools(tools)
		if err != nil {
			return nil, err
		}
		out.Models = append(out.Models, mm)
	}
	return out, nil
}

// Generate thử từng model; model đang trong cooldown được bỏ qua ở lượt đầu và chỉ thử lại
// nếu toàn bộ model dự phòng đều thất bại.
func (f *Fallback) Generate(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	var lastErr error
	var skipped []int
	now := time.Now()
	cd := f.cooldownDuration()
	for i, m := range f.Models {
		if f.isCooledDown(i, now) {
			skipped = append(skipped, i)
			continue
		}
		msg, err := m.Generate(ctx, in, opts...)
		if err == nil {
			f.clearCooldown(i)
			return tagModel(msg, m), nil
		}
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		f.markCooldown(i, time.Now().Add(cd))
		lastErr = err
	}
	for _, i := range skipped {
		msg, err := f.Models[i].Generate(ctx, in, opts...)
		if err == nil {
			f.clearCooldown(i)
			return tagModel(msg, f.Models[i]), nil
		}
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		lastErr = err
	}
	return nil, lastErr
}

// modelNamer là model báo được tên của mình (OpenAICompat).
type modelNamer interface{ ModelName() string }

// tagModel ghi tên model đã trả lời vào Extra["model"] để lưu trace.
func tagModel(msg *schema.Message, m model.ToolCallingChatModel) *schema.Message {
	n, ok := m.(modelNamer)
	if msg == nil || !ok || n.ModelName() == "" {
		return msg
	}
	if msg.Extra == nil {
		msg.Extra = map[string]any{}
	}
	msg.Extra["model"] = n.ModelName()
	return msg
}

// TurnModel trả tên model của tin trợ lý gần nhất có ghi model trong lượt ("" nếu không rõ, vd mock).
func TurnModel(msgs []*schema.Message) string {
	for i := len(msgs) - 1; i >= 0; i-- {
		if m := msgs[i]; m != nil && m.Role == schema.Assistant {
			if name, ok := m.Extra["model"].(string); ok && name != "" {
				return name
			}
		}
	}
	return ""
}

// Stream không dùng.
func (f *Fallback) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := f.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

// ---- MockLLM (be/app/agent/llm.py::MockLLM) ----

var (
	imageTagRE       = regexp.MustCompile(`\n?\[ĐÍNH KÈM ẢNH:\s*image_ref=([^\]]+)\]`)
	imageDHRE        = regexp.MustCompile(`(?i)DH[-_]?(\d+)`)
	receiptKeywords  = []string{"bill", "biên lai", "chuyển khoản", "thanh toán", "receipt"}
	textToolCallRE   = regexp.MustCompile(`(?s)(?:<tool_call>\s*)?([A-Za-z_]\w*)\s*((?:<arg_key>.*?</arg_key>\s*<arg_value>.*?</arg_value>\s*)*)</tool_call>`)
	textToolArgRE    = regexp.MustCompile(`(?s)<arg_key>(.*?)</arg_key>\s*<arg_value>(.*?)</arg_value>`)
	toolMarkupRE     = regexp.MustCompile(`</?(?:tool_call|arg_key|arg_value)>`)
	argSchemasOnce   sync.Once
	cachedArgSchemas map[string]map[string]map[string]any
)

// VisionTurnHint nhắc ngắn ngay cạnh ảnh lượt hiện tại (chỉ gửi LLM, không lưu DB; khớp PR #50).
const VisionTurnHint = "[HƯỚNG DẪN NỘI BỘ – không nhắc lại cho khách] Xác định loại ảnh và gọi tool TRƯỚC khi trả " +
	"lời: biên lai chuyển khoản → `verify_payment_receipt`; danh sách mua sắm → " +
	"`search_products` rồi `calculate_quote`; góc bàn/setup làm việc, thiết bị, dây cáp, củ sạc " +
	"→ `search_products` với từ khóa các món nên nâng cấp (kể cả khi khách không nói nhu cầu); " +
	"thiết bị đã mua bị lỗi → `search_faq`; ảnh hoàn toàn không liên quan công nghệ → chỉ mô tả " +
	"ngắn và hỏi nhu cầu."

const recoveryFallbackText = "Dạ em chưa xử lý được yêu cầu này, anh/chị mô tả thêm giúp em một chút nhé."

func toolArgSchemas() map[string]map[string]map[string]any {
	argSchemasOnce.Do(func() {
		cachedArgSchemas = map[string]map[string]map[string]any{}
		var raw map[string]struct {
			Schema map[string]any `json:"schema"`
		}
		if json.Unmarshal([]byte(toolSchemasJSON), &raw) != nil {
			return
		}
		for toolName, entry := range raw {
			resolved := openAIParams(entry.Schema)
			props, _ := resolved["properties"].(map[string]any)
			pm := map[string]map[string]any{}
			for k, v := range props {
				if m, ok := v.(map[string]any); ok {
					pm[k] = m
				}
			}
			cachedArgSchemas[toolName] = pm
		}
	})
	return cachedArgSchemas
}

func schemaTypes(prop map[string]any) map[string]bool {
	out := map[string]bool{}
	if prop == nil {
		return out
	}
	switch t := prop["type"].(type) {
	case string:
		out[t] = true
	case []any:
		for _, it := range t {
			if s, ok := it.(string); ok {
				out[s] = true
			}
		}
	}
	for _, key := range []string{"anyOf", "oneOf"} {
		if opts, ok := prop[key].([]any); ok {
			for _, opt := range opts {
				if om, ok := opt.(map[string]any); ok {
					for k := range schemaTypes(om) {
						out[k] = true
					}
				}
			}
		}
	}
	if _, hasItems := prop["items"]; hasItems {
		out["array"] = true
	} else if _, hasRef := prop["$ref"]; hasRef {
		out["object"] = true
	}
	delete(out, "null")
	return out
}

func schemaAllowsNull(prop map[string]any) bool {
	if prop == nil {
		return false
	}
	switch t := prop["type"].(type) {
	case string:
		if t == "null" {
			return true
		}
	case []any:
		for _, it := range t {
			if s, ok := it.(string); ok && s == "null" {
				return true
			}
		}
	}
	for _, key := range []string{"anyOf", "oneOf"} {
		if opts, ok := prop[key].([]any); ok {
			for _, opt := range opts {
				if om, ok := opt.(map[string]any); ok && schemaAllowsNull(om) {
					return true
				}
			}
		}
	}
	return false
}

func parseTextToolValue(raw string, prop map[string]any) any {
	val := strings.TrimSpace(raw)
	if strings.EqualFold(val, "null") && schemaAllowsNull(prop) {
		return nil
	}
	types := schemaTypes(prop)
	onlyString := len(types) == 1 && types["string"]
	startsComposite := strings.HasPrefix(val, "[") || strings.HasPrefix(val, "{")
	if len(types) == 0 || onlyString || (types["string"] && !startsComposite) {
		return val
	}
	if strings.EqualFold(val, "null") || strings.EqualFold(val, "none") {
		return nil
	}
	if types["boolean"] {
		if strings.EqualFold(val, "true") {
			return true
		}
		if strings.EqualFold(val, "false") {
			return false
		}
	}
	var parsed any
	dec := json.NewDecoder(strings.NewReader(val))
	dec.UseNumber()
	if err := dec.Decode(&parsed); err != nil || dec.More() {
		return val
	}
	return parsed
}

// RecoverTextToolCalls chuyển lời gọi tool dạng chữ (<arg_key>...</tool_call>) của GLM sang ToolCalls chuẩn
// và luôn dọn sạch thẻ markup khỏi câu trả lời gửi khách (port recover_text_tool_calls PR #50).
func RecoverTextToolCalls(msg *schema.Message, newID func() string) *schema.Message {
	if msg == nil || msg.Role != schema.Assistant || len(msg.ToolCalls) > 0 {
		return msg
	}
	text := MessageText(msg)
	if !strings.Contains(text, "</tool_call>") && !toolMarkupRE.MatchString(text) {
		return msg
	}
	allSchemas := toolArgSchemas()
	var calls []schema.ToolCall
	var stripped strings.Builder
	lastEnd := 0
	for _, idx := range textToolCallRE.FindAllStringSubmatchIndex(text, -1) {
		fullMatch := text[idx[0]:idx[1]]
		toolName := text[idx[2]:idx[3]]
		argsBlock := text[idx[4]:idx[5]]
		hasExplicitMarkup := strings.HasPrefix(strings.TrimSpace(fullMatch), "<tool_call>") || strings.Contains(argsBlock, "<arg_key>")
		if Tools[toolName] == nil && !hasExplicitMarkup {
			continue
		}
		stripped.WriteString(text[lastEnd:idx[0]])
		lastEnd = idx[1]
		if Tools[toolName] == nil {
			continue
		}
		propSchemas := allSchemas[toolName]
		args := map[string]any{}
		for _, kv := range textToolArgRE.FindAllStringSubmatch(argsBlock, -1) {
			argName := strings.TrimSpace(kv[1])
			args[argName] = parseTextToolValue(kv[2], propSchemas[argName])
		}
		rawArgs, _ := marshalNoEscape(args)
		id := "recovered-" + newHex(6)
		if newID != nil {
			id = newID()
		}
		calls = append(calls, schema.ToolCall{
			ID:   id,
			Type: "function",
			Function: schema.FunctionCall{
				Name:      toolName,
				Arguments: string(rawArgs),
			},
		})
	}
	stripped.WriteString(text[lastEnd:])
	remaining := strings.TrimSpace(toolMarkupRE.ReplaceAllString(stripped.String(), ""))
	if len(calls) > 0 {
		return &schema.Message{Role: schema.Assistant, Content: remaining, ToolCalls: calls}
	}
	if remaining == "" {
		remaining = recoveryFallbackText
	}
	return schema.AssistantMessage(remaining, nil)
}

// Mock là model giả lập xác định, không gọi mạng.
type Mock struct{ IDGen func() string }

// WithTools giữ nguyên.
func (m *Mock) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) { return m, nil }

// Stream không dùng.
func (m *Mock) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

func (m *Mock) id() string {
	if m.IDGen != nil {
		return m.IDGen()
	}
	return "mock-" + newHex(4)
}

func toolCallMsg(id, name string, args map[string]any) *schema.Message {
	raw, _ := json.Marshal(args)
	return &schema.Message{Role: schema.Assistant, ToolCalls: []schema.ToolCall{{ID: id, Type: "function",
		Function: schema.FunctionCall{Name: name, Arguments: string(raw)}}}}
}

// HasImageContent port has_image_content.
func HasImageContent(m *schema.Message) bool {
	for _, p := range m.UserInputMultiContent {
		if p.Type == schema.ChatMessagePartTypeImageURL {
			return true
		}
	}
	if ref, _ := m.Extra["image_ref"].(string); strings.TrimSpace(ref) != "" {
		return true
	}
	return imageTagRE.MatchString(MessageText(m))
}

// MessageText trả phần chữ của message (gộp các khối text như _extract_text).
func MessageText(m *schema.Message) string {
	if len(m.UserInputMultiContent) > 0 {
		var parts []string
		for _, p := range m.UserInputMultiContent {
			if p.Type == schema.ChatMessagePartTypeText {
				parts = append(parts, p.Text)
			}
		}
		return strings.Join(parts, "\n")
	}
	return m.Content
}

func extractOrderCodeFromImage(text, ref string) string {
	mm := imageDHRE.FindStringSubmatch(text)
	if mm == nil {
		mm = imageDHRE.FindStringSubmatch(ref)
	}
	if mm == nil {
		return ""
	}
	if len(mm[1]) <= 4 {
		var n int
		fmt.Sscanf(mm[1], "%d", &n)
		return fmt.Sprintf("DH-%04d", n)
	}
	return "DH-" + mm[1]
}

func activeTurnHasImage(msgs []*schema.Message) bool {
	for i := len(msgs) - 1; i >= 0; i-- {
		if msgs[i].Role == schema.User {
			if strings.HasPrefix(MessageText(msgs[i]), "[HỆ THỐNG") {
				continue
			}
			return HasImageContent(msgs[i])
		}
	}
	return false
}

// Generate trả lời xác định theo tin nhắn cuối.
func (m *Mock) Generate(_ context.Context, msgs []*schema.Message, _ ...model.Option) (*schema.Message, error) {
	if len(msgs) == 0 {
		return schema.AssistantMessage("[MOCK] Xin chào anh/chị, em có thể hỗ trợ gì hôm nay ạ?", nil), nil
	}
	last := msgs[len(msgs)-1]
	switch last.Role {
	case schema.User:
		text := MessageText(last)
		if strings.HasPrefix(text, "[HỆ THỐNG KIỂM DUYỆT]") {
			return schema.AssistantMessage("[MOCK] Dạ em đang kiểm tra lại thông tin chính xác từ kho ạ.", nil), nil
		}
		if HasImageContent(last) {
			ref := "uploaded"
			if r, _ := last.Extra["image_ref"].(string); r != "" {
				ref = r
			} else if mm := imageTagRE.FindStringSubmatch(text); mm != nil {
				ref = strings.TrimSpace(mm[1])
			}
			clean := strings.TrimSpace(imageTagRE.ReplaceAllString(strings.ReplaceAll(text, VisionTurnHint, ""), ""))
			hint := strings.ToLower(clean + " " + ref)
			for _, kw := range receiptKeywords {
				if strings.Contains(hint, kw) {
					if code := extractOrderCodeFromImage(clean, ref); code != "" {
						return toolCallMsg(m.id(), "verify_payment_receipt", map[string]any{"order_code": code, "image_ref": ref}), nil
					}
					return schema.AssistantMessage("[MOCK][VISION] Dạ em đã nhận được ảnh biên lai chuyển khoản. "+
						"Anh/chị cho em xin mã đơn hàng (ví dụ DH-0005) để em đối chiếu ạ.", nil), nil
				}
			}
			query := clean
			if clean == "" || clean == "Nhờ shop xem giúp mình ảnh đính kèm này ạ." {
				query = "bàn phím cơ chuột hub USB-C giá đỡ"
			}
			return toolCallMsg(m.id(), "search_products", map[string]any{"query": query}), nil
		}
		return toolCallMsg(m.id(), "search_products", map[string]any{"query": text}), nil
	case schema.Tool:
		var payload map[string]any
		_ = json.Unmarshal([]byte(last.Content), &payload)
		vision := activeTurnHasImage(msgs)
		if last.ToolName == "verify_payment_receipt" {
			detail := fmt.Sprint(valueOr(payload["message"], valueOr(payload["error"], fmt.Sprintf(
				"Đã kiểm tra biên lai cho đơn %v.", valueOr(payload["order_code"], "")))))
			return schema.AssistantMessage("[MOCK][VISION] "+detail, nil), nil
		}
		if items, _ := payload["items"].([]any); len(items) > 0 {
			var parts []string
			for _, it := range items {
				if mm, ok := it.(map[string]any); ok && store_truthy(mm["name"]) && store_truthy(mm["sku"]) {
					parts = append(parts, fmt.Sprintf("%v (%v)", mm["name"], mm["sku"]))
				}
			}
			if len(parts) > 0 {
				prefix := "[MOCK] Em tìm thấy: "
				if vision {
					prefix = "[MOCK][VISION] Qua ảnh đính kèm, em tìm thấy: "
				}
				return schema.AssistantMessage(prefix+strings.Join(parts, ", "), nil), nil
			}
		}
		prefix := "[MOCK] "
		if vision {
			prefix = "[MOCK][VISION] "
		}
		return schema.AssistantMessage(prefix+"Em chưa tìm thấy sản phẩm phù hợp trong kho hiện tại ạ.", nil), nil
	}
	return schema.AssistantMessage("[MOCK] Em sẵn sàng hỗ trợ anh/chị tư vấn và đặt hàng ạ.", nil), nil
}

func store_truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case string:
		return x != ""
	case bool:
		return x
	}
	return true
}

// ---- Cấu hình model theo llm.py ----

// LLMConfig là phần cấu hình model.
type LLMConfig struct {
	Mock                                 bool
	GLMAPIKey, GLMBaseURL, GLMModel      string
	GLMThinking                          bool
	GLMVisionModel, GLMVisionBackupModel string
	GoogleAPIKey, GeminiModel, GeminiURL string
	Timeout, VisionTimeout               time.Duration
	MaxRetries                           int
}

func thinking(enabled bool) map[string]any {
	t := "disabled"
	if enabled {
		t = "enabled"
	}
	return map[string]any{"thinking": map[string]any{"type": t}}
}

func geminiExtraBody(modelName string, enableThinking bool) map[string]any {
	if enableThinking {
		return nil
	}
	lower := strings.ToLower(strings.TrimSpace(modelName))
	if strings.HasPrefix(lower, "gemini-2.5-flash") {
		return map[string]any{"reasoning_effort": "none"}
	}
	if strings.HasPrefix(lower, "gemini-2.5-pro") || strings.HasPrefix(lower, "gemini-3") {
		return map[string]any{"reasoning_effort": "low"}
	}
	return nil
}

func maxTokensFor(enableThinking bool, extra map[string]any, limit int) int {
	if enableThinking || limit <= 0 {
		return 0
	}
	if extra != nil && extra["reasoning_effort"] == "low" {
		return 0
	}
	return limit
}

func applyFastFailoverRetries(cands []model.ToolCallingChatModel) {
	if len(cands) <= 1 {
		return
	}
	for i := 0; i < len(cands)-1; i++ {
		if oa, ok := cands[i].(*OpenAICompat); ok {
			oa.MaxRetries = 0
		}
	}
}

func (c LLMConfig) geminiURL() string {
	if c.GeminiURL != "" {
		return c.GeminiURL
	}
	return "https://generativelanguage.googleapis.com/v1beta/openai/"
}

// TextModel port get_llm: GLM chính, Gemini dự phòng; không có key → mock.
func (c LLMConfig) TextModel() model.ToolCallingChatModel {
	if c.Mock {
		return &Mock{}
	}
	var cands []model.ToolCallingChatModel
	if c.GLMAPIKey != "" {
		cands = append(cands, &OpenAICompat{BaseURL: c.GLMBaseURL, APIKey: c.GLMAPIKey, Model: c.GLMModel, Temperature: 0.2,
			MaxTokens: maxTokensFor(c.GLMThinking, nil, 1200), Timeout: c.Timeout, MaxRetries: c.MaxRetries, ExtraBody: thinking(c.GLMThinking)})
	}
	if c.GoogleAPIKey != "" {
		gemExtra := geminiExtraBody(c.GeminiModel, c.GLMThinking)
		cands = append(cands, &OpenAICompat{BaseURL: c.geminiURL(), APIKey: c.GoogleAPIKey, Model: c.GeminiModel,
			Temperature: 0.2, MaxTokens: maxTokensFor(c.GLMThinking, gemExtra, 1200), Timeout: c.Timeout, MaxRetries: c.MaxRetries,
			ExtraBody: gemExtra})
	}
	applyFastFailoverRetries(cands)
	return pick(cands)
}

func pick(cands []model.ToolCallingChatModel) model.ToolCallingChatModel {
	switch len(cands) {
	case 0:
		return &Mock{}
	case 1:
		return cands[0]
	}
	return &Fallback{Models: cands, Cooldown: defaultFallbackCooldown, state: &fallbackState{}}
}

func (c LLMConfig) visionCandidates(temperature float64, disableThinking bool) []model.ToolCallingChatModel {
	var cands []model.ToolCallingChatModel
	primary := strings.TrimSpace(c.GLMVisionModel)
	if primary == "" {
		primary = c.GLMModel
	}
	think := !disableThinking && c.GLMThinking
	tokenCap := 1200
	if disableThinking {
		tokenCap = 512
	}
	if c.GLMAPIKey != "" {
		cands = append(cands, &OpenAICompat{BaseURL: c.GLMBaseURL, APIKey: c.GLMAPIKey, Model: primary, Temperature: temperature,
			MaxTokens: maxTokensFor(think, nil, tokenCap), Timeout: c.VisionTimeout, MaxRetries: c.MaxRetries, ExtraBody: thinking(think)})
	}
	if c.GoogleAPIKey != "" {
		gemExtra := geminiExtraBody(c.GeminiModel, think)
		cands = append(cands, &OpenAICompat{BaseURL: c.geminiURL(), APIKey: c.GoogleAPIKey, Model: c.GeminiModel,
			Temperature: temperature, MaxTokens: maxTokensFor(think, gemExtra, tokenCap), Timeout: c.VisionTimeout, MaxRetries: c.MaxRetries,
			ExtraBody: gemExtra})
	}
	backup := strings.TrimSpace(c.GLMVisionBackupModel)
	if c.GLMAPIKey != "" && backup != "" && backup != primary {
		cands = append(cands, &OpenAICompat{BaseURL: c.GLMBaseURL, APIKey: c.GLMAPIKey, Model: backup, Temperature: temperature,
			MaxTokens: tokenCap, Timeout: c.VisionTimeout, MaxRetries: c.MaxRetries, ExtraBody: thinking(false)})
	}
	applyFastFailoverRetries(cands)
	return cands
}

// VisionModel port get_vision_llm.
func (c LLMConfig) VisionModel() model.ToolCallingChatModel {
	if c.Mock {
		return &Mock{}
	}
	return pick(c.visionCandidates(0.2, false))
}

// ReceiptOCRModel port get_receipt_ocr_llm (nil nếu mock/không có key).
func (c LLMConfig) ReceiptOCRModel() model.ToolCallingChatModel {
	if c.Mock {
		return nil
	}
	cands := c.visionCandidates(0, true)
	if len(cands) == 0 {
		return nil
	}
	return pick(cands)
}
