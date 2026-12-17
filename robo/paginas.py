"""Páginas de links de outros criadores como FONTE DE IDEIAS de produto (ex.: eusoubarone.link/yt).

A página lista os produtos dos vídeos do criador ("Lanterna Tática Recarregável #1702"). Os links dele levam
ao perfil de afiliado DELE no Mercado Livre, então não servem. O robô usa só o NOME do produto como ideia:
procura esse tipo de produto na Shopee (programa de afiliados, com o SEU link), escolhe o mais bem avaliado e
mais vendido e coloca na fila. Nada do criador é copiado: nem texto, nem foto, nem link, nem cupom.
Sorteios, grupos e cupons pessoais ficam de fora (só entram itens numerados "#1234").
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from html import unescape

import requests

from . import config, fila, shopee, supabase

CHAVE = "paginas_fonte"            # {url: maior número já visto}
CHAVE_DIA = "paginas_dia"
CHAVE_PROXIMA = "paginas_proxima"
RE_ITEM = re.compile(r'<span class="t">([^<]{3,160}?)\s*#(\d{2,6})\s*</span>', re.I)
RE_ITEM_SOLTO = re.compile(r">\s*([^<>]{3,160}?)\s*#(\d{2,6})\s*<", re.I)
RE_FORA = re.compile(r"sorteio|cupom|grupo|canal|pr[eê]mio|promozone|telegram|whatsapp|pix", re.I)
PALAVRAS_VAZIAS = {"de", "da", "do", "das", "dos", "para", "com", "sem", "e", "em", "a", "o", "kit", "novo", "nova"}


def ler_pagina(url: str) -> list[tuple[int, str]]:
    """[(número, nome)] dos produtos da página, do mais novo para o mais antigo."""
    r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "pt-BR"})
    r.raise_for_status()
    achados = RE_ITEM.findall(r.text) or RE_ITEM_SOLTO.findall(r.text)
    itens, vistos = [], set()
    for nome, numero in achados:
        nome = " ".join(unescape(nome).split()).strip(" -–|")
        if int(numero) in vistos or RE_FORA.search(nome):
            continue
        vistos.add(int(numero))
        itens.append((int(numero), nome))
    return sorted(itens, reverse=True)


def _palavras(texto: str) -> set[str]:
    from .ranking import _sem_acento
    return {p for p in re.findall(r"[a-z0-9]{3,}", _sem_acento(texto.lower())) if p not in PALAVRAS_VAZIAS}


def melhor_na_shopee(ideia: str) -> dict | None:
    """O produto desse tipo mais bem avaliado e vendido na Shopee (programa de afiliados)."""
    from .ranking import _e_do_tipo
    chave = _palavras(ideia)
    if not chave:
        return None
    melhores = []
    nos = []
    for termo in dict.fromkeys([ideia, " ".join(ideia.split()[:2])]):   # nome inteiro; se não vier nada, as 2 primeiras palavras
        try:
            nos = shopee.buscar(termo, shopee.ORDEM_MAIS_VENDIDOS, 20)
        except RuntimeError as erro:                                    # a busca da Shopee é instável
            print(f"Shopee ({termo}): {str(erro)[:80]}")
            nos = []
        if nos:
            break
    for n in nos:
        nome = str(n.get("productName") or "")
        try:
            nota, vendas = float(n.get("ratingStar") or 0), int(float(n.get("sales") or 0))
            preco = float(n.get("priceMin") or 0)
        except (TypeError, ValueError):
            continue
        if nota < 4.5 or vendas < 50 or preco < 10:
            continue
        comum = chave & _palavras(nome)
        if len(comum) < max(1, (len(chave) + 1) // 2):      # o anúncio tem de ser do mesmo tipo de produto
            continue
        primeira = sorted(chave, key=lambda p: ideia.lower().find(p) if p in ideia.lower() else 99)[0]
        if not _e_do_tipo(nome, primeira):                   # tira pulseira/capa/refil "para" o produto
            continue
        melhores.append((nota * 20 + len(str(vendas)) * 8, nome, n))
    if not melhores:
        return None
    melhores.sort(key=lambda m: -m[0])
    return melhores[0][2]


def se_for_hora(avisar) -> int:
    """De 2 em 2 horas (8h–22h): lê as páginas e põe na fila os produtos novos achados na Shopee."""
    if not (supabase.ativo() and shopee.ativo() and config.PAGINAS_FONTE):
        return 0
    agora = datetime.now(fila.FUSO)
    try:
        proxima = float((supabase.ler_config(CHAVE_PROXIMA) or {}).get("valor") or 0)
    except ValueError:
        proxima = 0
    if time.time() < proxima or not (8 <= agora.hour < 22):
        return 0
    supabase.gravar_config(CHAVE_PROXIMA, str(int(time.time() + config.PAGINAS_HORAS * 3600)))
    try:
        estado = json.loads((supabase.ler_config(CHAVE) or {}).get("valor") or "{}")
        dia = json.loads((supabase.ler_config(CHAVE_DIA) or {}).get("valor") or "{}")
    except ValueError:
        estado, dia = {}, {}
    if dia.get("dia") != agora.strftime("%y%m%d"):
        dia = {"dia": agora.strftime("%y%m%d"), "n": 0}
    novas, nomes = [], []
    for url in config.PAGINAS_FONTE:
        try:
            itens = ler_pagina(url)
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Página {url}: {str(erro)[:120]}")
            continue
        if not itens:
            continue
        visto = int(estado.get(url, 0))
        if not visto:                     # primeira leitura: começa pelos 3 mais novos, sem despejar a página toda
            visto = itens[min(3, len(itens) - 1)][0]
        for numero, ideia in sorted(i for i in itens if i[0] > visto):
            estado[url] = max(int(estado.get(url, 0)), numero)
            if dia["n"] >= config.PAGINAS_MAX_DIA:
                break
            try:
                achado = melhor_na_shopee(ideia)
            except Exception as erro:  # noqa: BLE001
                print(f"::warning::Shopee ({ideia}): {str(erro)[:100]}")
                continue
            if not achado:
                print(f"Página: nada bom na Shopee para '{ideia}'")
                continue
            link = achado.get("productLink") or achado.get("offerLink")
            nome = str(achado.get("productName") or ideia)[:120]
            novas.append(f"{link}\nnome: {nome}\norigem: canal")
            nomes.append(f"• {ideia} → {nome[:60]}")
            dia["n"] += 1
        estado.setdefault(url, visto)
    supabase.gravar_config(CHAVE, json.dumps(estado))
    supabase.gravar_config(CHAVE_DIA, json.dumps(dia))
    if novas:
        fila.adicionar(novas)
        avisar("💡 Ideias de produto das páginas de criadores — achei na Shopee (com o seu link):\n"
               + "\n".join(nomes[:10]) + f"\n\nHoje: {dia['n']} de {config.PAGINAS_MAX_DIA}. /fila para ver.")
    return len(novas)
