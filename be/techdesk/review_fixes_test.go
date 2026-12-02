package techdesk

import (
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// Mục 1: chỉ đúng domain Vercel của shop được coi là đã khai báo tĩnh, không phải mọi *.vercel.app.
func TestStaticCORSOnlyRealVercelDomain(t *testing.T) {
	for origin, want := range map[string]bool{
		"https://techdesk-kappa.vercel.app":          true,
		"https://techdesk-ai.vercel.app":             true,
		"https://evil.vercel.app":                    false,
		"https://techdesk-kappa.vercel.app.evil.com": false,
		"https://techdesk-ai.vercel.app.evil.com":    false,
		"http://localhost:3000":                      true,
		"https://evil.example":                       false,
	} {
		if got := isCoveredByStaticCORS(origin); got != want {
			t.Errorf("isCoveredByStaticCORS(%q) = %v, want %v", origin, got, want)
		}
	}
}

// Mục 3: cùng phiên thì tuần tự, khác phiên chạy song song, map tự dọn khi không còn ai giữ.
func TestSessionLocksSerializeAndCleanUp(t *testing.T) {
	var inside, maxInside int32
	var wg sync.WaitGroup
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			unlock := lockSession("s-same")
			defer unlock()
			n := atomic.AddInt32(&inside, 1)
			for {
				m := atomic.LoadInt32(&maxInside)
				if n <= m || atomic.CompareAndSwapInt32(&maxInside, m, n) {
					break
				}
			}
			time.Sleep(time.Millisecond)
			atomic.AddInt32(&inside, -1)
		}()
	}
	wg.Wait()
	if maxInside != 1 {
		t.Fatalf("cùng session phải tuần tự, có %d lượt chạy cùng lúc", maxInside)
	}

	unlockA := lockSession("s-a")
	done := make(chan struct{})
	go func() {
		unlockB := lockSession("s-b")
		unlockB()
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("phiên khác nhau không được chờ nhau")
	}
	unlockA()
	unlockA() // gọi lặp không được làm hỏng refs
	if n := activeSessionLocks(); n != 0 {
		t.Fatalf("map khóa phải rỗng sau khi trả hết, còn %d", n)
	}
}
