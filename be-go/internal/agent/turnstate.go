package agent

import "time"

const (
	// TurnStateVersion định danh schema phiên bản của trạng thái bền (§04, §08).
	TurnStateVersion = 1
	// MaxToolCallsPerTurn giữ bất biến tối đa 6 tool call mỗi lượt chat như Python (§08).
	MaxToolCallsPerTurn = 6
)

// SourceKind phân loại nguồn gốc dữ liệu đầu vào để tránh prompt injection nâng quyền (§08).
type SourceKind string

const (
	SourceUser   SourceKind = "user"
	SourceRAG    SourceKind = "rag"
	SourceVision SourceKind = "vision"
	SourceTool   SourceKind = "tool"
)

// TaggedContent gắn nhãn nguồn rõ ràng cho từng mẩu thông tin đưa vào ngữ cảnh.
type TaggedContent struct {
	Source SourceKind `json:"source"`
	Text   string     `json:"text"`
}

// VerifiedIdentity chỉ chứa bằng chứng danh tính do server xác minh, không lấy từ lời khai LLM (§04, §08).
type VerifiedIdentity struct {
	CustomerID         *int64          `json:"customer_id,omitempty"`
	VerifiedOrderCodes map[string]bool `json:"verified_order_codes,omitempty"`
	VerifiedPhones     map[string]bool `json:"verified_phones,omitempty"`
}

// QuoteSnapshot lưu báo giá đã tính ở Backend để đối chiếu trước khi cho phép tạo đơn (§08, §10).
type QuoteSnapshot struct {
	Items               map[string]int `json:"items"`
	TotalVND            int64          `json:"total_vnd"`
	PaymentMethod       string         `json:"payment_method"`
	ConfirmedInPrevTurn bool           `json:"confirmed_in_prev_turn"`
}

// ToolRecord ghi nhận kết quả thực thi từng tool trong lượt/phiên để chạy 5 chốt Guardrails (§08).
type ToolRecord struct {
	Name   string         `json:"name"`
	OK     bool           `json:"ok"`
	Output map[string]any `json:"output"`
}

// TurnCounters tách riêng bộ đếm tool call, retry model và retry guardrail (§08).
type TurnCounters struct {
	ToolCalls        int `json:"tool_calls"`
	ModelRetries     int `json:"model_retries"`
	GuardrailRetries int `json:"guardrail_retries"`
}

// TurnState gom toàn bộ trạng thái một lượt xử lý và tách khỏi tầng HTTP/SSE (§04, §08).
type TurnState struct {
	Version     int              `json:"version"`
	SessionID   string           `json:"session_id"`
	TurnID      string           `json:"turn_id"`
	Stage       string           `json:"stage"`
	Identity    VerifiedIdentity `json:"identity"`
	Quote       *QuoteSnapshot   `json:"quote,omitempty"`
	Inputs      []TaggedContent  `json:"inputs,omitempty"`
	ToolRecords []ToolRecord     `json:"tool_records,omitempty"`
	Artifacts   []map[string]any `json:"artifacts,omitempty"`
	Counters    TurnCounters     `json:"counters"`
	Deadline    time.Time        `json:"deadline"`
}

// NewTurnState khởi tạo TurnState chuẩn với version, hạn mức thời gian và map rỗng an toàn.
func NewTurnState(sessionID, turnID string, timeout time.Duration) *TurnState {
	if timeout <= 0 {
		timeout = 30 * time.Second
	}
	return &TurnState{
		Version:   TurnStateVersion,
		SessionID: sessionID,
		TurnID:    turnID,
		Stage:     "consult",
		Identity: VerifiedIdentity{
			VerifiedOrderCodes: make(map[string]bool),
			VerifiedPhones:     make(map[string]bool),
		},
		Deadline: time.Now().UTC().Add(timeout),
	}
}
