package business

import (
	"bytes"
	"encoding/json"
	"os"
	"testing"
)

type goldenK4 struct {
	Confirm []struct {
		Text string `json:"text"`
		Want bool   `json:"want"`
	} `json:"confirm"`
	Products map[string]struct {
		SKU                  string `json:"sku"`
		Name                 string `json:"name"`
		Price                int64  `json:"price"`
		Stock                int64  `json:"stock"`
		WholesaleMinQty      int64  `json:"wholesale_min_qty"`
		WholesaleDiscountPct int64  `json:"wholesale_discount_pct"`
	} `json:"products"`
	Quotes []struct {
		Items    []map[string]any `json:"items"`
		Months   *int64           `json:"months"`
		Approved *int64           `json:"approved"`
		Want     json.RawMessage  `json:"want"`
	} `json:"quotes"`
}

func loadGolden(t *testing.T) goldenK4 {
	raw, err := os.ReadFile("testdata/golden_k4.json")
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var g goldenK4
	if err := dec.Decode(&g); err != nil {
		t.Fatal(err)
	}
	return g
}

// Golden sinh từ be/app/services/order_core.py::is_explicit_user_confirmation.
func TestConfirmationMatchesPython(t *testing.T) {
	for _, c := range loadGolden(t).Confirm {
		if got := IsExplicitUserConfirmation(c.Text); got != c.Want {
			t.Errorf("IsExplicitUserConfirmation(%q) = %v, Python = %v", c.Text, got, c.Want)
		}
	}
}

// Golden sinh từ be/app/services/pricing_core.py::compute_quote.
func TestComputeQuoteMatchesPython(t *testing.T) {
	g := loadGolden(t)
	products := map[string]ProductLike{}
	for k, p := range g.Products {
		products[k] = ProductLike(p)
	}
	for i, c := range g.Quotes {
		items := make([]QuoteItem, len(c.Items))
		for j, it := range c.Items {
			sku, _ := it["sku"].(string)
			items[j] = QuoteItem{SKU: sku, Qty: it["qty"]}
		}
		got, _ := json.Marshal(ComputeQuote(products, items, c.Months, c.Approved))
		var a, b any
		_ = json.Unmarshal(got, &a)
		_ = json.Unmarshal(c.Want, &b)
		ga, _ := json.Marshal(a)
		gb, _ := json.Marshal(b)
		if !bytes.Equal(ga, gb) {
			t.Errorf("quote %d:\n go: %s\n py: %s", i, ga, gb)
		}
	}
}
