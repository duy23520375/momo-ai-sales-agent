package analytics

import (
	"bytes"
	"encoding/json"
	"os"
	"testing"
	"time"
)

type golden struct {
	Now   string `json:"now"`
	Parse []struct {
		Q    string         `json:"q"`
		Want map[string]any `json:"want"`
	} `json:"parse"`
	Answers []struct {
		Q    string         `json:"q"`
		Want map[string]any `json:"want"`
	} `json:"answers"`
	Orders []struct {
		CreatedAt     string `json:"created_at"`
		PaymentStatus string `json:"payment_status"`
		OrderStatus   string `json:"order_status"`
		Total         int64  `json:"total"`
		Discount      int64  `json:"discount"`
		Items         []any  `json:"items"`
	} `json:"orders"`
	Products []Product `json:"products"`
}

func queryMap(q Query) map[string]any {
	m := map[string]any{"intent": q.Intent, "period": q.Period, "offset": float64(q.Offset), "limit": float64(q.Limit),
		"comparison_offset": nil, "sku": nil, "sales": nil}
	if q.ComparisonOffset != nil {
		m["comparison_offset"] = float64(*q.ComparisonOffset)
	}
	if q.SKU != "" {
		m["sku"] = q.SKU
	}
	if q.Sales != nil {
		m["sales"] = queryMap(*q.Sales)
	}
	return m
}

// canon bỏ "change_pct": null (dataclass Python không có khóa này, Pydantic mới thêm khi trả API).
func canon(v any) string {
	raw, _ := json.Marshal(v)
	var x any
	_ = json.Unmarshal(raw, &x)
	if m, ok := x.(map[string]any); ok {
		if metrics, ok := m["metrics"].([]any); ok {
			for _, it := range metrics {
				if mm, ok := it.(map[string]any); ok && mm["change_pct"] == nil {
					delete(mm, "change_pct")
				}
			}
		}
	}
	out, _ := json.Marshal(x)
	return string(out)
}

// Golden sinh từ be/app/services/admin_analytics.py với now cố định.
func TestAnalyticsMatchesPython(t *testing.T) {
	raw, err := os.ReadFile("testdata/golden.json")
	if err != nil {
		t.Fatal(err)
	}
	var g golden
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	now, _ := time.Parse(time.RFC3339Nano, g.Now)
	for _, c := range g.Parse {
		if got, want := canon(queryMap(Parse(c.Q, now))), canon(c.Want); got != want {
			t.Errorf("Parse(%q)\n go=%s\n py=%s", c.Q, got, want)
		}
	}
	var orders []Order
	for _, o := range g.Orders {
		created, _ := time.Parse(time.RFC3339Nano, o.CreatedAt)
		var items []any
		rawItems, _ := json.Marshal(o.Items)
		dec := json.NewDecoder(bytes.NewReader(rawItems))
		dec.UseNumber()
		_ = dec.Decode(&items)
		orders = append(orders, Order{CreatedAt: created, PaymentStatus: o.PaymentStatus, OrderStatus: o.OrderStatus,
			Total: o.Total, Discount: o.Discount, Items: items})
	}
	for _, c := range g.Answers {
		if got, want := canon(AnswerQuery(Parse(c.Q, now), orders, g.Products, now)), canon(c.Want); got != want {
			t.Errorf("Answer(%q)\n go=%s\n py=%s", c.Q, got, want)
		}
	}
}
