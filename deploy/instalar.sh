#!/usr/bin/env bash
# Instala e ativa os serviços do cortex (systemd --user):
#   - cortex-atualizar.timer : reindexa o vault e copia o Google a cada 10 min
#   - cortex-web.service     : web app em http://127.0.0.1:8765 (sempre de pé)
#   - cortex-backup.timer    : cópia diária do banco (03:30), mantém as 14 últimas
# Desfazer:
#   systemctl --user disable --now cortex-atualizar.timer cortex-backup.timer cortex-web.service
#   rm ~/.config/systemd/user/cortex-*
set -euo pipefail
aqui="$(cd "$(dirname "$0")" && pwd)"
mkdir -p ~/.config/systemd/user
cp "$aqui"/systemd/cortex-* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cortex-atualizar.timer cortex-backup.timer cortex-web.service
systemctl --user start cortex-atualizar.service
systemctl --user list-timers "cortex-*" --no-pager
systemctl --user --no-pager status cortex-web.service | head -3
