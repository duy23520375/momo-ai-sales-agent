// Package upload port be/app/services/upload_store.py: kiểm magic bytes, MIME khai báo, giải mã
// đủ ảnh PNG/JPEG/WebP, giới hạn 5 MiB / 25 megapixel và ánh xạ image_ref an toàn.
package upload

import (
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"image"
	_ "image/jpeg" // đăng ký bộ giải mã JPEG
	_ "image/png"  // đăng ký bộ giải mã PNG
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	_ "golang.org/x/image/webp" // đăng ký bộ giải mã WebP
)

const (
	MaxUploadBytes = 5 * 1024 * 1024
	MaxImagePixels = 25_000_000
	// BodyBytes là giới hạn body multipart (ảnh + 64 KiB phần đầu).
	BodyBytes = MaxUploadBytes + 64*1024
)

var (
	pngEndChunk = []byte("\x00\x00\x00\x00IEND\xaeB\x60\x82")
	imageRefRE  = regexp.MustCompile(`^img_[0-9a-f]{24}$`)
	sampleRefRE = regexp.MustCompile(`^sample:([a-zA-Z0-9_.-]+\.(?:png|jpg|jpeg|webp))$`)
	// Giới hạn tối đa 4 lượt image.Decode đồng thời (25 MP ~ 100 MB/ảnh) để chống vọt RAM.
	decodeSem = make(chan struct{}, 4)
)

// ValidationError là lỗi ảnh kèm mã HTTP.
type ValidationError struct {
	Status  int
	Message string
}

func (e *ValidationError) Error() string { return e.Message }

// Stored mô tả ảnh đã lưu hoặc ảnh mẫu.
type Stored struct {
	ImageRef  string
	MimeType  string
	SizeBytes int64
	Path      string
	URL       string
}

// Store gắn thư mục upload và thư mục ảnh mẫu.
type Store struct {
	Dir        string
	SamplesDir string
}

// New chuẩn hóa đường dẫn tuyệt đối.
func New(dir, samplesDir string) *Store {
	abs := func(p string) string {
		if a, err := filepath.Abs(p); err == nil {
			return filepath.Clean(a)
		}
		return filepath.Clean(p)
	}
	return &Store{Dir: abs(dir), SamplesDir: abs(samplesDir)}
}

// DetectMime kiểm magic bytes; trả ("", "") nếu không phải PNG/JPEG/WebP.
func DetectMime(data []byte) (string, string) {
	switch {
	case bytes.HasPrefix(data, []byte("\x89PNG\r\n\x1a\n")):
		return "image/png", ".png"
	case bytes.HasPrefix(data, []byte("\xff\xd8\xff")):
		return "image/jpeg", ".jpg"
	case len(data) >= 12 && string(data[:4]) == "RIFF" && string(data[8:12]) == "WEBP":
		return "image/webp", ".webp"
	}
	return "", ""
}

func completePNGEndCRC(data []byte) []byte {
	for missing := 1; missing <= 4; missing++ {
		if bytes.HasSuffix(data, pngEndChunk[:len(pngEndChunk)-missing]) {
			return append(append([]byte{}, data...), pngEndChunk[len(pngEndChunk)-missing:]...)
		}
	}
	return data
}

func validateContent(data []byte, mime string) error {
	corrupt := &ValidationError{Status: 415, Message: "Ảnh bị hỏng hoặc không đầy đủ. Vui lòng chọn ảnh khác."}
	if mime == "image/png" && !bytes.HasSuffix(data, pngEndChunk) {
		return corrupt
	}
	cfg, format, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || "image/"+format != mime {
		return corrupt
	}
	if int64(cfg.Width)*int64(cfg.Height) > MaxImagePixels {
		return &ValidationError{Status: 413, Message: "Ảnh vượt quá giới hạn 25 megapixel. Vui lòng chọn ảnh nhỏ hơn."}
	}
	decodeSem <- struct{}{}
	_, _, decErr := image.Decode(bytes.NewReader(data))
	<-decodeSem
	if decErr != nil {
		return corrupt
	}
	return nil
}

func normalizeDeclared(ct string) string {
	before, _, _ := strings.Cut(ct, ";")
	return strings.ToLower(strings.TrimSpace(before))
}

