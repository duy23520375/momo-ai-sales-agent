package store

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const DefaultQueryTimeout = 5 * time.Second

// Store quản lý kết nối pgxpool tới PostgreSQL + pgvector hiện hữu (§07).
type Store struct {
	pool     *pgxpool.Pool
	isPooler bool
}

// NormalizePostgresDSN chuyển chuỗi DATABASE_URL (kể cả postgresql+asyncpg:// và tham số Neon)
// sang URI PostgreSQL chuẩn cho pgxpool, đồng thời nhận diện host -pooler. (PgBouncer).
func NormalizePostgresDSN(raw string) (dsn string, isPooler bool, err error) {
	cleaned := strings.TrimSpace(raw)
	if cleaned == "" {
		return "", false, errors.New("empty DATABASE_URL")
	}
	for _, prefix := range []string{"postgresql+asyncpg://", "postgresql+psycopg://", "postgres://"} {
		if strings.HasPrefix(cleaned, prefix) {
			cleaned = "postgresql://" + strings.TrimPrefix(cleaned, prefix)
			break
		}
	}

	u, err := url.Parse(cleaned)
	if err != nil {
		return "", false, fmt.Errorf("parse DATABASE_URL: %w", err)
	}
	if u.Scheme != "postgresql" {
		return "", false, fmt.Errorf("unsupported database scheme %q", u.Scheme)
	}

	q := u.Query()
	sslMode := strings.TrimSpace(strings.ToLower(q.Get("sslmode")))
	rawSSL := strings.TrimSpace(strings.ToLower(q.Get("ssl")))

	// Bóc các query key riêng của asyncpg mà libpq/pgx không nhận.
	q.Del("ssl")
	q.Del("uselibpqcompat")
	q.Del("statement_cache_size")
	q.Del("prepared_statement_cache_size")

	if sslMode == "" && rawSSL != "" {
		switch rawSSL {
		case "true", "1", "yes", "require":
			q.Set("sslmode", "require")
		case "false", "0", "no", "disable":
			q.Set("sslmode", "disable")
		default:
			q.Set("sslmode", rawSSL)
		}
	}
	u.RawQuery = q.Encode()
	hostLower := strings.ToLower(u.Hostname())
	isPooler = strings.Contains(hostLower, "pooler.")
	return u.String(), isPooler, nil
}

// New khởi tạo pgxpool với deadline và chế độ SimpleProtocol tự động cho Neon/Supabase PgBouncer.
func New(ctx context.Context, rawDSN string) (*Store, error) {
	return newWithPoolerOverride(ctx, rawDSN, false)
}

// NewSimpleProtocol khởi tạo pgxpool ép buộc QueryExecModeSimpleProtocol (dùng cho kiểm thử tương thích PgBouncer).
func NewSimpleProtocol(ctx context.Context, rawDSN string) (*Store, error) {
	return newWithPoolerOverride(ctx, rawDSN, true)
}

func newWithPoolerOverride(ctx context.Context, rawDSN string, forceSimple bool) (*Store, error) {
	dsn, isPooler, err := NormalizePostgresDSN(rawDSN)
	if err != nil {
		return nil, err
	}
	if forceSimple {
		isPooler = true
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("pgxpool parse config: %w", err)
	}
	cfg.MaxConns = 20
	cfg.MinConns = 2
	cfg.MaxConnLifetime = 5 * time.Minute
	cfg.MaxConnIdleTime = 2 * time.Minute
	cfg.ConnConfig.ConnectTimeout = 5 * time.Second
	if isPooler {
		cfg.ConnConfig.DefaultQueryExecMode = pgx.QueryExecModeSimpleProtocol
	}

	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("pgxpool new: %w", err)
	}
	return &Store{pool: pool, isPooler: isPooler}, nil
}

// Pool trả về pgxpool.Pool bên dưới để thực thi truy vấn có kiểm soát transaction.
func (s *Store) Pool() *pgxpool.Pool {
	return s.pool
}

