package retrieval

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"math"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be-go/internal/catalog"
	"techdesk.local/be-go/internal/store"
)

const (
	rrfK       = 60
	srcVector  = 0
	srcKeyword = 1
	srcExact   = 2
)

const qualifiedProductColumns = `p.sku, p.name, p.category, p.brand, p.price, p.stock, p.warranty_months, p.description,
	p.specs, p.wholesale_min_qty, p.wholesale_discount_pct, p.image_url`

const edgesScalarSubquery = `(
	SELECT json_agg(json_build_array(e.dst_type, e.dst_id, e.rel, dp.name) ORDER BY e.id)
	FROM (
		SELECT id, dst_type, dst_id, rel
		FROM kb_edges
		WHERE src_type = 'product' AND src_id = p.sku
		ORDER BY id
		LIMIT 20
	) e
	LEFT JOIN products dp ON e.dst_type = 'product' AND dp.sku = e.dst_id
) AS edges`

// QueryEmbedder là phần Embedder mà RAG cần (cho phép test thay bằng bản giả).
type QueryEmbedder interface {
	EmbedQuery(ctx context.Context, text string) ([]float32, error)
}

// RelatedProduct là cạnh 1-hop product → product kèm tên đích.
type RelatedProduct struct {
	SKU  string `json:"sku"`
	Name string `json:"name"`
	Rel  string `json:"rel"`
}

// ProductHit là phần tử kết quả search_products (khớp _serialize_product của Python).
type ProductHit struct {
	SKU            string           `json:"sku"`
	Name           string           `json:"name"`
	Category       string           `json:"category"`
	Brand          string           `json:"brand"`
	Price          int64            `json:"price"`
	Stock          int64            `json:"stock"`
	WarrantyMonths int64            `json:"warranty_months"`
	Description    string           `json:"description"`
	Specs          json.RawMessage  `json:"specs"`
	ImageURL       *string          `json:"image_url"`
	Related        []RelatedProduct `json:"related"`
	FAQIDs         []string         `json:"faq_ids"`
}

// FAQHit là phần tử kết quả search_faqs.
type FAQHit struct {
	ID       int64  `json:"id"`
	Topic    string `json:"topic"`
	Question string `json:"question"`
	Answer   string `json:"answer"`
}

type sqlFilter struct {
	clauses []string
	args    []any
}

func (f sqlFilter) with(clause string, arg any) sqlFilter {
	out := sqlFilter{clauses: append(append([]string{}, f.clauses...), clause)}
	out.args = append(append([]any{}, f.args...), arg)
	return out
}

// where trả điều kiện AND (đã đánh số tham số từ offset+1) và danh sách tham số.
func (f sqlFilter) where(offset int) (string, []any) {
	parts := make([]string, len(f.clauses))
	for i, c := range f.clauses {
		parts[i] = strings.ReplaceAll(c, "$?", fmt.Sprintf("$%d", offset+i+1))
	}
	return strings.Join(parts, " AND "), f.args
}

func keywordTerms(q string) []string {
	var tokens []string
	for _, t := range strings.Fields(q) {
		if utf8.RuneCountInString(t) >= 2 {
			tokens = append(tokens, t)
		}
	}
	if len(tokens) > 4 {
		tokens = tokens[:4]
	}
	seen := map[string]bool{}
	var out []string
	for _, t := range append([]string{q}, tokens...) {
		if !seen[t] {
			seen[t] = true
			out = append(out, t)
		}
	}
	return out
}

func joinWhere(parts ...string) string {
	var kept []string
	for _, p := range parts {
		if strings.TrimSpace(p) != "" {
			kept = append(kept, "("+p+")")
		}
	}
	if len(kept) == 0 {
		return ""
	}
	return " WHERE " + strings.Join(kept, " AND ")
}

func validQueryVector(vec []float32) []float32 {
	if len(vec) == 0 {
		return nil
	}
	for _, v := range vec {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return nil
		}
	}
	return vec
}

func embedSafe(ctx context.Context, emb QueryEmbedder, q string) []float32 {
	if q == "" || emb == nil {
		return nil
	}
	v, err := emb.EmbedQuery(ctx, q)
	if err != nil {
		return nil
	}
	return validQueryVector(v)
}

