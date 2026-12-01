package upload

import (
	"bytes"
	"image"
	"image/color"
	"image/png"
	"testing"
)

func TestSaveAndResolveValidPNGAndRejectBadMime(t *testing.T) {
	dir := t.TempDir()
	st := New(dir, dir)

	img := image.NewRGBA(image.Rect(0, 0, 4, 4))
	img.Set(0, 0, color.RGBA{R: 255, A: 255})
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatalf("png encode: %v", err)
	}

	saved, err := st.Save(buf.Bytes(), "image/png")
	if err != nil {
		t.Fatalf("Save valid PNG: %v", err)
	}
	if st.Resolve(saved.ImageRef) == nil {
		t.Fatalf("Resolve(%q) returned nil", saved.ImageRef)
	}

	if _, err := st.Save(buf.Bytes(), "image/jpeg"); err == nil {
		t.Fatalf("expected MIME mismatch error")
	}
}
