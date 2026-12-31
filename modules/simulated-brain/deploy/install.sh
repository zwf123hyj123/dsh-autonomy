#!/usr/bin/env bash
# 在真正的 Linux 上用（不是 proot）。Debian/Ubuntu 系。
# 判据：跑完 systemctl status 两个服务都是 active (running)
set -euo pipefail

PREFIX=${PREFIX:-/opt/matrix}
U=matrix

id -u "$U" >/dev/null 2>&1 || useradd --system --home "$PREFIX" --shell /usr/sbin/nologin "$U"
install -d -o "$U" -g "$U" "$PREFIX" /etc/matrix

# 代码与状态（从本机 rsync 过来，或 git clone 后放这里）
if [ ! -d "$PREFIX/德缪哥矩阵" ]; then
  echo "先把 德缪哥矩阵/ 与 记忆档案/ 放到 $PREFIX/ 再跑一次" >&2
  exit 2
fi
chown -R "$U:$U" "$PREFIX"

[ -f /etc/matrix/screen.env ] || {
  cp "$(dirname "$0")/screen.env.example" /etc/matrix/screen.env
  chmod 600 /etc/matrix/screen.env
  echo "已生成 /etc/matrix/screen.env —— 先把里面口令改成真的再启动" >&2
}

install -m644 "$(dirname "$0")/matrix.service"      /etc/systemd/system/matrix.service
install -m644 "$(dirname "$0")/matrix-screen.service"  /etc/systemd/system/matrix-screen.service
systemctl daemon-reload
systemctl enable --now matrix.service
systemctl enable --now matrix-screen.service

sleep 2
systemctl is-active matrix.service matrix-screen.service
curl -fsS "http://127.0.0.1:8794/health" && echo " ← 屏幕活着"
