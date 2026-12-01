package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"time"

	"techdesk.local/be/internal/config"
	"techdesk.local/be/internal/migrate"
	"techdesk.local/be/internal/retrieval"
	"techdesk.local/be/internal/seed"
	"techdesk.local/be/internal/store"
)

func main() {
	cfg := config.Load()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()

	st, err := store.New(ctx, cfg.DatabaseURL)
	if err != nil {
		log.Fatalf("kết nối DB thất bại: %v", err)
	}
	defer st.Close()

	if err := migrate.EnsureSchema(ctx, st.Pool()); err != nil {
		log.Fatalf("khởi tạo schema thất bại: %v", err)
	}

	emb := retrieval.NewClient(cfg.EmbedderURL, cfg.EmbedDim, 30*time.Second)
	if err := emb.CheckHealth(ctx); err != nil {
		log.Fatalf("embedder chưa sẵn sàng (%s): %v", cfg.EmbedderURL, err)
	}

	dataDir := filepath.Join(cfg.BEDir, "data")
	s, err := seed.Run(ctx, st.Pool(), emb, dataDir, os.Getenv("DEMO_CUSTOMER_PASSWORD"))
	if err != nil {
		log.Fatalf("seed thất bại: %v", err)
	}
	fmt.Printf("Seeded: %d products, %d faqs, %d edges, %d customers, %d orders, %d receipts, %d tickets\n",
		s.Products, s.FAQs, s.Edges, s.Customers, s.Orders, s.Receipts, s.Tickets)
}
