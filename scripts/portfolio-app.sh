#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
Usage: ./scripts/portfolio-app.sh <command> [options]

Commands:
  up [--no-pull]   Start prod profile (proxy + backend + cloudflared Quick Tunnel)
  down             Stop prod profile and remove containers (zero idle RAM/exposure)
  status           Show container status, active trycloudflare.com URL, and RAM usage
  logs             Follow prod container logs
  dev-up           Build and start local dev profile (backend + proxy)
  dev-down         Stop local dev profile
EOF
}

check_env_file() {
  if [[ ! -f .env ]]; then
    echo "ERROR: .env not found in $ROOT_DIR. Copy .env.example to .env and configure secrets first." >&2
    exit 1
  fi

  local perms=""
  if stat -c '%a' .env >/dev/null 2>&1; then
    perms="$(stat -c '%a' .env)"
  elif stat -f '%Lp' .env >/dev/null 2>&1; then
    perms="$(stat -f '%Lp' .env)"
  fi

  if [[ -n "$perms" && "$perms" != "600" ]]; then
    echo "WARNING: .env permissions are $perms (recommended: chmod 600 .env)" >&2
  fi
}

check_prod_flags() {
  local missing=0
  if ! grep -Eq '^[[:space:]]*APP_ENV=prod([[:space:]]*#.*)?$' .env; then
    echo "WARNING: APP_ENV=prod is not set in .env" >&2
    missing=1
  fi
  if ! grep -Eq '^[[:space:]]*COOKIE_SECURE=true([[:space:]]*#.*)?$' .env; then
    echo "WARNING: COOKIE_SECURE=true is not set in .env (required for HTTPS cookies)" >&2
    missing=1
  fi
  if ! grep -Eq '^[[:space:]]*ALLOW_PUBLIC_SIGNUP=false([[:space:]]*#.*)?$' .env; then
    echo "WARNING: ALLOW_PUBLIC_SIGNUP=false is not set in .env (recommended for public demos)" >&2
    missing=1
  fi
  if [[ "$missing" -eq 0 ]]; then
    echo "Prod security flags verified (APP_ENV=prod, COOKIE_SECURE=true, ALLOW_PUBLIC_SIGNUP=false)."
  fi
}

proxy_host_port() {
  local port
  port="$(grep -E '^[[:space:]]*PROXY_HOST_PORT=' .env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '[:space:]'\''"' || true)"
  echo "${port:-8080}"
}

extract_tunnel_url() {
  docker compose --profile prod logs --no-color cloudflared 2>/dev/null \
    | grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' \
    | tail -n 1 || true
}

print_stats() {
  local ids
  ids="$(docker compose --profile prod ps -q 2>/dev/null || true)"
  if [[ -n "$ids" ]]; then
    echo ""
    echo "Container resource usage:"
    docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}' $ids
  fi
}

cmd_up() {
  local do_pull=1
  if [[ "${1:-}" == "--no-pull" ]]; then
    do_pull=0
  elif [[ -n "${1:-}" ]]; then
    echo "Unknown option for up: $1" >&2
    usage
    exit 1
  fi

  check_env_file
  check_prod_flags

  if [[ "$do_pull" -eq 1 ]]; then
    echo "Pulling latest container images..."
    docker compose --profile prod pull
  fi

  echo "Starting EcoLensAI production stack..."
  docker compose --profile prod up -d --remove-orphans

  local port
  port="$(proxy_host_port)"
  local health_url="http://127.0.0.1:${port}/api/v1/health"
  echo "Waiting for health check at ${health_url}..."

  local healthy=0
  for _ in $(seq 1 30); do
    if curl -fsS "$health_url" >/dev/null 2>&1; then
      healthy=1
      break
    fi
    sleep 1
  done

  if [[ "$healthy" -ne 1 ]]; then
    echo "ERROR: Health check did not pass within 30s at ${health_url}." >&2
    docker compose --profile prod ps
    exit 1
  fi

  echo "Health check OK: $(curl -fsS "$health_url")"

  local tunnel_url=""
  for _ in $(seq 1 20); do
    tunnel_url="$(extract_tunnel_url)"
    if [[ -n "$tunnel_url" ]]; then
      break
    fi
    sleep 1
  done

  if [[ -n "$tunnel_url" ]]; then
    echo ""
    echo "Live Cloudflare Quick Tunnel URL: $tunnel_url"
  else
    echo "WARNING: trycloudflare.com URL not yet visible in cloudflared logs. Run './scripts/portfolio-app.sh status' in a few seconds." >&2
  fi

  print_stats
}

cmd_down() {
  echo "Stopping EcoLensAI production stack..."
  docker compose --profile prod down --remove-orphans
  echo "Stack stopped. Zero containers running."
}

cmd_status() {
  docker compose --profile prod ps
  local tunnel_url
  tunnel_url="$(extract_tunnel_url)"
  if [[ -n "$tunnel_url" ]]; then
    echo ""
    echo "Active Cloudflare Quick Tunnel URL: $tunnel_url"
  fi
  print_stats
}

cmd_logs() {
  docker compose --profile prod logs -f --tail=100
}

cmd_dev_up() {
  check_env_file
  docker compose --profile dev up -d --build
  local port
  port="$(proxy_host_port)"
  echo "Dev stack started. Proxy: http://127.0.0.1:${port}"
}

cmd_dev_down() {
  docker compose --profile dev down --remove-orphans
}

case "${1:-}" in
  up)
    shift
    cmd_up "${1:-}"
    ;;
  down)
    cmd_down
    ;;
  status)
    cmd_status
    ;;
  logs)
    cmd_logs
    ;;
  dev-up)
    cmd_dev_up
    ;;
  dev-down)
    cmd_dev_down
    ;;
  *)
    usage
    exit 1
    ;;
esac
