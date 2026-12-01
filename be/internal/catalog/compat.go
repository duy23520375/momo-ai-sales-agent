package catalog

import (
	"encoding/json"
	"fmt"
	"strings"
)

// USBAAdapterSKU là hub rẻ nhất có cổng USB-A, gợi ý khi máy chỉ có USB-C.
const USBAAdapterSKU = "HUB-003"

// Device mô tả một loại máy của khách cho ống kính tương thích.
type Device struct {
	Key            string
	Label          string
	OS             string
	HasUSBC        bool
	HasUSBA        bool
	HasThunderbolt bool
	OSAliases      []string
}

func (d Device) supports(osCompat []string) bool {
	names := append([]string{d.OS}, d.OSAliases...)
	for _, name := range names {
		for _, item := range osCompat {
			if item == name {
				return true
			}
		}
	}
	return false
}

// Devices giữ đúng thứ tự khai báo của Python (dict giữ thứ tự chèn).
var Devices = []Device{
	{Key: "macbook", Label: "MacBook (USB-C / Thunderbolt)", OS: "macOS", HasUSBC: true, HasThunderbolt: true},
	{Key: "windows-usbc", Label: "Laptop Windows có USB-C", OS: "Windows", HasUSBC: true, HasUSBA: true},
	{Key: "windows-usba", Label: "Laptop Windows chỉ có USB-A", OS: "Windows", HasUSBA: true},
	{Key: "ipad", Label: "iPad cổng USB-C", OS: "iPadOS", HasUSBC: true, OSAliases: []string{"iOS"}},
}

// DeviceByKey tra thiết bị theo khóa.
func DeviceByKey(key string) (Device, bool) {
	for _, d := range Devices {
		if d.Key == key {
			return d, true
		}
	}
	return Device{}, false
}

// CompatVerdict là nhãn tương thích của một sản phẩm với một máy.
type CompatVerdict struct {
	Status     string
	Reason     string
	SuggestSKU string
}

// CompatItem là phần tử JSON trả cho FE (suggest_sku null khi không có).
type CompatItem struct {
	SKU        string  `json:"sku"`
	Status     string  `json:"status"`
	Reason     string  `json:"reason"`
	SuggestSKU *string `json:"suggest_sku"`
}

// AsItem đổi verdict sang phần tử JSON.
func (v CompatVerdict) AsItem(sku string) CompatItem {
	item := CompatItem{SKU: sku, Status: v.Status, Reason: v.Reason}
	if v.SuggestSKU != "" {
		s := v.SuggestSKU
		item.SuggestSKU = &s
	}
	return item
}

func textList(raw any) []string {
	switch val := raw.(type) {
	case string:
		return []string{val}
	case []any:
		var out []string
		for _, item := range val {
			switch x := item.(type) {
			case string:
				out = append(out, x)
			case float64:
				out = append(out, pyNumber(x))
			case json.Number:
				out = append(out, x.String())
			}
		}
		return out
	}
	return nil
}

// pyNumber in số giống str() của Python cho int/float lấy từ JSON.
func pyNumber(x float64) string {
	if x == float64(int64(x)) {
		return fmt.Sprintf("%d", int64(x))
	}
	return fmt.Sprintf("%v", x)
}

// isPyInt mô phỏng isinstance(x, int) với giá trị JSON đã giải mã (không chấp nhận bool).
func isPyInt(raw any) (int64, bool) {
	switch x := raw.(type) {
	case float64:
		if x == float64(int64(x)) {
			return int64(x), true
		}
	case int:
		return int64(x), true
	case int64:
		return x, true
	case json.Number:
		if n, err := x.Int64(); err == nil {
			return n, true
		}
	}
	return 0, false
}

func needsUSBA(link string, receiverIsUSBC bool) bool {
	lower := strings.ToLower(link)
	if strings.Contains(lower, "usb-a") {
		return true
	}
	return strings.HasPrefix(lower, "2.4ghz") && !strings.Contains(lower, "usb-c") && !receiverIsUSBC
}

func checkHostPort(hostPort string, d Device) CompatVerdict {
	lower := strings.ToLower(hostPort)
	if !d.HasUSBC {
		return CompatVerdict{Status: "no", Reason: "Máy không có cổng USB-C để cắm hub"}
	}
	if strings.HasPrefix(lower, "thunderbolt") && !d.HasThunderbolt {
		return CompatVerdict{Status: "warn", Reason: "Cần cổng Thunderbolt 4/USB4 để chạy đủ tốc độ"}
	}
	return CompatVerdict{Status: "ok", Reason: "Cắm thẳng cổng USB-C của máy"}
}

func anyOf(items []string, pred func(string) bool) bool {
	for _, it := range items {
		if pred(it) {
			return true
		}
	}
	return false
}