type scoredProductRow struct {
	prod  store.Product
	src   int
	rnk   int
	edges []byte
}

func collectScoredProductRows(rows pgx.Rows, err error) ([]scoredProductRow, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []scoredProductRow
	for rows.Next() {
		var r scoredProductRow
		var specs []byte
		err := rows.Scan(
			&r.prod.SKU, &r.prod.Name, &r.prod.Category, &r.prod.Brand,
			&r.prod.Price, &r.prod.Stock, &r.prod.WarrantyMonths, &r.prod.Description,
			&specs, &r.prod.WholesaleMinQty, &r.prod.WholesaleDiscountPct, &r.prod.ImageURL,
			&r.src, &r.rnk, &r.edges,
		)
		if err != nil {
			return nil, err
		}
		r.prod.Specs = store.CompactJSON(specs, "{}")
		out = append(out, r)
	}
	return out, rows.Err()
}

func buildHybridProductsSQL(q string, vec []float32, filters sqlFilter, k int) (string, []any) {
	var parts []string
	var args []any

	if vec != nil {
		args = append(args, store.VectorLiteral(vec), k)
		vecParam, kParam := 1, 2
		fw, fargs := filters.where(len(args))
		args = append(args, fargs...)
		part := fmt.Sprintf(
			"(SELECT sku AS id, %d AS src, ROW_NUMBER() OVER () AS rnk "+
				"FROM (SELECT sku FROM products%s ORDER BY embedding <=> ($%d::text)::vector LIMIT $%d) v_top)",
			srcVector, joinWhere("embedding IS NOT NULL", fw), vecParam, kParam,
		)
		parts = append(parts, part)
	}

	if q != "" {
		fw, fargs := filters.where(len(args))
		args = append(args, fargs...)
		var or []string
		for _, term := range keywordTerms(q) {
			args = append(args, "%"+catalog.EscapeILike(term)+"%")
			pIdx := fmt.Sprintf("$%d", len(args))
			for _, col := range []string{"sku", "name", "category", "brand", "description", "specs::text"} {
				or = append(or, col+" ILIKE "+pIdx+` ESCAPE '\'`)
			}
		}
		args = append(args, k)
		kParam := len(args)
		part := fmt.Sprintf(
			"(SELECT sku AS id, %d AS src, ROW_NUMBER() OVER (ORDER BY stock DESC, sku ASC) AS rnk "+
				"FROM products%s ORDER BY rnk LIMIT $%d)",
			srcKeyword, joinWhere(fw, strings.Join(or, " OR ")), kParam,
		)
		parts = append(parts, part)
	} else if vec == nil {
		fw, fargs := filters.where(len(args))
		args = append(args, fargs...)
		args = append(args, k)
		kParam := len(args)
		part := fmt.Sprintf(
			"(SELECT sku AS id, %d AS src, ROW_NUMBER() OVER (ORDER BY sku ASC) AS rnk "+
				"FROM products%s ORDER BY rnk LIMIT $%d)",
			srcKeyword, joinWhere(fw), kParam,
		)
		parts = append(parts, part)
	}

	candSQL := strings.Join(parts, " UNION ALL ")
	fullSQL := "SELECT " + qualifiedProductColumns + ", cand.src, cand.rnk, " + edgesScalarSubquery +
		" FROM products p JOIN (" + candSQL + ") AS cand ON cand.id = p.sku"
	return fullSQL, args
}

func queryHybridProducts(ctx context.Context, db store.Querier, q string, vec []float32,
	filters sqlFilter, k int) ([]scoredProductRow, error) {
	sqlStr, args := buildHybridProductsSQL(q, vec, filters, k)
	rows, err := collectScoredProductRows(db.Query(ctx, sqlStr, args...))
	if err != nil && vec != nil {
		// Vector hỏng (vd lệch chiều từ mock): bỏ nhánh vector để nhánh từ khóa vẫn chạy (PR #50).
		// Lưu ý: db phải là Pool (không phải pgx.Tx đang mở) để câu fallback không vướng aborted tx.
		slog.Warn("product vector query failed; falling back to keyword-only search", "err", err)
		sqlFallback, fbArgs := buildHybridProductsSQL(q, nil, filters, k)
		return collectScoredProductRows(db.Query(ctx, sqlFallback, fbArgs...))
	}
	return rows, err
}

