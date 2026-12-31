"""Conexão com o Zernio (zernio.com), que publica no TikTok e no Instagram.

Plano grátis: 2 contas conectadas, posts ilimitados.
Segredo necessário no GitHub: ZERNIO_API_KEY.

O robô fala as duas versões da API e quem escolhe é você, no bot:
  /zernio        → versão em uso
  /zernio testar → confere a v2 com a sua conta, sem publicar nada
  /zernio v2     → passa a publicar pela v2 (só se a conferência der certo)
  /zernio v1     → volta para a versão antiga na hora

A v1 recebe correções até 07/03/2027; depois continua no ar, sem atualizações (docs.zernio.com).
O resto do robô monta os pedidos no formato da v1; a tradução para a v2 fica toda aqui.
"""
from __future__ import annotations

import time
import uuid

import requests

from . import config, supabase

API = "https://zernio.com/api/v1"
API_V2 = "https://api.zernio.com/v2"
CHAVE_VERSAO = "zernio_versao"
ESPERA_PUBLICAR_S = 120                    # a v2 publica em segundo plano: espera o resultado até este tempo
RECUSADO = (400, 403, 404, 422)            # a v2 recusou antes de criar: nada foi ao ar
_cache_contas: dict[str, list[dict]] = {}
_versao: str | None = None

# v1 (tiktokSettings) → v2 (platformOptions)
OPCOES_TIKTOK = {
    "video_cover_timestamp_ms": "videoCoverTimestampMs", "video_cover_image_url": "thumbnailUrl", "privacy_level": "privacyLevel",
    "allow_comment": "allowComment", "allow_duet": "allowDuet", "allow_stitch": "allowStitch",
    "content_preview_confirmed": "contentPreviewConfirmed", "express_consent_given": "expressConsentGiven",
}


class ErroZernio(RuntimeError):
    def __init__(self, codigo: int, texto: str):
        super().__init__(f"Zernio {codigo}: {texto}")
        self.codigo = codigo


def ativo() -> bool:
    return bool(config.ZERNIO_API_KEY)


def versao() -> str:
    """"v1" ou "v2" (lida uma vez por rodada). Na dúvida, a v1."""
    global _versao
    if _versao is None:
        try:
            valor = (supabase.ler_config(CHAVE_VERSAO) or {}).get("valor") if supabase.ativo() else ""
        except Exception:  # noqa: BLE001
            valor = ""
        _versao = "v2" if valor == "v2" else "v1"
    return _versao


def cabecalhos() -> dict:
    return {"Authorization": f"Bearer {config.ZERNIO_API_KEY}", "Content-Type": "application/json"}


def erro(r: requests.Response) -> str:
    try:
        dados = r.json()
        falha = dados.get("error") or dados.get("message") or dados
        if isinstance(falha, dict) and falha.get("message"):        # formato da v2
            falha = f"{falha.get('code') or ''}: {falha['message']}"
        return str(falha)[:200]
    except ValueError:
        return r.text[:200]


# ---------------------------------------------------------------------------
# Chamadas
# ---------------------------------------------------------------------------
def chamar(metodo: str, caminho: str, corpo: dict | None = None, params: dict | None = None, v: str = "") -> dict:
    """Uma chamada à API, na versão em uso (ou na pedida em v). Levanta ErroZernio se for recusada."""
    if (v or versao()) == "v2":
        return _chamar_v2(metodo, caminho, corpo, params)
    r = requests.request(metodo, f"{API}/{caminho}", headers=cabecalhos(), json=corpo, params=params, timeout=120)
    if r.status_code >= 300:
        raise ErroZernio(r.status_code, erro(r))
    return r.json() if r.content else {}


def _chamar_v2(metodo: str, caminho: str, corpo: dict | None = None, params: dict | None = None) -> dict:
    cab = cabecalhos()
    repetivel = metodo in ("GET", "POST")
    if metodo == "POST":                   # a mesma chave nas repetições: o Zernio não cria o post duas vezes
        cab["Idempotency-Key"] = str(uuid.uuid4())
    for tentativa in (1, 2, 3):
        ultima = tentativa == 3 or not repetivel
        try:
            r = requests.request(metodo, f"{API_V2}/{caminho}", headers=cab, json=corpo, params=params, timeout=120)
        except (requests.ConnectionError, requests.Timeout):
            if ultima:
                raise
            time.sleep(3 * tentativa)
            continue
        if r.status_code < 300:
            return r.json() if r.content else {}
        if ultima or r.status_code not in (429, 500, 502, 503, 504):
            raise ErroZernio(r.status_code, erro(r))
        espera = r.headers.get("Retry-After", "")
        time.sleep(min(int(espera), 60) if espera.isdigit() else 3 * tentativa)
    raise RuntimeError("Zernio não respondeu")


