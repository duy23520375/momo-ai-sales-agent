package agent

import (
	"fmt"
	"strings"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/store"
)

// Port các hàm trình bày của be/app/api/chat.py: tóm tắt tool, trích artifact và khử trùng lặp.

func optIntAny(v any) any {
	if n, ok := business.StrictInt(v); ok {
		return n
	}
	if n, ok := store.JSONInt(v); ok {
		if _, isBool := v.(bool); !isBool {
			return n
		}
	}
	return nil
}

func safeInt(v any) int64 {
	if n, ok := optIntAny(v).(int64); ok {
		return n
	}
	return 0
}

func safeList(v any) []any {
	if l, ok := v.([]any); ok {
		return l
	}
	return []any{}
}

func strDefault(v any, def string) string {
	if !store.Truthy(v) {
		return def
	}
	return business.PyStr(v)
}

// SummarizeToolOutput port _summarize_tool_output.
func SummarizeToolOutput(name string, ok bool, out map[string]any) string {
	if !ok {
		if store.Truthy(out["error"]) {
			return business.PyStr(out["error"])
		}
		if store.Truthy(out["message"]) {
			return business.PyStr(out["message"])
		}
		return "Thất bại"
	}
	if c, isMap := out["customer"].(map[string]any); name == "save_customer_profile" && isMap {
		n := strDefault(c["name"], "Khách hàng")
		if store.Truthy(out["returning"]) {
			return "Khách quen: " + n
		}
		return "Đã lưu hồ sơ: " + n
	}
	switch {
	case name == "verify_and_lookup_order" && store.Truthy(out["order_code"]):
		return fmt.Sprintf("Xác thực đơn %s", business.PyStr(out["order_code"]))
	case name == "upsert_support_ticket" && store.Truthy(out["code"]):
		verb := "Tạo phiếu"
		if out["action"] == "updated" {
			verb = "Gộp phiếu"
		}
		return fmt.Sprintf("%s %s", verb, business.PyStr(out["code"]))
	case name == "create_order_with_qr" && store.Truthy(out["order_code"]):
		code := business.PyStr(out["order_code"])
		if t, ok := optIntAny(out["total"]).(int64); ok {
			return fmt.Sprintf("Đơn %s · %s₫", code, business.FormatVND(t))
		}
		return "Đơn " + code
	case name == "verify_payment_receipt" && store.Truthy(out["order_code"]):
		return fmt.Sprintf("Đối soát %s", business.PyStr(out["order_code"]))
	case name == "request_owner_approval" && store.Truthy(out["code"]):
		verb := "Chờ duyệt"
		if out["action"] == "updated" {
			verb = "Cập nhật duyệt"
		}
		return fmt.Sprintf("%s %s", verb, business.PyStr(out["code"]))
	}
	if items, ok := out["items"].([]any); ok {
		return fmt.Sprintf("Tìm thấy %d kết quả", len(items))
	}
	if t, ok := optIntAny(out["total"]).(int64); ok {
		return fmt.Sprintf("Tổng %s₫", business.FormatVND(t))
	}
	return "Hoàn tất"
}

func orderArtifactFrom(order map[string]any, fallbackCode any, withItems bool, out map[string]any) map[string]any {
	art := map[string]any{
		"type":               "order",
		"order_code":         strDefault(valueOr(order["order_code"], fallbackCode), ""),
		"order_status":       strDefault(order["order_status"], "created"),
		"payment_status":     strDefault(order["payment_status"], "pending"),
		"payment_method":     strDefault(order["payment_method"], "vietqr"),
		"installment_months": optIntAny(order["installment_months"]),
		"subtotal":           optIntAny(order["subtotal"]),
		"discount":           optIntAny(order["discount"]),
		"total":              safeInt(order["total"]),
	}
	if !store.Truthy(order["order_code"]) {
		art["order_code"] = strDefault(fallbackCode, "")
	}
	if withItems {
		art["items"] = safeList(order["items"])
	}
	return art
}

