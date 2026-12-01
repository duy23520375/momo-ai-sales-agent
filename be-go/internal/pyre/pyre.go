// Package pyre bọc github.com/dlclark/regexp2 để chạy các biểu thức chính quy viết cho `re` của
// Python (lookbehind, lookahead, backreference, \b/\w theo Unicode) với chỉ số theo ký tự (rune)
// giống chuỗi Python. Dùng cho guardrails và các bộ kiểm tóm tắt đơn hàng.
package pyre

import (
	"time"

	"github.com/dlclark/regexp2"
)

// Tracker ghi nhận lỗi timeout/engine trong một lượt kiểm duyệt để đảm bảo fail-closed.
type Tracker struct {
	err error
}

func (t *Tracker) record(err error) {
	if err != nil && t != nil && t.err == nil {
		t.err = err
	}
}

// Err trả lỗi đầu tiên được ghi nhận (ví dụ regexp2.ErrMatchTimeout).
func (t *Tracker) Err() error {
	if t == nil {
		return nil
	}
	return t.err
}

// Re là một biểu thức đã biên dịch.
type Re struct{ re *regexp2.Regexp }

// Match là một lần khớp; Start/End tính theo rune như Python.
type Match struct {
	Start, End int
	Text       string
	Groups     []string // Groups[0] = toàn bộ; nhóm không khớp là ""
	GroupOK    []bool
}

// Group trả nhóm i (nil-safe).
func (m Match) Group(i int) (string, bool) {
	if i < len(m.Groups) {
		return m.Groups[i], m.GroupOK[i]
	}
	return "", false
}

// MustCompile biên dịch với timeout mặc định 200ms; ignoreCase tương ứng re.IGNORECASE.
func MustCompile(pattern string, ignoreCase bool) *Re {
	return MustCompileWithTimeout(pattern, ignoreCase, 200*time.Millisecond)
}

// MustCompileWithTimeout biên dịch với MatchTimeout tùy chỉnh (hữu ích cho kiểm thử fail-closed).
func MustCompileWithTimeout(pattern string, ignoreCase bool, timeout time.Duration) *Re {
	opts := regexp2.None
	if ignoreCase {
		opts = regexp2.IgnoreCase
	}
	r := regexp2.MustCompile(pattern, opts)
	r.MatchTimeout = timeout
	return &Re{re: r}
}

func toMatch(m *regexp2.Match) Match {
	gs := m.Groups()
	out := Match{Start: m.Index, End: m.Index + m.Length, Text: m.String(),
		Groups: make([]string, len(gs)), GroupOK: make([]bool, len(gs))}
	for i, g := range gs {
		if len(g.Captures) > 0 {
			out.Groups[i] = g.String()
			out.GroupOK[i] = true
		}
	}
	return out
}

// FindAllTracked trả mọi lần khớp và ghi lỗi timeout vào Tracker.
func (r *Re) FindAllTracked(s string, tr *Tracker) []Match {
	var out []Match
	m, err := r.re.FindStringMatch(s)
	for err == nil && m != nil {
		out = append(out, toMatch(m))
		m, err = r.re.FindNextMatch(m)
	}
	tr.record(err)
	return out
}

// FindAll trả mọi lần khớp không chồng lấn (re.finditer).
func (r *Re) FindAll(s string) []Match {
	return r.FindAllTracked(s, nil)
}

// SearchTracked kiểm tra khớp và ghi lỗi timeout vào Tracker.
func (r *Re) SearchTracked(s string, tr *Tracker) bool {
	ok, err := r.re.MatchString(s)
	tr.record(err)
	return err == nil && ok
}

// Search cho biết có khớp ở đâu đó (re.search).
func (r *Re) Search(s string) bool {
	return r.SearchTracked(s, nil)
}

// FirstTracked trả lần khớp đầu tiên và ghi lỗi timeout vào Tracker.
func (r *Re) FirstTracked(s string, tr *Tracker) (Match, bool) {
	m, err := r.re.FindStringMatch(s)
	tr.record(err)
	if err != nil || m == nil {
		return Match{}, false
	}
	return toMatch(m), true
}

// First trả lần khớp đầu tiên.
func (r *Re) First(s string) (Match, bool) {
	return r.FirstTracked(s, nil)
}

// MatchStartTracked khớp tại đầu chuỗi và ghi lỗi timeout vào Tracker.
func (r *Re) MatchStartTracked(s string, tr *Tracker) bool {
	m, ok := r.FirstTracked(s, tr)
	return ok && m.Start == 0
}

// MatchStart khớp tại đầu chuỗi (re.match).
func (r *Re) MatchStart(s string) bool {
	return r.MatchStartTracked(s, nil)
}

// FindAllStringsTracked mô phỏng re.findall kèm Tracker.
func (r *Re) FindAllStringsTracked(s string, tr *Tracker) []string {
	var out []string
	for _, m := range r.FindAllTracked(s, tr) {
		out = append(out, m.Text)
	}
	return out
}

// FindAllStrings mô phỏng re.findall cho mẫu không có nhóm bắt (trả toàn bộ chuỗi khớp).
func (r *Re) FindAllStrings(s string) []string {
	return r.FindAllStringsTracked(s, nil)
}

// SplitTracked mô phỏng re.split kèm Tracker.
func (r *Re) SplitTracked(s string, tr *Tracker) []string {
	runes := []rune(s)
	var out []string
	prev := 0
	for _, m := range r.FindAllTracked(s, tr) {
		out = append(out, string(runes[prev:m.Start]))
		prev = m.End
	}
	return append(out, string(runes[prev:]))
}

// Split mô phỏng re.split cho mẫu không có nhóm bắt.
func (r *Re) Split(s string) []string {
	return r.SplitTracked(s, nil)
}

// SubTracked thay mỗi lần khớp kèm Tracker.
func (r *Re) SubTracked(s string, repl func(Match) string, tr *Tracker) string {
	runes := []rune(s)
	var out []rune
	prev := 0
	for _, m := range r.FindAllTracked(s, tr) {
		out = append(out, runes[prev:m.Start]...)
		out = append(out, []rune(repl(m))...)
		prev = m.End
	}
	return string(append(out, runes[prev:]...))
}

// Sub thay mỗi lần khớp bằng kết quả hàm (re.sub với callable).
func (r *Re) Sub(s string, repl func(Match) string) string {
	return r.SubTracked(s, repl, nil)
}

// SubStringTracked thay bằng chuỗi cố định kèm Tracker.
func (r *Re) SubStringTracked(s, repl string, tr *Tracker) string {
	return r.SubTracked(s, func(Match) string { return repl }, tr)
}

// SubString thay bằng chuỗi cố định (không hỗ trợ \1).
func (r *Re) SubString(s, repl string) string {
	return r.SubStringTracked(s, repl, nil)
}

// Runes trả s[a:b] theo rune.
func Runes(s string, a, b int) string {
	rs := []rune(s)
	if a < 0 {
		a = 0
	}
	if b > len(rs) {
		b = len(rs)
	}
	if a > b {
		return ""
	}
	return string(rs[a:b])
}

// RuneLen trả số ký tự.
func RuneLen(s string) int { return len([]rune(s)) }
