package config

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Config tập trung toàn bộ cấu hình runtime cho be-go (§17), tuyệt đối không gọi os.Getenv rải rác.
type Config struct {
	Profile          string
	AllowSpikeRoutes bool

	DatabaseURL string
	EmbedderURL string
	EmbedDim    int

	LLMMode              string
	GLMAPIKey            string
	GLMBaseURL           string
	GLMModel             string
	GLMThinking          bool
	GLMVisionModel       string
	GLMVisionBackupModel string
	GoogleAPIKey         string
	GeminiModel          string
	LLMTimeout           time.Duration
	VisionTimeout        time.Duration
	LLMMaxRetries        int

	AuthSecret           string
	OwnerUsername        string
	OwnerName            string
	OwnerPassword        string
	AllowOwnerDemoLogin  bool
	DemoAccessCode       string
	CORSOrigins          []string
	ForwardedAllowIPs    string
	AuthRatePerIP        int
	ChatRatePerIP        int
	ChatRatePerSession   int
	UploadRatePerIP      int
	UploadRatePerSession int

	PaymentWebhookAPIKey   string
	ApprovalWebhookAPIKey  string
	ShopName               string
	ShopBankID             string
	ShopAccountNo          string
	ShopAccountName        string
	AllowDemoVietQR        bool
	AllowPaymentSimulation bool
	UploadDir              string
	// BEDir là thư mục be/ của Python: UPLOAD_DIR tương đối và ảnh mẫu data/test_images
	// được tính từ đây để Go và Python dùng chung file (§06).
	BEDir string

	LangfusePublicKey string
	LangfuseSecretKey string
	LangfuseHost      string
}

// Load đọc biến môi trường (tự nạp .env / ../.env khi chạy runtime ngoài test) với mặc định khớp hệ thống.
func Load() Config {
	loadDotEnvIfRuntime()
	corsRaw := envString("CORS_ORIGINS", "http://localhost:3000")
	var origins []string
	for _, item := range strings.Split(corsRaw, ",") {
		if trimmed := strings.TrimSpace(item); trimmed != "" {
			origins = append(origins, trimmed)
		}
	}

	llmTimeoutSec := envFloat("LLM_TIMEOUT_SECONDS", 20.0, 3.0)
	visionTimeoutSec := envFloat("VISION_TIMEOUT_SECONDS", 28.0, 5.0)
	maxRetries := envIntClamp("LLM_MAX_RETRIES", 1, 0, 3)

	profile := strings.ToLower(strings.TrimSpace(os.Getenv("TECHDESK_PROFILE")))
	if profile == "" {
		if isTestBinary() || runningInContainer() {
			profile = "prod"
		} else {
			profile = "dev"
		}
	}

	dbURL := envString("DATABASE_URL", "postgresql://app:app@127.0.0.1:5433/sales")
	embedURL := envString("EMBEDDER_URL", "http://127.0.0.1:8001")
	if !isTestBinary() && !runningInContainer() {
		dbURL, embedURL = RewriteLocalDevURLs(dbURL, embedURL, os.Getenv("POSTGRES_PORT"))
	}

	return Config{
		Profile:          profile,
		AllowSpikeRoutes: envBool("ALLOW_SPIKE_ROUTES", false),

		DatabaseURL: dbURL,
		EmbedderURL: strings.TrimRight(embedURL, "/"),
		EmbedDim:    envIntMin("EMBED_DIM", 384, 1),

		LLMMode:              envString("LLM_MODE", "auto"),
		GLMAPIKey:            strings.TrimSpace(os.Getenv("GLM_API_KEY")),
		GLMBaseURL:           envString("GLM_BASE_URL", "https://api.z.ai/api/paas/v4/"),
		GLMModel:             envString("GLM_MODEL", "glm-5.3-flash"),
		GLMThinking:          envBool("GLM_THINKING", false),
		GLMVisionModel:       strings.TrimSpace(os.Getenv("GLM_VISION_MODEL")),
		GLMVisionBackupModel: envString("GLM_VISION_BACKUP_MODEL", "glm-4.6v"),
		GoogleAPIKey:         strings.TrimSpace(os.Getenv("GOOGLE_API_KEY")),
		GeminiModel:          envString("GEMINI_MODEL", "gemini-3.8-flash"),
		LLMTimeout:           time.Duration(llmTimeoutSec * float64(time.Second)),
		VisionTimeout:        time.Duration(visionTimeoutSec * float64(time.Second)),
		LLMMaxRetries:        maxRetries,

		AuthSecret:           strings.TrimSpace(os.Getenv("AUTH_SECRET")),
		OwnerUsername:        envString("OWNER_USERNAME", "0909000999"),
		OwnerName:            envString("OWNER_NAME", "Chủ shop TechDesk"),
		OwnerPassword:        strings.TrimSpace(os.Getenv("OWNER_PASSWORD")),
		AllowOwnerDemoLogin:  envBool("ALLOW_OWNER_DEMO_LOGIN", false),
		DemoAccessCode:       os.Getenv("DEMO_ACCESS_CODE"),
		CORSOrigins:          origins,
		ForwardedAllowIPs:    strings.TrimSpace(os.Getenv("FORWARDED_ALLOW_IPS")),
		AuthRatePerIP:        envIntMin("AUTH_RATE_PER_IP", 10, 1),
		ChatRatePerIP:        envIntMin("CHAT_RATE_PER_IP", 30, 1),
		ChatRatePerSession:   envIntMin("CHAT_RATE_PER_SESSION", 12, 1),
		UploadRatePerIP:      envIntMin("UPLOAD_RATE_PER_IP", 20, 1),
		UploadRatePerSession: envIntMin("UPLOAD_RATE_PER_SESSION", 6, 1),

		PaymentWebhookAPIKey:   strings.TrimSpace(os.Getenv("PAYMENT_WEBHOOK_API_KEY")),
		ApprovalWebhookAPIKey:  strings.TrimSpace(os.Getenv("APPROVAL_WEBHOOK_API_KEY")),
		ShopName:               envString("SHOP_NAME", "TechDesk"),
		ShopBankID:             envString("SHOP_BANK_ID", "970422"),
		ShopAccountNo:          envString("SHOP_ACCOUNT_NO", "0000000000"),
		ShopAccountName:        envString("SHOP_ACCOUNT_NAME", "TECHDESK DEMO"),
		AllowDemoVietQR:        envBool("ALLOW_DEMO_VIETQR", false),
		AllowPaymentSimulation: envBool("ALLOW_PAYMENT_SIMULATION", false),
		UploadDir:              envString("UPLOAD_DIR", ".uploads"),
		BEDir:                  envString("TECHDESK_BE_DIR", defaultBEDir()),

		LangfusePublicKey: strings.TrimSpace(os.Getenv("LANGFUSE_PUBLIC_KEY")),
		LangfuseSecretKey: strings.TrimSpace(os.Getenv("LANGFUSE_SECRET_KEY")),
		LangfuseHost:      envString("LANGFUSE_HOST", "https://cloud.langfuse.com"),
	}
}

