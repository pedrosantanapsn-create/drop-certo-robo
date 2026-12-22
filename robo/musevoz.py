"""Voz Kokoro nos vídeos prontos do Muse (ou de outra IA).

O Muse entrega o vídeo com imagem, textos e música. Aqui o robô:
1. olha quadros do vídeo (Gemini, chave grátis de texto) e escreve uma fala curta para cada texto da tela,
   no tempo certo;
2. gera cada fala com a voz Kokoro (a mesma dos vídeos automáticos);
3. abaixa a música do vídeo enquanto a voz fala e devolve o vídeo pronto.
Sem Gemini, usa uma fala padrão com nome e preço.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from . import config, gemini, video
from .produto import formatar_preco

FINAL = "Link na bio, dropcerto ponto tech!"


def _quadros(arquivo: Path, pasta: Path, n: int = 10) -> list[tuple[float, Path]]:
    dur = video.duracao(arquivo)
    saida = []
    for i in range(n):
        t = round(0.3 + (dur - 0.6) * i / max(1, n - 1), 2)
        q = pasta / f"q_{i}.jpg"
        video._rodar(["ffmpeg", "-y", "-ss", f"{t}", "-i", str(arquivo), "-frames:v", "1", "-vf", "scale=360:-1", str(q)])
        saida.append((t, q))
    return saida


def falas_do_video(arquivo: Path, pasta: Path, nome: str = "", preco: float | None = None) -> list[tuple[float, str]]:
    """[(segundo em que começa, fala)] acompanhando os textos que aparecem no vídeo."""
    dur = video.duracao(arquivo)
    preco_txt = formatar_preco(preco) if preco else ""
    try:
        partes: list[dict] = [{"text": (
            "Você é o narrador do Drop Certo, perfil brasileiro de achados e ofertas. Abaixo estão quadros de um "
            f"vídeo vertical de {dur:.1f} s, cada um com o segundo em que aparece. "
            + (f"Produto: {nome}. " if nome else "") + (f"Preço: {preco_txt}. " if preco_txt else "")
            + "Escreva a narração em português do Brasil, tom de amigo animado mostrando um achado, frases MUITO curtas "
            "(no máximo 2,5 palavras por segundo de espaço até a próxima fala). Uma fala para cada texto novo que aparece "
            "na tela, começando no segundo em que o texto aparece. Fale o preço por extenso (ex.: 'três mil e quinhentos "
            "reais'). Use só o que está escrito na tela ou no produto/preço acima: não invente marca, especificação, "
            "desconto nem avaliação. A última fala deve ser exatamente: '" + (FINAL if dur >= 15 else "Link na bio!") + "'. "
            + ("O vídeo é curto: no máximo 4 falas de até 4 palavras. " if dur < 15 else "")
            + 'Responda só JSON: {"falas": [{"inicio": 0.3, "texto": "..."}]}')}]
        for t, q in _quadros(arquivo, pasta):
            partes.append({"text": f"Quadro em {t:.1f} s:"})
            partes.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(q.read_bytes()).decode()}})
        dados, _ = gemini.chamar(partes, temperatura=0.5)
        bruto = gemini.texto(dados)
        lista = json.loads(bruto[bruto.find("{"): bruto.rfind("}") + 1]).get("falas") or []
        falas = []
        for f in lista:
            texto = re.sub(r"\s+", " ", str(f.get("texto") or "")).strip()
            inicio = float(f.get("inicio") or 0)
            if texto and 0 <= inicio < dur - 0.5:
                falas.append((round(inicio, 2), texto))
        falas.sort()
        if len(falas) >= 2:
            return falas
    except Exception as erro:  # noqa: BLE001
        print("Muse (falas pelo Gemini):", repr(erro)[:200])
    if dur < 15:                                   # vídeo curto (10 s): só três falas rápidas
        curto = [(0.2, "Olha esse achado!")]
        if preco:
            from .redes import por_extenso
            reais, centavos = int(preco), round((preco - int(preco)) * 100)
            curto.append((dur * 0.62, f"Só {por_extenso(reais)}" + (f" e {por_extenso(centavos)}" if centavos else " reais") + "!"))
        curto.append((dur - 1.6, "Link na bio!"))
        return curto
    # reserva: fala padrão distribuída no vídeo
    padrao = [(0.3, "Olha o que eu achei!")]
    if nome:
        padrao.append((dur * 0.2, " ".join(nome.split()[:6]) + "."))
    if preco:
        from .redes import por_extenso
        reais, centavos = int(preco), round((preco - int(preco)) * 100)
        falado = f"{por_extenso(reais)} reais" + (f" e {por_extenso(centavos)} centavos" if centavos else "")
        padrao.append((dur * 0.65, f"Tudo isso por só {falado}!"))
    padrao.append((max(dur - 3.2, dur * 0.8), FINAL))
    return padrao


def colocar_voz(arquivo: Path, falas: list[tuple[float, str]], pasta: Path, destino: Path) -> Path:
    """Gera cada fala com o Kokoro e mistura no vídeo, abaixando a música enquanto a voz fala."""
    dur = video.duracao(arquivo)
    entradas, filtros = [], []
    for i, (inicio, texto) in enumerate(falas):
        bruto = pasta / f"fala_{i}.mp3"
        video._narrar_kokoro(texto, bruto)
        fim = falas[i + 1][0] if i + 1 < len(falas) else dur
        espaco = max(0.8, fim - inicio - 0.15)
        tempo = video.duracao(bruto)
        rapido = min(1.35, tempo / espaco) if tempo > espaco else 1.0      # acelera um pouco se não couber
        entradas += ["-i", str(bruto)]
        ms = int(inicio * 1000)
        filtros.append(f"[{i + 1}:a]aresample=48000,aformat=channel_layouts=stereo,atempo={rapido:.3f},"
                       f"volume=1.6,adelay={ms}|{ms}[v{i}]")
    n = len(falas)
    tem_audio = _tem_audio(arquivo)
    voz = "".join(f"[v{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0"
    if tem_audio:
        grafo = ";".join(filtros) + f";{voz},asplit[voz][chave];[0:a]aresample=48000,volume=0.9[mus];" \
            "[mus][chave]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[duck];" \
            "[duck][voz]amix=inputs=2:normalize=0,alimiter=limit=0.95[a]"
    else:
        grafo = ";".join(filtros) + f";{voz},alimiter=limit=0.95,apad[a]"
    video._rodar(["ffmpeg", "-y", "-i", str(arquivo), *entradas, "-filter_complex", grafo, "-map", "0:v", "-map", "[a]",
                  "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-t", f"{dur:.2f}", "-movflags", "+faststart", str(destino)])
    return destino


def _tem_audio(arquivo: Path) -> bool:
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                        str(arquivo)], capture_output=True, text=True)
    return bool(r.stdout.strip())