func splitProductsBySource(rows []scoredProductRow) ([]store.Product, []store.Product) {
	var vecRows, kwRows []scoredProductRow
	for _, r := range rows {
		switch r.src {
		case srcVector:
			vecRows = append(vecRows, r)
		case srcKeyword:
			kwRows = append(kwRows, r)
		}
	}
	sort.SliceStable(vecRows, func(i, j int) bool { return vecRows[i].rnk < vecRows[j].rnk })
	sort.SliceStable(kwRows, func(i, j int) bool { return kwRows[i].rnk < kwRows[j].rnk })

	vecOut := make([]store.Product, len(vecRows))
	for i, r := range vecRows {
		vecOut[i] = r.prod
	}
	kwOut := make([]store.Product, len(kwRows))
	for i, r := range kwRows {
		kwOut[i] = r.prod
	}
	return vecOut, kwOut
}

func parseGraphEdgesJSON(raw []byte) ([]RelatedProduct, []string) {
	related := []RelatedProduct{}
	faqIDs := []string{}
	if len(raw) == 0 || string(raw) == "null" {
		return related, faqIDs
	}
	var items [][4]*string
	if json.Unmarshal(raw, &items) != nil {
		return related, faqIDs
	}
	seenProd := map[string]bool{}
	seenFAQ := map[string]bool{}
	for _, edge := range items {
		if edge[0] == nil || edge[1] == nil || edge[2] == nil {
			continue
		}
		dstType, dstID, rel, dstName := *edge[0], *edge[1], *edge[2], edge[3]
		switch dstType {
		case "product":
			if seenProd[dstID] {
				continue
			}
			seenProd[dstID] = true
			if dstName != nil {
				related = append(related, RelatedProduct{SKU: dstID, Name: *dstName, Rel: rel})
			}
		case "faq":
			if !seenFAQ[dstID] {
				seenFAQ[dstID] = true
				faqIDs = append(faqIDs, dstID)
			}
		}
	}
	return related, faqIDs
}

func fuseRRFProducts(vectorHits, keywordHits []store.Product, q string, k int) []store.Product {
	scores := map[string]float64{}
	bySKU := map[string]store.Product{}
	var order []string
	qLow := strings.ToLower(q)
	for rank, p := range vectorHits {
		if _, ok := bySKU[p.SKU]; !ok {
			order = append(order, p.SKU)
		}
		bySKU[p.SKU] = p
		scores[p.SKU] += 1.0 / float64(rrfK+rank+1)
	}
	for rank, p := range keywordHits {
		if _, ok := bySKU[p.SKU]; !ok {
			order = append(order, p.SKU)
			bySKU[p.SKU] = p
		}
		bonus := 0.0
		skuLow := strings.ToLower(p.SKU)
		if qLow != "" && (skuLow == qLow || strings.Contains(skuLow, qLow)) {
			bonus = 1.0
		} else if qLow != "" && strings.Contains(strings.ToLower(p.Name), qLow) {
			bonus = 0.008
		}
		scores[p.SKU] += 1.0/float64(rrfK+rank+1) + bonus
	}
	sort.SliceStable(order, func(i, j int) bool {
		a, b := order[i], order[j]
		if scores[a] != scores[b] {
			return scores[a] > scores[b]
		}
		sa, sb := stockRank(bySKU[a]), stockRank(bySKU[b])
		if sa != sb {
			return sa < sb
		}
		return a < b
	})
	if len(order) > k {
		order = order[:k]
	}
	out := make([]store.Product, len(order))
	for i, sku := range order {
		out[i] = bySKU[sku]
	}
	return out
}

func stockRank(p store.Product) int {
	if p.Stock > 0 {
		return 0
	}
	return 1
}

