package api

import (
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"strconv"
	"strings"
)

// FieldKind là kiểu Pydantic cần mô phỏng cho một trường body.
type FieldKind int

const (
	KindStr FieldKind = iota
	KindInt
	KindIntOrStr // int | str | None
	KindAny
)

// Field mô tả một trường body JSON theo Pydantic: kiểu, bắt buộc, độ dài/giới hạn.
type Field struct {
	Name      string
	Kind      FieldKind
	Required  bool
	Nullable  bool
	MinLen    int
	MaxLen    int
	Ge, Le    *int64
	Gt        *int64
	NoBool    bool     // field_validator chặn bool (int field)
	Literals  []string // Literal["a","b"]
	BoolLabel string   // thông điệp ValueError của validator chặn bool
}

// Body là body JSON đã kiểm, giá trị đã ép kiểu (string, int64, nil hoặc any).
type Body map[string]any

// Str trả chuỗi hoặc nil.
func (b Body) Str(name string) *string {
	if v, ok := b[name].(string); ok {
		return &v
	}
	return nil
}

// StrOr trả chuỗi hoặc giá trị mặc định.
func (b Body) StrOr(name, def string) string {
	if v := b.Str(name); v != nil {
		return *v
	}
	return def
}

// Int trả số nguyên hoặc nil.
func (b Body) Int(name string) *int64 {
	if v, ok := b[name].(int64); ok {
		return &v
	}
	return nil
}

// Has cho biết trường có mặt trong body (kể cả null).
func (b Body) Has(name string) bool {
	_, ok := b[name]
	return ok
}

// ParseBody giải mã body JSON object và kiểm từng trường như Pydantic v2 ở chế độ lax.
func ParseBody(raw []byte, fields []Field) (Body, Errs) {
	var errs Errs
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 {
		errs.Add(Missing("body"))
		return nil, errs
	}
	dec := json.NewDecoder(bytes.NewReader(trimmed))
	dec.UseNumber()
	var decoded any
	if err := dec.Decode(&decoded); err != nil || dec.More() {
		errs.Add(ValidationErrorItem{Type: "json_invalid", Loc: []any{"body", 0}, Msg: "JSON decode error",
			Input: map[string]any{}, Ctx: map[string]any{"error": "Expecting value"}})
		return nil, errs
	}
	obj, ok := decoded.(map[string]any)
	if !ok {
		errs.Add(ValidationErrorItem{Type: "model_attributes_type", Loc: []any{"body"},
			Msg: "Input should be a valid dictionary or object to extract fields from", Input: decoded})
		return nil, errs
	}
	out := Body{}
	for _, f := range fields {
		val, present := obj[f.Name]
		loc := []any{"body", f.Name}
		if !present {
			if f.Required {
				errs.Add(ValidationErrorItem{Type: "missing", Loc: loc, Msg: "Field required", Input: obj})
			}
			continue
		}
		if val == nil {
			if f.Nullable {
				out[f.Name] = nil
				continue
			}
			errs.Add(typeError(f, nil, loc))
			continue
		}
		switch f.Kind {
		case KindAny:
			out[f.Name] = val
		case KindStr:
			s, ok := val.(string)
			if !ok {
				errs.Add(ValidationErrorItem{Type: "string_type", Loc: loc, Msg: "Input should be a valid string", Input: val})
				continue
			}
			if len(f.Literals) > 0 && !contains(f.Literals, s) {
				errs.Add(literalError(f.Literals, s, loc))
				continue
			}
			before := len(errs)
			CheckLen(&errs, s, f.MinLen, f.MaxLen, loc...)
			if len(errs) == before {
				out[f.Name] = s
			}
		case KindInt, KindIntOrStr:
			if f.Kind == KindIntOrStr {
				if s, ok := val.(string); ok {
					out[f.Name] = s
					continue
				}
			}
			if b, isBool := val.(bool); isBool && f.NoBool {
				_ = b
				errs.Add(ValidationErrorItem{Type: "value_error", Loc: loc, Input: val,
					Msg: "Value error, " + f.BoolLabel, Ctx: map[string]any{"error": map[string]any{}}})
				continue
			}
			n, item := coerceInt(val, loc)
			if item != nil {
				errs.Add(*item)
				continue
			}
			before := len(errs)
			IntBounds(&errs, n, val, f.Ge, f.Le, f.Gt, loc...)
			if len(errs) == before {
				out[f.Name] = n
			}
		}
	}
	return out, errs
}

