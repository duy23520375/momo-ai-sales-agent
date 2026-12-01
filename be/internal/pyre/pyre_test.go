package pyre

import (
	"strings"
	"testing"
	"time"
)

func TestTrackerRecordsMatchTimeout(t *testing.T) {
	re := MustCompileWithTimeout(`^(a+)+$`, false, time.Nanosecond)
	input := strings.Repeat("a", 45) + "!"
	var tr Tracker
	_ = re.SearchTracked(input, &tr)
	if tr.Err() == nil || !strings.Contains(strings.ToLower(tr.Err().Error()), "timeout") {
		t.Fatalf("expected timeout error recorded in Tracker, got %v", tr.Err())
	}
}