// Close đóng pool kết nối an toàn.
func (s *Store) Close() {
	if s != nil && s.pool != nil {
		s.pool.Close()
	}
}

// PingAndVerifyVector kiểm tra kết nối DB, extension pgvector và số chiều vector (384d).
func (s *Store) PingAndVerifyVector(ctx context.Context, expectedDim int) error {
	if s == nil || s.pool == nil {
		return errors.New("store is not initialized")
	}
	qCtx, cancel := context.WithTimeout(ctx, DefaultQueryTimeout)
	defer cancel()

	var extVersion string
	err := s.pool.QueryRow(
		qCtx,
		"SELECT extversion FROM pg_extension WHERE extname = 'vector'",
	).Scan(&extVersion)
	if err != nil {
		return fmt.Errorf("pgvector extension check failed: %w", err)
	}

	if expectedDim <= 0 {
		expectedDim = 384
	}
	vecLiteral := buildZeroVectorLiteral(expectedDim)
	var actualDim int
	err = s.pool.QueryRow(
		qCtx,
		"SELECT vector_dims(($1::text)::vector)",
		vecLiteral,
	).Scan(&actualDim)
	if err != nil {
		return fmt.Errorf("pgvector cast check failed: %w", err)
	}
	if actualDim != expectedDim {
		return fmt.Errorf("pgvector dim mismatch: got %d, want %d", actualDim, expectedDim)
	}
	return nil
}

func buildZeroVectorLiteral(dim int) string {
	var b strings.Builder
	b.Grow(dim*2 + 2)
	b.WriteByte('[')
	for i := 0; i < dim; i++ {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteByte('0')
	}
	b.WriteByte(']')
	return b.String()
}

// Ping chạy SELECT 1 có deadline (tương đương probe DB của /health Python).
func (s *Store) Ping(ctx context.Context) error {
	if s == nil || s.pool == nil {
		return errors.New("store is not initialized")
	}
	qCtx, cancel := context.WithTimeout(ctx, DefaultQueryTimeout)
	defer cancel()
	var one int
	return s.pool.QueryRow(qCtx, "SELECT 1").Scan(&one)
}

// VectorInfo trả phiên bản pgvector và số chiều khai báo của products.embedding (typmod của cột).
func (s *Store) VectorInfo(ctx context.Context) (extVersion string, columnDims int, err error) {
	qCtx, cancel := context.WithTimeout(ctx, DefaultQueryTimeout)
	defer cancel()
	err = s.pool.QueryRow(qCtx, `
		SELECT
			(SELECT extversion FROM pg_extension WHERE extname = 'vector'),
			(SELECT atttypmod FROM pg_attribute
			 WHERE attrelid = 'products'::regclass AND attname = 'embedding')`,
	).Scan(&extVersion, &columnDims)
	return extVersion, columnDims, err
}

// NearestProductSKUs tìm k SKU gần nhất theo cosine distance (pgvector `<=>`).
func (s *Store) NearestProductSKUs(ctx context.Context, vec []float32, k int) ([]string, error) {
	qCtx, cancel := context.WithTimeout(ctx, DefaultQueryTimeout)
	defer cancel()
	rows, err := s.pool.Query(qCtx, `
		SELECT sku FROM products
		WHERE embedding IS NOT NULL
		ORDER BY embedding <=> ($1::text)::vector
		LIMIT $2`, VectorLiteral(vec), k)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var sku string
		if err := rows.Scan(&sku); err != nil {
			return nil, err
		}
		out = append(out, sku)
	}
	return out, rows.Err()
}

// VectorLiteral chuyển vector float32 sang dạng text `[a,b,...]` của pgvector.
func VectorLiteral(vec []float32) string {
	var b strings.Builder
	b.Grow(len(vec)*12 + 2)
	b.WriteByte('[')
	for i, v := range vec {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteString(strconv.FormatFloat(float64(v), 'g', -1, 32))
	}
	b.WriteByte(']')
	return b.String()
}