func checkConnection(links []string, d Device) CompatVerdict {
	lowered := make([]string, len(links))
	for i, l := range links {
		lowered[i] = strings.ToLower(l)
	}
	if anyOf(lowered, func(l string) bool { return strings.Contains(l, "bluetooth") }) {
		return CompatVerdict{Status: "ok", Reason: "Kết nối Bluetooth, không cần cổng"}
	}
	if d.HasUSBC && anyOf(lowered, func(l string) bool {
		return strings.Contains(l, "usb-c") && !strings.Contains(l, "adapter")
	}) {
		return CompatVerdict{Status: "ok", Reason: "Cắm thẳng cổng USB-C"}
	}
	if d.HasUSBC && anyOf(lowered, func(l string) bool { return strings.Contains(l, "adapter usb-c") }) {
		return CompatVerdict{Status: "ok", Reason: "Có sẵn adapter USB-C đi kèm"}
	}
	receiverIsUSBC := anyOf(lowered, func(l string) bool {
		return strings.Contains(l, "receiver") && strings.Contains(l, "usb-c")
	})
	if anyOf(links, func(l string) bool { return needsUSBA(l, receiverIsUSBC) }) {
		if d.HasUSBA {
			return CompatVerdict{Status: "ok", Reason: "Cắm cổng USB-A của máy"}
		}
		return CompatVerdict{Status: "warn", Reason: "Cần thêm hub USB-C ra USB-A", SuggestSKU: USBAAdapterSKU}
	}
	if anyOf(lowered, func(l string) bool { return strings.Contains(l, "aux") }) {
		return CompatVerdict{Status: "ok", Reason: "Cắm jack 3.5mm"}
	}
	if anyOf(lowered, func(l string) bool { return strings.Contains(l, "usb-c") }) && !d.HasUSBC {
		return CompatVerdict{Status: "no", Reason: "Cần cổng USB-C, máy không có"}
	}
	return CompatVerdict{Status: "neutral", Reason: "Chưa đủ thông số kết nối để kết luận"}
}

// CheckProduct trả một nhãn tương thích ngắn cho một sản phẩm với một loại máy.
func CheckProduct(specs map[string]any, d Device) CompatVerdict {
	if specs == nil {
		specs = map[string]any{}
	}
	osCompat := textList(specs["os_compat"])
	if len(osCompat) > 0 && !d.supports(osCompat) {
		links := textList(specs["connection"])
		if d.Key == "ipad" && anyOf(links, func(l string) bool {
			return strings.Contains(strings.ToLower(l), "bluetooth")
		}) {
			return CompatVerdict{Status: "warn", Reason: "Hãng chưa xác nhận iPadOS, thường vẫn dùng qua Bluetooth"}
		}
		return CompatVerdict{Status: "no", Reason: "Hãng chưa hỗ trợ " + d.OS}
	}

	if hp, ok := specs["host_port"].(string); ok && strings.TrimSpace(hp) != "" {
		return checkHostPort(hp, d)
	}

	if conn, ok := specs["connector"].(string); ok && strings.HasPrefix(strings.ToLower(conn), "usb-c to usb-c") {
		if !d.HasUSBC {
			return CompatVerdict{Status: "no", Reason: "Máy không có cổng USB-C"}
		}
		if power := specs["power_w"]; pyTruthy(power) {
			return CompatVerdict{Status: "ok", Reason: fmt.Sprintf("Sạc & truyền dữ liệu USB-C %sW", pyStr(power))}
		}
		return CompatVerdict{Status: "ok", Reason: "Dùng cổng USB-C"}
	}

	ports := textList(specs["ports"])
	if pw, ok := isPyInt(specs["power_w"]); ok && anyOf(ports, func(p string) bool {
		return strings.Contains(strings.ToLower(p), "usb-c pd")
	}) {
		if !d.HasUSBC {
			return CompatVerdict{Status: "warn", Reason: "Máy sạc bằng adapter riêng, chỉ sạc được phụ kiện"}
		}
		return CompatVerdict{Status: "ok", Reason: fmt.Sprintf("Sạc nhanh PD %dW cho máy", pw)}
	}

	if links := textList(specs["connection"]); len(links) > 0 {
		return checkConnection(links, d)
	}

	if maxInch, ok := isPyInt(specs["max_laptop_inch"]); ok {
		if d.Key == "ipad" {
			return CompatVerdict{Status: "neutral", Reason: fmt.Sprintf("Thiết kế cho laptop tới %d inch", maxInch)}
		}
		return CompatVerdict{Status: "ok", Reason: fmt.Sprintf("Đỡ laptop tới %d inch", maxInch)}
	}
	return CompatVerdict{Status: "neutral", Reason: "Dùng độc lập, không phụ thuộc máy"}
}

func pyTruthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case float64:
		return x != 0
	case json.Number:
		f, _ := x.Float64()
		return f != 0
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}

func pyStr(v any) string {
	switch x := v.(type) {
	case string:
		return x
	case float64:
		return pyNumber(x)
	case json.Number:
		return x.String()
	case bool:
		if x {
			return "True"
		}
		return "False"
	}
	return fmt.Sprint(v)
}

var (
	usbCWords       = []string{"usb-c", "usb c", "type-c", "type c", "thunderbolt", "usb4"}
	noUSBCPhrases   = []string{"không có usb-c", "không có usb c", "không có type-c", "không có cổng c"}
	usbAWords       = []string{"usb-a", "usb a"}
	windowsHintWord = []string{
		"windows", "thinkpad", " dell", " hp ", "asus", "lenovo", "acer", " msi", "laptop",
		"surface", " pc ",
	}
)

func containsAny(text string, words []string) bool {
	for _, w := range words {
		if strings.Contains(text, w) {
			return true
		}
	}
	return false
}

// DeviceFromText đoán loại máy từ ô "thiết bị đang dùng" (vd "MacBook Air M2" → macbook).
func DeviceFromText(raw string) string {
	text := " " + strings.Join(strings.Fields(strings.ToLower(raw)), " ") + " "
	if strings.TrimSpace(text) == "" {
		return ""
	}
	if strings.Contains(text, "ipad") {
		return "ipad"
	}
	if containsAny(text, []string{"macbook", " mac ", "imac"}) {
		return "macbook"
	}
	if containsAny(text, noUSBCPhrases) || (containsAny(text, usbAWords) && !containsAny(text, usbCWords)) {
		return "windows-usba"
	}
	if containsAny(text, windowsHintWord) {
		return "windows-usbc"
	}
	return ""
}
