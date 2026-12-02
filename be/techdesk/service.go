// Package techdesk là service Encore của backend Go (K1 spike): /health và các route /api/_spike/*.
package techdesk

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"

	"encore.dev/rlog"

	"techdesk.local/be/api"
	"techdesk.local/be/internal/agent"
	"techdesk.local/be/internal/auth"
	"techdesk.local/be/internal/config"
	"techdesk.local/be/internal/guard"
	"techdesk.local/be/internal/migrate"
	"techdesk.local/be/internal/payments"
	"techdesk.local/be/internal/retrieval"
	"techdesk.local/be/internal/store"
	"techdesk.local/be/internal/upload"
)

//encore:service
type Service struct {
	cfg       config.Config
	store     *store.Store
	embed     *retrieval.Client
	signer    *auth.Signer
	limiter   *guard.RateLimiter
	uploads   *upload.Store
	dummyHash string
	runner    *agent.Runner
}

// productionFrontendOrigins là các domain Vercel chính thức được khai báo tĩnh trong encore.app (không mở *.vercel.app).
var productionFrontendOrigins = map[string]bool{
	"https://techdesk-kappa.vercel.app": true,
	"https://techdesk-ai.vercel.app":    true,
}

func isCoveredByStaticCORS(origin string) bool {
	o := strings.ToLower(strings.TrimSpace(origin))
	if o == "" {
		return true
	}
	if strings.HasPrefix(o, "http://localhost:") || o == "http://localhost" ||
		strings.HasPrefix(o, "http://127.0.0.1:") || o == "http://127.0.0.1" {
		return true
	}
	return productionFrontendOrigins[o]
}

func initService() (*Service, error) {
	cfg := config.Load()
	if cfg.IsProduction() && cfg.AuthSecret == "" {
		return nil, errors.New("AUTH_SECRET is required when TECHDESK_PROFILE is prod/production")
	}
	for _, origin := range cfg.CORSOrigins {
		if !isCoveredByStaticCORS(origin) {
			rlog.Warn("CORS_ORIGINS contains origin not covered by static encore.app global_cors; pass --config infra.prod.json during encore build docker", "origin", origin)
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	// pgxpool không chặn khởi động khi DB chưa lên; /health sẽ báo db=error thay vì crash.
	st, err := store.New(ctx, cfg.DatabaseURL)
	if err != nil {
		return nil, err
	}
	if err := migrate.EnsureSchema(ctx, st.Pool()); err != nil {
		rlog.Warn("schema auto-migrate skipped", "err", err)
	}
	return newService(cfg, st), nil
}

// newService gắn các thành phần dùng chung (dùng cả trong test).
func newService(cfg config.Config, st *store.Store) *Service {
	dummy, _ := auth.HashPassword("techdesk-dummy-password")
	if cfg.AuthSecret == "" {
		rlog.Warn("AUTH_SECRET is not set; using an ephemeral signing key for login tokens.")
	}
	s := &Service{
		cfg:       cfg,
		store:     st,
		embed:     retrieval.NewClient(cfg.EmbedderURL, cfg.EmbedDim, 6*time.Second),
		signer:    auth.NewSigner(cfg.AuthSecret),
		limiter:   guard.NewRateLimiter(),
		uploads:   upload.New(cfg.UploadPath(), cfg.SampleImagesPath()),
		dummyHash: dummy,
	}
	if st != nil {
		s.runner = s.newRunner()
	}
	return s
}

func (s *Service) llmConfig() agent.LLMConfig {
	return agent.LLMConfig{
		Mock: s.cfg.LLMModeEffective() == "mock", GLMAPIKey: s.cfg.GLMAPIKey, GLMBaseURL: s.cfg.GLMBaseURL,
		GLMModel: s.cfg.GLMModel, GLMThinking: s.cfg.GLMThinking, GLMVisionModel: s.cfg.GLMVisionModel,
		GLMVisionBackupModel: s.cfg.GLMVisionBackupModel, GoogleAPIKey: s.cfg.GoogleAPIKey,
		GeminiModel: s.cfg.GeminiModel, Timeout: s.cfg.LLMTimeout, VisionTimeout: s.cfg.VisionTimeout,
		MaxRetries: s.cfg.LLMMaxRetries,
	}
}

func (s *Service) newRunner() *agent.Runner {
	ss := s.sessionSettings()
	d := &agent.Deps{
		Pool: s.store.Pool(), Embed: s.embed, Uploads: s.uploads, Bank: ss.Bank,
		Receipt: payments.ReceiptSettings{ShopAccountNo: s.cfg.ShopAccountNo, MockMode: s.cfg.LLMModeEffective() == "mock",
			AllowPaymentSimulation: s.cfg.AllowPaymentSimulation, PaymentWebhookAPIKey: s.cfg.PaymentWebhookAPIKey},
		LiveMode: s.cfg.LLMModeEffective() == "live", AllowSim: s.cfg.AllowPaymentSimulation,
		ReceiptOCR: s.receiptOCR, TokenMatches: s.signer.TokenMatches,
	}
	lc := s.llmConfig()
	r, err := agent.NewRunner(d, lc.TextModel(), lc.VisionModel(), s.cfg.ShopName, !lc.Mock)
	if err != nil {
		panic(err)
	}
	r.VisionTimeout = s.cfg.VisionTimeout
	return r
}

// Shutdown được Encore gọi khi tắt tiến trình.
func (s *Service) Shutdown(force context.Context) {
	s.store.Close()
}

// internalError ghi log (không lộ chi tiết ra client) và trả 500 như Starlette.
func (s *Service) internalError(w http.ResponseWriter, op string, err error) {
	rlog.Error("unhandled error", "op", op, "err", err)
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusInternalServerError)
	_, _ = w.Write([]byte("Internal Server Error"))
}

// NotFound trả 404 {"detail":"Not Found"} như FastAPI cho mọi route chưa khai báo.
//
//encore:api public raw path=/!fallback
func (s *Service) NotFound(w http.ResponseWriter, req *http.Request) {
	api.WriteDetailError(w, http.StatusNotFound, "Not Found", nil)
}
