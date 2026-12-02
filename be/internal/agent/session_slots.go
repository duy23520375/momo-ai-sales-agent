package agent

import (
	"context"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/store"
)

// slotsFromUpsert là phần thông tin khách tự cung cấp trong lượt này, ghi vào chat_sessions.slots.
// Chỉ gồm dữ liệu người đang chat nhập, không bao giờ chứa giá trị cũ đọc từ hồ sơ.
func slotsFromUpsert(up *business.CustomerUpsert) map[string]any {
	out := map[string]any{}
	for k, v := range map[string]string{"name": up.Name, "phone": up.Phone, "email": up.Email, "customer_type": up.CustomerType} {
		if v != "" {
			out[k] = v
		}
	}
	for k, v := range up.ProfilePatch {
		out[k] = v
	}
	return out
}

// SessionSlotsPatch gộp slots_patch của các lần lưu hồ sơ thành công trong lượt (lần sau ghi đè lần trước).
func SessionSlotsPatch(recs []Record) map[string]any {
	var out map[string]any
	for _, r := range recs {
		if r.Name != "save_customer_profile" || !r.OK {
			continue
		}
		patch, ok := r.Output["slots_patch"].(map[string]any)
		if !ok {
			continue
		}
		if out == nil {
			out = map[string]any{}
		}
		for k, v := range patch {
			out[k] = v
		}
	}
	return out
}

// fillFromSlots điền các trường khách đã khai trước đó trong cùng phiên (vd tên công ty/MST khi chưa có SĐT)
// vào lần lưu hồ sơ hiện tại; chỉ điền trường còn trống, không điền SĐT.
func fillFromSlots(in *business.CustomerInput, slots map[string]any) {
	str := func(dst **string, key string) {
		if *dst != nil {
			return
		}
		if v, ok := slots[key].(string); ok && v != "" {
			*dst = &v
		}
	}
	str(&in.Name, "name")
	str(&in.Device, "device")
	str(&in.CustomerType, "customer_type")
	str(&in.Email, "email")
	str(&in.Company, "company")
	str(&in.TaxID, "tax_id")
	str(&in.Address, "address")
	str(&in.Notes, "notes")
	if in.Budget == nil {
		if v, ok := slots["budget"]; ok && v != nil {
			in.Budget = v
		}
	}
}

// loadSessionSlots đọc slots hiện có của phiên chat (rỗng nếu phiên chưa lưu).
func loadSessionSlots(ctx context.Context, d *Deps, sessionID string) map[string]any {
	if sessionID == "" || d.Pool == nil {
		return nil
	}
	var raw []byte
	if err := d.Pool.QueryRow(ctx, "SELECT slots FROM chat_sessions WHERE id = $1", sessionID).Scan(&raw); err != nil {
		return nil
	}
	return store.DecodeObject(raw)
}
