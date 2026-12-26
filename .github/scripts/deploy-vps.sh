set -Eeuo pipefail

SITE="https://boostconvert.com.br"
HEALTH="http://127.0.0.1:5001/health"
BACKUPS="/root/backups-boostconvert/deploy"
BACKUPS_KEEP=5
COOKIES="$(mktemp)"
trap 'rm -f "$COOKIES"' EXIT

log() { echo "[$(date +%T)] $*"; }
die() { log "ERRO: $*"; exit 1; }

health_ok() {
  for _ in {1..30}; do
    curl -fsS -o /dev/null --max-time 3 "$HEALTH" 2>/dev/null && return 0
    sleep 2
  done

  return 1
}

session_token() {
  curl -fsS --max-time 20 -b "$COOKIES" -c "$COOKIES" "$SITE/login" \
    | grep -o 'name="_csrf_token"[^>]*' | grep -o 'value="[^"]*"' | head -1
}

publish() {
  git reset --quiet --hard "$1"
  venv/bin/pip install -q -r backend/requirements.txt gunicorn
}

migrate() {
  local output

  if output="$(cd backend && ../venv/bin/flask --app app:create_app db upgrade 2>&1)"; then
    return 0
  fi

  # Ao voltar versão, o banco conhece migrations que o código antigo não tem; ele fica como está.
  if grep -q "Can't locate revision" <<<"$output"; then
    log "banco mais novo que o código: mantido como está"
    return 0
  fi

  echo "$output"
  return 1
}

revert() {
  trap - ERR
  set +e
  log "falhou: voltando para ${PREVIOUS:0:7}"
  publish "$PREVIOUS"
  systemctl restart boostconvert
  health_ok && log "versão anterior no ar" || log "a versão anterior também não respondeu"
  exit 1
}

[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || die "commit inválido"
cd "$APP_PATH"

exec 9>/run/lock/boostconvert-deploy.lock
flock -n 9 || die "outro deploy em andamento"

PREVIOUS="$(git rev-parse HEAD)"
git fetch --quiet origin clean-main
git merge-base --is-ancestor "$SHA" origin/clean-main || die "$SHA não pertence à clean-main"

TOKEN_BEFORE="$(session_token || true)"

log "cópia do banco"
install -d -m 700 "$BACKUPS"
(cd / && sudo -u postgres pg_dump -Fc BoostConvert) > "$BACKUPS/$(date +%Y%m%d-%H%M%S)-${PREVIOUS:0:7}.dump"
ls -1t "$BACKUPS"/*.dump | tail -n +$((BACKUPS_KEEP + 1)) | xargs -r rm -f

trap revert ERR
log "publicando ${PREVIOUS:0:7} → ${SHA:0:7}"
publish "$SHA"
migrate
systemctl restart boostconvert
health_ok
trap - ERR

if [[ -z "$TOKEN_BEFORE" ]]; then
  log "AVISO: não deu para conferir se as sessões continuam abertas"
elif [[ "$(session_token || true)" == "$TOKEN_BEFORE" ]]; then
  log "sessões continuam abertas"
else
  die "a versão está no ar, mas as sessões caíram: confira a SECRET_KEY em backend/.env"
fi

log "no ar: ${SHA:0:7}"
