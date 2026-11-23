#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-http://localhost:8000}"
MESSAGE="${2:-tư vấn bàn phím cơ cho macbook}"
BASE="${BASE_URL%/}"

echo "[1/2] Checking ${BASE}/health ..."
HEALTH_RAW="$(curl -sS "${BASE}/health")"
echo "Health: ${HEALTH_RAW}"

if ! echo "${HEALTH_RAW}" | grep -q '"status"[[:space:]]*:[[:space:]]*"ok"' \
   || ! echo "${HEALTH_RAW}" | grep -q '"embedder"[[:space:]]*:[[:space:]]*"ok"'; then
  echo "Health check failed (expected status=ok and embedder=ok)." >&2
  exit 1
fi

TMP_JSON="$(mktemp)"
trap 'rm -f "${TMP_JSON}"' EXIT

RAND_ID="smoke-${RANDOM:-$$}"
if command -v python3 >/dev/null 2>&1; then
  python3 -c 'import json, sys; print(json.dumps({"session_id": sys.argv[1], "message": sys.argv[2]}, ensure_ascii=False))' \
    "${RAND_ID}" "${MESSAGE}" > "${TMP_JSON}"
else
  ESCAPED_MSG="${MESSAGE//\"/\\\"}"
  printf '{"session_id":"%s","message":"%s"}\n' "${RAND_ID}" "${ESCAPED_MSG}" > "${TMP_JSON}"
fi

echo "[2/2] Streaming ${BASE}/api/chat/stream ..."
SSE_OUT="$(curl -sS -N -X POST "${BASE}/api/chat/stream" \
  -H "Content-Type: application/json" \
  --data-binary "@${TMP_JSON}")"

if ! echo "${SSE_OUT}" | grep -qE '^event:[[:space:]]*done' \
   || echo "${SSE_OUT}" | grep -qE '^event:[[:space:]]*error'; then
  echo "${SSE_OUT}" >&2
  echo "SSE smoke test failed." >&2
  exit 1
fi

echo "Result:"
echo "${SSE_OUT}" | grep -E '"sku"|"text"' || true
echo "SMOKE PASS"