// UploadPath trả thư mục upload tuyệt đối/tương đối đã ghép BEDir như get_upload_dir().
func (c Config) UploadPath() string {
	if filepath.IsAbs(c.UploadDir) {
		return c.UploadDir
	}
	return filepath.Join(c.BEDir, c.UploadDir)
}

// SampleImagesPath là be/data/test_images.
func (c Config) SampleImagesPath() string {
	return filepath.Join(c.BEDir, "data", "test_images")
}

// LLMModeEffective khớp thuộc tính llm_mode_effective của Python.
func (c Config) LLMModeEffective() string {
	if strings.EqualFold(strings.TrimSpace(c.LLMMode), "mock") {
		return "mock"
	}
	if c.GLMAPIKey == "" && c.GoogleAPIKey == "" {
		return "mock"
	}
	return "live"
}

// IsOwnerPasswordConfigured trả true khi OWNER_PASSWORD được đặt khác rỗng.
func (c Config) IsOwnerPasswordConfigured() bool {
	return strings.TrimSpace(c.OwnerPassword) != ""
}

// OwnerDemoLoginEffective tự tắt đăng nhập demo ngay khi OWNER_PASSWORD được cấu hình.
func (c Config) OwnerDemoLoginEffective() bool {
	return c.AllowOwnerDemoLogin && !c.IsOwnerPasswordConfigured()
}

// IsProduction trả true trừ khi TECHDESK_PROFILE được đặt tường minh là dev, test hoặc spike.
func (c Config) IsProduction() bool {
	switch c.Profile {
	case "dev", "test", "spike":
		return false
	default:
		return true
	}
}

// SpikeRoutesEnabled dùng allowlist chặt: chỉ mở /api/_spike/* khi cả TECHDESK_PROFILE là spike/test
// VÀ ALLOW_SPIKE_ROUTES=true được bật tường minh (§17).
func (c Config) SpikeRoutesEnabled() bool {
	return c.AllowSpikeRoutes && (c.Profile == "spike" || c.Profile == "test")
}

// RedactedSummary chỉ xuất cờ boolean đã cấu hình hay chưa, tuyệt đối không lộ DSN hay secret (§17).
func (c Config) RedactedSummary() map[string]any {
	return map[string]any{
		"profile":                     c.Profile,
		"spike_routes_enabled":        c.SpikeRoutesEnabled(),
		"database_url_configured":     strings.TrimSpace(c.DatabaseURL) != "",
		"embedder_url_configured":     strings.TrimSpace(c.EmbedderURL) != "",
		"embed_dim":                   c.EmbedDim,
		"llm_mode_effective":          c.LLMModeEffective(),
		"glm_key_configured":          c.GLMAPIKey != "",
		"google_key_configured":       c.GoogleAPIKey != "",
		"auth_secret_configured":      c.AuthSecret != "",
		"owner_password_configured":   c.IsOwnerPasswordConfigured(),
		"owner_demo_login_effective":  c.OwnerDemoLoginEffective(),
		"demo_access_code_configured": c.DemoAccessCode != "",
		"payment_webhook_configured":  c.PaymentWebhookAPIKey != "",
		"approval_webhook_configured": c.ApprovalWebhookAPIKey != "",
		"langfuse_configured":         c.LangfusePublicKey != "" && c.LangfuseSecretKey != "",
	}
}

func envString(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envBool(key string, fallback bool) bool {
	raw := strings.TrimSpace(strings.ToLower(os.Getenv(key)))
	switch raw {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return fallback
	}
}

func envIntMin(key string, fallback, minVal int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n < minVal {
		return fallback
	}
	return n
}

func envIntClamp(key string, fallback, minVal, maxVal int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	n, err := strconv.Atoi(raw)
	if err != nil {
		return fallback
	}
	if n < minVal {
		return minVal
	}
	if n > maxVal {
		return maxVal
	}
	return n
}

func envFloat(key string, fallback, minVal float64) float64 {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	f, err := strconv.ParseFloat(raw, 64)
	if err != nil || f < minVal {
		return fallback
	}
	return f
}
