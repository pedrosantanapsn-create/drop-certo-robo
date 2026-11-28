#!/usr/bin/env python3
"""Drop Certo — VIGIA dos canais-fonte (roda no servidor, 24 h).

A cada 45 segundos olha a página pública (t.me/s/…) de cada canal-fonte. Se apareceu um post mais novo
do que o último que o robô já leu, chama o robô no GitHub na hora (workflow robo.yml, canais=agora).
Sem o vigia o robô só olha os canais de 10 em 10 minutos.

Só usa a biblioteca padrão do Python. Único segredo: GITHUB_TOKEN (token "fine-grained" com permissão
Actions: Read and write só neste repositório), lido de variável de ambiente — nunca aparece em registro.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

REPO = os.environ.get("REPO", "pedrosantanapsn-create/drop-certo-robo")
LISTA = os.environ.get("LISTA_URL", "https://euctzxrnxeizgtnmlesn.supabase.co/storage/v1/object/public/"
                                    "produtos/robo/canais_fonte.json")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
PAUSA = int(os.environ.get("PAUSA_SEGUNDOS", "45"))
ENTRE_CHAMADAS = int(os.environ.get("ENTRE_CHAMADAS", "120"))   # no mínimo isso entre duas chamadas ao robô
FUSO = ZoneInfo("America/Sao_Paulo")
RE_POST = re.compile(r'data-post="[^"/]+/(\d+)"')
NAVEGADOR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"


def diga(texto: str) -> None:
    print(f"{datetime.now(FUSO):%d/%m %H:%M:%S} {texto}", flush=True)


def baixar(url: str) -> str:
    pedido = urllib.request.Request(url, headers={"User-Agent": NAVEGADOR, "Accept-Language": "pt-BR,pt;q=0.9",
                                                  "Cache-Control": "no-cache"})
    with urllib.request.urlopen(pedido, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


def ultimo_post(canal: str) -> int:
    return max((int(n) for n in RE_POST.findall(baixar(f"https://t.me/s/{canal}"))), default=0)


def chamar_robo() -> bool:
    corpo = json.dumps({"ref": "main", "inputs": {"canais": "agora"}}).encode()
    pedido = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/actions/workflows/robo.yml/dispatches", data=corpo, method="POST",
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "drop-certo-vigia"})
    try:
        with urllib.request.urlopen(pedido, timeout=25) as r:
            return r.status in (200, 201, 204)
    except urllib.error.HTTPError as erro:
        diga(f"GitHub recusou a chamada ({erro.code}). Se for 401/403/404, o token venceu ou está sem a permissão "
             "Actions: Read and write — rode o instalador do vigia de novo com um token novo.")
        return False


def testar_token() -> bool:
    pedido = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/actions/workflows/robo.yml",
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                 "User-Agent": "drop-certo-vigia"})
    try:
        with urllib.request.urlopen(pedido, timeout=25) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    if not TOKEN:
        diga("Falta o GITHUB_TOKEN. Rode o instalador do vigia.")
        return 1
    if "--testar" in sys.argv:
        ok = testar_token()
        print("TOKEN OK" if ok else "TOKEN RECUSADO")
        return 0 if ok else 1
    diga(f"Vigia ligado. Olho os canais a cada {PAUSA} s (das 8h às 23h).")
    ultima_chamada = 0.0
    tentativas: dict[str, int] = {}          # "canal:post" -> quantas vezes já chamei o robô por ele
    avisou_vazio = False
    while True:
        try:
            agora = datetime.now(FUSO)
            if not 8 <= agora.hour < 23:      # o robô não lê canais de madrugada
                time.sleep(300)
                continue
            dados = json.loads(baixar(f"{LISTA}?t={int(time.time())}"))
            canais, estado = dados.get("canais") or [], dados.get("estado") or {}
            if not canais and not avisou_vazio:
                diga("Ainda não há canais-fonte publicados pelo robô (aparece em até 10 minutos).")
                avisou_vazio = True
            novos = []
            for canal in canais:
                try:
                    visto = ultimo_post(canal)
                except Exception as erro:  # noqa: BLE001
                    diga(f"@{canal}: não consegui abrir ({str(erro)[:80]})")
                    continue
                if visto > int(estado.get(canal, 0) or 0):
                    novos.append(f"{canal}:{visto}")
            # Só chama por post que ainda não insistiu demais (3 vezes): se o robô não consegue ler, não adianta repetir
            validos = [n for n in novos if tentativas.get(n, 0) < 3]
            if validos and time.time() - ultima_chamada >= ENTRE_CHAMADAS:
                if chamar_robo():
                    ultima_chamada = time.time()
                    for n in validos:
                        tentativas[n] = tentativas.get(n, 0) + 1
                    diga("Post novo em " + ", ".join("@" + n.split(":")[0] for n in validos) + " → chamei o robô.")
                else:
                    ultima_chamada = time.time() + 480          # chamada recusada: espera 10 min antes de tentar de novo
            if len(tentativas) > 500:
                tentativas = dict(list(tentativas.items())[-200:])
        except Exception as erro:  # noqa: BLE001
            diga(f"Erro passageiro: {str(erro)[:120]}")
        time.sleep(PAUSA)


if __name__ == "__main__":
    sys.exit(main())