// ExtractToolArtifacts port _extract_tool_artifacts.
func ExtractToolArtifacts(name string, ok bool, out map[string]any) []map[string]any {
	if !ok || store.Truthy(out["already_created"]) {
		return nil
	}
	if name == "create_order_with_qr" {
		var arts []map[string]any
		if store.Truthy(out["order_code"]) {
			var months any
			if inst, ok := out["installment"].(map[string]any); ok {
				months = optIntAny(inst["months"])
			}
			arts = append(arts, map[string]any{
				"type": "order", "order_code": business.PyStr(out["order_code"]),
				"order_status":       strDefault(out["order_status"], "created"),
				"payment_status":     strDefault(out["payment_status"], "pending"),
				"payment_method":     strDefault(out["payment_method"], "vietqr"),
				"installment_months": months, "subtotal": optIntAny(out["subtotal"]), "discount": optIntAny(out["discount"]),
				"total": safeInt(out["total"]), "items": safeList(out["items"]),
			})
		}
		if qr, ok := out["artifact"].(map[string]any); ok {
			arts = append(arts, qr)
		}
		return arts
	}
	if existing, ok := out["artifact"].(map[string]any); ok {
		return []map[string]any{existing}
	}
	switch name {
	case "verify_and_lookup_order":
		order, ok := out["order"].(map[string]any)
		if !ok {
			return nil
		}
		art := orderArtifactFrom(order, out["order_code"], false, out)
		art["created_at"] = order["created_at"]
		art["items_warranty"] = safeList(out["items_warranty"])
		return []map[string]any{art}
	case "upsert_support_ticket":
		t, ok := out["ticket"].(map[string]any)
		if !ok {
			return nil
		}
		comments := safeList(t["comments"])
		var latest any
		if len(comments) > 1 {
			if c, ok := comments[len(comments)-1].(map[string]any); ok {
				if s := strings.TrimSpace(business.PyStr(valueOr(c["text"], ""))); s != "" && c["text"] != nil {
					latest = s
				}
			}
		}
		var count any = optIntAny(t["comment_count"])
		if count == nil {
			if len(comments) > 0 {
				count = int64(len(comments))
			} else {
				count = int64(1)
			}
		}
		return []map[string]any{{"type": "ticket", "action": strDefault(out["action"], "created"),
			"code": strDefault(valueOr(t["code"], out["code"]), ""), "order_code": t["order_code"],
			"status": strDefault(t["status"], "open"), "priority": strDefault(t["priority"], "normal"),
			"summary": strDefault(t["summary"], ""), "comment_count": count, "latest_comment": latest}}
	case "verify_payment_receipt":
		var arts []map[string]any
		if order, ok := out["order"].(map[string]any); ok && (store.Truthy(order["order_code"]) || store.Truthy(out["order_code"])) {
			arts = append(arts, orderArtifactFrom(order, out["order_code"], true, out))
		}
		if ap, ok := out["approval"].(map[string]any); ok && store.Truthy(ap["code"]) {
			arts = append(arts, map[string]any{"type": "approval", "action": strDefault(out["approval_action"], "created"),
				"code": business.PyStr(ap["code"]), "approval_kind": strDefault(ap["approval_kind"], "receipt_review"),
				"order_code": ap["order_code"], "status": strDefault(ap["status"], "pending"),
				"priority": strDefault(ap["priority"], "high"), "summary": strDefault(ap["summary"], ""),
				"requested_discount_pct": optIntAny(ap["requested_discount_pct"])})
		}
		return arts
	case "request_owner_approval":
		ap, ok := out["approval"].(map[string]any)
		if !ok {
			return nil
		}
		return []map[string]any{{"type": "approval", "action": strDefault(out["action"], "created"),
			"code": strDefault(valueOr(ap["code"], out["code"]), ""), "approval_kind": strDefault(ap["approval_kind"], "b2b_discount"),
			"order_code": ap["order_code"], "status": strDefault(ap["status"], "pending"),
			"priority": strDefault(ap["priority"], "normal"), "summary": strDefault(ap["summary"], ""),
			"requested_discount_pct": optIntAny(ap["requested_discount_pct"])}}
	}
	return nil
}

// ArtifactDedupKey port _artifact_dedup_key ("" nếu không khử trùng).
func ArtifactDedupKey(a map[string]any) string {
	t := business.PyStr(valueOr(a["type"], ""))
	switch {
	case t == "order" && store.Truthy(a["order_code"]):
		return "order|" + business.PyStr(a["order_code"])
	case (t == "qr" || t == "vietqr") && store.Truthy(a["order_code"]):
		return "qr|" + business.PyStr(a["order_code"])
	case (t == "ticket" || t == "approval") && store.Truthy(a["code"]):
		return t + "|" + business.PyStr(a["code"])
	}
	return ""
}

// DedupTurnArtifacts port _dedup_turn_artifacts.
func DedupTurnArtifacts(arts []map[string]any) []map[string]any {
	hasNonEmpty := false
	for _, a := range arts {
		if a["type"] == "products" && store.Truthy(a["items"]) {
			hasNonEmpty = true
		}
	}
	if !hasNonEmpty {
		return arts
	}
	var out []map[string]any
	for _, a := range arts {
		if !(a["type"] == "products" && !store.Truthy(a["items"])) {
			out = append(out, a)
		}
	}
	return out
}