// SearchProducts port be/app/rag/retrieve.py::search_products (PR #50): gộp vector top-k ∪ keyword
// top-k + cạnh 1-hop GraphRAG vào đúng 1 câu SQL duy nhất, tái sử dụng vector khi nới danh mục.
func SearchProducts(ctx context.Context, db store.Querier, emb QueryEmbedder, query, category string,
	maxPrice *int64, k int) ([]ProductHit, error) {
	normCategory := catalog.NormalizeCategoryFilter(category)
	priceFilters := sqlFilter{}
	if maxPrice != nil {
		priceFilters = priceFilters.with("price <= $?", *maxPrice)
	}
	filters := priceFilters
	if normCategory != "" {
		filters = filters.with(`category ILIKE $? ESCAPE '\'`, "%"+catalog.EscapeILike(normCategory)+"%")
	}

	q := strings.TrimSpace(query)
	var rows []scoredProductRow
	var merged []store.Product
	var err error
	if sku := catalog.NormalizeProductSKU(q); sku != "" {
		var pFilters sqlFilter
		if maxPrice != nil {
			pFilters = pFilters.with("p.price <= $?", *maxPrice)
		}
		fw, fargs := pFilters.where(1)
		sqlStr := "SELECT " + qualifiedProductColumns + fmt.Sprintf(", %d AS src, 1 AS rnk, ", srcExact) +
			edgesScalarSubquery + " FROM products p" + joinWhere("p.sku = $1", fw)
		rows, err = collectScoredProductRows(db.Query(ctx, sqlStr, append([]any{sku}, fargs...)...))
		for _, r := range rows {
			merged = append(merged, r.prod)
		}
	} else {
		vec := embedSafe(ctx, emb, q)
		rows, err = queryHybridProducts(ctx, db, q, vec, filters, k)
		if err == nil && len(rows) == 0 && normCategory != "" && q != "" {
			rows, err = queryHybridProducts(ctx, db, q, vec, priceFilters, k)
		}
		if err == nil {
			vecHits, kwHits := splitProductsBySource(rows)
			merged = fuseRRFProducts(vecHits, kwHits, q, k)
		}
	}
	if err != nil {
		return nil, err
	}
	if len(merged) == 0 {
		return []ProductHit{}, nil
	}

	qLow := strings.ToLower(q)
	sort.SliceStable(merged, func(i, j int) bool {
		return finalRank(merged[i], qLow) < finalRank(merged[j], qLow)
	})

	edgesBySKU := map[string][]byte{}
	for _, r := range rows {
		if _, exists := edgesBySKU[r.prod.SKU]; !exists {
			edgesBySKU[r.prod.SKU] = r.edges
		}
	}

	out := make([]ProductHit, len(merged))
	for i, p := range merged {
		related, faqs := parseGraphEdgesJSON(edgesBySKU[p.SKU])
		out[i] = ProductHit{
			SKU: p.SKU, Name: p.Name, Category: p.Category, Brand: p.Brand, Price: p.Price,
			Stock: p.Stock, WarrantyMonths: p.WarrantyMonths, Description: p.Description,
			Specs: p.Specs, ImageURL: p.ImageURL, Related: related, FAQIDs: faqs,
		}
	}
	return out, nil
}

func finalRank(p store.Product, qLow string) int {
	if qLow != "" && strings.ToLower(p.SKU) == qLow {
		return 0
	}
	if p.Stock > 0 {
		return 1
	}
	return 2
}

type scoredFAQRow struct {
	faq FAQHit
	src int
	rnk int
}

