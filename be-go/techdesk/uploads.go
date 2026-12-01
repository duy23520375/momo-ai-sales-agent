package techdesk

import (
	"bytes"
	"errors"
	"io"
	"mime"
	"mime/multipart"
	"net/http"
	"strings"

	"encore.dev"
	"encore.dev/rlog"

	"techdesk.local/be-go/api"
	"techdesk.local/be-go/internal/guard"
	"techdesk.local/be-go/internal/upload"
)

const uploadStoreFailed = "Máy chủ tạm thời chưa lưu ảnh được, anh/chị vui lòng thử lại sau ít phút ạ."

// demoGate port DemoProtectionMiddleware cho POST chat/upload: mã demo → hạn mức IP →
// (upload) hạn mức phiên → giới hạn byte body. Trả body đã đọc; nil khi đã ghi lỗi.
func (s *Service) demoGate(w http.ResponseWriter, req *http.Request, route string, budget int, bodyLimit int64) ([]byte, bool) {
	ip := s.clientIP(req)
	if !api.CheckDemoAccessCode(req, s.cfg.DemoAccessCode) {
		if s.rateLimited(w, guard.Key{Route: "demo", Scope: "auth_fail", Value: ip}, guard.DemoAuthFailuresPerMinute) {
			return nil, false
		}
		api.WriteDetailError(w, http.StatusUnauthorized, "Vui lòng nhập mã truy cập demo hợp lệ.", nil)
		return nil, false
	}
	if s.rateLimited(w, guard.Key{Route: route, Scope: "ip", Value: ip}, budget) {
		return nil, false
	}
	if route == "upload" {
		session := strings.TrimSpace(req.Header.Get("X-Chat-Session-Id"))
		if len([]rune(session)) > guard.SessionIDLength {
			api.WriteDetailError(w, http.StatusUnprocessableEntity, "Mã phiên chat không hợp lệ.", nil)
			return nil, false
		}
		if session != "" && s.rateLimited(w, guard.Key{Route: route, Scope: "session", Value: session}, s.cfg.UploadRatePerSession) {
			return nil, false
		}
	}
	raw, tooLarge, err := api.ReadBoundedBody(req, bodyLimit)
	if tooLarge {
		api.WriteDetailError(w, http.StatusRequestEntityTooLarge, "Yêu cầu vượt quá dung lượng cho phép.", nil)
		return nil, false
	}
	if err != nil {
		api.WriteDetailError(w, http.StatusBadRequest, "Không đọc được nội dung yêu cầu.", nil)
		return nil, false
	}
	return raw, true
}

// UploadImage port POST /api/uploads (multipart, trường "file").
//
//encore:api public raw method=POST path=/api/uploads
func (s *Service) UploadImage(w http.ResponseWriter, req *http.Request) {
	raw, ok := s.demoGate(w, req, "upload", s.cfg.UploadRatePerIP, upload.BodyBytes)
	if !ok {
		return
	}
	data, declared, found := readMultipartFile(req.Header.Get("Content-Type"), raw)
	if !found {
		api.WriteValidationError(w, []api.ValidationErrorItem{api.Missing("body", "file")})
		return
	}
	stored, err := s.uploads.Save(data, declared)
	var verr *upload.ValidationError
	switch {
	case errors.As(err, &verr):
		api.WriteDetailError(w, verr.Status, verr.Message, nil)
		return
	case err != nil:
		rlog.Error("cannot store upload", "upload_dir", s.uploads.Dir, "err", err)
		api.WriteDetailError(w, http.StatusServiceUnavailable, uploadStoreFailed, nil)
		return
	}
	api.WriteJSON(w, http.StatusOK, map[string]any{
		"ok": true, "image_ref": stored.ImageRef, "mime_type": stored.MimeType,
		"size_bytes": stored.SizeBytes, "url": stored.URL,
	})
}

// readMultipartFile lấy tối đa MaxUploadBytes+1 byte của phần "file" và Content-Type khai báo.
func readMultipartFile(contentType string, body []byte) ([]byte, string, bool) {
	mediaType, params, err := mime.ParseMediaType(contentType)
	if err != nil || mediaType != "multipart/form-data" || params["boundary"] == "" {
		return nil, "", false
	}
	mr := multipart.NewReader(bytes.NewReader(body), params["boundary"])
	for {
		part, err := mr.NextPart()
		if err != nil {
			return nil, "", false
		}
		if part.FormName() != "file" || part.FileName() == "" {
			continue
		}
		data, err := io.ReadAll(io.LimitReader(part, upload.MaxUploadBytes+1))
		if err != nil {
			return nil, "", false
		}
		return data, part.Header.Get("Content-Type"), true
	}
}

// GetUpload port GET /api/uploads/{image_ref}.
//
//encore:api public raw method=GET path=/api/uploads/:image_ref
func (s *Service) GetUpload(w http.ResponseWriter, req *http.Request) {
	s.serveUpload(w, req, encore.CurrentRequest().PathParams.Get("image_ref"))
}

func (s *Service) serveUpload(w http.ResponseWriter, req *http.Request, ref string) {
	if strings.Contains(ref, "/") {
		// Starlette không khớp route khi path param đã giải mã chứa "/".
		api.WriteDetailError(w, http.StatusNotFound, "Not Found", nil)
		return
	}
	stored := s.uploads.Resolve(ref)
	if stored == nil {
		api.WriteDetailError(w, http.StatusNotFound, "Không tìm thấy ảnh đính kèm.", nil)
		return
	}
	w.Header().Set("Content-Type", stored.MimeType)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "private, max-age=3600")
	http.ServeFile(w, req, stored.Path)
}