func typeError(f Field, val any, loc []any) ValidationErrorItem {
	if f.Kind == KindStr {
		return ValidationErrorItem{Type: "string_type", Loc: loc, Msg: "Input should be a valid string", Input: val}
	}
	return ValidationErrorItem{Type: "int_type", Loc: loc, Msg: "Input should be a valid integer", Input: val}
}

func literalError(options []string, got string, loc []any) ValidationErrorItem {
	quoted := make([]string, len(options))
	for i, o := range options {
		quoted[i] = "'" + o + "'"
	}
	expected := strings.Join(quoted, " or ")
	if len(quoted) > 2 {
		expected = strings.Join(quoted[:len(quoted)-1], ", ") + " or " + quoted[len(quoted)-1]
	}
	return ValidationErrorItem{Type: "literal_error", Loc: loc, Input: got,
		Msg: "Input should be " + expected, Ctx: map[string]any{"expected": expected}}
}

func contains(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// coerceInt ép kiểu như Pydantic lax: số nguyên, float không phần lẻ, chuỗi số, bool.
func coerceInt(val any, loc []any) (int64, *ValidationErrorItem) {
	switch x := val.(type) {
	case bool:
		if x {
			return 1, nil
		}
		return 0, nil
	case json.Number:
		if n, err := strconv.ParseInt(x.String(), 10, 64); err == nil {
			return n, nil
		}
		f, err := x.Float64()
		if err == nil && f == math.Trunc(f) && !math.IsInf(f, 0) {
			return int64(f), nil
		}
		return 0, &ValidationErrorItem{Type: "int_from_float", Loc: loc, Input: val,
			Msg: "Input should be a valid integer, got a number with a fractional part"}
	case string:
		if n, err := strconv.ParseInt(strings.TrimSpace(x), 10, 64); err == nil {
			return n, nil
		}
		return 0, &ValidationErrorItem{Type: "int_parsing", Loc: loc, Input: val,
			Msg: "Input should be a valid integer, unable to parse string as an integer"}
	}
	return 0, &ValidationErrorItem{Type: "int_type", Loc: loc, Msg: "Input should be a valid integer", Input: val}
}

// ReadJSONBody đọc body (giới hạn) rồi ParseBody; ghi lỗi 413/422 và trả ok=false nếu hỏng.
func ReadJSONBody(w http.ResponseWriter, r *http.Request, maxBytes int64, fields []Field) (Body, bool) {
	raw, tooLarge, err := ReadBoundedBody(r, maxBytes)
	if tooLarge {
		WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return nil, false
	}
	if err != nil {
		WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return nil, false
	}
	body, errs := ParseBody(raw, fields)
	if errs.Write(w) {
		return nil, false
	}
	return body, true
}

// ErrStatus là lỗi nghiệp vụ mang HTTP status + detail (tương đương HTTPException).
type ErrStatus struct {
	Status  int
	Detail  string
	Headers map[string]string
}

func (e *ErrStatus) Error() string { return fmt.Sprintf("%d: %s", e.Status, e.Detail) }

// HTTPError tạo ErrStatus.
func HTTPError(status int, detail string) *ErrStatus {
	return &ErrStatus{Status: status, Detail: detail}
}

// Write ghi ErrStatus thành {"detail": ...}.
func (e *ErrStatus) Write(w http.ResponseWriter) {
	WriteDetailError(w, e.Status, e.Detail, e.Headers)
}
