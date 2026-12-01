// Package guard port be/app/services/demo_protection.py: token bucket theo phạm vi (IP/phiên),
// xác định IP client sau proxy tin cậy và mã truy cập demo.
package guard

import (
	"container/list"
	"fmt"
	"math"
	"net"
	"net/http"
	"net/netip"
	"strings"
	"sync"
	"time"
)

const (
	ChatBodyBytes             = 64 * 1024
	SessionIDLength           = 128
	DemoCodeLength            = 128
	DemoAuthFailuresPerMinute = 10
	windowSeconds             = 60.0
	defaultMaxBuckets         = 4096
)

// Key là khóa bucket (route, scope, value) như tuple của Python.
type Key struct{ Route, Scope, Value string }

type bucket struct {
	key     Key
	tokens  float64
	updated float64
}

// RateLimiter là token bucket theo từng scope, hết hạn khi rảnh 60 giây.
type RateLimiter struct {
	mu         sync.Mutex
	maxBuckets int
	clock      func() float64
	scopes     map[string]*scopeBuckets
}

type scopeBuckets struct {
	order *list.List // phần tử *bucket, cũ nhất ở đầu
	index map[Key]*list.Element
}

// NewRateLimiter tạo limiter dùng đồng hồ đơn điệu.
func NewRateLimiter() *RateLimiter {
	start := time.Now()
	return NewRateLimiterWithClock(defaultMaxBuckets, func() float64 { return time.Since(start).Seconds() })
}

// NewRateLimiterWithClock cho phép test cố định thời gian.
func NewRateLimiterWithClock(maxBuckets int, clock func() float64) *RateLimiter {
	return &RateLimiter{maxBuckets: maxBuckets, clock: clock, scopes: map[string]*scopeBuckets{}}
}

// Consume trả số giây cần chờ (>0) nếu hết lượt, 0 nếu được phép.
func (l *RateLimiter) Consume(key Key, perMinute int) int {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := l.clock()
	sb := l.scopes[key.Scope]
	if sb == nil {
		sb = &scopeBuckets{order: list.New(), index: map[Key]*list.Element{}}
		l.scopes[key.Scope] = sb
	}
	for sb.order.Len() > 0 {
		front := sb.order.Front()
		if now-front.Value.(*bucket).updated < windowSeconds {
			break
		}
		delete(sb.index, front.Value.(*bucket).key)
		sb.order.Remove(front)
	}
	var cur *bucket
	if el, ok := sb.index[key]; ok {
		cur = el.Value.(*bucket)
		sb.order.Remove(el)
		delete(sb.index, key)
	}
	if cur == nil && sb.order.Len() >= l.maxBuckets {
		if key.Scope != "session" && key.Scope != "phone" {
			oldest := sb.order.Front().Value.(*bucket).updated
			return maxInt(1, int(math.Ceil(windowSeconds-(now-oldest))))
		}
		front := sb.order.Front()
		delete(sb.index, front.Value.(*bucket).key)
		sb.order.Remove(front)
	}
	rate := float64(perMinute) / windowSeconds
	tokens, updated := float64(perMinute), now
	if cur != nil {
		tokens, updated = cur.tokens, cur.updated
	}
	tokens = math.Min(float64(perMinute), tokens+(now-updated)*rate)
	b := &bucket{key: key, updated: now}
	if tokens < 1 {
		b.tokens = tokens
		sb.index[key] = sb.order.PushBack(b)
		return maxInt(1, int(math.Ceil((1-tokens)/rate)))
	}
	b.tokens = tokens - 1
	sb.index[key] = sb.order.PushBack(b)
	return 0
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// RateError là lỗi 429 kèm Retry-After.
type RateError struct{ Delay int }

func (e *RateError) Error() string {
	return fmt.Sprintf("Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau %d giây.", e.Delay)
}

// Enforce trả *RateError khi vượt hạn mức.
func (l *RateLimiter) Enforce(key Key, budget int) *RateError {
	if d := l.Consume(key, budget); d > 0 {
		return &RateError{Delay: d}
	}
	return nil
}

// ClientIP lấy IP client như uvicorn --proxy-headers rồi chuẩn hóa như client_ip của Python:
// IPv4-mapped → IPv4, IPv6 → tiền tố /64. trusted là FORWARDED_ALLOW_IPS ("*" = tin mọi proxy).
func ClientIP(r *http.Request, trusted string) string {
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		host = r.RemoteAddr
	}
	if trusted != "" && isTrusted(host, trusted) {
		if xff := r.Header.Values("X-Forwarded-For"); len(xff) > 0 {
			var hops []string
			for _, v := range xff {
				for _, h := range strings.Split(v, ",") {
					if h = strings.TrimSpace(h); h != "" {
						hops = append(hops, h)
					}
				}
			}
			// uvicorn chọn host đầu tiên không tin cậy tính từ phải sang.
			chosen := ""
			for i := len(hops) - 1; i >= 0; i-- {
				chosen = hops[i]
				if !isTrusted(hops[i], trusted) {
					break
				}
			}
			if chosen != "" {
				host = chosen
			}
		}
	}
	return normalizeIP(host)
}

func normalizeIP(host string) string {
	addr, err := netip.ParseAddr(strings.Trim(host, "[]"))
	if err != nil {
		return "unknown"
	}
	addr = addr.WithZone("")
	if addr.Is4In6() {
		return addr.Unmap().String()
	}
	if addr.Is6() {
		prefix, _ := addr.Prefix(64)
		return prefix.Addr().String() + "/64"
	}
	return addr.String()
}

func parseNormalizedAddr(raw string) (netip.Addr, bool) {
	addr, err := netip.ParseAddr(strings.Trim(raw, "[]"))
	if err != nil {
		return netip.Addr{}, false
	}
	return addr.WithZone("").Unmap(), true
}

func isTrusted(host, trusted string) bool {
	hostAddr, hostOK := parseNormalizedAddr(host)
	for _, item := range strings.Split(trusted, ",") {
		item = strings.TrimSpace(item)
		if item == "" {
			continue
		}
		if item == "*" {
			return true
		}
		if tAddr, ok := parseNormalizedAddr(item); ok && hostOK && hostAddr == tAddr {
			return true
		}
		if p, err := netip.ParsePrefix(item); err == nil && hostOK && p.Masked().Contains(hostAddr) {
			return true
		}
		if item == host {
			return true
		}
	}
	return false
}
