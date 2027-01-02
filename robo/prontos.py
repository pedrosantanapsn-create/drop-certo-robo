"""Vídeos prontos: animações feitas fora do robô (história, passo a passo…), que ele só publica.

Cada vídeo é uma pasta em prontos/:
  prontos/<id>/video.json   {"titulo", "estilo", "legenda", "quando": "2027-01-05T18:00", "sha256"}
  prontos/<id>/video.mp4    não entra no download de toda rodada; o robô só busca na hora de usar
  prontos/<id>/capa.jpg     opcional

Estar na main quer dizer aprovado. Para cada vídeo, em ordem de data:
  1. uma hora antes, o vídeo chega no Telegram do dono, com o comando para cancelar;
  2. na hora, sai no Instagram (Reels) e no TikTok.
Sai no máximo um por dia, entre 9h e 21h. Cada rede é marcada ANTES do envio: se o robô cair no meio, ele avisa
e não tenta de novo sozinho, para nunca publicar em dobro.

Guarda no Supabase (tabela "config"):
  prontos_estado   -> o que já foi feito com cada vídeo (JSON)
  prontos_proximo  -> horário (segundos desde 1970) em que o robô precisa acordar
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import requests

from . import config, instagram, relatorio, supabase, telegram, tiktok
from .fila import FUSO

PASTA = Path(__file__).resolve().parent.parent / "prontos"
CHAVE_ESTADO, CHAVE_PROXIMO = "prontos_estado", "prontos_proximo"
ANTECEDENCIA = timedelta(hours=1)
HORA_INICIO, HORA_FIM = 9, 21
REDES = {"instagram": "Instagram", "tiktok": "TikTok"}


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------
def _estado() -> dict:
    """Levanta erro se o Supabase falhar: sem saber o que já saiu, o robô não pode publicar."""
    r = requests.get(f"{config.SUPABASE_URL}/rest/v1/config", headers=supabase._cabecalhos(),
                     params={"chave": f"eq.{CHAVE_ESTADO}", "select": "valor"}, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase {r.status_code}: não li a agenda dos vídeos prontos")
    linhas = r.json()
    return json.loads(linhas[0]["valor"] or "{}") if linhas else {}


def _gravar(estado: dict) -> None:
    supabase.gravar_config(CHAVE_ESTADO, json.dumps(estado, ensure_ascii=False))


def lista() -> list[dict]:
    """Vídeos da pasta prontos/, do mais antigo para o mais novo. Um arquivo com erro não derruba os outros."""
    videos = []
    for arquivo in sorted(PASTA.glob("*/video.json")):
        try:
            v = json.loads(arquivo.read_text(encoding="utf-8"))
            videos.append({**v, "id": arquivo.parent.name, "titulo": str(v["titulo"]), "legenda": str(v["legenda"]),
                           "quando": datetime.fromisoformat(v["quando"]).replace(tzinfo=FUSO)})
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Vídeo pronto {arquivo.parent.name}: {str(erro)[:150]}")
    return sorted(videos, key=lambda v: (v["quando"], v["id"]))


def _baixar(video: dict, nome: str) -> bytes:
    """O checkout do robô não traz os mp4 nem as capas: ele busca no GitHub só os do vídeo da vez."""
    caminho = PASTA / video["id"] / nome
    if caminho.exists():
        return caminho.read_bytes()
    r = subprocess.run(["git", "show", f"HEAD:prontos/{video['id']}/{nome}"], cwd=PASTA.parent,
                       capture_output=True, timeout=180)
    if r.returncode:
        raise RuntimeError(f"não consegui baixar {nome}: {r.stderr.decode(errors='replace')[-150:]}")
    return r.stdout


def _capa(video: dict, destino: Path) -> Path | None:
    """A capa é opcional: sem ela, a rede usa o primeiro quadro, que já é a capa."""
    try:
        dados = _baixar(video, "capa.jpg")
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Vídeo pronto {video['id']}: sem capa ({str(erro)[:100]})")
        return None
    saida = destino / f"{video['id']}.jpg"
    saida.write_bytes(dados)
    return saida


def _arquivo(video: dict, destino: Path) -> Path:
    """O mp4, conferido pelo sha256."""
    dados = _baixar(video, "video.mp4")
    if hashlib.sha256(dados).hexdigest() != video.get("sha256"):
        raise RuntimeError("o arquivo do vídeo não confere com o aprovado (sha256 diferente)")
    saida = destino / f"{video['id']}.mp4"
    saida.write_bytes(dados)
    return saida


# ---------------------------------------------------------------------------
# Agenda
# ---------------------------------------------------------------------------
def _pendente(estado: dict) -> dict | None:
    """O próximo vídeo a sair (um de cada vez)."""
    for v in lista():
        e = estado.get(v["id"], {})
        if not (e.get("feito") or e.get("cancelado")):
            return v
    return None


def _dentro_do_horario(quando: datetime) -> datetime:
    if quando.hour < HORA_INICIO:
        return quando.replace(hour=HORA_INICIO, minute=0, second=0, microsecond=0)
    if quando.hour >= HORA_FIM:
        return (quando + timedelta(days=1)).replace(hour=HORA_INICIO, minute=0, second=0, microsecond=0)
    return quando


def _hora_do_post(video: dict, estado: dict) -> datetime:
    """Data marcada, empurrada para respeitar /prontos adiar, um vídeo por dia e a prévia de uma hora."""
    e = estado.get(video["id"], {})
    quando = video["quando"] + timedelta(days=int(e.get("adiar", 0)))
    ultimo = max((x["feito"] for x in estado.values() if x.get("feito")), default=0)
    if ultimo:
        dia = datetime.fromtimestamp(ultimo, FUSO).date()
        while quando.date() <= dia:
            quando += timedelta(days=1)
    if e.get("previa"):
        quando = max(quando, datetime.fromtimestamp(e["previa"], FUSO) + ANTECEDENCIA)
    return _dentro_do_horario(quando)


def _marcar_proximo(estado: dict, agora: datetime, espera: timedelta = timedelta(minutes=4)) -> None:
    video = _pendente(estado)
    if not video:
        valor = "9999999999"                  # nada na lista: não acorda o robô à toa
    else:
        quando = _hora_do_post(video, estado)
        if not estado.get(video["id"], {}).get("previa"):
            quando -= ANTECEDENCIA
        valor = str(int(max(quando, agora + espera).timestamp()))
    if str((supabase.ler_config(CHAVE_PROXIMO) or {}).get("valor", "")) != valor:
        supabase.gravar_config(CHAVE_PROXIMO, valor)


def se_for_hora(enviar) -> bool:
    """Chamado a cada rodada: prévia uma hora antes e publicação na hora."""
    if not (config.VIDEOS_PRONTOS and supabase.ativo() and config.ADMIN_CHAT_ID and PASTA.exists()):
        return False
    agora = datetime.now(FUSO)
    estado = _estado()
    fez, espera = False, timedelta(minutes=4)
    video = _pendente(estado)
    if video:
        e = estado.setdefault(video["id"], {})
        quando = _hora_do_post(video, estado)
        passo = _publicar if e.get("previa") else _previa
        if agora >= (quando if e.get("previa") else quando - ANTECEDENCIA):
            try:
                passo(video, estado, enviar)
                fez = True
            except Exception as erro:  # noqa: BLE001 — avisa uma vez e tenta de novo a cada hora
                espera = timedelta(hours=1)
                print(f"::warning::Vídeo pronto {video['id']}: {str(erro)[:150]}")
                if not e.get("avisado"):
                    e["avisado"] = True
                    _gravar(estado)
                    enviar(f"⚠️ Vídeo pronto \"{video['titulo']}\": {str(erro)[:200]}\n"
                           "Tento de novo a cada hora; /prontos cancelar desiste.")
    _marcar_proximo(estado, agora, espera)
    return fez


def _previa(video: dict, estado: dict, _enviar) -> None:
    agora = datetime.now(FUSO)
    with tempfile.TemporaryDirectory() as pasta:
        arquivo = _arquivo(video, Path(pasta))
        e = estado[video["id"]]
        depois = {**estado, video["id"]: {**e, "previa": int(agora.timestamp())}}
        hora = _hora_do_post(video, depois)
        telegram.enviar_video(config.ADMIN_CHAT_ID, arquivo,
                              f"🎬 Vídeo pronto: {video['titulo']}\nSai no Instagram e no TikTok em "
                              f"{hora:%d/%m} às {hora:%H:%M}.\n\n/prontos cancelar — não publica\n"
                              "/prontos adiar — deixa para o dia seguinte")
    e["previa"] = int(agora.timestamp())       # só depois que a prévia chegou: sem prévia, não publica
    _gravar(estado)


def _publicar(video: dict, estado: dict, enviar) -> list[str]:
    e, status = estado[video["id"]], []
    feitas = e.setdefault("redes", {})
    parada = e.pop("tentando", "")
    if parada:                                 # caiu no meio da outra vez: pode ter saído, então não repete
        feitas[parada] = "interrompido"
        status.append(f"• {REDES[parada]}: o envio foi interrompido. Confira no aplicativo se o vídeo saiu; "
                      "eu não repito para não publicar em dobro.")
    with tempfile.TemporaryDirectory() as pasta:
        arquivo = _arquivo(video, Path(pasta))
        capa = _capa(video, Path(pasta))
        envios = {"instagram": (instagram.ativo, lambda: instagram.publicar_reels(arquivo, video["legenda"], capa=capa)),
                  "tiktok": (tiktok.ativo, lambda: tiktok.publicar(arquivo, video["legenda"]))}
        for rede, (ativo, publicar) in envios.items():
            if rede in feitas or not ativo():
                continue
            e["tentando"] = rede
            _gravar(estado)
            try:
                saiu = publicar()
                feitas[rede] = "ok"
                status.append(f"• {REDES[rede]}: publicado ✅ {saiu}")
            except Exception as erro:  # noqa: BLE001
                feitas[rede] = "erro"
                status.append(f"• {REDES[rede]}: erro — {str(erro)[:160]}")
            e.pop("tentando", None)
            _gravar(estado)
    e["feito"] = int(datetime.now(FUSO).timestamp())
    _gravar(estado)
    if "ok" in feitas.values():
        relatorio.registrar_post(video["titulo"], None, config.SITE_URL, status, extra=True)
    enviar("\n".join([f"🎬 {video['titulo']}", "", *(status or ["• Nenhuma rede ligada: nada foi publicado."])]))
    return status


# ---------------------------------------------------------------------------
# Comando /prontos
# ---------------------------------------------------------------------------
def comando(texto: str) -> str:
    if not supabase.ativo():
        return "⚠️ Falta o Supabase para guardar a agenda dos vídeos prontos."
    acao = (re.split(r"\s+", texto.strip().lower()) or [""])[0]
    estado, agora = _estado(), datetime.now(FUSO)
    video = _pendente(estado)
    if acao == "voltar":
        cancelados = [v for v in lista() if estado.get(v["id"], {}).get("cancelado")]
        if not cancelados:
            return "Nenhum vídeo pronto foi cancelado."
        video = cancelados[-1]
        estado[video["id"]] = {}               # recomeça: manda a prévia de novo antes de publicar
    elif acao in ("cancelar", "adiar"):
        if not video:
            return "Não há vídeo pronto na agenda."
        e = estado.setdefault(video["id"], {})
        if e.get("tentando"):
            return "⏳ Esse vídeo já está sendo publicado agora; não dá mais para mudar."
        if acao == "cancelar":
            e["cancelado"] = True
        else:
            dia = _hora_do_post(video, estado).date()
            e.pop("previa", None)
            e["adiar"] = max(1, (max(dia, agora.date()) - video["quando"].date()).days + 1)
    elif acao:
        return "Use /prontos, /prontos adiar, /prontos cancelar ou /prontos voltar."
    if acao:
        _gravar(estado)
        _marcar_proximo(estado, agora)
    if acao == "cancelar":
        return f"🚫 Cancelado: {video['titulo']}. Para voltar atrás: /prontos voltar"
    if acao:
        hora = _dentro_do_horario(max(_hora_do_post(video, estado), agora + ANTECEDENCIA))
        return f"🗓️ {video['titulo']}: sai a partir de {hora:%d/%m} às {hora:%H:%M}, com prévia uma hora antes."
    linhas = []
    for v in lista():
        e = estado.get(v["id"], {})
        if e.get("feito"):
            redes = ", ".join(f"{REDES.get(r, r)} {s}" for r, s in e.get("redes", {}).items()) or "nenhuma rede ligada"
            linhas.append(f"✅ {v['titulo']} — {datetime.fromtimestamp(e['feito'], FUSO):%d/%m} ({redes})")
        elif e.get("cancelado"):
            linhas.append(f"🚫 {v['titulo']} — cancelado")
        elif video and v["id"] == video["id"]:
            linhas.append(f"🗓️ {v['titulo']} — {_hora_do_post(v, estado):%d/%m às %H:%M}")
        else:
            linhas.append(f"⏳ {v['titulo']} — depois do anterior")
    if not config.VIDEOS_PRONTOS:
        linhas.append("\n⏸️ Desligado (VIDEOS_PRONTOS=false).")
    return "🎬 Vídeos prontos\n\n" + ("\n".join(linhas) or "Nenhum na pasta.")
