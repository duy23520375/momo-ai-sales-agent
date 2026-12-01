package guard

import (
	"net/http/httptest"
	"testing"
)

func TestRateLimiterBucketAndRetryAfter(t *testing.T) {
	now := 0.0
	l := NewRateLimiterWithClock(4096, func() float64 { return now })
	k := Key{"chat", "ip", "1.2.3.4"}
	for i := 0; i < 3; i++ {
		if d := l.Consume(k, 3); d != 0 {
			t.Fatalf("lượt %d bị chặn", i)
		}
	}
	if d := l.Consume(k, 3); d != 20 {
		t.Fatalf("Retry-After = %d, want 20", d)
	}
	now = 20
	if d := l.Consume(k, 3); d != 0 {
		t.Fatal("sau 20s phải hồi 1 lượt")
	}
}

func TestRateLimiterFullScopeRejectsIPButEvictsSession(t *testing.T) {
	now := 0.0
	l := NewRateLimiterWithClock(2, func() float64 { return now })
	l.Consume(Key{"chat", "ip", "a"}, 5)
	l.Consume(Key{"chat", "ip", "b"}, 5)
	now = 10
	if d := l.Consume(Key{"chat", "ip", "c"}, 5); d != 50 {
		t.Fatalf("scope ip đầy: delay = %d, want 50", d)
	}
	l.Consume(Key{"chat", "session", "a"}, 5)
	l.Consume(Key{"chat", "session", "b"}, 5)
	if d := l.Consume(Key{"chat", "session", "c"}, 5); d != 0 {
		t.Fatal("scope session đầy phải đẩy bucket cũ ra")
	}
	l.Consume(Key{"auth", "phone", "0901000001"}, 5)
	l.Consume(Key{"auth", "phone", "0901000002"}, 5)
	if d := l.Consume(Key{"auth", "phone", "0901000003"}, 5); d != 0 {
		t.Fatal("scope phone đầy phải đẩy bucket cũ ra")
	}
}

func TestClientIP(t *testing.T) {
	cases := []struct{ remote, xff, trusted, want string }{
		{"1.2.3.4:5", "", "", "1.2.3.4"},
		{"[::ffff:1.2.3.4]:5", "", "", "1.2.3.4"},
		{"[2001:db8:1:2:3:4:5:6]:5", "", "", "2001:db8:1:2::/64"},
		{"10.0.0.1:5", "9.9.9.9", "", "10.0.0.1"},
		{"10.0.0.1:5", "9.9.9.9, 10.0.0.2", "10.0.0.0/8", "9.9.9.9"},
		{"[::ffff:10.0.0.1]:1234", "9.9.9.9, ::ffff:10.0.0.2", "10.0.0.0/8", "9.9.9.9"},
		{"[::ffff:127.0.0.1]:8080", "203.0.113.7", "127.0.0.1", "203.0.113.7"},
		{"10.0.0.1:5", "8.8.8.8, 9.9.9.9", "*", "8.8.8.8"},
	}
	for _, c := range cases {
		r := httptest.NewRequest("GET", "/", nil)
		r.RemoteAddr = c.remote
		if c.xff != "" {
			r.Header.Set("X-Forwarded-For", c.xff)
		}
		if got := ClientIP(r, c.trusted); got != c.want {
			t.Errorf("ClientIP(%q,%q,%q) = %q, want %q", c.remote, c.xff, c.trusted, got, c.want)
		}
	}
}