func collectScoredFAQRows(rows pgx.Rows, err error) ([]scoredFAQRow, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []scoredFAQRow
	for rows.Next() {
		var r scoredFAQRow
		if err := rows.Scan(&r.faq.ID, &r.faq.Topic, &r.faq.Question, &r.faq.Answer, &r.src, &r.rnk); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

func buildHybridFAQsSQL(q string, vec []float32, k int) (string, []any) {
	var parts []string
	var args []any

	if vec != nil {
		args = append(args, store.VectorLiteral(vec), k)
		parts = append(parts, fmt.Sprintf(
			"(SELECT id, %d AS src, ROW_NUMBER() OVER () AS rnk "+
				"FROM (SELECT id FROM faqs WHERE embedding IS NOT NULL ORDER BY embedding <=> ($1::text)::vector LIMIT $2) v_top)",
			srcVector,
		))
	}

	if q != "" {
		var or []string
		for _, term := range keywordTerms(q) {
			args = append(args, "%"+catalog.EscapeILike(term)+"%")
			pIdx := fmt.Sprintf("$%d", len(args))
			or = append(or, "question ILIKE "+pIdx+` ESCAPE '\'`, "answer ILIKE "+pIdx+` ESCAPE '\'`)
		}
		args = append(args, k)
		kParam := len(args)
		parts = append(parts, fmt.Sprintf(
			"(SELECT id, %d AS src, ROW_NUMBER() OVER (ORDER BY id ASC) AS rnk FROM faqs WHERE %s ORDER BY rnk LIMIT $%d)",
			srcKeyword, strings.Join(or, " OR "), kParam,
		))
	} else if vec == nil {
		args = append(args, k)
		kParam := len(args)
		parts = append(parts, fmt.Sprintf(
			"(SELECT id, %d AS src, ROW_NUMBER() OVER (ORDER BY id ASC) AS rnk FROM faqs ORDER BY rnk LIMIT $%d)",
			srcKeyword, kParam,
		))
	}

	candSQL := strings.Join(parts, " UNION ALL ")
	fullSQL := "SELECT f.id, f.topic, f.question, f.answer, cand.src, cand.rnk FROM faqs f JOIN (" +
		candSQL + ") AS cand ON cand.id = f.id"
	return fullSQL, args
}

// SearchFAQs port search_faqs (PR #50): gộp vector ∪ keyword vào 1 câu SQL duy nhất rồi trộn RRF.
// db nên là *pgxpool.Pool (không phải pgx.Tx đang mở) để nhánh fallback từ khóa hoạt động khi lỗi vector.
func SearchFAQs(ctx context.Context, db store.Querier, emb QueryEmbedder, query string, k int) ([]FAQHit, error) {
	q := strings.TrimSpace(query)
	vec := embedSafe(ctx, emb, q)

	sqlStr, args := buildHybridFAQsSQL(q, vec, k)
	rows, err := collectScoredFAQRows(db.Query(ctx, sqlStr, args...))
	if err != nil && vec != nil {
		slog.Warn("faq vector query failed; falling back to keyword-only search", "err", err)
		sqlFallback, fbArgs := buildHybridFAQsSQL(q, nil, k)
		rows, err = collectScoredFAQRows(db.Query(ctx, sqlFallback, fbArgs...))
	}
	if err != nil {
		return nil, err
	}

	var vectorRows, kwRows []scoredFAQRow
	for _, r := range rows {
		if r.src == srcVector {
			vectorRows = append(vectorRows, r)
		} else {
			kwRows = append(kwRows, r)
		}
	}
	sort.SliceStable(vectorRows, func(i, j int) bool { return vectorRows[i].rnk < vectorRows[j].rnk })
	sort.SliceStable(kwRows, func(i, j int) bool { return kwRows[i].rnk < kwRows[j].rnk })

	scores := map[int64]float64{}
	byID := map[int64]FAQHit{}
	var ids []int64
	for rank, r := range vectorRows {
		if _, ok := byID[r.faq.ID]; !ok {
			ids = append(ids, r.faq.ID)
		}
		byID[r.faq.ID] = r.faq
		scores[r.faq.ID] += 1.0 / float64(rrfK+rank+1)
	}
	for rank, r := range kwRows {
		if _, ok := byID[r.faq.ID]; !ok {
			ids = append(ids, r.faq.ID)
			byID[r.faq.ID] = r.faq
		}
		scores[r.faq.ID] += 1.0 / float64(rrfK+rank+1)
	}
	sort.SliceStable(ids, func(i, j int) bool {
		if scores[ids[i]] != scores[ids[j]] {
			return scores[ids[i]] > scores[ids[j]]
		}
		return ids[i] < ids[j]
	})
	if len(ids) > k {
		ids = ids[:k]
	}
	out := make([]FAQHit, len(ids))
	for i, id := range ids {
		out[i] = byID[id]
	}
	return out, nil
}
