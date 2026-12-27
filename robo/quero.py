"""Teste do "Comente QUERO" no Top 5 do Instagram.

Quem comenta QUERO no Reels recebe os links no direct (automação de comentários do Zernio).
O link no canal do Telegram e na bio continua como sempre: isto é um caminho a mais.

Nasce DESLIGADO. Quem liga é você, no bot:
  /quero          → situação, conferência da conta no Zernio e resultado até agora
  /quero testar   → 7 dias, um Top 5 por dia com QUERO e o outro sem (alternando 12h e 20h)
  /quero desligar → volta tudo ao normal

Ordem da publicação: rascunho no Zernio → automação ligada a ele → publica o rascunho. Assim o vídeo só
promete a mensagem se a automação já existe; se ela falhar, sai o vídeo comum.
Regras: a pessoa pede (comenta) e recebe UMA resposta por post; cada cartão avisa que é publicidade com link de
afiliado e a data do preço (CDC arts. 36 e 37; CONAR). O robô só lê totais, nunca quem comentou (LGPD).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import requests

from . import amazon, config, instagram, supabase, zernio
from .fila import FUSO
from .produto import formatar_preco

CHAVE = "quero_teste"
CHAVE_HISTORICO = "ranking_historico"      # a mesma do ranking.py
DIAS_TESTE = 7
DIAS_RESULTADO = 10                        # as visualizações chegam 2 dias depois do último post
PALAVRA = "QUERO"


class NaoPublicou(RuntimeError):
    """Certeza de que nada foi ao ar: pode publicar o vídeo comum no lugar."""


# ---------------------------------------------------------------------------
# Liga/desliga
# ---------------------------------------------------------------------------
def _ler(chave: str, padrao):
    try:
        return json.loads((supabase.ler_config(chave) or {}).get("valor") or json.dumps(padrao))
    except ValueError:
        return padrao


def _dia_do_teste() -> int | None:
    """0 = dia em que ligou; None = desligado."""
    try:
        inicio = datetime.strptime(str(_ler(CHAVE, {}).get("inicio")), "%Y-%m-%d").date()
    except ValueError:
        return None
    return (datetime.now(FUSO).date() - inicio).days


def e_a_vez(hora_do_post: int | None) -> bool:
    """Este Top 5 leva o QUERO? Um por dia, trocando de horário a cada dia, para a comparação ser justa."""
    if hora_do_post is None or not supabase.ativo():      # /video_top e /custo ficam fora do teste
        return False
    dia = _dia_do_teste()
    if dia is None or not 0 <= dia < DIAS_TESTE:
        return False
    return (hora_do_post < 15) == (dia % 2 == 0)


# ---------------------------------------------------------------------------
# Zernio
# ---------------------------------------------------------------------------
def _chamar(metodo: str, caminho: str, corpo: dict | None = None) -> dict:
    r = requests.request(metodo, f"{zernio.API}/{caminho}", headers=zernio.cabecalhos(), json=corpo, timeout=120)
    if r.status_code >= 300:
        raise RuntimeError(f"Zernio {r.status_code}: {zernio.erro(r)}")
    return r.json() if r.content else {}


def _apagar(caminho: str) -> bool:
    try:
        _chamar("DELETE", caminho)
        return True
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::QUERO: não apagou {caminho}: {str(erro)[:120]}")
        return False


def _botao(loja: str, preco: float | None, link: str) -> dict:
    """O botão diz a loja de destino (a Amazon exige) e o preço, se couber nos 20 caracteres do Instagram."""
    titulo = f"{loja} {formatar_preco(preco)}".strip()
    return {"type": "url", "title": titulo if len(titulo) <= 20 else loja[:20], "url": str(link)}


def _cartoes(itens: list[dict], nomes: list[str]) -> list[dict]:
    hoje = datetime.now(FUSO).strftime("%d/%m")
    cartoes = []
    for pos, (item, nome) in enumerate(zip(itens, nomes), 1):
        ofertas = (item.get("ofertas") or [])[:2]          # já vêm da mais barata para a mais cara
        if item.get("preco"):
            preco = f"{formatar_preco(item['preco'])} em {hoje}, pode mudar"
        else:
            preco = f"Preços de {hoje}, podem mudar" if ofertas else "Preço de hoje no link"
        cartao = {"title": f"{pos}. {nome}"[:80],
                  "subtitle": f"{preco} · #publi, link de afiliado"[:80],
                  "buttons": [*([] if item.get("sem_ml") else [_botao(str(item.get("loja") or "Ver na loja"), None, item["link"])]),
                              *(_botao(o["loja"], o["preco"], o["link"]) for o in ofertas)]}
        if str(item.get("imagem") or "").startswith("http"):
            cartao["imageUrl"] = re.sub(r"^http://", "https://", item["imagem"])
        cartoes.append(cartao)
    if any(o["loja"] == "Amazon" for i in itens for o in (i.get("ofertas") or [])[:2]):
        cartoes.append({"title": "#publi · Links de afiliado", "subtitle": amazon.AVISO,   # frase exigida pela Amazon
                        "buttons": [{"type": "url", "title": "Mais ofertas", "url": config.SITE_URL}]})
    return cartoes


def _automacao(conta: dict, post_id: str, itens: list[dict], nomes: list[str]) -> dict:
    perfil = conta.get("profileId")
    if isinstance(perfil, dict):
        perfil = perfil.get("_id") or perfil.get("id")
    return {
        "profileId": perfil, "accountId": conta["_id"], "postId": post_id,
        "name": f"Top 5 QUERO {datetime.now(FUSO):%d/%m %Hh}",
        "keywords": [PALAVRA.lower()], "matchMode": "word", "typoTolerance": True,
        "excludeKeywords": ["não quero", "nao quero"],
        # vai no lugar dos cartões se eles forem retirados no painel do Zernio
        "dmMessage": f"Os links do Top 5 estão em {config.SITE_URL} · {config.AVISO_LEGAL}",
        "template": {"type": "generic", "elements": _cartoes(itens, nomes)},
        "commentReply": "Te mandei os links no direct! Se não aparecer, olhe em Solicitações de mensagem.",
        "publicReplyPolicy": "after_dm",
        # Contar cliques faria o link passar por um endereço do Zernio, e a Amazon não paga comissão de link que
        # passa por site intermediário. Sem isso, vai o link de afiliado puro.
        "linkTracking": False,
    }


def publicar_reels(video: Path, legenda: str, capa: Path | None, itens: list[dict],
                   nomes: list[str]) -> tuple[str, str]:
    """Publica o Reels já com a automação armada. Devolve (texto do status, id da automação)."""
    conta = instagram._conta_zernio()
    if not conta:
        raise NaoPublicou("Instagram não está conectado no Zernio")
    post_id = automacao_id = ""
    try:
        dados: dict = {"shareToFeed": True}
        if capa:
            dados["instagramThumbnail"] = supabase.url_publica(capa, "image/jpeg")
        post = zernio.postar({
            "content": legenda[:2200],
            "mediaItems": [{"type": "video", "url": supabase.url_publica(video, "video/mp4")}],
            "platforms": [{"platform": "instagram", "accountId": conta["_id"], "platformSpecificData": dados}],
            "isDraft": True,
        })
        post_id = str(post.get("_id") or post.get("id") or "")
        if not post_id:
            raise RuntimeError("o Zernio não devolveu o id do rascunho")
        criada = _chamar("POST", "comment-automations", _automacao(conta, post_id, itens, nomes))
        automacao_id = str((criada.get("automation") or {}).get("id") or "")
        if not automacao_id:
            raise RuntimeError("o Zernio não devolveu o id da automação")
    except Exception as erro:  # noqa: BLE001 — até aqui é só rascunho: nada foi ao ar
        if automacao_id:
            _apagar(f"comment-automations/{automacao_id}")
        if post_id:
            _apagar(f"posts/{post_id}")
        raise NaoPublicou(str(erro)[:160]) from erro

    falha = ""
    try:
        resposta = _chamar("PUT", f"posts/{post_id}", {"isDraft": False, "publishNow": True})
        situacao = str((resposta.get("post") or resposta).get("status") or "")
    except Exception as erro:  # noqa: BLE001 — pode ter publicado mesmo assim (ex.: demorou a responder)
        falha, situacao = str(erro)[:120], ""
    if situacao not in ("published", "publishing", "scheduled"):
        try:
            resposta = _chamar("GET", f"posts/{post_id}")
            situacao = str((resposta.get("post") or resposta).get("status") or "")
        except Exception as erro:  # noqa: BLE001
            falha = falha or str(erro)[:120]
    if situacao in ("published", "publishing", "scheduled"):
        return f"via Zernio {situacao} {post_id}", automacao_id
    # Só publica o comum se o rascunho sumiu de fato: o Zernio recusa apagar post publicado
    if situacao in ("draft", "failed", "cancelled") and _apagar(f"posts/{post_id}"):
        _apagar(f"comment-automations/{automacao_id}")
        raise NaoPublicou(falha or f"o Zernio devolveu a situação '{situacao}'")
    raise RuntimeError(f"não deu para saber se o Reels saiu ({falha or situacao or 'sem resposta'}). "
                       "Confira o perfil antes de postar de novo")


# ---------------------------------------------------------------------------
# Resultado e comando
# ---------------------------------------------------------------------------
def _media(posts: list[dict], campo: str) -> str:
    valores = [h[campo] for h in posts if isinstance(h.get(campo), (int, float))]
    return f"{sum(valores) / len(valores):.0f}" if valores else "–"


def resultado() -> str:
    inicio = str(_ler(CHAVE, {}).get("inicio") or _ler(CHAVE, {}).get("ultimo") or "")
    if not inicio:
        return "Ainda não houve teste."
    fim = (datetime.strptime(inicio, "%Y-%m-%d") + timedelta(days=DIAS_TESTE)).strftime("%Y-%m-%d")
    posts = [h for h in _ler(CHAVE_HISTORICO, [])
             if inicio <= str(h.get("data")) < fim and h.get("ig") and h.get("origem") != "pedido"]
    com, sem = [h for h in posts if h.get("quero")], [h for h in posts if not h.get("quero")]
    linhas = [f"📊 Top 5 no Instagram desde {inicio[8:10]}/{inicio[5:7]} (média por vídeo)", "",
              f"Com QUERO ({len(com)}) · Sem QUERO ({len(sem)})"]
    for nome, campo in (("Visualizações", "ig_views"), ("Curtidas", "ig_curtidas"),
                        ("Comentários", "ig_comentarios"), ("Envios", "ig_envios")):
        linhas.append(f"{nome}: {_media(com, campo)} · {_media(sem, campo)}")
    soma, lidos = {"dmsSent": 0, "dmsFailed": 0}, 0
    for h in com:
        try:
            dados = (_chamar("GET", f"comment-automations/{h['quero']}").get("automation") or {}).get("stats") or {}
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::QUERO resultado: {str(erro)[:120]}")
            continue
        lidos += 1
        for campo in soma:
            soma[campo] += int(dados.get(campo) or 0)
    if com:
        linhas += ["", f"Mensagens enviadas: {soma['dmsSent']} (falharam: {soma['dmsFailed']})"]
        if lidos < len(com):
            linhas.append(f"(o Zernio só respondeu por {lidos} de {len(com)} vídeos)")
    linhas += ["", "As visualizações aparecem 2 dias depois do post. Comentário a mais é esperado, porque o vídeo pede: "
               "compare principalmente as visualizações. Os cliques não são contados, para não arriscar a comissão."]
    return "\n".join(linhas)


def _conferir_zernio() -> tuple[bool, str]:
    if not zernio.ativo():
        return False, "❌ Falta a chave do Zernio."
    conta = instagram._conta_zernio()
    if not conta:
        return False, "❌ Instagram não está conectado no Zernio."
    if not conta.get("profileId"):
        return False, "❌ O Zernio não informou o perfil da conta do Instagram."
    try:
        _chamar("GET", "comment-automations")
    except Exception as erro:  # noqa: BLE001
        return False, f"❌ O Zernio não liberou as automações: {str(erro)[:160]}"
    return True, (f"✅ Zernio respondeu e o Instagram @{conta.get('username', '')} está conectado. A permissão para "
                  "enviar mensagem só se confirma no primeiro vídeo; se faltar, sai o vídeo comum e eu aviso.")


def comando(texto: str) -> str:
    """/quero · /quero testar · /quero desligar"""
    pedido = texto.strip().lower()
    if pedido in ("desligar", "off", "parar"):
        estado = _ler(CHAVE, {})
        supabase.gravar_config(CHAVE, json.dumps({"ultimo": estado.get("inicio") or estado.get("ultimo") or ""}))
        return ("🛑 QUERO desligado: os próximos Top 5 saem como antes. Quem comentar nos vídeos já publicados "
                "continua recebendo os links.")
    dia = _dia_do_teste()
    if pedido in ("testar", "ligar", "on"):
        if dia is not None and dia < DIAS_TESTE:
            return "O teste já está ligado. /quero mostra o resultado e /quero desligar para."
        ok, situacao = _conferir_zernio()
        if not ok:
            return f"{situacao}\n\nO teste NÃO foi ligado."
        agora = datetime.now(FUSO)
        comeca = agora if agora.hour < 11 else agora + timedelta(days=1)     # o primeiro QUERO é o das 12h
        supabase.gravar_config(CHAVE, json.dumps({"inicio": comeca.strftime("%Y-%m-%d")}))
        return (f"✅ Teste ligado por {DIAS_TESTE} dias, começando no Top 5 das 12h de {comeca:%d/%m}. Um Top 5 por dia sai com \"Comente QUERO\" e o outro sem, "
                f"trocando de horário a cada dia.\n{situacao}\n\n/quero mostra o resultado · /quero desligar para.")
    if pedido:
        return "Use /quero, /quero testar ou /quero desligar."
    if dia is None:
        cabeca = "QUERO: desligado. Para começar o teste de 7 dias: /quero testar"
    elif dia < 0:
        cabeca = "QUERO: ligado, começa amanhã no Top 5 das 12h."
    elif dia < DIAS_TESTE:
        cabeca = f"QUERO: ligado, dia {dia + 1} de {DIAS_TESTE}."
    else:
        cabeca = "QUERO: os 7 dias acabaram; esperando as últimas visualizações."
    return "\n\n".join([cabeca, _conferir_zernio()[1], resultado()])


def fechar_se_acabou(enviar) -> None:
    """Depois do teste e da última medição: manda o resultado uma vez e desliga."""
    if not supabase.ativo():
        return
    dia = _dia_do_teste()
    if dia is None or dia < DIAS_RESULTADO:
        return
    texto = resultado()
    supabase.gravar_config(CHAVE, json.dumps({"ultimo": _ler(CHAVE, {}).get("inicio")}))
    enviar("🏁 Terminou o teste do \"Comente QUERO\".\n\n" + texto)
