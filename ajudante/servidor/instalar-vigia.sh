#!/bin/bash
# Drop Certo — instala o VIGIA dos canais-fonte no servidor (postagem quase instantânea).
#
# Uso (no terminal do servidor, como root):
#   curl -fsSL https://raw.githubusercontent.com/pedrosantanapsn-create/drop-certo-robo/main/ajudante/servidor/instalar-vigia.sh | bash
#
# Ele pede UM segredo: um token do GitHub que só consegue "rodar o robô" (Actions: Read and write, só neste
# repositório). Você cola na hora — o que você digita não aparece na tela e fica guardado só no servidor.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Rode como root (no terminal do painel da hospedagem)."; exit 1; }

BASE=https://raw.githubusercontent.com/pedrosantanapsn-create/drop-certo-robo/main/ajudante/servidor
mkdir -p /opt/drop-certo /etc/drop-certo
curl -fsSL "$BASE/vigia.py" -o /opt/drop-certo/vigia.py
chmod 755 /opt/drop-certo/vigia.py

echo
echo "Cole agora o token do GitHub e aperte Enter (não aparece nada enquanto você cola — é normal):"
read -rs TOKEN </dev/tty
echo
TOKEN="$(printf '%s' "$TOKEN" | tr -d '[:space:]')"
[ -n "$TOKEN" ] || { echo "Nenhum token colado. Rode de novo."; exit 1; }

umask 077
printf 'GITHUB_TOKEN=%s\n' "$TOKEN" > /etc/drop-certo/vigia.env
chmod 600 /etc/drop-certo/vigia.env
unset TOKEN

echo "Conferindo o token com o GitHub…"
if ! (set -a; . /etc/drop-certo/vigia.env; set +a; python3 /opt/drop-certo/vigia.py --testar); then
  echo "O GitHub não aceitou esse token. Confira se ele é deste repositório e tem a permissão"
  echo "\"Actions: Read and write\". Depois rode este instalador de novo."
  exit 1
fi

cat > /etc/systemd/system/drop-certo-vigia.service <<'UNIDADE'
[Unit]
Description=Drop Certo - vigia dos canais-fonte
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/drop-certo/vigia.env
ExecStart=/usr/bin/python3 /opt/drop-certo/vigia.py
Restart=always
RestartSec=20
DynamicUser=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIDADE
systemctl daemon-reload
systemctl enable drop-certo-vigia >/dev/null 2>&1
systemctl restart drop-certo-vigia
sleep 3

echo
if systemctl is-active --quiet drop-certo-vigia; then
  echo "PRONTO. O vigia está ligado e volta sozinho se o servidor reiniciar."
  echo "Para ver o que ele está fazendo:   journalctl -u drop-certo-vigia -n 20 --no-pager"
else
  echo "O vigia não ficou ligado. Mostre ao Claude o resultado de:"
  echo "  journalctl -u drop-certo-vigia -n 20 --no-pager"
  exit 1
fi
