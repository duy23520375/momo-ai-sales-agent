package config

import (
	"flag"
	"net"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
)

var dotEnvOnce sync.Once

func isTestBinary() bool {
	if flag.Lookup("test.v") != nil {
		return true
	}
	if len(os.Args) > 0 {
		exe := strings.ToLower(os.Args[0])
		return strings.HasSuffix(exe, ".test") || strings.HasSuffix(exe, ".test.exe")
	}
	return false
}

func runningInContainer() bool {
	for _, marker := range []string{"/.dockerenv", "/run/.containerenv"} {
		if _, err := os.Stat(marker); err == nil {
			return true
		}
	}
	return false
}

// findBERoot tìm thư mục gốc backend Go (chứa encore.app) từ thư mục làm việc hiện tại.
func findBERoot() string {
	wd, err := os.Getwd()
	if err != nil {
		return ""
	}
	cur := wd
	for i := 0; i < 4; i++ {
		if _, err := os.Stat(filepath.Join(cur, "encore.app")); err == nil {
			return cur
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			break
		}
		cur = parent
	}
	return ""
}

func defaultBEDir() string {
	wd, err := os.Getwd()
	if err != nil {
		return "."
	}
	cur := wd
	for i := 0; i < 4; i++ {
		if _, err := os.Stat(filepath.Join(cur, "encore.app")); err == nil {
			if _, err2 := os.Stat(filepath.Join(cur, "data")); err2 == nil {
				return cur
			}
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			break
		}
		cur = parent
	}
	return "."
}

// ParseDotEnv phân tích nội dung tệp .env chuẩn (hỗ trợ BOM, # comment, export KEY=VAL, ngoặc đơn/kép).
func ParseDotEnv(content string) map[string]string {
	content = strings.TrimPrefix(content, "\ufeff")
	out := map[string]string{}
	for _, rawLine := range strings.Split(content, "\n") {
		line := strings.TrimSpace(strings.TrimSuffix(rawLine, "\r"))
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.HasPrefix(line, "export ") {
			line = strings.TrimSpace(strings.TrimPrefix(line, "export "))
		}
		eq := strings.IndexByte(line, '=')
		if eq <= 0 {
			continue
		}
		key := strings.TrimSpace(line[:eq])
		if key == "" || strings.ContainsAny(key, " \t") {
			continue
		}
		val := strings.TrimSpace(line[eq+1:])
		if len(val) >= 2 && ((val[0] == '"' && val[len(val)-1] == '"') || (val[0] == '\'' && val[len(val)-1] == '\'')) {
			val = val[1 : len(val)-1]
		}
		out[key] = val
	}
	return out
}

// RewriteLocalDevURLs đổi hostname nội bộ Docker (db:5432, embedder:8000) sang localhost khi chạy ngoài container.
func RewriteLocalDevURLs(dbURL, embedURL, postgresPort string) (string, string) {
	pgPort := strings.TrimSpace(postgresPort)
	if pgPort == "" {
		pgPort = "5433"
	}
	outDB := dbURL
	if raw := strings.TrimSpace(dbURL); raw != "" {
		if u, err := url.Parse(raw); err == nil && strings.EqualFold(u.Hostname(), "db") && (u.Port() == "" || u.Port() == "5432") {
			u.Host = net.JoinHostPort("127.0.0.1", pgPort)
			outDB = u.String()
		}
	}
	outEmbed := embedURL
	if raw := strings.TrimSpace(embedURL); raw != "" {
		if u, err := url.Parse(raw); err == nil && strings.EqualFold(u.Hostname(), "embedder") && (u.Port() == "" || u.Port() == "8000") {
			u.Host = net.JoinHostPort("127.0.0.1", "8001")
			outEmbed = u.String()
		}
	}
	return outDB, outEmbed
}

// loadDotEnvIfRuntime tự nạp .env / ../.env một lần khi chạy thật (bỏ qua hoàn toàn trong go test).
func loadDotEnvIfRuntime() {
	if isTestBinary() {
		return
	}
	dotEnvOnce.Do(func() {
		var candidates []string
		if wd, err := os.Getwd(); err == nil {
			candidates = append(candidates, filepath.Join(wd, ".env"), filepath.Join(filepath.Dir(wd), ".env"))
		}
		if root := findBERoot(); root != "" {
			candidates = append(candidates, filepath.Join(root, ".env"), filepath.Join(filepath.Dir(root), ".env"))
		}
		seen := map[string]bool{}
		for _, path := range candidates {
			clean := filepath.Clean(path)
			if seen[clean] {
				continue
			}
			seen[clean] = true
			data, err := os.ReadFile(clean)
			if err != nil {
				continue
			}
			for k, v := range ParseDotEnv(string(data)) {
				if strings.TrimSpace(os.Getenv(k)) == "" && v != "" {
					_ = os.Setenv(k, v)
				}
			}
		}
	})
}
