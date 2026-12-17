#!/bin/bash
# Drop Certo — atualiza a extensão do ajudante no servidor (rodar como root).
# Na primeira vez também instala o atalho:  atualizar-ajudante
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Rode como root (terminal do painel da hospedagem)."; exit 1; }
URL=https://github.com/pedrosantanapsn-create/drop-certo-robo/archive/refs/heads/main.tar.gz
DESTINO=/home/ajudante/drop-certo
TMP=$(mktemp -d)
curl -fsSL "$URL" -o "$TMP/r.tar.gz"
mkdir -p "$DESTINO"
tar xzf "$TMP/r.tar.gz" -C "$DESTINO" --strip-components=2 drop-certo-robo-main/ajudante/extensao
chown -R ajudante:ajudante "$DESTINO"
VERSAO=$(grep -o '"version": *"[^"]*"' "$DESTINO/extensao/manifest.json" | grep -o '[0-9][0-9.]*')
rm -rf "$TMP"
if [ ! -x /usr/local/bin/atualizar-ajudante ]; then
  curl -fsSL https://raw.githubusercontent.com/pedrosantanapsn-create/drop-certo-robo/main/ajudante/servidor/atualizar.sh -o /usr/local/bin/atualizar-ajudante
  chmod 755 /usr/local/bin/atualizar-ajudante
fi
echo
echo "PRONTO: extensão $VERSAO baixada."
echo "Agora no Chrome do servidor: chrome://extensions -> seta circular no cartão do ajudante."
echo "Das próximas vezes, basta digitar:  atualizar-ajudante"
