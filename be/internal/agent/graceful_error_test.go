package agent

import (
	"strings"
	"testing"
)

// Khi LLM tạm lỗi, chỉ nhắc "mô tả nội dung ảnh" nếu khách thật sự gửi ảnh (QA sheet TC-080).
func TestGracefulLiveErrorText(t *testing.T) {
	if strings.Contains(gracefulLiveErrorText(false), "ảnh") {
		t.Fatalf("không có ảnh mà vẫn nhắc ảnh: %q", gracefulLiveErrorText(false))
	}
	if !strings.Contains(gracefulLiveErrorText(true), "ảnh") {
		t.Fatalf("lượt có ảnh phải gợi ý mô tả ảnh: %q", gracefulLiveErrorText(true))
	}
}
