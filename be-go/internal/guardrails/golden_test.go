package guardrails

import (
	"encoding/json"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"

	"techdesk.local/be-go/internal/pyre"
)

type golden struct {
	Cases []struct {
		Reply   string `json:"reply"`
		Records []struct {
			Name   string         `json:"name"`
			OK     bool           `json:"ok"`
			Output map[string]any `json:"output"`
		} `json:"records"`
		KW   map[string][]any `json:"kw"`
		Want []string         `json:"want"`
	} `json:"cases"`
	Amounts []struct {
		Text string  `json:"text"`
		Want []int64 `json:"want"`
	} `json:"amounts"`
	Phones []struct {
		Text string   `json:"text"`
		Want []string `json:"want"`
	} `json:"phones"`
}

func strSet(v []any) map[string]bool {
	out := map[string]bool{}
	for _, x := range v {
		out[x.(string)] = true
	}
	return out
}

func intSet(v []any) map[int64]bool {
	out := map[int64]bool{}
	for _, x := range v {
		n, _ := x.(json.Number).Int64()
		out[n] = true
	}
	return out
}

// Golden sinh từ be/app/guardrails/checks.py::run_guardrails.
func TestGuardrailsMatchPython(t *testing.T) {
	raw, err := os.ReadFile("testdata/golden.json")
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(strings.NewReader(string(raw)))
	dec.UseNumber()
	var g golden
	if err := dec.Decode(&g); err != nil {
		t.Fatal(err)
	}
	for _, c := range g.Cases {
		in := Input{}
		for _, r := range c.Records {
			in.Records = append(in.Records, ToolRecord{Name: r.Name, OK: r.OK, Output: r.Output})
		}
		in.UserAmounts, in.VerifiedAmounts = intSet(c.KW["user_amounts"]), intSet(c.KW["verified_amounts"])
		in.UserPhones, in.UserCodes = strSet(c.KW["user_phones"]), strSet(c.KW["user_codes"])
		in.VerifiedPaidOrders, in.VerifiedUnpaidOrders = strSet(c.KW["verified_paid_orders"]), strSet(c.KW["verified_unpaid_orders"])
		var got []string
		for _, v := range Run(c.Reply, in) {
			got = append(got, v.Code)
		}
		if len(got) == 0 && len(c.Want) == 0 {
			continue
		}
		if !reflect.DeepEqual(got, c.Want) {
			t.Errorf("%q: go=%v py=%v", c.Reply, got, c.Want)
		}
	}
	for _, c := range g.Amounts {
		var got []int64
		for v := range ExtractUserAmountsVND(c.Text) {
			got = append(got, v)
		}
		sort.Slice(got, func(i, j int) bool { return got[i] < got[j] })
		if len(got) == 0 && len(c.Want) == 0 {
			continue
		}
		if !reflect.DeepEqual(got, c.Want) {
			t.Errorf("amounts %q: go=%v py=%v", c.Text, got, c.Want)
		}
	}
	for _, c := range g.Phones {
		var got []string
		for p := range ExtractVNPhones(c.Text) {
			got = append(got, p)
		}
		sort.Strings(got)
		if len(got) == 0 && len(c.Want) == 0 {
			continue
		}
		if !reflect.DeepEqual(got, c.Want) {
			t.Errorf("phones %q: go=%v py=%v", c.Text, got, c.Want)
		}
	}
}

func TestReceiptAndB2BApprovalTicketClaimsAllowed(t *testing.T) {
	receiptPending := Input{
		Records: []ToolRecord{{
			Name: "verify_payment_receipt",
			OK:   true,
			Output: map[string]any{
				"order_code":    "DH-0005",
				"approval_code": "AP-0012",
				"risk_status":   "pending_bank",
			},
		}},
	}
	reply := "Biên lai đơn DH-0005 đang chờ ngân hàng ghi nhận, em đã mở phiếu AP-0012 để chủ shop đối chiếu ạ."
	if v := Run(reply, receiptPending); len(v) != 0 {
		t.Fatalf("expected receipt escalation ticket claim allowed, got %+v", v)
	}
	if v := Run("Em đã mở phiếu BH-0099 cho anh/chị rồi ạ.", Input{}); len(v) == 0 {
		t.Fatalf("expected fabricated ticket claim without tool to fail")
	}
	approvalEscalation := Input{
		Records: []ToolRecord{{
			Name:   "request_owner_approval",
			OK:     true,
			Output: map[string]any{"ok": true, "code": "AP-0006"},
		}},
	}
	if v := Run("Em đã tạo phiếu AP-0006 gửi chủ shop rồi ạ.", approvalEscalation); len(v) != 0 {
		t.Fatalf("expected request_owner_approval ticket claim allowed, got %+v", v)
	}
	if v := Run("Giá mẫu KB-001 khoảng 1 triệu 2 ạ.", Input{}); len(v) == 0 {
		t.Fatalf("expected ungrounded '1 triệu 2' (1.200.000) to fail guardrails")
	}
}

func TestGuardrailsFailClosedOnRegexTimeout(t *testing.T) {
	orig := priceKeyword
	priceKeyword = pyre.MustCompileWithTimeout(`^(a+)+$`, false, 1)
	defer func() { priceKeyword = orig }()

	reply := strings.Repeat("a", 45) + "# mức 1.999.000đ"
	in := Input{UserAmounts: map[int64]bool{1999000: true}}
	violations := Run(reply, in)
	if len(violations) != 1 || violations[0].Code != "guardrail_timeout" {
		t.Fatalf("expected fail-closed guardrail_timeout, got %+v", violations)
	}
}
