#!/usr/bin/env bash
# BAIZE TG INDEX 一键启动（Mac / Linux）
# 用法：./start.sh            只启动网页+后台
#       BOT_TOKEN=xxx ./start.sh   网页+后台+Telegram Bot 一起启动
set -e
cd "$(dirname "$0")"

# 本地密钥文件（已 gitignore，绝不上传）
if [ -f .env.local ]; then set -a; . ./.env.local; set +a; fi

# 后台口令：没有就自动生成 24 位随机口令并保存到 .env.local
if [ -z "$BAIZE_ADMIN_KEY" ]; then
  BAIZE_ADMIN_KEY=$(python3 -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(24)))")
  umask 077
  printf 'BAIZE_ADMIN_KEY=%s\n' "$BAIZE_ADMIN_KEY" >> .env.local
  chmod 600 .env.local
  export BAIZE_ADMIN_KEY
  echo "已自动生成后台口令并保存到 .env.local（只在本机，别发任何人）"
fi

python3 baize_tg_index.py seed

echo ""
echo "==============================================="
echo " BAIZE TG INDEX 已启动"
echo " 用户页：  http://127.0.0.1:8766"
echo " 后台：    http://127.0.0.1:8766/admin"
echo " 后台口令：$BAIZE_ADMIN_KEY"
echo " 停止：    Ctrl+C"
echo "==============================================="
echo ""

if [ -n "$BOT_TOKEN" ]; then
  echo "检测到 BOT_TOKEN，Telegram Bot 一并启动（后台运行，日志 bot.log）"
  BOT_TOKEN="$BOT_TOKEN" ADMIN_IDS="${ADMIN_IDS:-}" nohup python3 baize_tg_index.py bot > bot.log 2>&1 &
  echo "Bot 进程号 $!，去 Telegram 给机器人发 /start 和 /myid"
fi

exec python3 baize_tg_index.py serve
