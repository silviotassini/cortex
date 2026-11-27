#!/usr/bin/env bash
# Publica a web app do cortex só dentro da sua rede Tailscale (HTTPS, sem abrir porta na internet).
# Depois, no celular com o app Tailscale logado na mesma conta: https://<este-pc>.<tailnet>.ts.net
set -euo pipefail
if ! tailscale serve --bg --https=443 http://127.0.0.1:8765 2>/tmp/cortex-serve.err; then
  if grep -qi "access denied\|operator" /tmp/cortex-serve.err; then
    echo "O Tailscale pede permissão de operador uma única vez:"
    echo "  sudo tailscale set --operator=\$USER   e rode este script de novo."
  else
    cat /tmp/cortex-serve.err
  fi
  exit 1
fi
tailscale serve status
echo
echo "Para desfazer: tailscale serve --https=443 off"
