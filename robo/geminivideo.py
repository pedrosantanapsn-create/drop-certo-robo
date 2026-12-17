"""Vídeo do produto feito pelo Gemini (habilidade da dona), pedido ao ajudante do servidor.

Fluxo: o robô escolhe um produto bom de vídeo → pede ao ajudante (loja "video_gemini") → o ajudante abre o
Gemini logado na conta do projeto, chama a habilidade com "@", cola a foto e envia → quando o vídeo fica
pronto, devolve em pedaços → o robô junta, publica no Instagram e no TikTok e manda para a dona.
O vídeo já vem completo (mascote, preço, tela final), então o robô não põe nada por cima.
"""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime
from pathlib import Path

import requests

from . import ajudante, config, fila, supabase

CHAVE_DIA = "gemini_videos"
LOJA = "video_gemini"
AVISO_IA = "\n\n🤖 Vídeo criado com inteligência artificial."


def _hoje() -> str:
    return datetime.now(fila.FUSO).strftime("%y%m%d")


def _dia() -> dict:
    try:
        d = json.loads((supabase.ler_config(CHAVE_DIA) or {}).get("valor") or "{}")
    except ValueError:
        d = {}
    return d if d.get("dia") == _hoje() else {"dia": _hoje(), "n": 0, "ultimo": 0}


def pausar(horas: float) -> None:
    """Sem assinatura (o Gemini pede upgrade): para de pedir por um tempo, e os vídeos automáticos voltam."""
    supabase.gravar_config("gemini_pausado_ate", str(int(time.time() + horas * 3600)))


def pausado() -> bool:
    try:
        return time.time() < float((supabase.ler_config("gemini_pausado_ate") or {}).get("valor") or 0)
    except (TypeError, ValueError):
        return False


def disponivel() -> bool:
    """Dá para pedir um vídeo ao Gemini agora? (ligado, ajudante vivo, vaga no dia e nenhum em andamento)"""
    try:
        if not (config.GEMINI_VIDEO and supabase.ativo() and ajudante.ativo() and ajudante.ligado()):
            return False
        if pausado():
            return False
        if not (ajudante.sinal() or {}).get("gemini"):       # o teste do Gemini ainda não passou no navegador do ajudante
            return False
        dia = _dia()
        if dia["n"] >= config.GEMINI_VIDEOS_DIA:
            return False
        if time.time() - float(dia.get("ultimo") or 0) < config.GEMINI_INTERVALO_H * 3600:
            return False
        return not ajudante._ler({"status": "eq.pendente", "loja": f"eq.{LOJA}", "select": "id", "limit": "1"})
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Gemini (disponível?): {str(erro)[:120]}")
        return False


def pedir(produto, foto: Path, legenda: str) -> bool:
    from .produto import formatar_preco
    dia = _dia()
    url = supabase.enviar_imagem(foto, f"gemini_{int(time.time())}.jpg")
    nome = " ".join((produto.nome or "").split())[:90]
    prompt = config.GEMINI_PROMPT.format(nome=nome, preco=formatar_preco(produto.preco) or "")
    criado = ajudante.pedir(f"gv:{dia['dia']}:{dia['n'] + 1}", url,
                            {"skill": config.GEMINI_SKILL, "prompt": prompt, "nome": produto.nome,
                             "legenda": legenda}, loja=LOJA)
    if criado:
        dia["n"] += 1
        dia["ultimo"] = int(time.time())
        supabase.gravar_config(CHAVE_DIA, json.dumps(dia))
    return criado


def _partes(ident: str) -> list[dict]:
    return ajudante._ler({"loja": "eq._sistema", "chave": f"like.gvparte:{ident}:*", "select": "chave,dados",
                          "order": "chave.asc", "limit": "60"})


def _apagar_partes(ident: str) -> None:
    try:
        requests.delete(ajudante._url(), headers=supabase._cabecalhos(),
                        params={"loja": "eq._sistema", "chave": f"like.gvparte:{ident}:*"}, timeout=30)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Gemini (limpeza): {str(erro)[:100]}")


def publicar(pedido: dict, avisar) -> None:
    """O ajudante entregou o vídeo: junta os pedaços e publica."""
    import tempfile
    from . import instagram, redes, relatorio, telegram, tiktok, video
    dados = pedido.get("dados") or {}
    nome = str(dados.get("nome") or "produto")
    partes = _partes(pedido["id"])
    if not partes or len(partes) < int(dados.get("partes") or 1):
        raise RuntimeError(f"vídeo incompleto ({len(partes)} de {dados.get('partes')} partes)")
    bruto = base64.b64decode("".join(str((x.get("dados") or {}).get("b") or "") for x in partes))
    status = []
    with tempfile.TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        (pasta / "bruto.mp4").write_bytes(bruto)
        final = pasta / "gemini.mp4"
        video._rodar(["ffmpeg", "-y", "-i", str(pasta / "bruto.mp4"), "-vf",
                      "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                      "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                      "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(final)])
        legenda = str(dados.get("legenda") or nome).rstrip() + AVISO_IA
        if instagram.ativo():
            try:
                status.append(f"• Instagram: Reels publicado ✅ {instagram.publicar_reels(final, legenda)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Instagram: erro — {str(erro)[:160]}")
        if tiktok.ativo():
            try:
                status.append(f"• TikTok: publicado ✅ {tiktok.publicar(final, legenda)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• TikTok: erro — {str(erro)[:160]}")
        try:
            telegram.enviar_video(config.ADMIN_CHAT_ID, final, "🎬 Vídeo feito pelo Gemini (habilidade "
                                  f"{config.GEMINI_SKILL})", capa=None)
        except Exception as erro:  # noqa: BLE001
            status.append(f"• Não consegui te mandar o arquivo — {str(erro)[:100]}")
    try:
        redes.marcar(nome)
        relatorio.registrar_post(nome, None, "", status)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Gemini (histórico): {str(erro)[:100]}")
    _apagar_partes(pedido["id"])
    avisar(f"🎬 Vídeo do Gemini: {nome[:70]}\n" + "\n".join(status)
           + "\n\nNo Instagram, marque o vídeo como \"feito com IA\" (Editar → Mais opções) — o robô não consegue marcar.")
