"""Vídeo do produto feito pelo Gemini (habilidade da dona), pedido ao ajudante do servidor.

Fluxo: o robô escolhe um produto bom de vídeo → pede ao ajudante (loja "video_gemini") → o ajudante abre o
Gemini logado na conta do projeto, chama a habilidade com "@", cola a foto e envia → quando o vídeo fica
pronto, devolve em pedaços → o robô junta, publica no Instagram e no TikTok e manda para a dona.
O vídeo já vem completo (mascote, preço, tela final), então o robô não põe nada por cima.
"""
from __future__ import annotations

import base64
import json
import re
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


def gerador() -> str:
    """Quem faz os vídeos de IA agora: "muse" ou "gemini"."""
    return "muse" if config.VIDEO_IA == "muse" else "gemini"


def pausar(horas: float, quem: str = "gemini") -> None:
    """Sem assinatura (Gemini) ou limite do dia (Muse): para de pedir por um tempo, e os vídeos automáticos voltam."""
    supabase.gravar_config(f"{quem}_pausado_ate", str(int(time.time() + horas * 3600)))


def pausado(quem: str | None = None) -> bool:
    try:
        return time.time() < float((supabase.ler_config(f"{quem or gerador()}_pausado_ate") or {}).get("valor") or 0)
    except (TypeError, ValueError):
        return False


def disponivel() -> bool:
    """Dá para pedir um vídeo ao Gemini agora? (ligado, ajudante vivo, vaga no dia e nenhum em andamento)"""
    try:
        if not (config.GEMINI_VIDEO and supabase.ativo() and ajudante.ativo() and ajudante.ligado()):
            return False
        if pausado():
            return False
        quem = gerador()
        if not (ajudante.sinal() or {}).get(quem):           # o teste (Gemini ou Muse) ainda não passou no navegador do ajudante
            return False
        dia = _dia()
        limite, intervalo = ((config.MUSE_VIDEOS_DIA, config.MUSE_INTERVALO_H) if quem == "muse"
                             else (config.GEMINI_VIDEOS_DIA, config.GEMINI_INTERVALO_H))
        if dia["n"] >= limite:
            return False
        if time.time() - float(dia.get("ultimo") or 0) < intervalo * 3600:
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
    quem = gerador()
    marca = f"[pedido DC-{dia['dia']}-{dia['n'] + 1}-{int(time.time()) % 10000}]"
    if quem == "muse":
        try:
            rodizio = int((supabase.ler_config("muse_estilo") or {}).get("valor") or 0)
        except (TypeError, ValueError):
            rodizio = 0
        estilo_nome, estilo = config.MUSE_ESTILOS[rodizio % len(config.MUSE_ESTILOS)]
        supabase.gravar_config("muse_estilo", str(rodizio + 1))
        prompt = config.MUSE_PROMPT.format(nome=nome, preco=formatar_preco(produto.preco) or "", formato=config.MUSE_FORMATO,
                                           estilo=estilo)
        prompt += " " + marca
    else:
        prompt = config.GEMINI_PROMPT.format(nome=nome, preco=formatar_preco(produto.preco) or "")
    criado = ajudante.pedir(f"gv:{dia['dia']}:{dia['n'] + 1}", url,
                            {"skill": config.GEMINI_SKILL, "prompt": prompt, "nome": produto.nome, "gerador": quem, "marca": marca, "estilo": estilo_nome if quem == "muse" else "", "conversa": config.MUSE_CONVERSA,
                             "preco": produto.preco, "legenda": legenda}, loja=LOJA)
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


# Frase da capa por estilo do Muse (o "adivinha" não pode mostrar o preço na capa: estraga a brincadeira)
FRASE_CAPA = {"achado-relampago": "Olha o que eu achei!", "adivinha-o-preco": "Adivinha o preço?"}


def capa(pedido: dict, pasta: Path) -> Path | None:
    """Capa com a foto real do produto. Os vídeos do Muse começam num fundo colorido, com o produto ainda entrando."""
    from . import arte, montagem, video
    from .produto import Produto
    dados = pedido.get("dados") or {}
    cores = config.COR_FUNDO, config.COR_DESTAQUE
    try:
        r = requests.get(str(pedido.get("url") or ""), timeout=30)
        r.raise_for_status()
        foto = pasta / "foto_capa.jpg"
        foto.write_bytes(r.content)
        nome, estilo = str(dados.get("nome") or ""), str(dados.get("estilo") or "")
        adivinha = estilo == "adivinha-o-preco"
        preco = float(dados["preco"]) if dados.get("preco") not in (None, "") and not adivinha else None
        curto = re.sub(r"(\s+(com|sem|de|para|e|em|a|o))+$", "", montagem._nome_curto(nome, 7), flags=re.I)
        modelo = video.MODELOS[sum(nome.encode()) % len(video.MODELOS)]      # só as cores; a voz continua a mesma
        config.COR_FUNDO, config.COR_DESTAQUE = modelo["fundo"], modelo["destaque"]
        return arte.capa_produto(Produto(link="", nome=nome, preco=preco), FRASE_CAPA.get(estilo, "Olha esse achado!"),
                                 curto, foto, pasta / "capa_ia.jpg",
                                 sem_preco="Veja no vídeo" if adivinha else "Veja o preço no link")
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Capa do vídeo de IA: {str(erro)[:140]}")
        return None
    finally:
        config.COR_FUNDO, config.COR_DESTAQUE = cores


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
        quem = "Muse" if dados.get("gerador") == "muse" else "Gemini"
        if quem == "Muse":                                  # o Muse faz sem narração: o robô põe a voz Kokoro
            try:
                from . import musevoz
                preco = float(dados["preco"]) if dados.get("preco") not in (None, "") else None
                falas = musevoz.falas_do_video(final, pasta, nome, preco)
                com_voz = musevoz.colocar_voz(final, falas, pasta, pasta / "muse_voz.mp4")
                final = com_voz
                if dados.get("estilo"):
                    status.append(f"• Estilo do vídeo: {dados['estilo']}")
                status.append("• Voz Kokoro: " + " / ".join(f for _, f in falas)[:300])
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Voz: não consegui pôr ({str(erro)[:120]}) — saiu só com a música")
        legenda = str(dados.get("legenda") or nome).rstrip() + AVISO_IA
        imagem_capa = capa(pedido, pasta) if config.CAPA_PRODUTO else None
        if instagram.ativo():
            try:
                status.append(f"• Instagram: Reels publicado ✅ {instagram.publicar_reels(final, legenda, capa=imagem_capa)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Instagram: erro — {str(erro)[:160]}")
        if tiktok.ativo():
            try:
                status.append(f"• TikTok: publicado ✅ {tiktok.publicar(final, legenda, capa=imagem_capa)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• TikTok: erro — {str(erro)[:160]}")
        try:
            telegram.enviar_video(config.ADMIN_CHAT_ID, final, f"🎬 Vídeo feito pelo {quem}"
                                  + (" + voz Kokoro" if quem == "Muse" else f" (habilidade {config.GEMINI_SKILL})"), capa=None)
        except Exception as erro:  # noqa: BLE001
            status.append(f"• Não consegui te mandar o arquivo — {str(erro)[:100]}")
    try:
        redes.marcar(nome)
        relatorio.registrar_post(nome, None, "", status)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Gemini (histórico): {str(erro)[:100]}")
    _apagar_partes(pedido["id"])
    avisar(f"🎬 Vídeo do {quem}: {nome[:70]}\n" + "\n".join(status)
           + "\n\nNo Instagram, marque o vídeo como \"feito com IA\" (Editar → Mais opções) — o robô não consegue marcar.")
