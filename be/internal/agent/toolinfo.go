package agent

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"strings"

	"github.com/cloudwego/eino/schema"
	"github.com/eino-contrib/jsonschema"
)

func newHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// NewHex trả chuỗi hex ngẫu nhiên 2n ký tự.
func NewHex(n int) string { return newHex(n) }

// openAIParams biến JSON schema Pydantic thành tham số function như convert_to_openai_tool của
// LangChain: thay $ref bằng $defs, bỏ "title".
func openAIParams(raw map[string]any) map[string]any {
	defs, _ := raw["$defs"].(map[string]any)
	var walk func(v any) any
	walk = func(v any) any {
		switch x := v.(type) {
		case map[string]any:
			if ref, ok := x["$ref"].(string); ok && strings.HasPrefix(ref, "#/$defs/") {
				return walk(defs[strings.TrimPrefix(ref, "#/$defs/")])
			}
			out := map[string]any{}
			for k, val := range x {
				if k == "title" || k == "$defs" {
					if _, isStr := val.(string); isStr || k == "$defs" {
						continue
					}
				}
				if k == "properties" {
					props := map[string]any{}
					for pk, pv := range val.(map[string]any) {
						props[pk] = walk(pv)
					}
					out[k] = props
					continue
				}
				out[k] = walk(val)
			}
			return out
		case []any:
			out := make([]any, len(x))
			for i, it := range x {
				out[i] = walk(it)
			}
			return out
		}
		return v
	}
	out := walk(raw).(map[string]any)
	delete(out, "description")
	return out
}

// ToolInfos trả mô tả 9 tool cho LLM theo đúng thứ tự ALL_TOOLS.
func ToolInfos() []*schema.ToolInfo {
	var all map[string]struct {
		Description string         `json:"description"`
		Schema      map[string]any `json:"schema"`
	}
	if err := json.Unmarshal([]byte(toolSchemasJSON), &all); err != nil {
		panic(err)
	}
	out := make([]*schema.ToolInfo, 0, len(ToolOrder))
	for _, name := range ToolOrder {
		t := all[name]
		raw, _ := json.Marshal(openAIParams(t.Schema))
		var js jsonschema.Schema
		if err := json.Unmarshal(raw, &js); err != nil {
			panic(err)
		}
		out = append(out, &schema.ToolInfo{Name: name, Desc: t.Description, ParamsOneOf: schema.NewParamsOneOfByJSONSchema(&js)})
	}
	return out
}
