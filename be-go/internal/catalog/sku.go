// Package catalog chứa logic thuần về sản phẩm: chuẩn hóa SKU, alias danh mục và ống kính
// tương thích theo máy. Port từ be/app/rag/sku.py, be/app/rag/retrieve.py và
// be/app/services/compat_core.py; không phụ thuộc DB nên kiểm thử offline được.
package catalog

import (
	"regexp"
	"strings"
	"unicode"

	"golang.org/x/text/unicode/norm"
)

// skuPattern khớp `\b([A-Za-z]{2,4})-?(\d{3})\b` ở chế độ ASCII như Python.
var skuPattern = regexp.MustCompile(`\b([A-Za-z]{2,4})-?(\d{3})\b`)

var nonProductPrefixes = map[string]bool{"AP": true, "BH": true, "DH": true}

var skuFull = regexp.MustCompile(`^([A-Za-z]{2,4})-?(\d{3})$`)

// NormalizeProductSKU trả "KB-001" nếu cả chuỗi là một mã sản phẩm, ngược lại "".
func NormalizeProductSKU(value string) string {
	m := skuFull.FindStringSubmatch(strings.TrimSpace(value))
	if m == nil {
		return ""
	}
	prefix := strings.ToUpper(m[1])
	if nonProductPrefixes[prefix] {
		return ""
	}
	return prefix + "-" + m[2]
}

// ProductSKUsIn trả tập SKU sản phẩm xuất hiện trong text, theo thứ tự gặp đầu tiên.
func ProductSKUsIn(text string) []string {
	var out []string
	seen := map[string]bool{}
	for _, m := range skuPattern.FindAllStringSubmatch(text, -1) {
		prefix := strings.ToUpper(m[1])
		if nonProductPrefixes[prefix] {
			continue
		}
		sku := prefix + "-" + m[2]
		if !seen[sku] {
			seen[sku] = true
			out = append(out, sku)
		}
	}
	return out
}

// EscapeILike escape ký tự wildcard (\, %, _) trước khi đưa vào ILIKE với ESCAPE '\'.
func EscapeILike(term string) string {
	r := strings.NewReplacer(`\`, `\\`, `%`, `\%`, `_`, `\_`)
	return r.Replace(term)
}

// FoldVietnamese hạ chữ thường, đổi đ→d, bỏ dấu (NFD bỏ ký tự Mn) và gộp khoảng trắng.
func FoldVietnamese(text string) string {
	lowered := strings.ReplaceAll(strings.ToLower(strings.TrimSpace(text)), "đ", "d")
	decomposed := norm.NFD.String(lowered)
	var b strings.Builder
	for _, r := range decomposed {
		if unicode.Is(unicode.Mn, r) {
			continue
		}
		b.WriteRune(r)
	}
	return strings.Join(strings.Fields(b.String()), " ")
}

var categoryAliases = map[string]string{
	"keyboard":              "Bàn phím cơ",
	"keyboards":             "Bàn phím cơ",
	"mechanical keyboard":   "Bàn phím cơ",
	"ban phim":              "Bàn phím cơ",
	"ban phim co":           "Bàn phím cơ",
	"mouse":                 "Chuột máy tính",
	"mice":                  "Chuột máy tính",
	"chuot":                 "Chuột máy tính",
	"chuot may tinh":        "Chuột máy tính",
	"hub":                   "Hub & Cáp chuyển",
	"usb hub":               "Hub & Cáp chuyển",
	"dock":                  "Hub & Cáp chuyển",
	"cable":                 "Hub & Cáp chuyển",
	"adapter":               "Hub & Cáp chuyển",
	"cap":                   "Hub & Cáp chuyển",
	"hub & cap chuyen":      "Hub & Cáp chuyển",
	"charger":               "Sạc & Nguồn",
	"chargers":              "Sạc & Nguồn",
	"power":                 "Sạc & Nguồn",
	"gan":                   "Sạc & Nguồn",
	"sac":                   "Sạc & Nguồn",
	"cu sac":                "Sạc & Nguồn",
	"sac & nguon":           "Sạc & Nguồn",
	"headphone":             "Tai nghe",
	"headphones":            "Tai nghe",
	"headset":               "Tai nghe",
	"earphone":              "Tai nghe",
	"audio":                 "Tai nghe",
	"tai nghe":              "Tai nghe",
	"stand":                 "Giá đỡ & Arm màn hình",
	"arm":                   "Giá đỡ & Arm màn hình",
	"monitor arm":           "Giá đỡ & Arm màn hình",
	"mount":                 "Giá đỡ & Arm màn hình",
	"gia do":                "Giá đỡ & Arm màn hình",
	"tay nang":              "Giá đỡ & Arm màn hình",
	"webcam":                "Webcam & Micro",
	"camera":                "Webcam & Micro",
	"mic":                   "Webcam & Micro",
	"microphone":            "Webcam & Micro",
	"webcam & micro":        "Webcam & Micro",
	"lamp":                  "Phụ kiện bàn làm việc",
	"light":                 "Phụ kiện bàn làm việc",
	"lightbar":              "Phụ kiện bàn làm việc",
	"deskmat":               "Phụ kiện bàn làm việc",
	"wrist rest":            "Phụ kiện bàn làm việc",
	"accessory":             "Phụ kiện bàn làm việc",
	"accessories":           "Phụ kiện bàn làm việc",
	"ke tay":                "Phụ kiện bàn làm việc",
	"lot ban":               "Phụ kiện bàn làm việc",
	"den man hinh":          "Phụ kiện bàn làm việc",
	"phu kien ban lam viec": "Phụ kiện bàn làm việc",
	"organizer":             "Tổ chức & Vệ sinh",
	"cleaning":              "Tổ chức & Vệ sinh",
	"ve sinh":               "Tổ chức & Vệ sinh",
	"gon cap":               "Tổ chức & Vệ sinh",
	"to chuc & ve sinh":     "Tổ chức & Vệ sinh",
}

// NormalizeCategoryFilter chuẩn hóa alias danh mục ("keyboard" → "Bàn phím cơ"); "" nếu trống.
func NormalizeCategoryFilter(category string) string {
	clean := strings.TrimSpace(category)
	if clean == "" {
		return ""
	}
	if v, ok := categoryAliases[FoldVietnamese(clean)]; ok {
		return v
	}
	return clean
}
