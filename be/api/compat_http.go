package api

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const (
	MaxChatBodyBytes  = 64 * 1024
	MaxMessageRunes   = 4000
	MaxSessionIDRunes = 128
	MaxImageRefRunes  = 128
	MaxDemoCodeBytes  = 128
)

// ValidationErrorItem tái tạo đúng cấu trúc phần tử lỗi 422 kiểu Pydantic cho Frontend (§05, D2).
type ValidationErrorItem struct {
	Type  string         `json:"type"`
	Loc   []any          `json:"loc"`
	Msg   string         `json:"msg"`
	Input any            `json:"input"`
	Ctx   map[string]any `json:"ctx,omitempty"`
}

// ChatStreamPayload là body JSON của POST /api/chat/stream (và spike SSE).
type ChatStreamPayload struct {
	SessionID string  `json:"session_id"`
	Message   string  `json:"message"`
	ImageRef  *string `json:"image_ref,omitempty"`
	// InterFrameDelayMs chỉ dùng cho route /api/_spike/sse ở profile test/spike để đo flush frame đầu (§17).
	InterFrameDelayMs int `json:"inter_frame_delay_ms,omitempty"`
}

// WriteJSON ghi JSON UTF-8 không escape ký tự HTML kèm mã HTTP tương ứng.
func WriteJSON(w http.ResponseWriter, status int, payload any) {
	raw, err := marshalUnescaped(payload)
	if err != nil {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = io.WriteString(w, "Internal Server Error")
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Content-Length", strconv.Itoa(len(raw)))
	w.WriteHeader(status)
	_, _ = w.Write(raw)
}

// WriteDetailError trả lỗi nghiệp vụ dạng {"detail": "<chuỗi tiếng Việt>"} khớp FastAPI HTTPException.
func WriteDetailError(w http.ResponseWriter, status int, detail string, extraHeaders map[string]string) {
	for k, v := range extraHeaders {
		w.Header().Set(k, v)
	}
	WriteJSON(w, status, map[string]string{"detail": detail})
}

// WriteValidationError trả lỗi 422 dạng {"detail": [...]} khớp Pydantic ValidationError.
func WriteValidationError(w http.ResponseWriter, items []ValidationErrorItem) {
	WriteJSON(w, http.StatusUnprocessableEntity, map[string]any{"detail": items})
}

// ReadBoundedBody đọc body tối đa maxBytes kể cả khi chunked không có Content-Length (§06).
func ReadBoundedBody(r *http.Request, maxBytes int64) ([]byte, bool, error) {
	if r.ContentLength > maxBytes {
		return nil, true, nil
	}
	limited := io.LimitReader(r.Body, maxBytes+1)
	data, err := io.ReadAll(limited)
	if err != nil {
		return nil, false, err
	}
	if int64(len(data)) > maxBytes {
		return nil, true, nil
	}
	return data, false, nil
}

// CheckDemoAccessCode đối chiếu hằng thời gian X-Demo-Access-Code trên SHA-256 digest (§06).
func CheckDemoAccessCode(r *http.Request, expected string) bool {
	if expected == "" {
		return true
	}
	values := r.Header.Values("X-Demo-Access-Code")
	if len(values) != 1 || len(values[0]) > MaxDemoCodeBytes {
		return false
	}
	ha := sha256.Sum256([]byte(values[0]))
	hb := sha256.Sum256([]byte(expected))
	return subtle.ConstantTimeCompare(ha[:], hb[:]) == 1
}

// ParseAndValidateChatPayload kiểm tra kích thước byte, UTF-8 và độ dài theo ký tự (rune) khớp ChatRequest (§06).
func ParseAndValidateChatPayload(raw []byte) (ChatStreamPayload, []ValidationErrorItem, error) {
	var payload ChatStreamPayload
	if err := json.Unmarshal(raw, &payload); err != nil {
		return payload, []ValidationErrorItem{{
			Type:  "json_invalid",
			Loc:   []any{"body"},
			Msg:   "JSON decode error",
			Input: string(raw),
		}}, nil
	}

	var errs []ValidationErrorItem
	rawSessionID := payload.SessionID
	trimmedSessionID := strings.TrimSpace(rawSessionID)
	sidRunes := utf8.RuneCountInString(trimmedSessionID)
	if sidRunes < 1 {
		errs = append(errs, ValidationErrorItem{
			Type:  "string_too_short",
			Loc:   []any{"body", "session_id"},
			Msg:   "String should have at least 1 character",
			Input: rawSessionID,
			Ctx:   map[string]any{"min_length": 1},
		})
	} else if utf8.RuneCountInString(rawSessionID) > MaxSessionIDRunes {
		errs = append(errs, ValidationErrorItem{
			Type:  "string_too_long",
			Loc:   []any{"body", "session_id"},
			Msg:   "String should have at most 128 characters",
			Input: rawSessionID,
			Ctx:   map[string]any{"max_length": MaxSessionIDRunes},
		})
	}
	payload.SessionID = trimmedSessionID

	msgRunes := utf8.RuneCountInString(payload.Message)
	if msgRunes > MaxMessageRunes {
		errs = append(errs, ValidationErrorItem{
			Type:  "string_too_long",
			Loc:   []any{"body", "message"},
			Msg:   "String should have at most 4000 characters",
			Input: payload.Message,
			Ctx:   map[string]any{"max_length": MaxMessageRunes},
		})
	}

	if payload.ImageRef != nil && utf8.RuneCountInString(*payload.ImageRef) > MaxImageRefRunes {
		errs = append(errs, ValidationErrorItem{
			Type:  "string_too_long",
			Loc:   []any{"body", "image_ref"},
			Msg:   "String should have at most 128 characters",
			Input: *payload.ImageRef,
			Ctx:   map[string]any{"max_length": MaxImageRefRunes},
		})
	}

	hasMsg := strings.TrimSpace(payload.Message) != ""
	hasImg := payload.ImageRef != nil && strings.TrimSpace(*payload.ImageRef) != ""
	if len(errs) == 0 && !hasMsg && !hasImg {
		errs = append(errs, ValidationErrorItem{
			Type: "value_error",
			Loc:  []any{"body"},
			Msg:  "Value error, Cần nhập nội dung tin nhắn hoặc đính kèm ảnh.",
			Input: map[string]any{
				"session_id": payload.SessionID,
				"message":    payload.Message,
			},
		})
	}

	return payload, errs, nil
}

// SSEWriter ghi từng frame UTF-8 và flush tức thì qua ResponseController / http.Flusher (§06).
type SSEWriter struct {
	mu    sync.Mutex
	w     http.ResponseWriter
	rc    *http.ResponseController
	flush func() error
}

// OpenSSE thiết lập đúng bộ header SSE chuẩn baseline và flush header ngay lập tức.
func OpenSSE(w http.ResponseWriter) (*SSEWriter, error) {
	rc := http.NewResponseController(w)
	flusher, hasFlusher := w.(http.Flusher)

	flushFn := func() error {
		if err := rc.Flush(); err == nil {
			return nil
		} else if !errors.Is(err, http.ErrNotSupported) {
			return err
		}
		if hasFlusher {
			flusher.Flush()
			return nil
		}
		return errors.New("response writer does not support streaming flush")
	}

	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	if err := flushFn(); err != nil {
		return nil, err
	}
	return &SSEWriter{w: w, rc: rc, flush: flushFn}, nil
}

// Send phát 1 frame SSE (`event: <name>\ndata: <json>\n\n`) và flush ngay xuống socket.
func (s *SSEWriter) Send(event string, data any) error {
	var buf strings.Builder
	raw, err := marshalUnescaped(data)
	if err != nil {
		return err
	}
	buf.WriteString("event: ")
	buf.WriteString(event)
	buf.WriteString("\ndata: ")
	buf.Write(raw)
	buf.WriteString("\n\n")

	return s.write(buf.String())
}

func (s *SSEWriter) write(frame string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, err := fmt.Fprint(s.w, frame); err != nil {
		return err
	}
	return s.flush()
}

// Ping gửi comment SSE giữ kết nối qua proxy (sse_starlette gửi ": ping" mỗi 15 giây).
func (s *SSEWriter) Ping() error {
	return s.write(": ping - " + time.Now().UTC().Format("2006-01-02 15:04:05.000000+00:00") + "\r\n\r\n")
}

// KeepAlive gửi Ping định kỳ tới khi ctx kết thúc hoặc stop được gọi.
func (s *SSEWriter) KeepAlive(done <-chan struct{}, every time.Duration) {
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		select {
		case <-done:
			return
		case <-t.C:
			if s.Ping() != nil {
				return
			}
		}
	}
}

func marshalUnescaped(v any) ([]byte, error) {
	var sb strings.Builder
	enc := json.NewEncoder(&sb)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	out := strings.TrimSuffix(sb.String(), "\n")
	return []byte(out), nil
}
