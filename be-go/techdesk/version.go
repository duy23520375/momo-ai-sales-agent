package techdesk

import (
	"net/http"

	"techdesk.local/be-go/api"
)

// spikeMarker đổi giá trị để đo vòng sửa code → response mới (§14).
const spikeMarker = "m0"

// SpikeVersion trả dấu phiên bản code đang chạy (chỉ profile dev/spike).
//
//encore:api public raw method=GET path=/api/_spike/version
func (s *Service) SpikeVersion(w http.ResponseWriter, req *http.Request) {
	if !s.spikeGuard(w) {
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]string{"marker": spikeMarker})
}
