package techdesk

import (
	"net/http"
	"sync"

	"techdesk.local/be-go/api"
)

type healthResponse struct {
	Status   string `json:"status"`
	DB       string `json:"db"`
	Embedder string `json:"embedder"`
	LLMMode  string `json:"llm_mode"`
}

func okOrError(ok bool) string {
	if ok {
		return "ok"
	}
	return "error"
}

// Health giữ đúng hợp đồng /health của Python: luôn 200, status ok|degraded.
//
//encore:api public raw method=GET path=/health
func (s *Service) Health(w http.ResponseWriter, req *http.Request) {
	ctx := req.Context()
	var dbOK, embOK bool
	var wg sync.WaitGroup
	wg.Add(2)
	go func() { defer wg.Done(); dbOK = s.store.Ping(ctx) == nil }()
	go func() { defer wg.Done(); embOK = s.embed.CheckHealth(ctx) == nil }()
	wg.Wait()

	status := "degraded"
	if dbOK && embOK {
		status = "ok"
	}
	api.WriteJSON(w, http.StatusOK, healthResponse{
		Status:   status,
		DB:       okOrError(dbOK),
		Embedder: okOrError(embOK),
		LLMMode:  s.cfg.LLMModeEffective(),
	})
}