# ---------------------------------------------------------------------------
# Contas
# ---------------------------------------------------------------------------
def contas(v: str = "") -> list[dict]:
    """Contas conectadas no Zernio (lidas uma vez por rodada)."""
    v = v or versao()
    if v not in _cache_contas:
        if v == "v2":
            dados = chamar("GET", "accounts", params={"limit": 100}, v=v).get("data", [])
            _cache_contas[v] = [{**c, "_id": c.get("id")} for c in dados]      # o robô usa o nome da v1
        else:
            _cache_contas[v] = chamar("GET", "accounts", v=v).get("accounts", [])
    return _cache_contas[v]


def conta(plataforma: str, preferida: str = "", v: str = "") -> dict | None:
    lista = [c for c in contas(v) if c.get("platform") == plataforma and c.get("isActive", True)]
    if preferida:
        lista = [c for c in lista if c.get("_id") == preferida] or lista
    return lista[0] if lista else None


# ---------------------------------------------------------------------------
# Posts
# ---------------------------------------------------------------------------
def _post_v2(corpo: dict) -> dict:
    """Pedido da v1 → pedido da v2, que recusa qualquer campo com nome antigo."""
    novo = {k: valor for k, valor in corpo.items() if k not in ("platforms", "tiktokSettings")}
    novo["platforms"] = []
    for destino in corpo.get("platforms", []):
        opcoes = dict(destino.get("platformSpecificData") or {})
        if "instagramThumbnail" in opcoes:
            opcoes["thumbnailUrl"] = opcoes.pop("instagramThumbnail")
        if destino["platform"] == "tiktok":
            opcoes |= {OPCOES_TIKTOK.get(k, k): valor for k, valor in (corpo.get("tiktokSettings") or {}).items()}
        novo["platforms"].append({"platform": destino["platform"], "accountId": destino["accountId"],
                                  **({"platformOptions": opcoes} if opcoes else {})})
    return novo


def _esperar(post: dict) -> dict:
    """A v2 responde antes de publicar. Acompanha o post até publicar, falhar ou acabar o tempo."""
    limite = time.monotonic() + ESPERA_PUBLICAR_S
    while post.get("status") in ("scheduled", "publishing") and time.monotonic() < limite:
        time.sleep(5)
        try:
            post = ler_post(post["id"], v="v2")
        except (ErroZernio, requests.RequestException) as falha:
            print(f"::warning::Zernio: não leu o post {post['id']}: {str(falha)[:120]}")
    return post


def _motivo(post: dict) -> str:
    return next((str(d["error"].get("message")) for d in post.get("platforms") or [] if d.get("error")), "sem detalhe")


def postar(corpo: dict) -> dict:
    if versao() == "v1":
        return _postar_v1(corpo)
    try:
        post = chamar("POST", "posts", _post_v2(corpo), v="v2")
    except ErroZernio as falha:
        if falha.codigo not in RECUSADO:
            raise
        # A v2 não aceitou o pedido e nada foi criado: publica pela v1, para o robô não parar
        from . import alertas
        print(f"::warning::Zernio v2 recusou, publicando pela v1: {falha}")
        post = _postar_v1(corpo)
        alertas.avisar("zernio:v2", f"A versão nova do Zernio recusou um post e ele saiu pela antiga: {str(falha)[:200]}\n\n"
                       "👉 Se repetir, mande /zernio v1 e me avise.")
        return post
    if corpo.get("isDraft"):
        return post
    post = _esperar(post)
    if post.get("status") == "failed":
        motivo = _motivo(post)
        try:                               # apaga para o Zernio não tentar de novo depois que o robô usar o plano B
            apagar_post(post["id"])
        except Exception as falha:  # noqa: BLE001
            print(f"::warning::Zernio: não apagou o post que falhou: {str(falha)[:120]}")
        raise RuntimeError(f"Zernio não publicou: {motivo[:200]}")
    return post


