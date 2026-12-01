package retrieval

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"strings"
	"sync"
	"time"
)

const MaxEmbedBatchSize = 64

// Client giao tiếp với service Embedder E5 384 chiều hiện hữu (§11).
type Client struct {
	baseURL     string
	expectedDim int
	httpClient  *http.Client

	mu          sync.Mutex
	cache       map[string][]float32
	cacheOrder  []string
	circuitOpen time.Time
}

const (
	queryCacheMax   = 256
	circuitCooldown = 15 * time.Second
)

// ErrCircuitOpen báo Embedder vừa lỗi kết nối, chưa thử lại trong 15 giây (như Python).
var ErrCircuitOpen = errors.New("embedder circuit breaker is open")

// EmbedQuery nhúng một câu truy vấn, có cache LRU theo chuỗi đã chuẩn hóa và circuit breaker
// 15 giây sau lỗi kết nối, khớp be/app/rag/embedder_client.py.
func (c *Client) EmbedQuery(ctx context.Context, text string) ([]float32, error) {
	key := strings.Join(strings.Fields(strings.ToLower(strings.TrimSpace(text))), " ")
	c.mu.Lock()
	if vec, ok := c.cache[key]; ok {
		c.touch(key)
		c.mu.Unlock()
		return vec, nil
	}
	if time.Now().Before(c.circuitOpen) {
		c.mu.Unlock()
		return nil, ErrCircuitOpen
	}
	c.mu.Unlock()

	vecs, err := c.Embed(ctx, []string{text}, "query")
	c.mu.Lock()
	defer c.mu.Unlock()
	if err != nil {
		var netErr interface{ Timeout() bool }
		if errors.As(err, &netErr) || isTransportErr(err) {
			c.circuitOpen = time.Now().Add(circuitCooldown)
		}
		return nil, err
	}
	c.circuitOpen = time.Time{}
	if c.cache == nil {
		c.cache = map[string][]float32{}
	}
	c.cache[key] = vecs[0]
	c.touch(key)
	if len(c.cacheOrder) > queryCacheMax {
		oldest := c.cacheOrder[0]
		c.cacheOrder = c.cacheOrder[1:]
		delete(c.cache, oldest)
	}
	return vecs[0], nil
}

func (c *Client) touch(key string) {
	for i, k := range c.cacheOrder {
		if k == key {
			c.cacheOrder = append(c.cacheOrder[:i], c.cacheOrder[i+1:]...)
			break
		}
	}
	c.cacheOrder = append(c.cacheOrder, key)
}

// ResetCache xóa cache truy vấn và đóng circuit breaker (dùng trong test).
func (c *Client) ResetCache() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.cache = nil
	c.cacheOrder = nil
	c.circuitOpen = time.Time{}
}

type transportError struct{ err error }

func (e transportError) Error() string { return e.err.Error() }
func (e transportError) Unwrap() error { return e.err }

func isTransportErr(err error) bool {
	var te transportError
	return errors.As(err, &te)
}

type healthResp struct {
	Status string `json:"status"`
	Dim    int    `json:"dim"`
	Model  string `json:"model"`
}

type embedReq struct {
	Texts []string `json:"texts"`
	Kind  string   `json:"kind"`
}

type embedResp struct {
	Vectors [][]float64 `json:"vectors"`
	Dim     int         `json:"dim"`
}

// NewClient tạo HTTP client có timeout kết nối lại lâu dài tới Embedder.
func NewClient(baseURL string, expectedDim int, timeout time.Duration) *Client {
	if expectedDim <= 0 {
		expectedDim = 384
	}
	if timeout <= 0 {
		timeout = 6 * time.Second
	}
	return &Client{
		baseURL:     strings.TrimRight(strings.TrimSpace(baseURL), "/"),
		expectedDim: expectedDim,
		httpClient: &http.Client{
			Timeout: timeout,
			Transport: &http.Transport{
				MaxIdleConns:        16,
				MaxIdleConnsPerHost: 8,
				IdleConnTimeout:     60 * time.Second,
			},
		},
	}
}

// CheckHealth kiểm tra GET /health của Embedder và đối chiếu đúng số chiều 384d.
func (c *Client) CheckHealth(ctx context.Context) error {
	if c == nil || c.baseURL == "" {
		return errors.New("embedder URL is empty")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.baseURL+"/health", nil)
	if err != nil {
		return err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("embedder health request: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("embedder health status %d", resp.StatusCode)
	}
	var payload healthResp
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return fmt.Errorf("decode embedder health: %w", err)
	}
	if payload.Status != "ok" || payload.Dim != c.expectedDim {
		return fmt.Errorf("unexpected embedder health: status=%q dim=%d (want %d)", payload.Status, payload.Dim, c.expectedDim)
	}
	return nil
}

// Embed gửi POST /embed với kind="query"|"passage" và kiểm chứng vector trả về hợp lệ, hữu hạn, đúng 384 chiều.
func (c *Client) Embed(ctx context.Context, texts []string, kind string) ([][]float32, error) {
	if len(texts) == 0 {
		return nil, errors.New("texts must not be empty")
	}
	if len(texts) > MaxEmbedBatchSize {
		return nil, fmt.Errorf("embed batch size %d exceeds max %d", len(texts), MaxEmbedBatchSize)
	}
	if kind != "query" && kind != "passage" {
		return nil, fmt.Errorf("invalid embed kind %q", kind)
	}

	bodyBytes, err := json.Marshal(embedReq{Texts: texts, Kind: kind})
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.baseURL+"/embed", bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, transportError{fmt.Errorf("embed request failed: %w", err)}
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("embed returned HTTP %d", resp.StatusCode)
	}

	var decoded embedResp
	if err := json.NewDecoder(resp.Body).Decode(&decoded); err != nil {
		return nil, fmt.Errorf("decode embed response: %w", err)
	}
	if len(decoded.Vectors) != len(texts) {
		return nil, fmt.Errorf("vector count mismatch: got %d, want %d", len(decoded.Vectors), len(texts))
	}

	out := make([][]float32, len(decoded.Vectors))
	for i, vec := range decoded.Vectors {
		if len(vec) != c.expectedDim {
			return nil, fmt.Errorf("vector[%d] dim=%d, want %d", i, len(vec), c.expectedDim)
		}
		f32 := make([]float32, c.expectedDim)
		var normSq float64
		for j, v := range vec {
			if math.IsNaN(v) || math.IsInf(v, 0) {
				return nil, fmt.Errorf("vector[%d][%d] is non-finite", i, j)
			}
			normSq += v * v
			f32[j] = float32(v)
		}
		if normSq <= 1e-9 {
			return nil, fmt.Errorf("vector[%d] has zero norm", i)
		}
		out[i] = f32
	}
	return out, nil
}