func newRef() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	return "img_" + hex.EncodeToString(b[:])[:24]
}

// Save kiểm và lưu ảnh; trả *ValidationError khi ảnh không hợp lệ, lỗi khác khi ghi đĩa hỏng.
func (s *Store) Save(data []byte, declared string) (*Stored, error) {
	if len(data) == 0 {
		return nil, &ValidationError{Status: 400, Message: "File ảnh trống, vui lòng chọn ảnh hợp lệ."}
	}
	mime, ext := DetectMime(data)
	if mime == "image/png" {
		data = completePNGEndCRC(data)
	}
	if len(data) > MaxUploadBytes {
		return nil, &ValidationError{Status: 413, Message: "Ảnh vượt quá giới hạn 5MB. Vui lòng chọn ảnh có dung lượng nhỏ hơn."}
	}
	if mime == "" {
		return nil, &ValidationError{Status: 415, Message: "Định dạng ảnh không hợp lệ. Chỉ chấp nhận ảnh PNG, JPEG hoặc WebP."}
	}
	d := normalizeDeclared(declared)
	allowed := d == "" || d == "application/octet-stream" || d == mime || (mime == "image/jpeg" && d == "image/jpg")
	if !allowed {
		return nil, &ValidationError{Status: 415, Message: "Kiểu MIME khai báo không khớp với dữ liệu thực của ảnh."}
	}
	if err := validateContent(data, mime); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(s.Dir, 0o755); err != nil {
		return nil, err
	}
	ref := newRef()
	target := filepath.Join(s.Dir, ref+ext)
	if filepath.Dir(target) != s.Dir {
		return nil, &ValidationError{Status: 400, Message: "Đường dẫn lưu ảnh không hợp lệ."}
	}
	if err := os.WriteFile(target, data, 0o644); err != nil {
		return nil, err
	}
	return &Stored{ImageRef: ref, MimeType: mime, SizeBytes: int64(len(data)), Path: target,
		URL: "/api/uploads/" + ref}, nil
}

func inspect(path string) (string, int64, bool) {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 {
		return "", 0, false
	}
	f, err := os.Open(path)
	if err != nil {
		return "", 0, false
	}
	defer f.Close()
	head := make([]byte, 16)
	n, _ := io.ReadFull(f, head)
	mime, _ := DetectMime(head[:n])
	if mime == "" {
		return "", 0, false
	}
	return mime, info.Size(), true
}

// Resolve ánh xạ `img_<hex>` hoặc `sample:<file>` sang file an toàn; nil nếu không có.
func (s *Store) Resolve(imageRef string) *Stored {
	ref := strings.TrimSpace(imageRef)
	if ref == "" {
		return nil
	}
	if imageRefRE.MatchString(ref) {
		for _, ext := range []string{".png", ".jpg", ".webp"} {
			candidate := filepath.Join(s.Dir, ref+ext)
			info, err := os.Stat(candidate)
			if err != nil || !info.Mode().IsRegular() {
				continue
			}
			mime, size, ok := inspect(candidate)
			if !ok {
				return nil
			}
			return &Stored{ImageRef: ref, MimeType: mime, SizeBytes: size, Path: candidate, URL: "/api/uploads/" + ref}
		}
		return nil
	}
	if m := sampleRefRE.FindStringSubmatch(ref); m != nil {
		name := m[1]
		if strings.Contains(name, "..") {
			return nil
		}
		candidate := filepath.Join(s.SamplesDir, name)
		if filepath.Dir(candidate) != s.SamplesDir {
			return nil
		}
		mime, size, ok := inspect(candidate)
		if !ok {
			return nil
		}
		canonical := "sample:" + name
		return &Stored{ImageRef: canonical, MimeType: mime, SizeBytes: size, Path: candidate, URL: "/api/uploads/" + canonical}
	}
	return nil
}

// DataURL đọc ảnh và mã hóa base64 data URL cho model Vision.
func (s *Store) DataURL(imageRef string) (*Stored, string, error) {
	st := s.Resolve(imageRef)
	if st == nil {
		return nil, "", os.ErrNotExist
	}
	raw, err := os.ReadFile(st.Path)
	if err != nil {
		return nil, "", err
	}
	return st, "data:" + st.MimeType + ";base64," + base64.StdEncoding.EncodeToString(raw), nil
}
