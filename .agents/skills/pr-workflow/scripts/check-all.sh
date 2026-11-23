#!/usr/bin/env bash
set -euo pipefail

SKIP_BE=0
SKIP_FE=0
for arg in "$@"; do
  case "${arg}" in
    --skip-be) SKIP_BE=1 ;;
    --skip-fe) SKIP_FE=1 ;;
    *)
      echo "Unknown argument: ${arg}" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"

cd "${REPO_ROOT}"
echo "==> Checking staged files for forbidden .env files"
if git diff --cached --name-only | grep -qE '(^|/)(\.env|\.env\.local)$'; then
  echo "Error: forbidden .env or .env.local file is staged." >&2
  exit 1
fi

if [[ "${SKIP_BE}" -eq 0 ]]; then
  echo "==> be: uv run ruff check ."
  (cd "${REPO_ROOT}/be" && uv run ruff check .)
  echo "==> be: uv run pytest -q"
  (cd "${REPO_ROOT}/be" && uv run pytest -q)
fi

if [[ "${SKIP_FE}" -eq 0 ]]; then
  echo "==> fe: pnpm exec next typegen"
  (cd "${REPO_ROOT}/fe" && pnpm exec next typegen)
  echo "==> fe: pnpm lint"
  (cd "${REPO_ROOT}/fe" && pnpm lint)
  echo "==> fe: pnpm exec tsc --noEmit"
  (cd "${REPO_ROOT}/fe" && pnpm exec tsc --noEmit)
  echo "==> fe: pnpm build"
  (cd "${REPO_ROOT}/fe" && pnpm build)
fi

echo "ALL LOCAL CI CHECKS PASSED"
