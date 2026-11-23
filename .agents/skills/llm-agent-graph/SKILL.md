---
name: llm-agent-graph
description: >-
  Guides editing the LangGraph agent loop, system prompt, GLM primary / Gemini fallback routing,
  multimodal Vision routing, Postgres checkpointer, guardrails retry, and Langfuse callbacks
  (issues #1, #7, #9, #13). Use when modifying be/app/agent/ or be/app/guardrails/
  (sửa LangGraph, prompt, GLM, Gemini fallback, Vision, checkpointer, Langfuse, guardrails).
---

# LangGraph Agent, Prompt, LLM Fallback & Guardrails (`be/app/agent/`)

## Kiến trúc thực tế trong code
- **Graph (`be/app/agent/graph.py`):**
  - 3 node: `"agent"` (`agent_node`) → `"tools"` (`tools_node`) → `"guardrail"` (`guardrail_node`).
  - Giới hạn vòng lặp: `MAX_TOOL_CALLS_PER_TURN = 6` (vượt ngưỡng sẽ chèn tin nhắn hệ thống ép tổng hợp câu trả lời).
  - Guardrail retry: chạy `run_guardrails` (`be/app/guardrails/checks.py`); nếu vi phạm và `guard_retries < 1`, chèn `[HỆ THỐNG KIỂM DUYỆT] <hints>` quay lại `agent` đúng 1 lần; lần 2 vẫn lỗi sẽ trả câu fallback an toàn.
  - Khởi tạo qua `build_graph(llm=..., tools_by_name=..., checkpointer=...)` (mặc định dùng `MemorySaver()`) và singleton `get_graph()` (`@lru_cache`).
- **State & Prompt:**
  - `AgentState` ở `be/app/agent/state.py`: `messages`, `turn_id`, `tool_records`, `guard_retries`, `guard_result`.
  - `build_system_prompt()` ở `be/app/agent/prompts.py`: giữ đúng nhịp `20% Tư vấn – 60% Chốt đơn & Thanh toán – 20% Hậu mãi`, nguyên tắc đáp trước hỏi sau, đồng cảm trước (empathy-first), không bịa mã/số tiền.
- **Chọn model (`be/app/agent/llm.py` & `be/app/config.py`):**
  - `settings.llm_mode_effective` trả `"mock"` nếu `LLM_MODE=mock` hoặc cả `GLM_API_KEY` lẫn `GOOGLE_API_KEY` đều trống; ngược lại trả `"live"`.
  - Chế độ `live`: ưu tiên `ChatOpenAI` kết nối GLM (`GLM_MODEL`, `GLM_BASE_URL`), tự gắn `.with_fallbacks([gemini])` dùng `ChatGoogleGenerativeAI` (`GEMINI_MODEL`, `GOOGLE_API_KEY`).
  - Chế độ `mock`: dùng `MockLLM` (deterministic, gọi `search_products`).

## Quy tắc khi nâng cấp (Issues `#1`, `#7`, `#9`, `#13`)
1. **Giữ đường chạy `mock` hoạt động ổn định:** mọi test trong `be/tests/` (như `be/tests/test_mock_agent.py`) phải pass với `LLM_MODE=mock`, không gọi mạng thật.
2. **Mở rộng `AgentState` / Checkpointer (`#1`, `#9`):** đảm bảo các field mới có giá trị mặc định an toàn để không làm hỏng `turn_input` trong `be/app/api/chat.py` và các unit test dùng `build_graph`.
3. **Langfuse Cloud (`#13`):** chỉ gắn callback khi cả `settings.langfuse_public_key` và `settings.langfuse_secret_key` đều có giá trị; tắt an toàn trong môi trường `mock`/CI.
4. **Vision (`#7`):** tin nhắn kèm ảnh định tuyến sang Gemini Vision (`GOOGLE_API_KEY`); nếu thiếu key hoặc ở chế độ `mock`, trả phản hồi mock/thông báo rõ ràng thay vì crash.
5. **Test với API key thật tại máy:**
   - Điền `GLM_API_KEY` và/hoặc `GOOGLE_API_KEY` vào file `.env` cục bộ (đã gitignore — tuyệt đối không commit).
   - Chạy `docker compose up -d --force-recreate be`.
   - Gọi `curl.exe -s http://localhost:8000/health` xác nhận `"llm_mode": "live"`.

## Kiểm tra
```bash
cd be
uv run ruff check .
uv run pytest -q
```
Chạy thêm `.agents/skills/local-dev-smoke/scripts/smoke.ps1` để kiểm chứng toàn luồng `agent → tools → guardrail → SSE`.
