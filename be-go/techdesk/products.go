package techdesk

import (
	"encoding/json"
	"net/http"
	"strings"

	"techdesk.local/be-go/api"
	"techdesk.local/be-go/internal/catalog"
	"techdesk.local/be-go/internal/store"
)

type productItemOut struct {
	SKU                  string          `json:"sku"`
	Name                 string          `json:"name"`
	Category             string          `json:"category"`
	Brand                string          `json:"brand"`
	Price                int64           `json:"price"`
	Stock                int64           `json:"stock"`
	WarrantyMonths       int64           `json:"warranty_months"`
	Description          string          `json:"description"`
	Specs                json.RawMessage `json:"specs"`
	ImageURL             *string         `json:"image_url"`
	WholesaleMinQty      int64           `json:"wholesale_min_qty"`
	WholesaleDiscountPct int64           `json:"wholesale_discount_pct"`
}

// ListProducts port GET /api/products (be/app/api/products.py).
//
//encore:api public raw method=GET path=/api/products
func (s *Service) ListProducts(w http.ResponseWriter, req *http.Request) {
	var errs api.Errs
	q, _ := api.QueryString(req, &errs, "q", 0)
	limit := api.QueryInt(req, &errs, "limit", 10, api.I64(1), api.I64(50))
	if errs.Write(w) {
		return
	}
	ctx := req.Context()
	qClean := strings.TrimSpace(q)
	sql := "SELECT " + store.ProductColumns + " FROM products"
	var args []any
	if sku := catalog.NormalizeProductSKU(qClean); sku != "" {
		sql += " WHERE sku = $2"
		args = append(args, sku)
	} else if qClean != "" {
		sql += ` WHERE sku ILIKE $2 ESCAPE '\' OR name ILIKE $2 ESCAPE '\' OR category ILIKE $2 ESCAPE '\'
			OR brand ILIKE $2 ESCAPE '\' OR description ILIKE $2 ESCAPE '\'`
		args = append(args, "%"+catalog.EscapeILike(qClean)+"%")
	}
	sql += " ORDER BY sku LIMIT $1"
	rows, err := store.CollectProducts(s.store.Pool().Query(ctx, sql, append([]any{limit}, args...)...))
	if err != nil {
		s.internalError(w, "list products", err)
		return
	}
	items := make([]productItemOut, len(rows))
	for i, p := range rows {
		items[i] = productItemOut{
			SKU: p.SKU, Name: p.Name, Category: p.Category, Brand: p.Brand, Price: p.Price,
			Stock: p.Stock, WarrantyMonths: p.WarrantyMonths, Description: p.Description,
			Specs: p.Specs, ImageURL: p.ImageURL, WholesaleMinQty: p.WholesaleMinQty,
			WholesaleDiscountPct: p.WholesaleDiscountPct,
		}
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{"items": items, "total": len(items)})
}

type compatDeviceOut struct {
	Key   string `json:"key"`
	Label string `json:"label"`
}

// ProductsCompatibility port GET /api/products/compatibility.
//
//encore:api public raw method=GET path=/api/products/compatibility
func (s *Service) ProductsCompatibility(w http.ResponseWriter, req *http.Request) {
	var errs api.Errs
	device, _ := api.QueryString(req, &errs, "device", 32)
	deviceText, _ := api.QueryString(req, &errs, "device_text", 255)
	if errs.Write(w) {
		return
	}
	key := strings.TrimSpace(device)
	if key == "" {
		key = catalog.DeviceFromText(deviceText)
	}
	target, ok := catalog.DeviceByKey(key)
	if !ok {
		api.WriteDetailError(w, http.StatusUnprocessableEntity, "Chưa hỗ trợ loại máy này.", nil)
		return
	}
	rows, err := s.store.Pool().Query(req.Context(), "SELECT sku, specs FROM products ORDER BY sku")
	if err != nil {
		s.internalError(w, "compatibility", err)
		return
	}
	defer rows.Close()
	items := []catalog.CompatItem{}
	for rows.Next() {
		var sku string
		var specs []byte
		if err := rows.Scan(&sku, &specs); err != nil {
			s.internalError(w, "compatibility scan", err)
			return
		}
		items = append(items, catalog.CheckProduct(store.DecodeObject(specs), target).AsItem(sku))
	}
	if err := rows.Err(); err != nil {
		s.internalError(w, "compatibility rows", err)
		return
	}
	devices := make([]compatDeviceOut, len(catalog.Devices))
	for i, d := range catalog.Devices {
		devices[i] = compatDeviceOut{Key: d.Key, Label: d.Label}
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{
		"device":  compatDeviceOut{Key: target.Key, Label: target.Label},
		"devices": devices,
		"items":   items,
	})
}