def _postar_v1(corpo: dict) -> dict:
    dados = chamar("POST", "posts", corpo, v="v1")
    return dados.get("post", dados)


def ler_post(post_id: str, v: str = "") -> dict:
    dados = chamar("GET", f"posts/{post_id}", v=v)
    return dados.get("post") or dados


def publicar_rascunho(post_id: str) -> dict:
    corpo = {"isDraft": False, "publishNow": True}
    if versao() == "v2":
        return _esperar(chamar("PATCH", f"posts/{post_id}", corpo))
    dados = chamar("PUT", f"posts/{post_id}", corpo)
    return dados.get("post") or dados


def apagar_post(post_id: str) -> None:
    chamar("DELETE", f"posts/{post_id}")


def metricas(post_id: str) -> dict | None:
    """Números do post; None = ainda não disponível. Levanta PermissionError se o plano não dá acesso."""
    if versao() == "v2":
        try:
            linhas = chamar("GET", "metrics/posts", params={"postId": post_id}).get("data") or []
            return (linhas[0].get("metrics") or {}) if linhas else None
        except ErroZernio as falha:        # a v1 ainda pode responder
            print(f"::warning::Zernio v2, números: {str(falha)[:120]}")
    try:
        return chamar("GET", "analytics", params={"postId": post_id}, v="v1").get("analytics") or {}
    except ErroZernio as falha:
        if falha.codigo == 402:
            raise PermissionError(str(falha)) from falha
        return None


# ---------------------------------------------------------------------------
# Automação de comentários (Comente QUERO)
# ---------------------------------------------------------------------------
def _automacao_v2(a: dict) -> dict:
    return {
        "name": a["name"],
        "trigger": {
            "type": "comment.keyword", "profileId": a["profileId"], "accountId": a["accountId"], "postId": a["postId"],
            "filter": {"left": {"var": "comment.text"}, "op": "matches_text",
                       "right": {"keywords": a["keywords"], "mode": a["matchMode"],
                                 "exclude": a["excludeKeywords"], "typoTolerance": a["typoTolerance"]}},
            "entry": ["dm"],
        },
        "graph": {
            "nodes": [
                {"id": "dm", "type": "messages.send",
                 "config": {"via": "trigger", "text": a["dmMessage"], "template": a["template"],
                            "linkTracking": a["linkTracking"]}},
                {"id": "reply", "type": "comments.reply",
                 "config": {"text": a["commentReply"], "publicReplyPolicy": a["publicReplyPolicy"],
                            "secondsAfterTrigger": 0}},
            ],
            "edges": [{"source": "dm", "target": "reply", "sourceHandle": "sent"}],
        },
        "limits": {"repeat": {"mode": "once"}},        # uma mensagem por pessoa em cada post
    }


def criar_automacao(a: dict) -> str:
    if versao() == "v2":
        return str(chamar("POST", "automations", _automacao_v2(a)).get("id") or "")
    return str((chamar("POST", "comment-automations", a).get("automation") or {}).get("id") or "")


def apagar_automacao(automacao_id: str) -> None:
    chamar("DELETE", f"{'automations' if versao() == 'v2' else 'comment-automations'}/{automacao_id}")


def numeros_automacao(automacao_id: str) -> dict:
    """Só totais (LGPD). Automação criada na v1 continua sendo lida, mesmo depois da troca."""
    if versao() == "v2":
        try:
            return chamar("GET", f"automations/{automacao_id}").get("stats") or {}
        except ErroZernio as falha:
            print(f"::warning::Zernio v2, automação: {str(falha)[:120]}")
    return (chamar("GET", f"comment-automations/{automacao_id}", v="v1").get("automation") or {}).get("stats") or {}


def conferir_automacoes(v: str = "") -> None:
    """Levanta ErroZernio se a conta não tem acesso às automações."""
    if (v or versao()) == "v2":
        chamar("GET", "automations", params={"kind": "comment", "limit": 1}, v="v2")
    else:
        chamar("GET", "comment-automations", v="v1")


