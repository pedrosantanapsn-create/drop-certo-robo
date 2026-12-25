"""Ajudante do PC — lado do robô.

O Mercado Livre só gera o meli.la (o link que conta a comissão) para quem está logada.
O "ajudante" é um programa no PC da dona: ele usa o Edge logado na conta dela, gera o
meli.la de cada produto pedido e devolve aqui. O robô do GitHub:

  1. pede:      ajudante.pedir("ml:MLB123", url_do_produto, {"texto": oferta})
  2. o ajudante (quando o PC está ligado) gera o meli.la e marca o pedido como "pronto";
  3. importa:   ajudante.importar() põe a oferta na fila com o meli.la dela.

Tabela: ajudante_pedidos (ver supabase/ajudante.sql). Desligar: variável AJUDANTE=false.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import requests

from urllib.parse import quote_plus

from . import config, fila, supabase

TABELA = "ajudante_pedidos"
VIVO_MINUTOS = 20           # ajudante "ligado" = deu sinal nos últimos minutos
VALIDADE_HORAS = 48         # pedido que ninguém atendeu nesse tempo é descartado


def ativo() -> bool:
    return bool(config.AJUDANTE and supabase.ativo())


def _url() -> str:
    return f"{config.SUPABASE_URL}/rest/v1/{TABELA}"


def _ler(params: dict) -> list[dict]:
    r = requests.get(_url(), headers=supabase._cabecalhos(), params=params, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"ajudante: Supabase {r.status_code} {r.text[:120]}")
    return r.json()


def _mudar(ident: str, campos: dict) -> None:
    r = requests.patch(_url(), headers=supabase._cabecalhos({"Content-Type": "application/json",
                                                             "Prefer": "return=minimal"}),
                       params={"id": f"eq.{ident}"}, json=campos, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"ajudante: Supabase {r.status_code} {r.text[:120]}")


def sinal() -> dict | None:
    """Último sinal de vida do ajudante: {'quando': datetime, 'precisa_login': bool} ou None."""
    linhas = _ler({"chave": "eq._batimento", "select": "feito_em,dados"})
    if not linhas or not linhas[0].get("feito_em"):
        return None
    quando = datetime.fromisoformat(str(linhas[0]["feito_em"]).replace("Z", "+00:00"))
    dados = linhas[0].get("dados") or {}
    return {"quando": quando, "precisa_login": bool(dados.get("precisa_login")), "gemini": bool(dados.get("gemini")), "whatsapp": bool(dados.get("whatsapp")), "muse": bool(dados.get("muse")),
            "versao": str(dados.get("versao") or "")}


def ligado() -> bool:
    try:
        s = sinal()
    except Exception:  # noqa: BLE001
        return False
    return bool(s and datetime.now(timezone.utc) - s["quando"] < timedelta(minutes=VIVO_MINUTOS))


def usado_recentemente(dias: int = 3) -> bool:
    """O ajudante deu sinal nos últimos dias? (só então vale pedir links para a fila automática)"""
    try:
        s = sinal()
    except Exception:  # noqa: BLE001
        return False
    return bool(s and datetime.now(timezone.utc) - s["quando"] < timedelta(days=dias))


def pedir(chave: str, url: str, dados: dict, loja: str = "ml") -> bool:
    """Cria o pedido (se já existe um igual, não repete). True = pedido novo criado."""
    r = requests.post(_url(), headers=supabase._cabecalhos({
        "Content-Type": "application/json", "Prefer": "resolution=ignore-duplicates,return=representation"}),
        params={"on_conflict": "chave"}, json={"loja": loja, "chave": chave, "url": url, "dados": dados},
        timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"ajudante: Supabase {r.status_code} {r.text[:120]}")
    return bool(r.json())


# Buscas que o navegador da dona faz nas lojas que bloqueiam o robô
BUSCAS = {
    "terabyte": {"loja": "busca_terabyte", "nome": "Terabyte", "codigo": "T",
                 "url": "https://www.terabyteshop.com.br/busca?str={termo}"},
    "amazon": {"loja": "busca_amazon", "nome": "Amazon", "codigo": "Z",
               "url": "https://www.amazon.com.br/s?k={termo}"},
}


def pedir_busca(qual: str, termo: str, teto: float | None = None, auto: int = 0) -> bool:
    """Pede ao ajudante para procurar `termo` na loja (terabyte/amazon). O resultado chega em importar().

    auto = quantas ofertas pôr direto na fila (fila automática); 0 = só mandar a lista para a dona escolher.
    """
    b = BUSCAS[qual]
    carimbo = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    return pedir(f"busca:{qual}:{termo.lower()[:60]}:{carimbo}", b["url"].format(termo=quote_plus(termo)),
                 {"termo": termo, "teto": teto, "auto": auto}, loja=b["loja"])


def _num(valor) -> float | None:
    try:
        v = float(valor)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _filtrar_busca(qual: str, dados: dict) -> list[dict]:
    """Produtos da busca que servem (palavras no nome, preço, novos), cada um já com o texto da oferta."""
    import re

    from . import amazon, terabyte
    termo, teto = str(dados.get("termo") or ""), _num(dados.get("teto"))
    palavras = re.findall(r"[a-zà-ú0-9]{2,}", termo.lower())
    itens = []
    for it in dados.get("resultado") or []:
        nome, preco = str(it.get("nome") or "").strip(), _num(it.get("preco"))
        if not (nome and preco and it.get("link")) or (teto and preco > teto):
            continue
        if re.search(r"open\s*b(ox)?\b|reembalad|recondicionad|usad[oa]\b|seminov|vitrine", nome, re.I):
            continue                    # Open Box / usado: não é produto novo, fica fora da lista
        if palavras and not all(re.search(rf"\b{re.escape(p)}", nome.lower()) for p in palavras):
            continue
        antigo = _num(it.get("preco_antigo"))
        antigo = antigo if antigo and antigo > preco * 1.02 else None
        if qual == "amazon":
            link = amazon.link_com_minha_tag(str(it["link"]))[0] or str(it["link"])
            obs = ""
        else:
            link = terabyte.link_com_meu_codigo(str(it["link"]))[0]
            obs = "\nobs: preço à vista no Pix ou boleto"
        texto = f"{link}\nnome: {nome[:150]}\npreco: " + f"{preco:.2f}".replace(".", ",")
        if antigo:
            texto += "\nde: " + f"{antigo:.2f}".replace(".", ",")
        if str(it.get("imagem") or "").startswith("http"):
            texto += f"\nfoto: {it['imagem']}"
        itens.append({**it, "nome": nome, "preco": preco, "preco_antigo": antigo, "texto": texto + obs,
                      "desconto": round((1 - preco / antigo) * 100) if antigo else 0})
    itens.sort(key=lambda i: (-i["desconto"], i["preco"]))
    return itens


def _mensagem_busca(qual: str, dados: dict) -> str:
    """Lista T1/Z1… com o que o ajudante achou; guarda os textos prontos para o /add."""
    from . import sugestoes
    from .produto import formatar_preco
    b = BUSCAS[qual]
    termo = str(dados.get("termo") or "")
    itens = _filtrar_busca(qual, dados)[:8]
    if not itens:
        return f"🧩 {b['nome']} — \"{termo}\": o ajudante não achou produtos com essa busca."
    linhas = [f"🧩 {b['nome']} — {termo} (busca feita no seu navegador)", ""]
    for n, it in enumerate(itens, 1):
        linhas += [f"{b['codigo']}{n}. {it['nome'][:90]}",
                   f"💰 {formatar_preco(it['preco'])}" + (f" (antes {formatar_preco(it['preco_antigo'])} · "
                                                          f"-{it['desconto']}%)" if it["preco_antigo"] else ""), ""]
    sugestoes._guardar(b["codigo"], [it["texto"] for it in itens])
    linhas += [f"➕ Pôr na fila: /add {b['codigo']}1 {b['codigo']}3",
               "ℹ️ Preço visto agora na loja pelo seu navegador; confira antes de postar."]
    return "\n".join(linhas)


def _auto_fila(qual: str, dados: dict) -> list[str]:
    """Fila automática: põe na fila as melhores da busca (marca conhecida, ainda não sugeridas)."""
    import json

    from . import marcas, reabastecer, sugestoes
    from .produto import formatar_preco
    b = BUSCAS[qual]
    quantas = int(dados.get("auto") or 0)
    vistas = sugestoes._vistas()
    ja, escolhidos = set(vistas), []
    for it in _filtrar_busca(qual, dados):
        chave = f"{qual}:{it.get('id') or it['link']}"
        if chave in ja or not marcas.conhecida(it["nome"]):
            continue
        ja.add(chave)
        escolhidos.append((chave, it))
        if len(escolhidos) >= quantas:
            break
    if not escolhidos:
        return []
    textos, linhas = [], []
    for chave, it in escolhidos:
        pontos = reabastecer._nota_previa(it["nome"], it["preco"], float(it["desconto"]), "", {})
        textos.append(f"{it['texto']}\norigem: auto\nnota: {pontos}")
        linhas.append(f"🧩 {b['nome']}: {it['nome'][:50]} — {formatar_preco(it['preco'])}"
                      + (f" (-{it['desconto']}%)" if it["desconto"] else "") + f" · nota {pontos}")
    fila.adicionar(textos)
    supabase.gravar_config(sugestoes.CHAVE_VISTAS, json.dumps((vistas + [c for c, _ in escolhidos])[-400:]))
    return linhas


def pendentes() -> int:
    return len(_ler({"status": "eq.pendente", "loja": "neq._sistema", "select": "id"}))


def importar(avisar) -> int:
    """Põe na fila as ofertas cujo link o ajudante já gerou; avisa erros e pedido de login."""
    if not ativo():
        return 0
    postas = 0
    for p in _ler({"status": "eq.pronto", "select": "id,loja,chave,url,link,dados", "order": "feito_em.asc",
                   "limit": "20"}):
        dados = p.get("dados") or {}
        if p.get("loja") == "whatsapp":                        # publicado no canal do WhatsApp: nada a fazer
            _mudar(p["id"], {"status": "importado"})
            continue
        if p.get("loja") == "video_gemini":                    # vídeo do Gemini pronto: publica
            from . import geminivideo
            try:
                geminivideo.publicar(p, avisar)
            except Exception as erro:  # noqa: BLE001
                avisar(f"🎬 Gemini: o vídeo chegou mas não consegui publicar ({str(erro)[:200]})")
            _mudar(p["id"], {"status": "importado"})
            continue
        if str(p.get("loja", "")).startswith("cupons_"):       # página de cupons lida: manda os novos
            from . import cuponslojas
            try:
                texto_cupons = cuponslojas.mensagem(str(p["loja"]).replace("cupons_", ""), dados)
                if texto_cupons:
                    avisar(texto_cupons)
            except Exception as erro:  # noqa: BLE001
                avisar(f"🎟️ Cupons: não consegui montar a lista ({str(erro)[:150]})")
            _mudar(p["id"], {"status": "importado"})
            continue
        if str(p.get("loja", "")).startswith("busca_") and not dados.get("top5"):   # resultado de busca: manda a lista
            qual = str(p["loja"]).replace("busca_", "")
            try:
                if dados.get("auto"):                           # fila automática: escolhe e põe na fila
                    linhas = _auto_fila(qual, dados)
                    if linhas:
                        avisar("🤖 Fila automática — coloquei ofertas achadas pelo ajudante:\n\n" + "\n".join(linhas)
                               + "\n\n/fila para ver · /limpar para cancelar tudo.")
                else:
                    avisar(_mensagem_busca(qual, dados))
            except Exception as erro:  # noqa: BLE001
                avisar(f"🧩 Busca: não consegui montar a lista ({str(erro)[:150]})")
            _mudar(p["id"], {"status": "importado"})
            continue
        if dados.get("top5"):                                  # meli.la de um vídeo Top 5: quem usa é o ranking
            if not str(p.get("chave", "")).startswith(f"top5:{datetime.now(fila.FUSO).strftime('%Y-%m-%d')}:"):
                _mudar(p["id"], {"status": "importado"})       # sobra de outro dia (Top 5 cancelado)
            continue
        texto = str(dados.get("texto") or p["url"])
        original = str(dados.get("link_original") or p["url"])
        texto = texto.replace(original, p["link"]) if original in texto else f"{p['link']}\n{texto}"
        fila.adicionar([texto])
        _mudar(p["id"], {"status": "importado"})
        postas += 1
    if postas:
        avisar(f"🧩 O ajudante gerou {postas} link(s) meli.la seu(s) — já estão na fila. /fila para ver.")

    for p in _ler({"status": "eq.erro", "loja": "neq._sistema", "select": "id,loja,url,erro", "limit": "10"}):
        if p.get("loja") == "whatsapp":
            avisar(f"📱 WhatsApp: o ajudante não conseguiu publicar no canal.\nMotivo: {str(p.get('erro'))[:400]}")
        elif p.get("loja") == "video_gemini" and str(p.get("erro") or "").startswith("Muse"):
            erro = str(p.get("erro") or "")
            if any(t in erro.lower() for t in ("limite", "cota", "amanhã", "amanha", "try again later")):
                from . import geminivideo
                geminivideo.pausar(12, "muse")
                avisar("🎬 Muse: chegou ao limite de vídeos. Pausei os pedidos ao Muse por 12 h — enquanto isso "
                       f"saem os vídeos automáticos do robô.\nResposta: {erro[:300]}")
            else:
                avisar(f"🎬 O ajudante não conseguiu fazer o vídeo no Muse.\nMotivo: {erro[:500]}\n"
                       "Esse vídeo não sai (a oferta já foi para o canal e o site).")
        elif p.get("loja") == "video_gemini" and "upgrade" in str(p.get("erro") or "").lower():
            from . import geminivideo
            geminivideo.pausar(24)
            avisar("🎬 Gemini: a conta do projeto está SEM a assinatura que gera vídeos (o Gemini respondeu \"faça upgrade "
                   "para um plano do Google AI\").\nPausei os pedidos ao Gemini por 24 h — enquanto isso voltam os vídeos "
                   "automáticos do robô. Quando renovar a assinatura, os vídeos do Gemini voltam sozinhos.")
        elif p.get("loja") == "video_gemini":
            avisar(f"🎬 O ajudante não conseguiu fazer o vídeo no Gemini.\nMotivo: {str(p.get('erro'))[:500]}\n"
                   "Esse vídeo do dia não sai (a oferta já foi para o canal e o site).")
        elif str(p.get("loja", "")).startswith("cupons_"):
            avisar(f"🎟️ O ajudante não conseguiu ler a página de cupons:\n{p['url']}\nMotivo: {str(p.get('erro'))[:300]}")
        elif str(p.get("loja", "")).startswith("busca_"):
            avisar(f"🧩 O ajudante não conseguiu fazer a busca:\n{p['url']}\nMotivo: {str(p.get('erro'))[:600]}")
        else:
            avisar(f"🧩 O ajudante não conseguiu gerar o link de:\n{p['url']}\nMotivo: {str(p.get('erro'))[:200]}\n"
                   "Gere o meli.la no app e mande para mim.")
        _mudar(p["id"], {"status": "avisado"})

    limite = (datetime.now(timezone.utc) - timedelta(hours=VALIDADE_HORAS)).isoformat()
    velhos = _ler({"status": "eq.pendente", "loja": "neq._sistema", "criado_em": f"lt.{limite}", "select": "id"})
    for p in velhos:
        _mudar(p["id"], {"status": "vencido"})

    # O ajudante avisou que caiu o login do Mercado Livre: avisa a dona 1 vez por dia
    try:
        s = sinal()
        if s and s["precisa_login"]:
            hoje = datetime.now(fila.FUSO).strftime("%Y-%m-%d")
            if (supabase.ler_config("ajudante_aviso_login") or {}).get("valor") != hoje:
                supabase.gravar_config("ajudante_aviso_login", hoje)
                avisar("🧩 O ajudante do PC perdeu o login do Mercado Livre.\nNo PC, abra \"2 - Fazer login.bat\", "
                       "entre na sua conta e depois ligue o ajudante de novo.")
    except Exception as erro:  # noqa: BLE001
        print("Ajudante (sinal):", erro)
    return postas
