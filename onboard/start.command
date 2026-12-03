#!/bin/zsh
set -e
cd -- "$(dirname -- "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

for interpreter in python3.12 python3; do
  if command -v "$interpreter" >/dev/null 2>&1; then
    exec "$interpreter" server.py --open "$@"
  fi
done

echo '未找到 Python 3，请安装后再启动初见 Onboard。'
read -r
exit 1