# ---------------------------------------------------------------------------
# /zernio
# ---------------------------------------------------------------------------
def _testar_v2() -> tuple[bool, str]:
    """Confere a v2 com a conta de verdade, sem publicar. (pode trocar?, relatório)"""
    linhas, serve = [], True
    video = [{"type": "video", "url": f"{config.SITE_URL}/teste.mp4"}]       # endereço de teste: nada é enviado às redes
    try:
        achadas = {"instagram": conta("instagram", config.ZERNIO_INSTAGRAM_ACCOUNT, "v2"),
                   "tiktok": conta("tiktok", config.ZERNIO_TIKTOK_ACCOUNT, "v2")}
    except Exception as falha:  # noqa: BLE001
        return False, f"❌ Contas: {str(falha)[:200]}"
    for rede, nome in (("instagram", "Instagram"), ("tiktok", "TikTok")):
        alvo = achadas[rede]
        if not alvo:
            linhas.append(f"❌ {nome}: conta não encontrada na v2")
            serve = False
            continue
        corpo = {"content": "Teste #publi", "mediaItems": video, "publishNow": True,
                 "platforms": [{"platform": rede, "accountId": alvo["_id"]}]}
        if rede == "tiktok":
            corpo["tiktokSettings"] = {
                "privacy_level": "PUBLIC_TO_EVERYONE", "allow_comment": True, "allow_duet": True, "allow_stitch": True,
                "content_preview_confirmed": True, "express_consent_given": True, "video_cover_timestamp_ms": 100,
                "commercialContentType": config.TIKTOK_AVISO_COMERCIAL}
        else:
            corpo["platforms"][0]["platformSpecificData"] = {
                "shareToFeed": True, "instagramThumbnail": f"{config.SITE_URL}/teste.jpg"}
        try:
            resposta = chamar("POST", "posts/validations", _post_v2(corpo), v="v2")
            avisos = "; ".join(str(i.get("message")) for i in resposta.get("issues") or [])
            linhas.append(f"✅ {nome} @{alvo.get('username', '')}: pedido aceito"
                          + (f" (observação: {avisos[:200]})" if avisos else ""))
        except Exception as falha:  # noqa: BLE001
            linhas.append(f"❌ {nome}: {str(falha)[:200]}")
            serve = False
    for nome, prova, sem in (
            ("Comente QUERO", lambda: conferir_automacoes("v2"), "na v2, sai o vídeo comum no lugar dele"),
            ("Visualizações", lambda: chamar("GET", "metrics/posts", params={"syncStatus": "synced", "limit": 1}, v="v2"),
             "os números continuam vindo da v1")):
        try:
            prova()
            linhas.append(f"✅ {nome}: liberado")
        except Exception as falha:  # noqa: BLE001
            linhas.append(f"⚠️ {nome}: {str(falha)[:160]} ({sem})")
    return serve, "\n".join(linhas)


def comando(texto: str) -> str:
    """/zernio · /zernio testar · /zernio v2 · /zernio v1"""
    global _versao
    if not ativo():
        return "❌ Falta a chave do Zernio (ZERNIO_API_KEY)."
    pedido = texto.strip().lower()
    if pedido == "testar":
        serve, relatorio = _testar_v2()
        return (f"🔎 Conferência da versão nova (nada foi publicado):\n\n{relatorio}\n\n"
                + (f"Em uso agora: {versao()}. Para trocar: /zernio v2" if serve else "Ainda NÃO dá para trocar. Me mande esta mensagem."))
    if pedido in ("v1", "v2"):
        if not supabase.ativo():
            return "❌ Preciso do Supabase para guardar a escolha."
        if pedido == "v2":
            from . import quero
            if quero.em_teste():
                return "⏳ O teste do Comente QUERO ainda está rodando. Troque depois que ele acabar, para não misturar os resultados."
            serve, relatorio = _testar_v2()
            if not serve:
                return f"{relatorio}\n\nA troca NÃO foi feita: o robô continua na {versao()}."
        supabase.gravar_config(CHAVE_VERSAO, pedido)
        _versao = pedido
        if pedido == "v1":
            return "↩️ O robô voltou para a versão antiga do Zernio (v1)."
        return f"✅ O robô passou a usar a versão nova do Zernio (v2).\n\n{relatorio}\n\nPara voltar: /zernio v1"
    if pedido:
        return "Use /zernio, /zernio testar, /zernio v2 ou /zernio v1."
    return f"Zernio: o robô usa a {versao()}.\n\n/zernio testar confere a v2 sem publicar · /zernio v2 troca · /zernio v1 volta"
