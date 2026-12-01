package approvals

import "testing"

func TestTraceVerifiesOrder(t *testing.T) {
	traceQR := map[string]any{
		"artifacts": []any{map[string]any{"type": "qr", "order_code": "DH-0007"}},
	}
	if !TraceVerifiesOrder(traceQR, "DH-0007") {
		t.Fatalf("expected qr artifact to verify DH-0007")
	}
	if TraceVerifiesOrder(traceQR, "DH-0099") {
		t.Fatalf("unexpected verification for different order code")
	}
}
