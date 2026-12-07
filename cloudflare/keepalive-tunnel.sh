#!/usr/bin/env bash
# keepalive-tunnel.sh — cloudflared 临时隧道看门狗
#
# 作用：在沙箱存活期间，保证指向 localhost:3000 的 trycloudflare 隧道一直可用。
#   1. 隧道进程意外退出 → 自动重启（带退避，避免触发 Cloudflare 429 限流）
#   2. 重启后域名变了 → 自动提取新域名
#   3. 把新域名同步到 README（含徽章/正文/日志示例）并推送到 Gitee
#
# 局限：沙箱休眠/平台重建会连本脚本一起杀掉，此时无法自愈。
#       真正的长期稳定请用 Cloudflare 命名隧道 + 固定域名，或云端部署（Workers）。
#
# 用法：bash cloudflare/keepalive-tunnel.sh
#       建议交给 WorkBuddy 助手以「后台任务」方式运行，不要手动 nohup。

set -u

TARGET="http://localhost:3000"
LOG="/tmp/cf-tunnel-watchdog.log"
STATE="/tmp/cf-tunnel-domain.txt"
README_GITEE="/workspace/gitee-export/README.md"
README_APP="/workspace/kaogong-webapp/README.md"
INTERVAL="${KEEPALIVE_INTERVAL:-6}"
MAX_BACKOFF=600          # 429 时最长退避 10 分钟（Cloudflare 限流窗口可能更长，属正常）
PROVISION_WAIT=12        # 启动后等待隧道分配域名的时间

# 注意：Cloudflare 对无账号 Quick Tunnel 的创建频率有限流（429）。
# 短时间内反复重建会触发它，且窗口可能长达十几分钟——这就是为什么
# 本脚本必须退避、且不要手动频繁 kill 隧道去"测试"。限流结束后会自动恢复。

log() { echo "[$(date -u +'%Y-%m-%d %H:%M:%S')Z] $*"; }

is_running() {
  pgrep -f "cloudflared tunnel --no-autoupdate --url ${TARGET}" >/dev/null 2>&1
}

has_domain() {
  grep -qE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" 2>/dev/null
}

is_rate_limited() {
  grep -q '429' "$LOG" 2>/dev/null
}

extract_domain() {
  grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" 2>/dev/null \
    | head -1 | sed 's#^https://##'
}

sync_domain() {
  local new="$1" old="$2"
  [ -n "$new" ] || return 0
  [ "$new" = "$old" ] && return 0

  if [ -n "$old" ]; then
    sed -i "s#${old}#${new}#g" "$README_GITEE" "$README_APP" 2>/dev/null
    ( cd /workspace/gitee-export && \
      git add README.md && \
      git commit -m "docs: 隧道自动重连，域名更新为 ${new}" >/dev/null 2>&1 && \
      git push origin HEAD:master >/dev/null 2>&1 ) \
      && log "域名已同步并推送: ${old} → ${new}" \
      || log "域名已更新到本地 README，但 Gitee 推送失败（可能无网络/凭证）"
  fi
  printf '%s' "$new" > "$STATE"
}

backoff=15
log "看门狗启动，目标 ${TARGET}，检查间隔 ${INTERVAL}s"

while true; do
  if ! is_running; then
    log "隧道进程不在，重新启动（退避 ${backoff}s 前的限流冷却）…"
    sleep "$backoff"
    : > "$LOG"
    cloudflared tunnel --no-autoupdate --url "$TARGET" >"$LOG" 2>&1 &
    sleep "$PROVISION_WAIT"

    if is_rate_limited; then
      backoff=$(( backoff * 2 ))
      [ "$backoff" -gt "$MAX_BACKOFF" ] && backoff="$MAX_BACKOFF"
      log "Cloudflare 返回 429 限流，下次退避 ${backoff}s"
    elif has_domain; then
      backoff=15
      log "隧道已重新分配域名"
    fi
  fi

  new="$(extract_domain)"
  old="$(cat "$STATE" 2>/dev/null || true)"
  if [ -n "$new" ] && [ "$new" != "$old" ]; then
    sync_domain "$new" "$old"
  fi

  sleep "$INTERVAL"
done
