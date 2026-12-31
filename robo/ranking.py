"""Vídeos "Top 5" (ranking) — todo dia às 12h e às 20h (TOP_POR_DIA=1 deixa só o das 20h).

• 11h e 19h: o robô escolhe a categoria do dia (gira e não repete por 4 semanas), busca
  os produtos nas APIs (Shopee: nota e vendas; Mercado Livre: mais vendidos) e
  manda uma PRÉVIA para você. /cancelar_top cancela.
• 12h e 20h: monta o vídeo (capa → #5 … #1 → final), com narração e um dos modelos de
  cor/voz, e publica no Reels, Story, TikTok e no canal (com os 5 links rastreados).
  Cada Top 5 usa uma vaga "reservada" do dia no Reels e no TikTok (os posts comuns
  ficam com essas vagas a menos), então não passa dos limites.
• /video_top fone bluetooth até 100 → monta e publica um ranking na hora.

Linguagem: "mais bem avaliados" / "mais vendidos", com o critério dito no vídeo —
o robô não testa os produtos, então não chama de "melhores" (CDC art. 37; CONAR).
"""
from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import requests
from urllib.parse import quote_plus

from . import (ajudante, amazon, arte, awin, config, gemini, instagram, marcas, mercadolivre, precos, quero, rastreio, relatorio,
               shopee, sugestoes, supabase, telegram, tiktok, video)
from .fila import FUSO
from .produto import formatar_preco

CHAVE_ESTADO = "ranking_estado"
CHAVE_PROXIMO = "ranking_proximo"
CHAVE_HISTORICO = "ranking_historico"
HORA_PREVIA, HORA_POST = 19, 20
# Todo dia desde 17/12/2026 (o Top 5 foi o formato que mais rendeu: 756 visualizações contra ~100 dos outros)
DIAS = {0: "casa", 1: "perifericos", 2: "cuidados", 3: "pc", 4: "utilidades", 5: "audio", 6: "casa"}
NOMES_DIA = {0: "segunda", 1: "terça", 2: "quarta", 3: "quinta", 4: "sexta", 5: "sábado", 6: "domingo"}
SEMANAS_SEM_REPETIR = 4
# Segundo Top 5 do dia, no almoço (pedido em 22/12/2026: o Top 5 é o único formato que passou de 150
# visualizações no Reels). O grupo do almoço nunca é o mesmo da noite.
DIAS_ALMOCO = {0: "perifericos", 1: "casa", 2: "audio", 3: "utilidades", 4: "pc", 5: "cuidados", 6: "perifericos"}
# (sufixo das chaves no Supabase, hora da prévia, hora do post, grupo de cada dia) — a noite mantém as chaves antigas
TURNO_NOITE = ("", HORA_PREVIA, HORA_POST, DIAS)
TURNO_ALMOCO = ("_almoco", 11, 12, DIAS_ALMOCO)


def turnos() -> list[tuple]:
    return [TURNO_ALMOCO, TURNO_NOITE] if config.TOP_POR_DIA >= 2 else [TURNO_NOITE]

# (palavra de busca, nome no título, teto de preço ou None)
CATEGORIAS = {
    "perifericos": [("mouse gamer", "mouses gamer", 150), ("teclado mecanico", "teclados mecânicos", 250),
                    ("headset gamer", "headsets gamer", 200), ("webcam full hd", "webcams", 200),
                    ("mousepad gamer", "mousepads gamer", 80), ("controle bluetooth", "controles sem fio", 250)],
    "pc": [("ssd nvme", "SSDs NVMe", 400), ("memoria ram ddr4", "memórias RAM DDR4", 300),
           ("water cooler 240mm", "water coolers", 500), ("fonte 650w 80 plus", "fontes 650W", 500),
           ("gabinete gamer", "gabinetes gamer", 400), ("cooler para processador", "coolers para processador", 200)],
    "audio": [("fone bluetooth", "fones bluetooth", 100), ("smartwatch", "smartwatches", 250),
              ("caixa de som bluetooth", "caixas de som bluetooth", 200), ("carregador turbo", "carregadores turbo", 80),
              ("power bank", "power banks", 150), ("fone gamer bluetooth", "fones gamer sem fio", 200)],
    # Fora da informática (pedido em 17/12/2026): casa, cuidados pessoais e utilidades
    "casa": [("air fryer", "air fryers", 450), ("aspirador robo", "aspiradores robô", 1200),
             ("cafeteira eletrica", "cafeteiras elétricas", 300), ("liquidificador", "liquidificadores", 300),
             ("mop giratorio", "mops giratórios", 150), ("ventilador", "ventiladores", 300)],
    "cuidados": [("secador de cabelo", "secadores de cabelo", 300), ("prancha alisadora", "pranchas alisadoras", 250),
                 ("barbeador eletrico", "barbeadores elétricos", 250), ("escova dental eletrica", "escovas dentais elétricas", 250),
                 ("balanca digital corporal", "balanças digitais", 120), ("massageador eletrico", "massageadores", 250)],
    "utilidades": [("garrafa termica", "garrafas térmicas", 150), ("mochila notebook", "mochilas para notebook", 250),
                   ("lampada inteligente", "lâmpadas inteligentes", 100), ("camera de seguranca wifi", "câmeras Wi-Fi", 250),
                   ("luminaria de mesa", "luminárias de mesa", 150), ("organizador de gaveta", "organizadores", 100)],
}
GRUPOS_TECNOLOGIA = {"perifericos", "pc", "audio"}


CHAVE_TEMAS = "ranking_temas"      # lista de temas pesquisados (tendências), usada antes do rodízio fixo
MAX_TEMAS = 40
_fora_da_tecnologia: set[str] = set()     # temas pesquisados que não são de informática


def _e_tecnologia(palavra: str) -> bool:
    """Busca de informática? (só nelas vale o filtro que tira cozinha/ferramentas)"""
    if palavra in _fora_da_tecnologia:
        return False
    for grupo, opcoes in CATEGORIAS.items():
        if any(o[0] == palavra for o in opcoes):
            return grupo in GRUPOS_TECNOLOGIA
    return True


# ---------------------------------------------------------------------------
# Estado (Supabase)
# ---------------------------------------------------------------------------
def _ler(chave: str, padrao):
    try:
        return json.loads((supabase.ler_config(chave) or {}).get("valor") or json.dumps(padrao))
    except ValueError:
        return padrao


def _hoje() -> str:
    return datetime.now(FUSO).strftime("%Y-%m-%d")


def estado_hoje(turno: tuple = TURNO_NOITE) -> dict:
    estado = _ler(CHAVE_ESTADO + turno[0], {})
    return estado if estado.get("data") == _hoje() else {}


def reservas_hoje() -> int:
    """Quantos Top 5 de hoje ainda não saíram: os posts comuns deixam essas vagas livres no Reels e no TikTok."""
    if not (config.VIDEO_TOP and supabase.ativo()):
        return 0
    agora = datetime.now(FUSO)
    return sum(1 for turno in turnos()
               if agora.weekday() in turno[3]
               and estado_hoje(turno).get("fase") not in ("postado", "cancelado", "sem_produtos"))


def reservado_hoje() -> bool:
    return reservas_hoje() > 0


def _proximo_dia_util(agora: datetime, turno: tuple = TURNO_NOITE) -> datetime:
    for i in range(0, 8):
        dia = agora + timedelta(days=i)
        alvo = dia.replace(hour=turno[1], minute=0, second=0, microsecond=0)
        if dia.weekday() in turno[3] and alvo > agora:
            return alvo
    return agora + timedelta(days=1)


# ---------------------------------------------------------------------------
# Escolha da categoria e dos produtos
# ---------------------------------------------------------------------------
def escolher_categoria(grupo: str) -> tuple[str, str, int | None]:
    historico = _ler(CHAVE_HISTORICO, [])
    recentes = {h.get("palavra") for h in historico[-(SEMANAS_SEM_REPETIR * len(DIAS) * len(turnos())):]}
    opcoes = CATEGORIAS[grupo]
    for palavra, titulo, teto in opcoes:
        if palavra not in recentes:
            return palavra, titulo, teto
    usadas = [h.get("palavra") for h in historico]
    return min(opcoes, key=lambda o: max((i for i, u in enumerate(usadas) if u == o[0]), default=-1))


def _tema_valido(t) -> dict | None:
    """Confere um tema vindo de fora (pesquisa ou /tema). Devolve o tema limpo ou None."""
    if not isinstance(t, dict):
        return None
    palavra = re.sub(r"\s+", " ", str(t.get("palavra") or "")).strip().lower()
    titulo = re.sub(r"\s+", " ", str(t.get("titulo") or "")).strip() or palavra
    if not (3 <= len(palavra) <= 40 and len(titulo) <= 45) or re.search(r"[<>{}\\]|https?:", palavra + titulo):
        return None
    try:
        teto = float(t["teto"]) if t.get("teto") not in (None, "", 0) else None
    except (TypeError, ValueError):
        return None
    if teto is not None and not 10 <= teto <= 5000:
        return None
    limpo = {"palavra": palavra, "titulo": titulo, "teto": teto, "tecnologia": bool(t.get("tecnologia", True)),
             "origem": str(t.get("origem") or "pesquisa")[:20]}
    escolhidos = _produtos_validos(t.get("produtos"))
    if escolhidos:
        limpo["produtos"] = escolhidos
    return limpo


MAX_ESCOLHIDOS = 8
RE_MOTIVO_PROIBIDO = re.compile(r"r\$|\d\s*%|https?:|[<>{}\\]|\bmelhor do mundo\b|\bgarantid|\bcura\b|\bmilagr", re.I)


def _produtos_validos(lista) -> list[dict]:
    """Produtos indicados pela pesquisa para um tema: o modelo (nome, que o robô procura no catálogo do Mercado
    Livre) ou o código de catálogo (MLB…), um motivo curto e a fonte. O motivo não pode trazer preço, desconto, link nem promessa (CDC art. 37): o robô não
    tem como conferir isso na hora do vídeo."""
    bons, vistos = [], set()
    for x in lista if isinstance(lista, list) else []:
        if not isinstance(x, dict):
            continue
        codigo = str(x.get("ml") or "").strip().upper()
        motivo = re.sub(r"\s+", " ", str(x.get("motivo") or "")).strip().rstrip(".")
        fonte = str(x.get("fonte") or "").strip()
        nome = re.sub(r"\s+", " ", str(x.get("nome") or "")).strip()
        if codigo and not re.fullmatch(r"MLB\d{5,12}", codigo):
            continue
        if not codigo and (not 4 <= len(nome) <= 60 or re.search(r"[<>{}\\]|https?:|r\$", nome, re.I)):
            continue
        if (codigo or nome.lower()) in vistos:
            continue
        if not 8 <= len(motivo) <= 70 or RE_MOTIVO_PROIBIDO.search(motivo):
            continue
        if not re.fullmatch(r"https://[^\s<>\"']{4,200}", fonte):
            continue
        vistos.add(codigo or nome.lower())
        bons.append({**({"ml": codigo} if codigo else {"nome": nome}), "motivo": motivo, "fonte": fonte})
    return bons[:MAX_ESCOLHIDOS]


def temas() -> list[dict]:
    return [v for v in (_tema_valido(t) for t in _ler(CHAVE_TEMAS, [])) if v]


def adicionar_temas(novos: list, origem: str = "pesquisa") -> int:
    """Põe temas no fim da lista (sem repetir palavra). Devolve quantos entraram."""
    lista = temas()
    ja = {t["palavra"] for t in lista}
    entrou = 0
    for n in novos:
        v = _tema_valido({**n, "origem": origem} if isinstance(n, dict) else n)
        if v and v["palavra"] not in ja:
            lista.append(v)
            ja.add(v["palavra"])
            entrou += 1
    supabase.gravar_config(CHAVE_TEMAS, json.dumps(lista[-MAX_TEMAS:], ensure_ascii=False))
    return entrou


def _tirar_tema(palavra: str) -> None:
    supabase.gravar_config(CHAVE_TEMAS, json.dumps([t for t in temas() if t["palavra"] != palavra],
                                                   ensure_ascii=False))


def _proximo_tema() -> dict | None:
    """Primeiro tema pesquisado que não virou Top 5 nas últimas semanas."""
    historico = _ler(CHAVE_HISTORICO, [])
    recentes = {h.get("palavra") for h in historico[-(SEMANAS_SEM_REPETIR * len(DIAS) * len(turnos())):]}
    for t in temas():
        if t["palavra"] not in recentes:
            return t
    return None


def _buscar_itens(categoria: tuple, modo: str) -> tuple[str, list[dict]]:
    itens = buscar_custo(categoria[0], categoria[2], []) if modo == "custo" else []
    if len(itens) < 3:
        modo, itens = "avaliados", buscar_produtos(categoria[0], categoria[2])
    return modo, itens


def _porque_sem_ml(usar_ml: bool, palavra: str) -> str:
    """Linha para a prévia quando o Top 5 saiu com a Shopee: diz por que o Mercado Livre não entrou."""
    if not config.TOP5_MERCADO_LIVRE:
        return ""
    if not usar_ml:
        motivo = ("a API do Mercado Livre não está autorizada" if not mercadolivre.ativo()
                  else "o ajudante do servidor estava desligado")
        return f"\n\n🛒 Sem Mercado Livre desta vez: {motivo}."
    if _ultimo_diag.get("palavra") == palavra:
        return "\n\n🛒 Sem Mercado Livre desta vez (menos de 3 produtos). " + _texto_diag(palavra, _ultimo_diag)
    return "\n\n🛒 Sem Mercado Livre desta vez: a busca deu erro."


def _buscar_ml_seguro(categoria: tuple) -> list[dict]:
    try:
        return buscar_ml_top(categoria[0], categoria[2])
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Top 5 Mercado Livre: {str(erro)[:150]}")
        return []


def _parecidos(a: str, b: str) -> bool:
    pa = set(re.findall(r"[a-z0-9]{3,}", a.lower()))
    pb = set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    return bool(pa and pb) and len(pa & pb) / min(len(pa), len(pb)) > 0.6


def buscar_produtos(palavra: str, teto: float | None, quantos: int = 5) -> list[dict]:
    """[{nome, preco, nota, vendas, link, imagem, loja}] — ordenados do melhor para o 5º."""
    candidatos: list[dict] = []
    if shopee.ativo():
        vistos = set()
        for ordem in (shopee.ORDEM_MAIS_VENDIDOS, shopee.ORDEM_MAIOR_COMISSAO):
            try:
                nos = shopee.buscar(palavra, ordem, 50)
            except Exception as erro:  # noqa: BLE001
                print(f"::warning::Top 5 Shopee: {str(erro)[:120]}")
                continue
            for n in nos:
                if n.get("itemId") in vistos:
                    continue
                vistos.add(n.get("itemId"))
                preco = sugestoes._num(n.get("priceMin"), None)
                nota = sugestoes._num(n.get("ratingStar"))
                vendas = int(sugestoes._num(n.get("sales")))
                nome = str(n.get("productName") or "")
                if not preco or (teto and preco > teto) or preco < _piso(teto) or nota < 4.5 or vendas < 50:
                    continue
                if (_e_tecnologia(palavra) and sugestoes.RE_NAO_PC.search(nome)) or not _e_do_tipo(nome, palavra):
                    continue
                candidatos.append({"nome": nome, "preco": preco, "nota": nota, "vendas": vendas,
                                   "link": n.get("productLink") or n.get("offerLink"), "imagem": n.get("imageUrl"),
                                   "loja": "Shopee", "_nota": nota * 20 + math.log10(vendas + 1) * 8})
    candidatos.sort(key=lambda c: -c["_nota"])
    candidatos = _conferir_com_ia(palavra, candidatos[:20]) + candidatos[20:]
    escolhidos: list[dict] = []
    for c in candidatos:
        if any(_parecidos(c["nome"], e["nome"]) for e in escolhidos):
            continue
        escolhidos.append(c)
        if len(escolhidos) >= quantos:
            break
    # Link de afiliada da Shopee só para os escolhidos (poupa chamadas)
    for c in escolhidos:
        try:
            c["link"] = shopee.link_afiliado(str(c["link"]), "dropcerto_top5")
        except Exception:  # noqa: BLE001
            pass
    if len(escolhidos) < quantos and mercadolivre.ativo() and config.ML_NOS_RANKINGS:
        try:
            for n in sugestoes.buscar_ml([palavra], quantas=quantos * 2):
                if (teto and n["preco"] > teto) or n["preco"] < _piso(teto) or not _e_do_tipo(n["nome"], palavra):
                    continue
                if any(_parecidos(n["nome"], e["nome"]) for e in escolhidos):
                    continue
                escolhidos.append({"nome": n["nome"], "preco": n["preco"], "nota": None, "vendas": None,
                                   "link": n["link"], "imagem": None, "id_ml": n["id"], "loja": "Mercado Livre",
                                   "_nota": 0})
                if len(escolhidos) >= quantos:
                    break
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Top 5 ML: {str(erro)[:120]}")
    return escolhidos[:quantos]


# ---------------------------------------------------------------------------
# Top 5 com MERCADO LIVRE: mais vendidos da categoria (API oficial) + link meli.la gerado pelo ajudante
# ---------------------------------------------------------------------------
ML_OLHAR = 25                # posições do ranking da categoria que o robô examina


def ml_no_top() -> bool:
    """Só vale com o ajudante ligado agora: sem ele não há meli.la, e link sem comissão não é publicado."""
    return bool(config.TOP5_MERCADO_LIVRE and mercadolivre.ativo() and ajudante.ativo() and ajudante.ligado())


def _ml_candidatos(palavra: str, teto: float | None, quantos: int = 5,
                   sem_preco: bool = False) -> tuple[list[dict], dict]:
    """(itens, diagnóstico). O diagnóstico conta o que a API devolveu e por que cada anúncio saiu, para o
    robô poder dizer por que um Top 5 não saiu com o Mercado Livre.

    sem_preco=True: a lista sai só com nome, foto e posição no ranking (o ML bloqueia o preço pela API para
    apps não certificados). Nenhum preço é mostrado e o teto não vale, porque não há como conferi-lo."""
    diag = {"categoria": "", "ranking": 0, "tipos": {}, "sem_dados": 0, "sem_preco": 0, "preco": 0, "tipo": 0,
            "repetido": 0, "exemplos": [], "erros": {}, "sem_ranking": []}

    def anotar(onde: str, erro: Exception) -> None:
        chave = f"{onde}: {type(erro).__name__} {str(erro)[:70]}"
        diag["erros"][chave] = diag["erros"].get(chave, 0) + 1

    # A loja sugere até 3 categorias para a busca; vale a primeira que tem ranking de mais vendidos
    dominios = mercadolivre._get("/sites/MLB/domain_discovery/search", q=palavra, limit=3) or []
    ranking_ml: list = []
    for dominio in dominios:
        if not dominio.get("category_id"):
            continue
        nome_cat = str(dominio.get("category_name") or dominio["category_id"])
        try:
            ranking_ml = mercadolivre._get(f"/highlights/MLB/category/{dominio['category_id']}").get("content") or []
        except LookupError:
            ranking_ml = []
        if ranking_ml:
            diag["categoria"] = nome_cat
            break
        diag["sem_ranking"].append(nome_cat)
    if not ranking_ml:
        return [], diag
    diag["ranking"] = len(ranking_ml)
    escolhidos: list[dict] = []
    for pos in ranking_ml[:ML_OLHAR]:
        pid, tipo = str(pos.get("id") or ""), str(pos.get("type") or "?")
        diag["tipos"][tipo] = diag["tipos"].get(tipo, 0) + 1
        if tipo not in ("PRODUCT", "ITEM") or not pid:
            continue
        imagem = None
        try:
            if tipo == "PRODUCT":
                prod = mercadolivre._get(f"/products/{pid}")
                nome = str(prod.get("name") or "")
                link = f"https://www.mercadolivre.com.br/p/{pid}"
                ganhador = prod.get("buy_box_winner") or {}
                if not ganhador.get("price") and not sem_preco:   # o ML quase não preenche mais o buy_box_winner
                    try:
                        ganhador = (mercadolivre._get(f"/products/{pid}/items").get("results") or [{}])[0]
                    except Exception as erro:  # noqa: BLE001
                        anotar("vendedores do produto", erro)
                        ganhador = {}
                preco = sugestoes._num(ganhador.get("price"), None)
                if not preco and ganhador.get("item_id"):
                    preco = sugestoes._num(mercadolivre._preco_venda(str(ganhador["item_id"]))[0], None)
            else:                                   # anúncio avulso (categoria sem catálogo)
                item = mercadolivre._get(f"/items/{pid}")
                nome, preco = str(item.get("title") or ""), sugestoes._num(item.get("price"), None)
                link = str(item.get("permalink") or "")
                fotos_item = item.get("pictures") or []
                imagem = (fotos_item[0].get("secure_url") or fotos_item[0].get("url")) if fotos_item \
                    else item.get("thumbnail")
                if item.get("condition") not in (None, "new") or item.get("status") not in (None, "active"):
                    nome = ""
        except Exception as erro:  # noqa: BLE001
            anotar("ficha do produto" if tipo == "PRODUCT" else "anúncio", erro)
            diag["sem_dados"] += 1
            continue
        if len(diag["exemplos"]) < 4 and nome:
            diag["exemplos"].append(f"{nome[:45]} ({formatar_preco(preco) if preco else 'sem preço na API'})")
        if not nome or not link:
            diag["sem_dados"] += 1
            continue
        if sem_preco:
            preco = None                     # lista sem preço: nenhum item mostra valor, para ficar tudo igual
        elif not preco:
            diag["sem_preco"] += 1
            continue
        elif (teto and preco > teto) or preco < _piso(teto):
            diag["preco"] += 1
            continue
        if ((_e_tecnologia(palavra) and sugestoes.RE_NAO_PC.search(nome)) or not _e_do_tipo(nome, palavra)
                or _varias_versoes(nome)):
            diag["tipo"] += 1
            continue
        if any(_parecidos(nome, e["nome"]) for e in escolhidos):
            diag["repetido"] += 1
            continue
        if preco:
            precos.registrar(f"ml:{pid}", preco)
        posicao = int(pos.get("position") or 0)
        escolhidos.append({"nome": nome, "preco": preco, "nota": None, "vendas": None, "imagem": imagem,
                           "id_ml": pid if tipo == "PRODUCT" else None, "chave_ml": pid,
                           "loja": "Mercado Livre", "posicao": posicao, "link": link,
                           "motivo": f"{posicao}º mais vendido da categoria" if posicao else ""})
        if len(escolhidos) >= quantos + 5:      # folga: a IA ainda pode tirar algum que não é o produto
            break
    diag["passaram"] = len(escolhidos)
    itens = _conferir_com_ia(palavra, escolhidos)[:quantos]
    diag["finais"] = len(itens)
    return itens, diag


def _texto_diag(palavra: str, diag: dict) -> str:
    tipos = ", ".join(f"{n} {t}" for t, n in diag.get("tipos", {}).items()) or "nada"
    return (f"Mercado Livre '{palavra}': categoria \"{diag.get('categoria') or 'não achada'}\", "
            f"{diag.get('ranking', 0)} no ranking (olhei: {tipos}); sem dados {diag.get('sem_dados', 0)}, "
            f"sem preço na API {diag.get('sem_preco', 0)}, "
            f"fora do preço {diag.get('preco', 0)}, outro tipo de produto {diag.get('tipo', 0)}, "
            f"repetidos {diag.get('repetido', 0)}; passaram {diag.get('passaram', 0)}, "
            f"ficaram {diag.get('finais', 0)}."
            + (f" Categorias sem ranking: {', '.join(diag['sem_ranking'])}." if diag.get("sem_ranking") else "")
            + ("".join(f"\n⚠️ {n}× {e}" for e, n in list(diag.get("erros", {}).items())[:4])))


def _ml_com_ou_sem_preco(palavra: str, teto: float | None, quantos: int = 5) -> tuple[list[dict], dict]:
    """Tenta a lista com preço; se a API não entregar preço de 3 produtos, monta a lista sem preço."""
    itens, diag = _ml_candidatos(palavra, teto, quantos)
    if len(itens) < 3 and config.TOP5_ML_SEM_PRECO and diag.get("sem_preco", 0) >= 3:
        itens, diag2 = _ml_candidatos(palavra, None, quantos, sem_preco=True)
        diag = {**diag2, "sem_preco": diag.get("sem_preco", 0), "erros": diag.get("erros", {}), "lista_sem_preco": True}
    return itens, diag


def _fichas(texto: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", _sem_acento(texto.lower())))


RE_KIT = re.compile(r"\bkit\b|\bcombo\b|\bconjunto\b|\+|\bteclado e mouse\b|\bmouse e teclado\b|\be mouse\b|"
                    r"\bcom mouse\b|\b\d+ ?(?:unidades|pe[cç]as|un)\b|\bpack\b", re.I)


# Variante de outro idioma/teclado (ex.: "K380s … idioma espanhol", "K250 rosa (esp)"): o motivo da pesquisa fala
# do produto vendido no Brasil ("padrão ABNT2"); com a variante estrangeira a frase ficaria errada (CDC art. 37).
RE_VARIANTE = re.compile(r"espanhol|español|\besp\b|\blatam\b|\bingl[eê]s\b|\blayout us\b|\bus int", re.I)


def _tipo(palavra: str) -> str:
    """Tipo do produto do tema: a primeira palavra ('teclado sem fio' → 'teclado'). Para um modelo já escolhido
    pelo nome, exigir o tema inteiro no anúncio barraria 'Teclado Bluetooth Logitech K380s' (não diz 'sem fio')."""
    return (palavra.split() or [""])[0]


def _mesmo_modelo(pedido: set[str], modelo: str, nome: str) -> bool:
    """O anúncio é o MESMO produto do modelo pedido? Tem todas as palavras do modelo e não é kit/combo com
    outro item (a não ser que o modelo pedido já seja um kit). Sem isso o vídeo mostraria o kit teclado + mouse
    no lugar do teclado, e a comparação de preço misturaria kit com produto avulso."""
    return (pedido <= _fichas(nome) and (bool(RE_KIT.search(modelo)) or not RE_KIT.search(nome))
            and (bool(RE_VARIANTE.search(modelo)) or not RE_VARIANTE.search(nome)))


def _achar_no_catalogo(modelo: str) -> str | None:
    """Código de catálogo (MLB…) do modelo indicado, pela busca oficial de produtos da API. Só aceita um
    resultado cujo nome traga TODAS as palavras do modelo (marca e código, ex.: 'logitech k380s'), para não
    trocar um produto por outro parecido."""
    achados = mercadolivre._get("/products/search", status="active", site_id="MLB", q=modelo, limit=10).get("results") or []
    pedido = _fichas(modelo)
    bons = [a for a in achados if a.get("id") and _mesmo_modelo(pedido, modelo, str(a.get("name") or ""))]
    # entre os que servem, o de nome mais enxuto (menos palavras além do modelo) é o produto "puro"
    return str(min(bons, key=lambda a: len(_fichas(str(a.get("name") or ""))))["id"]) if bons else None


def diagnostico_modelo(texto: str) -> str:
    """/top_modelo logitech k380s — mostra se o robô acha um modelo no catálogo do Mercado Livre. Não publica."""
    modelo = texto.strip()
    if len(modelo) < 4:
        return "Use assim: /top_modelo logitech k380s"
    try:
        achados = mercadolivre._get("/products/search", status="active", site_id="MLB", q=modelo, limit=10).get("results") or []
    except Exception as erro:  # noqa: BLE001
        return f"🔎 Modelo '{modelo}'\n\n❌ A busca de produtos da API respondeu com erro: {str(erro)[:300]}"
    escolhido = _achar_no_catalogo(modelo) if achados else None
    linhas = [f"🔎 Modelo '{modelo}': a API devolveu {len(achados)} produto(s) de catálogo.", ""]
    linhas += [f"{'✅' if a.get('id') == escolhido else '🚫 kit' if RE_KIT.search(str(a.get('name') or '')) and not RE_KIT.search(modelo) else '🚫 outro idioma' if RE_VARIANTE.search(str(a.get('name') or '')) and not RE_VARIANTE.search(modelo) else '•'} "
               f"{str(a.get('name') or '')[:70]} ({a.get('id')})" for a in achados]
    linhas += ["", "O robô usaria o marcado com ✅." if escolhido
               else "Nenhum resultado serve (falta palavra do modelo ou é kit com outro produto): o robô não usaria nenhum.", "Nada foi publicado."]
    return "\n".join(linhas)


def buscar_ml_escolhidos(tema: dict, quantos: int = 5) -> list[dict]:
    """Produtos que a pesquisa indicou para o tema, conferidos na API do Mercado Livre (existe, está ativo e é
    do tipo do tema). Saem sem preço, na ordem em que a pesquisa indicou. Menos de 3: devolve vazio."""
    itens = []
    for x in tema.get("produtos") or []:
        try:
            codigo = x.get("ml") or _achar_no_catalogo(x["nome"])
            if not codigo:
                print(f"Top 5 escolhidos: não achei '{x.get('nome')}' no catálogo do Mercado Livre")
                continue
            prod = mercadolivre._get(f"/products/{codigo}")
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Top 5 escolhidos {x.get('ml') or x.get('nome')}: {str(erro)[:100]}")
            continue
        x = {**x, "ml": codigo}
        nome = str(prod.get("name") or "")
        if not nome or prod.get("status", "active") != "active" or not _e_do_tipo(nome, _tipo(tema["palavra"])):
            print(f"Top 5 escolhidos: {x['ml']} ficou de fora ({nome[:50] or 'sem nome'})")
            continue
        if any(_parecidos(nome, e["nome"]) for e in itens):
            continue
        fotos = prod.get("pictures") or []
        itens.append({"nome": nome, "preco": None, "nota": None, "vendas": None,
                      "imagem": fotos[0].get("url") if fotos else None, "id_ml": x["ml"], "chave_ml": x["ml"],
                      "loja": "Mercado Livre", "posicao": 0, "link": f"https://www.mercadolivre.com.br/p/{x['ml']}",
                      "motivo": x["motivo"], "fonte": x["fonte"], **({"modelo": x["nome"]} if x.get("nome") else {})})
        if len(itens) >= quantos:
            break
    return itens if len(itens) >= 3 else []


# ---------------------------------------------------------------------------
# Outras lojas: o MESMO modelo na Shopee e nas lojas da Awin (KaBuM…), onde o preço chega por caminho oficial
# ---------------------------------------------------------------------------
def _modelo_comparavel(modelo: str) -> set[str] | None:
    """Palavras do modelo, se ele identifica UM produto: pelo menos duas palavras e uma com número (o código do
    modelo, ex.: 'logitech k380s'). 'teclado dobrável' não serve: bateria em vários produtos diferentes."""
    fichas = _fichas(modelo or "")
    return fichas if len(fichas) >= 2 and any(re.search(r"\d", f) for f in fichas) else None


def juntar_ofertas(itens: list[dict], palavra: str) -> list[dict]:
    """Põe em cada item 'ofertas': [{loja, preco, link}] do mesmo modelo em outras lojas, da mais barata para a
    mais cara. Só entra anúncio cujo nome tem todas as palavras do modelo e é do tipo do tema. Na Shopee, só
    vendedor com nota 4,5+ e 50+ vendas. Qualquer falha deixa o item sem ofertas (o vídeo sai igual)."""
    if not config.TOP5_OUTRAS_LOJAS:
        return itens
    comparaveis = [(it, _modelo_comparavel(it.get("modelo", ""))) for it in itens]
    if not any(f for _, f in comparaveis):
        return itens
    feed: list[dict] = []
    if awin.feed_ativo():
        try:                                   # uma leitura só do feed, pelo tipo do produto (ex.: "teclado")
            feed = awin.buscar_produtos((palavra.split() or [""])[0], limite=400)
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Top 5 outras lojas (Awin): {str(erro)[:120]}")
    for it, fichas in comparaveis:
        it.pop("ofertas", None)
        if not fichas:
            continue
        ofertas: list[dict] = []
        do_feed = [a for a in feed if _mesmo_modelo(fichas, it["modelo"], a["nome"]) and _e_do_tipo(a["nome"], _tipo(palavra))]
        if do_feed:
            a = min(do_feed, key=lambda a: a["preco"])
            try:
                link = a["link"] if awin.e_link_awin(a["link"]) else awin.converter(a["link"])[1]
            except Exception:  # noqa: BLE001
                link = ""
            if link:
                ofertas.append({"loja": str(a["loja"])[:20], "preco": float(a["preco"]), "link": link})
        if shopee.ativo():
            try:
                bons = []
                for n in shopee.buscar(it["modelo"], shopee.ORDEM_MAIS_VENDIDOS, 20):
                    nome, preco = str(n.get("productName") or ""), sugestoes._num(n.get("priceMin"), None)
                    if (preco and _mesmo_modelo(fichas, it["modelo"], nome) and _e_do_tipo(nome, _tipo(palavra))
                            and sugestoes._num(n.get("ratingStar")) >= 4.5 and int(sugestoes._num(n.get("sales"))) >= 50):
                        bons.append((int(sugestoes._num(n.get("sales"))), preco, n))
                # muito abaixo da outra loja costuma ser peça, outra versão ou anúncio enganoso: fica de fora
                piso = min((o["preco"] for o in ofertas), default=0) * 0.5
                bons = [b for b in bons if b[1] >= piso]
                if bons:
                    _, preco, n = max(bons, key=lambda b: b[0])        # o anúncio mais vendido, não o mais barato
                    link = shopee.link_afiliado(str(n.get("productLink") or n.get("offerLink")), "dropcerto_top5")
                    ofertas.append({"loja": "Shopee", "preco": float(preco), "link": link})
            except Exception as erro:  # noqa: BLE001
                print(f"::warning::Top 5 outras lojas (Shopee): {str(erro)[:120]}")
        try:
            da_amazon = _oferta_amazon(it, fichas, palavra, min((o["preco"] for o in ofertas), default=0) * 0.5)
            if da_amazon:
                ofertas.append(da_amazon)
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Top 5 outras lojas (Amazon): {str(erro)[:120]}")
        if ofertas:
            it["ofertas"] = sorted(ofertas, key=lambda o: o["preco"])
    return itens


def _pedir_amazon(itens: list[dict], marca: str) -> None:
    """Pede ao ajudante a busca de cada modelo na Amazon (o resultado é lido na hora do vídeo). Decisão de
    Pedro em 25/12/2026, ciente de que é leitura da página de busca no navegador dele."""
    if not (config.TOP5_OUTRAS_LOJAS and config.TOP5_AMAZON and config.AMAZON_TAG):
        return
    for n, it in enumerate(itens):
        if not _modelo_comparavel(it.get("modelo", "")):
            continue
        it["pedido_az"] = f"top5:{marca}:az:{n}"
        try:
            ajudante.pedir(it["pedido_az"], ajudante.BUSCAS["amazon"]["url"].format(termo=quote_plus(it["modelo"])),
                           {"top5": True, "termo": it["modelo"]}, loja=ajudante.BUSCAS["amazon"]["loja"])
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Top 5 Amazon (pedido): {str(erro)[:120]}")


def _oferta_amazon(it: dict, fichas: set[str], palavra: str, piso: float) -> dict | None:
    """Oferta da Amazon para o item, se a busca pedida ao ajudante já voltou: o anúncio mais barato que tem
    todas as palavras do modelo, é do tipo do tema e não está muito abaixo das outras lojas."""
    if not it.get("pedido_az") or not config.AMAZON_TAG:
        return None
    linhas = ajudante._ler({"chave": f"eq.{it['pedido_az']}", "select": "id,status,dados"})
    achados = []
    for l in linhas:
        if l.get("status") != "pronto":
            continue
        for a in (l.get("dados") or {}).get("resultado") or []:
            nome, preco, asin = str(a.get("nome") or ""), sugestoes._num(a.get("preco"), None), str(a.get("id") or "")
            if (preco and preco >= piso and re.fullmatch(r"[A-Z0-9]{10}", asin)
                    and _mesmo_modelo(fichas, it["modelo"], nome) and _e_do_tipo(nome, _tipo(palavra))):
                achados.append((preco, asin))
        try:
            ajudante._mudar(l["id"], {"status": "importado"})
        except Exception:  # noqa: BLE001
            pass
    if not achados:
        return None
    preco, asin = min(achados)
    return {"loja": "Amazon", "preco": float(preco), "link": f"https://www.amazon.com.br/dp/{asin}?tag={config.AMAZON_TAG}"}


def _completar_com_outras_lojas(itens: list[dict], com_link: list[dict], palavra: str) -> list[dict]:
    """Modo seleção: produto cujo meli.la não chegou entra com o SEU link da loja de menor preço visto (KaBuM
    pela Awin, Shopee, Amazon), na posição que a pesquisa deu. Produto sem link nenhum fica de fora. Assim um
    dia ruim do gerador de links do Mercado Livre não derruba o vídeo inteiro (26/12/2026: 1 de 5 chegou)."""
    prontos = {it.get("pedido"): it for it in com_link}
    faltam = [it for it in itens if it.get("pedido") not in prontos]
    if faltam:
        juntar_ofertas(faltam, palavra)
    lista = []
    for it in itens:
        if it.get("pedido") in prontos:
            lista.append(prontos[it["pedido"]])
        elif _menor(it):
            lista.append({**it, "link": _menor(it)["link"], "loja": _menor(it)["loja"], "sem_ml": True})
    return lista


def _menor(item: dict) -> dict | None:
    return (item.get("ofertas") or [None])[0]


def _lojas_vistas(itens: list[dict]) -> str:
    lojas = sorted({o["loja"] for it in itens for o in it.get("ofertas") or []})
    return " e ".join([", ".join(lojas[:-1]), lojas[-1]] if len(lojas) > 1 else lojas)


def _sem_preco(itens: list[dict]) -> bool:
    return any(not i.get("preco") for i in itens)


def buscar_ml_top(palavra: str, teto: float | None, quantos: int = 5) -> list[dict]:
    """Mais vendidos da categoria no Mercado Livre que são do tipo pedido, na ordem do ranking da loja."""
    itens, diag = _ml_com_ou_sem_preco(palavra, teto, quantos)
    print(_texto_diag(palavra, diag))
    _ultimo_diag.clear()
    _ultimo_diag.update(diag, palavra=palavra)
    return itens


_ultimo_diag: dict = {}


def diagnostico_ml(texto: str) -> str:
    """/top_ml mouse sem fio até 120 — mostra o que o Mercado Livre devolve para um tema, sem publicar nada."""
    m = re.search(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*(\d+)", texto, re.I)
    teto = float(m.group(1)) if m else None
    palavra = re.sub(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*\d+", "", texto, flags=re.I).strip().lower()
    if not palavra:
        return "Use assim: /top_ml mouse sem fio até 120"
    linhas = [f"🔎 Teste do Top 5 com Mercado Livre: {palavra}" + (f" até R$ {int(teto)}" if teto else ""), "",
              f"API do Mercado Livre: {'ligada' if mercadolivre.ativo() else 'DESLIGADA'}",
              f"Ajudante: {'ligado' if (ajudante.ativo() and ajudante.ligado()) else 'DESLIGADO (sem ele não há meli.la)'}",
              f"TOP5_MERCADO_LIVRE: {'sim' if config.TOP5_MERCADO_LIVRE else 'não'}", ""]
    try:
        itens, diag = _ml_com_ou_sem_preco(palavra, teto)
    except Exception as erro:  # noqa: BLE001
        return "\n".join(linhas + [f"❌ A API respondeu com erro: {str(erro)[:300]}"])
    linhas += [_texto_diag(palavra, diag), ""]
    if diag.get("exemplos"):
        linhas += ["Primeiros do ranking da loja:"] + [f"• {e}" for e in diag["exemplos"]] + [""]
    if diag.get("lista_sem_preco"):
        linhas += ["O Mercado Livre não liberou o preço: a lista abaixo sairia SEM preço (\"preço de hoje no link\")."
                   + (" O limite de preço do tema não vale." if teto else ""), ""]
    linhas += [f"{i}. {it['nome'][:60]}" + (f" — {formatar_preco(it['preco'])}" if it.get("preco") else "")
               + f" ({it['posicao']}º)" for i, it in enumerate(itens, 1)] or ["Nenhum produto serviu."]
    linhas += ["", "Precisa de 3 ou mais para o vídeo sair com o Mercado Livre. Nada foi publicado."]
    return "\n".join(linhas)


def _pedir_links_ml(itens: list[dict], marca: str) -> None:
    """Pede ao ajudante o meli.la de cada item (o pedido fica guardado no item, em 'pedido')."""
    for it in itens:
        it["pedido"] = f"top5:{marca}:{it.get('chave_ml') or it.get('id_ml')}"
        ajudante.pedir(it["pedido"], it["link"], {"top5": True, "nome": it["nome"][:80]})


def _receber_links_ml(itens: list[dict]) -> list[dict]:
    """Itens cujo meli.la já chegou, com o link trocado. Marca os pedidos como usados."""
    chaves = [it["pedido"] for it in itens if it.get("pedido")]
    if not chaves:
        return []
    linhas = ajudante._ler({"chave": "in.(" + ",".join(f'"{c}"' for c in chaves) + ")", "select": "id,chave,status,link"})
    prontos = {l["chave"]: l for l in linhas if l.get("status") == "pronto" and "meli.la" in str(l.get("link") or "")}
    com_link = []
    for it in itens:
        linha = prontos.get(it.get("pedido"))
        if linha:
            com_link.append({**it, "link": str(linha["link"])})
    for l in linhas:
        if l.get("status") in ("pronto", "pendente"):
            try:
                ajudante._mudar(l["id"], {"status": "importado"})
            except Exception:  # noqa: BLE001
                pass
    return com_link


# ---------------------------------------------------------------------------
# Modo CUSTO-BENEFÍCIO (grátis): ficha técnica + preço + nota, avaliado pelo Gemini
# ---------------------------------------------------------------------------
SINONIMOS = {
    "dongle": r"2[.,]4\s*g|dongle|receptor|wireless usb|usb wireless|lightspeed",
    "bluetooth": r"bluetooth|\bbt\s*5",
    "rgb": r"\brgb\b",
    "microfone": r"microfone|\bmic\b",
    "mecanico": r"mec[aâ]nico|switch",
    "sem fio": r"sem fio|wireless|bluetooth|2[.,]4\s*g",
    "anc": r"\banc\b|cancelamento (ativo )?de ru[ií]do",
}


def separar_pedido(texto: str) -> tuple[str, float | None, list[str]]:
    """'fone com dongle até 300' -> ('fone', 300, ['dongle'])"""
    m = re.search(r"(?:at[eé]|<=?)\s*r?\$?\s*(\d+)", texto, re.I)
    teto = float(m.group(1)) if m else None
    resto = re.sub(r"(?:at[eé]|<=?)\s*r?\$?\s*\d+", "", texto, flags=re.I).strip()
    requisitos = []
    if " com " in f" {resto} ":
        palavra, _, extras = f" {resto} ".partition(" com ")
        requisitos = [r.strip() for r in re.split(r"\s+e\s+|,", extras) if r.strip()]
        resto = palavra.strip()
    return resto, teto, requisitos


TIPOS = {
    "fone": r"fone|headset|headphone|auricular|earbud|tws",
    "fones": r"fone|headset|headphone|auricular|earbud|tws",
    "headset": r"headset|fone|headphone",
    "mouse": r"\bmouse\b(?!\s*pad)", "teclado": r"teclado|keyboard", "ssd": r"\bssd\b",
    "memoria": r"mem[oó]ria|ram\b", "monitor": r"monitor", "webcam": r"webcam|c[aâ]mera",
    "controle": r"controle|gamepad|joystick", "caixa": r"caixa de som|speaker",
    "dental": r"dental|dente", "wifi": r"wi-?fi|wireless|sem fio|inteligente", "termica": r"termica|termico",
    "notebook": r"notebook|laptop", "eletrica": r"eletric[ao]", "eletrico": r"eletric[ao]",
}


RE_ACESSORIO = re.compile(r"\badaptador|\bcabo\b|\bcapa\b|\bcase\b|suporte|almofada|espuma|dissipador|"
                          r"protetor|pel[ií]cula|\bkit \d+ adaptador|transmissor|reposi[cç][aã]o|"
                          r"case|gaveta|cooler para ssd|heatsink|receptor avulso|pulseira|bracelete|correia|"
                          r"carregador (?:magn[eé]tico )?para|capinha|\bkit \d+ pulseiras|\brefil|\breposicao|cabeca de reposi", re.I)
# "… para Apple Watch", "… para smartwatch": é peça/acessório PARA o produto, não o produto
RE_PARA_O_PRODUTO = re.compile(r"\bpara (?:o |a |os |as )?(?:seu |sua )?(?:apple watch|smartwatch|rel[oó]gio|"
                               r"celular|iphone|galaxy|fone|headset|controle|notebook|monitor|mouse|teclado|ps5|xbox)",
                               re.I)
RE_INFANTIL_BARATO = re.compile(r"infantil|crian[cç]a|kids\b|brinquedo", re.I)


def _piso(teto: float | None) -> float:
    """Preço mínimo do ranking: abaixo de 15% do teto quase sempre é acessório, brinquedo ou anúncio enganoso."""
    return (teto or 0) * 0.15


def _sem_acento(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def _e_do_tipo(nome: str, palavra: str) -> bool:
    """O anúncio é do produto pedido? (evita 'adaptador dongle' numa busca de fone)"""
    nome, palavra = _sem_acento((nome or "").lower()), _sem_acento(palavra or "")
    inicio = " ".join(nome.split()[:6])          # o "tipo" do anúncio vem nas primeiras palavras
    if RE_ACESSORIO.search(inicio) and not RE_ACESSORIO.search(palavra):
        return False
    primeira = (palavra.split() or [""])[0]
    if (RE_PARA_O_PRODUTO.search(nome) and not RE_ACESSORIO.search(palavra)
            and primeira not in nome.split()[:2]):            # "Mochila para notebook" é mochila; "Pulseira para smartwatch" não é smartwatch
        return False
    if RE_INFANTIL_BARATO.search(nome) and not RE_INFANTIL_BARATO.search(palavra):
        return False
    for tok in re.findall(r"[a-zà-ú0-9]{3,}", palavra.lower()):
        padrao = TIPOS.get(tok, re.escape(tok).replace("e", "[eé]") if tok.isalpha() else re.escape(tok))
        if not re.search(padrao, nome, re.I):
            return False
    return True


def _atende(texto: str, requisitos: list[str]) -> bool:
    texto = (texto or "").lower()
    for req in requisitos:
        padrao = SINONIMOS.get(req.lower().replace("ê", "e"), re.escape(req.lower()))
        if not re.search(padrao, texto, re.I):
            return False
    return True


def _ficha_ml(produto_id: str) -> str:
    try:
        p = mercadolivre._get(f"/products/{produto_id}")
    except Exception:  # noqa: BLE001
        return ""
    attrs = [f"{a.get('name')}: {a.get('value_name')}" for a in (p.get("attributes") or [])
             if a.get("value_name") and len(str(a.get("value_name"))) < 40][:18]
    return "; ".join(attrs)


RE_CAPACIDADE = re.compile(r"\b\d+\s?(?:gb|tb)\b", re.I)


def _varias_versoes(nome: str) -> bool:
    """Anúncio com várias capacidades ("120GB 240GB 1TB"): o preço mostrado é o da menor — engana."""
    if re.search(r"\b\d{2,4}\s*(?:gb|tb)?\s*/\s*\d{2,4}\s*(?:gb|tb)?\s*/", nome or "", re.I):
        return True                       # "128 / 256 / 512 / 1TB"
    return len({m.group(0).lower().replace(" ", "") for m in RE_CAPACIDADE.finditer(nome or "")}) >= 3


def buscar_custo(palavra: str, teto: float | None, requisitos: list[str], quantos: int = 5,
                 sub_id: str = "dropcerto_custo", minimo: int = 3) -> list[dict]:
    """Candidatos que cumprem o pedido; o Gemini escolhe os 5 de melhor custo-benefício."""
    busca = " ".join([palavra, *requisitos]).strip()
    candidatos: list[dict] = []
    if shopee.ativo():
        vistos = set()
        curto = " ".join(palavra.split()[:2])
        extras = []
        for req in requisitos:                       # ex.: dongle -> "fone 2.4g", "headset 2.4g"
            if req.lower() == "dongle":
                extras += [f"{palavra} 2.4g", f"{palavra} 2.4ghz receptor usb"]
                if re.search(r"fone|headset", palavra, re.I):
                    extras += ["headset gamer sem fio 2.4g", "headset wireless 2.4ghz", "fone gamer sem fio 2.4g"]
            elif req.lower() == "sem fio":
                extras.append(f"{palavra} wireless")
        for termo in dict.fromkeys([t for t in [busca, *extras, palavra, curto, f"{palavra} original"] if t]):
            for ordem in (shopee.ORDEM_MAIS_VENDIDOS, shopee.ORDEM_MAIOR_COMISSAO):
                try:
                    nos = shopee.buscar(termo, ordem, 50)
                except Exception:  # noqa: BLE001
                    continue
                for n in nos:
                    nome = str(n.get("productName") or "")
                    preco = sugestoes._num(n.get("priceMin"), None)
                    nota = sugestoes._num(n.get("ratingStar"))
                    vendas = int(sugestoes._num(n.get("sales")))
                    if n.get("itemId") in vistos or not preco or (teto and preco > teto) or preco < _piso(teto):
                        continue
                    vistos.add(n.get("itemId"))
                    if (nota < 4.3 or vendas < 15 or (_e_tecnologia(palavra) and sugestoes.RE_NAO_PC.search(nome))
                            or _varias_versoes(nome)
                            or not _atende(nome, requisitos) or not _e_do_tipo(nome, palavra)):
                        continue
                    candidatos.append({"nome": nome, "preco": preco, "nota": nota, "vendas": vendas, "ficha": nome,
                                       "link": n.get("productLink") or n.get("offerLink"),
                                       "imagem": n.get("imageUrl"), "loja": "Shopee"})
    if mercadolivre.ativo() and config.ML_NOS_RANKINGS:
        try:
            dominio = (mercadolivre._get("/sites/MLB/domain_discovery/search", q=busca, limit=1) or [{}])[0]
            ranking_ml = (mercadolivre._get(f"/highlights/MLB/category/{dominio['category_id']}").get("content")
                          if dominio.get("category_id") else []) or []
            for pos in ranking_ml[:20]:
                if pos.get("type") != "PRODUCT":
                    continue
                pid = pos["id"]
                try:
                    prod = mercadolivre._get(f"/products/{pid}")
                    vend = (mercadolivre._get(f"/products/{pid}/items").get("results") or [{}])[0]
                except Exception:  # noqa: BLE001
                    continue
                nome, preco = prod.get("name", ""), vend.get("price")
                if not preco or (teto and preco > teto) or not _e_do_tipo(nome, palavra):
                    continue
                ficha = "; ".join(f"{a.get('name')}: {a.get('value_name')}" for a in (prod.get("attributes") or [])
                                  if a.get("value_name") and len(str(a.get("value_name"))) < 40)[:600]
                if not _atende(nome + " " + ficha, requisitos):
                    continue
                candidatos.append({"nome": nome, "preco": preco, "nota": None, "vendas": None,
                                   "ficha": f"{pos.get('position')}º mais vendido da categoria; {ficha}",
                                   "link": mercadolivre.link_afiliado(pid), "imagem": None,
                                   "id_ml": pid, "loja": "Mercado Livre"})
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Custo ML: {str(erro)[:120]}")
    # tira repetidos e limita a 16 para a IA comparar
    unicos: list[dict] = []
    for c in sorted(candidatos, key=lambda c: -((c["nota"] or 4.5) * 20 + math.log10((c["vendas"] or 100) + 1) * 8
                                                + (12 if marcas.conhecida(c["nome"]) else 0))):
        if not any(_parecidos(c["nome"], u["nome"]) for u in unicos):
            unicos.append(c)
        if len(unicos) >= 16:
            break
    print(f"Custo-benefício '{busca}': {len(candidatos)} candidatos, {len(unicos)} únicos")
    if len(unicos) < minimo:
        return []
    escolhidos = _avaliar_custo(palavra, requisitos, teto, unicos, quantos)
    for c in escolhidos:
        if c["loja"] == "Shopee":
            try:
                c["link"] = shopee.link_afiliado(str(c["link"]), sub_id)
            except Exception:  # noqa: BLE001
                pass
    return escolhidos


def _conferir_com_ia(palavra: str, cands: list[dict]) -> list[dict]:
    """Gemini confere se cada anúncio É o produto do ranking (tira pulseira em 'smartwatch', peça, brinquedo, kit
    estranho). Mantém a ordem (nota e vendas reais). Se o Gemini falhar, fica a lista como veio."""
    if not cands:
        return cands
    lista = [{"i": i, "nome": c["nome"][:140], "preco": c["preco"]} for i, c in enumerate(cands)]
    prompt = (f"Ranking de '{palavra}'. Para cada anúncio abaixo, diga se ele É de fato um(a) {palavra} completo(a), "
              "do jeito que um comprador entende. NÃO é: acessório ou peça para o produto (pulseira, capa, película, "
              "suporte, carregador, refil), brinquedo ou versão infantil (se não foi pedido), kit de outra coisa, "
              "anúncio enganoso ou de outra categoria. Use só o nome e o preço.\n"
              'Responda só JSON com os números que SÃO o produto: {"sao": [0, 2, 3]}\n' + json.dumps(lista, ensure_ascii=False))
    try:
        dados, _ = gemini.chamar([{"text": prompt}], temperatura=0.0)
        resposta = json.loads(re.sub(r"^```(?:json)?|```$", "", gemini.texto(dados).strip(), flags=re.M))
        bons = {int(i) for i in (resposta.get("sao") if isinstance(resposta, dict) else resposta) or []}
        filtrados = [c for i, c in enumerate(cands) if i in bons]
        print(f"Top 5 '{palavra}': a IA tirou {len(cands) - len(filtrados)} de {len(cands)} anúncios")
        return filtrados if len(filtrados) >= 3 else cands     # resposta estranha: não esvazia o ranking
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Top 5 (conferência Gemini): {str(erro)[:150]}")
        return cands


def _avaliar_custo(palavra, requisitos, teto, cands: list[dict], quantos: int) -> list[dict]:
    """Gemini compara ficha × preço × nota. Sem Gemini: fórmula simples (nota e vendas por real)."""
    lista = [{"i": i, "nome": c["nome"][:140], "preco": c["preco"], "nota": c["nota"], "vendas": c["vendas"],
              "ficha": (c["ficha"] or "")[:500]} for i, c in enumerate(cands)]
    prompt = (
        f"Você é um analista de custo-benefício de produtos. Produto procurado: {palavra}"
        + (f" com {', '.join(requisitos)}" if requisitos else "") + (f", até R$ {int(teto)}" if teto else "")
        + ".\nCompare os candidatos abaixo usando SOMENTE os dados informados (nome, ficha, preço, nota e vendas). "
        "Custo-benefício = o que o produto entrega (recursos, bateria, conexões, capacidade, potência) pelo preço, "
        "com nota boa como garantia. Não invente especificações que não estão nos dados. "
        f"DESCARTE o que não for de fato um(a) {palavra} (acessórios, peças, adaptadores) e o que não cumprir o pedido.\n"
        f"Escolha até {quantos} em ordem (1 = melhor) e para cada um escreva um motivo de no máximo "
        "10 palavras citando RECURSOS concretos da ficha (ex.: 'dongle e Bluetooth, 26h de bateria'); "
        "não repita preço nem nota no motivo (já aparecem no vídeo).\n"
        'Responda só JSON: [{"i": 0, "motivo": "..."}]\n' + json.dumps(lista, ensure_ascii=False))
    try:
        dados, _ = gemini.chamar([{"text": prompt}], temperatura=0.2)
        resposta = json.loads(re.sub(r"^```(?:json)?|```$", "", gemini.texto(dados).strip(), flags=re.M))
        escolhidos = []
        for r in resposta:
            i = int(r.get("i", -1))
            if 0 <= i < len(cands) and cands[i] not in escolhidos:
                cands[i]["motivo"] = str(r.get("motivo") or "")[:80]
                escolhidos.append(cands[i])
        return escolhidos[:quantos]          # a IA descartou o resto (acessórios, fora do pedido)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Custo-benefício (Gemini): {str(erro)[:150]}")
    def nota(c):
        return ((c["nota"] or 4.5) * 20 + math.log10((c["vendas"] or 100) + 1) * 8) / max(c["preco"], 1) ** 0.35
    return sorted(cands, key=nota, reverse=True)[:quantos]


def _nomes_curtos(nomes: list[str]) -> list[str]:
    """Nomes de até 6 palavras para a tela e a narração (Gemini; se falhar, corta)."""
    reserva = [" ".join(re.sub(r"[|,(\[].*$", "", n).split()[:6]) or n[:40] for n in nomes]
    if not config.GEMINI_API_KEY:
        return reserva
    prompt = ("Resuma cada nome de produto em no máximo 6 palavras, mantendo marca e modelo, sem inventar nada. "
              "Responda só uma lista JSON de textos, na mesma ordem.\n" + json.dumps(nomes, ensure_ascii=False))
    try:
        dados, _ = gemini.chamar([{"text": prompt}], temperatura=0.2, json_saida=True)
        lista = json.loads(re.sub(r"^```(?:json)?|```$", "", gemini.texto(dados).strip(), flags=re.M))
        if isinstance(lista, list) and len(lista) == len(nomes):
            return [str(x)[:60] or r for x, r in zip(lista, reserva)]
    except Exception:  # noqa: BLE001
        pass
    return reserva


def _preco_falado(valor: float) -> str:
    reais, centavos = int(valor), round((valor - int(valor)) * 100)
    return f"{reais} reais" + (f" e {centavos}" if centavos else "")


# ---------------------------------------------------------------------------
# Vídeo e publicação
# ---------------------------------------------------------------------------
CRITERIOS = {"avaliados": "pela nota e pelas vendas de quem comprou",
             "custo": "pela ficha técnica, preço e avaliação dos compradores",
             "vendidos": "pela posição entre os mais vendidos da categoria no Mercado Livre",
             "selecao": "feito com a escolha do Drop Certo, a partir de análises e avaliações públicas, "
                        "sem ordem de melhor para pior"}


def _titulo(titulo: str, teto: float | None, modo: str = "avaliados") -> str:
    base = (f"custo-benefício: {titulo}" if modo == "custo"
            else f"{titulo} que a gente indica" if modo == "selecao"
            else f"mais vendidos em {titulo}" if modo == "vendidos" else f"{titulo} mais bem avaliados")
    return base + (f" até R$ {int(teto)}" if teto else "")


# Na capa o critério vai no selo ("TOP 5 MAIS VENDIDOS") e o título fica só com o tema
SELO_CAPA = {"custo": "custo-benefício", "selecao": "indicados", "vendidos": "mais vendidos", "avaliados": "bem avaliados"}


def _abertura(quantos: int, titulo: str, teto: float | None, modo: str) -> str:
    """Primeira frase falada: curta, para prender nos 2 primeiros segundos. O critério completo do ranking
    fica na legenda do post, fora da tela do vídeo (CDC art. 37: o consumidor vê como a lista foi feita)."""
    ate = f" até {int(teto)} reais" if teto else ""
    if modo == "custo":
        return f"{quantos} {titulo}{ate} com bom custo-benefício."
    if modo == "selecao":
        return f"{quantos} {titulo} que a gente indica, e o porquê de cada um."
    if modo == "vendidos":
        return f"{quantos} {titulo}{ate} entre os mais vendidos do Mercado Livre."
    return f"{quantos} {titulo}{ate} com nota alta de quem comprou."


def publicar(palavra: str, titulo: str, teto: float | None, itens: list[dict], enviar,
             reservado: bool, modo: str = "avaliados", origem: str = "pedido",
             hora_do_post: int | None = None) -> list[str]:
    """Monta o vídeo e publica. Devolve as linhas de status."""
    status: list[str] = []
    automacao = ""
    pasta = Path(tempfile.mkdtemp(prefix="top5_"))
    try:
        try:
            numero = int(str((supabase.ler_config("modelo_video") or {}).get("valor") or 0))
            modelo = video.usar_modelo(numero)
            supabase.gravar_config("modelo_video", str(numero + 1))
            status.append(f"• Modelo: {modelo['nome']} · voz {config.VOZ_KOKORO}")
        except Exception:  # noqa: BLE001
            pass
        curtos = _nomes_curtos([i["nome"] for i in itens])
        fotos: list[Path | None] = []
        for k, item in enumerate(itens):
            foto = None
            url = item.get("imagem")
            if not url and item.get("id_ml"):
                try:
                    imgs = (mercadolivre._get(f"/products/{item['id_ml']}").get("pictures") or [])
                    url = imgs[0].get("url") if imgs else None
                except Exception:  # noqa: BLE001
                    url = None
            if url:
                item["imagem"] = url            # o cartão do direct (QUERO) usa a mesma foto
                try:
                    r = requests.get(url, timeout=30)
                    r.raise_for_status()
                    foto = pasta / f"p{k}.jpg"
                    foto.write_bytes(r.content)
                except Exception:  # noqa: BLE001
                    foto = None
            fotos.append(foto)

        sem_preco = _sem_preco(itens)
        if sem_preco:
            teto = None                      # sem preço conferido, o vídeo não promete "até R$ X"
        titulo_video = _titulo(titulo, teto, modo)
        criterio = CRITERIOS.get(modo, CRITERIOS["avaliados"])
        if config.CAPA_PRODUTO:
            capa = arte.capa_ranking(titulo + (f" até R$ {int(teto)}" if teto else ""), fotos, pasta / "capa.jpg",
                                     SELO_CAPA.get(modo, SELO_CAPA["avaliados"]))
        else:
            capa = arte.cena_ranking_capa(titulo_video, pasta / "capa.jpg")
        cenas = [(capa, 1.3)]
        falas = [_abertura(len(itens), titulo, teto, modo)]
        for pos in range(len(itens), 0, -1):
            item, nome = itens[pos - 1], curtos[pos - 1]
            cenas.append((arte.cena_ranking_item(pos, nome, item["preco"], item.get("nota"), item.get("vendas"),
                                                 item["loja"], fotos[pos - 1], pasta / f"item{pos}.png",
                                                 motivo=" · ".join(x for x in (
                                                     item.get("motivo", ""),
                                                     f"{formatar_preco(_menor(item)['preco'])} na {_menor(item)['loja']} hoje"
                                                     if _menor(item) else "preço de hoje no link" if sem_preco else "") if x)),
                          1.15 if item.get("motivo") else 1.0))
            fala = f"Número {pos}: {nome}" + ("" if sem_preco else f", por {_preco_falado(item['preco'])}")
            if item.get("motivo"):
                fala += f". {item['motivo']}"
            if _menor(item):
                fala += f". Hoje por {_preco_falado(_menor(item)['preco'])} na {_menor(item)['loja'].rstrip('!')}"
            elif item.get("nota") and pos == 1:     # nota falada só no 1º (vídeo mais curto)
                fala += f", nota {str(round(item['nota'], 1)).replace('.', ',')}"
            falas.append(fala + ".")
        cenas.append((arte.cena_ranking_fim(pasta / "fim.png"), 0.8))
        falas.append(("Qual você levaria? O preço de hoje está nos links, no canal e na bio. "
                      if sem_preco else "Qual você levaria? Links no canal e na bio. ")
                     + "Segue o perfil pra ver o próximo Top 5!")
        caminho, com_voz = video.renderizar(cenas, " ".join(falas), pasta, "top5.mp4")
        status.append("• Vídeo: pronto" + (" com narração" if com_voz else " (sem narração)"))

        # Teste "Comente QUERO": só muda a última cena e a última frase, e só no Reels (o TikTok não manda direct)
        video_quero = None
        if instagram.ativo() and quero.e_a_vez(hora_do_post):
            try:
                cenas_quero = [*cenas[:-1], (arte.cena_ranking_fim(pasta / "fim_quero.png", quero=True), 1.0)]
                falas_quero = [*falas[:-1], "Qual você levaria? Comenta QUERO que eu te mando os links no direct!"]
                video_quero, _ = video.renderizar(cenas_quero, " ".join(falas_quero), pasta, "top5_quero.mp4")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Comente QUERO: vídeo falhou, sai o comum ({str(erro)[:100]})")

        linhas_lista = [f"{p}. {curtos[p - 1]}"
                        + ("" if sem_preco else f" — {formatar_preco(itens[p - 1]['preco'])}")
                        + (f" ({itens[p - 1]['motivo']})" if itens[p - 1].get("motivo") else "")
                        + (f" · {formatar_preco(_menor(itens[p - 1])['preco'])} na {_menor(itens[p - 1])['loja']}"
                           if _menor(itens[p - 1]) else "")
                        for p in range(1, len(itens) + 1)]
        vistas = _lojas_vistas(itens)
        nota_precos = (f"💰 Preços vistos hoje às {datetime.now(FUSO):%Hh%M} só em: {vistas}. É o menor que vimos nessas "
                       "lojas, e pode mudar."
                       + ("" if all(i.get("sem_ml") for i in itens) else " No Mercado Livre, o preço está no link.") if vistas
                       else "💰 Preço de hoje: veja no link de cada produto.")
        if "Amazon" in vistas:                 # frase exigida pelo Programa de Associados
            nota_precos += " " + amazon.AVISO
        hashtags = ("#top5 #achadinhos #tecnologia #custobeneficio #oferta" if _e_tecnologia(palavra)
                    else "#top5 #achadinhos #casa #custobeneficio #oferta")
        legenda_redes = "\n".join([f"🏆 Top {len(itens)} {titulo_video}", f"(ranking {criterio})", "",
                                   *linhas_lista, *(["", nota_precos] if sem_preco else []),
                                   "", f"🛒 Links no canal do Telegram e na bio · {config.ARROBA}", "👉 Siga o perfil para não perder o próximo Top 5!",
                                   "", config.AVISO_LEGAL, hashtags])

        chamada_links = f"🛒 Links no canal do Telegram e na bio · {config.ARROBA}"
        legenda_quero = legenda_redes.replace(
            chamada_links, "💬 Comente QUERO e receba os links no direct (olhe também em Solicitações)\n"
                           f"🛒 Ou pegue no canal do Telegram e na bio · {config.ARROBA}")

        # Canal do Telegram: capa + lista com os 5 links rastreados
        if config.CANAL_ID:
            try:
                partes = [f"🏆 <b>TOP {len(itens)} {escape(titulo_video.upper())}</b>",
                          f"<i>Ranking {escape(criterio)}</i>", ""]
                for p in range(1, len(itens) + 1):
                    it = itens[p - 1]
                    extra = f" · ★ {it['nota']:.1f}".replace(".", ",") if it.get("nota") else ""
                    if it.get("motivo"):
                        extra += f"\n   <i>{escape(it['motivo'])}</i>"
                    url = rastreio.link(str(it["link"]), None, curtos[p - 1])
                    valor = "" if sem_preco else f" — {formatar_preco(it['preco'])}"
                    rotulo = "Mercado Livre ➜" if it.get("ofertas") else "ver ➜"
                    partes.append(f"{p}. {escape(curtos[p - 1])}{valor}{extra}  "
                                  + ("" if it.get("sem_ml") else f"<a href=\"{escape(url)}\">{rotulo}</a>")
                                  + "".join(f" · <a href=\"{escape(rastreio.link(str(o['link']), None, curtos[p - 1]))}\">"
                                            f"{escape(o['loja'])} {formatar_preco(o['preco'])} ➜</a>"
                                            for o in it.get("ofertas") or []))
                partes += ["", escape(nota_precos) if sem_preco
                           else "Preços vistos agora — podem mudar.", escape(config.AVISO_LEGAL)]
                telegram.enviar_foto(config.CANAL_ID, capa, "\n".join(partes), html=True)
                status.append(f"• Canal {config.CANAL_ID}: publicado ✅")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Canal: erro — {str(erro)[:120]}")

        # Reels / Story / TikTok — vaga reservada nos dias de Top 5
        limite_ig = config.INSTAGRAM_MAX_DIA
        if instagram.ativo() and (reservado or not limite_ig
                                  or relatorio.postados_hoje("instagram") < limite_ig):
            try:
                saiu = ""
                if video_quero:
                    try:
                        saiu, automacao = quero.publicar_reels(video_quero, legenda_quero, capa, itens, curtos)
                        status.append("• Comente QUERO: ligado neste Reels")
                    except quero.NaoPublicou as erro:
                        video_quero = None
                        status.append(f"• Comente QUERO: não ligou, saiu o vídeo comum ({str(erro)[:140]})")
                saiu = saiu or instagram.publicar_reels(caminho, legenda_redes, capa=capa)
                status.append(f"• Instagram: Reels publicado ✅ {saiu}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Instagram: erro — {str(erro)[:160]}")
        elif instagram.ativo():
            status.append("• Reels: pulado — limite do dia já atingido")
        if instagram.story_ativo() and video.duracao(caminho) <= 59:
            try:
                status.append(f"• Story no Instagram: publicado ✅ {instagram.publicar_story(caminho)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• Story no Instagram: erro — {str(erro)[:160]}")
        limite_tt = config.TIKTOK_MAX_DIA
        if tiktok.ativo() and (reservado or not limite_tt or relatorio.postados_hoje("tiktok") < limite_tt):
            try:
                status.append(f"• TikTok: publicado ✅ {tiktok.publicar(caminho, legenda_redes)}")
            except Exception as erro:  # noqa: BLE001
                status.append(f"• TikTok: erro — {str(erro)[:160]}")
        elif tiktok.ativo():
            status.append("• TikTok: pulado — limite do dia já atingido")

        if config.ADMIN_CHAT_ID:
            try:
                telegram.enviar_video(config.ADMIN_CHAT_ID, video_quero or caminho, f"🏆 Top {len(itens)}: {titulo_video}")
            except Exception:  # noqa: BLE001
                pass
        relatorio.registrar_post(f"Top {len(itens)} {titulo_video}", None,
                                 config.CANAL_ID or config.SITE_URL, status)
        historico = (_ler(CHAVE_HISTORICO, []) + [{"palavra": palavra, "data": _hoje(), "modo": modo,
                                                   "origem": origem, "titulo": titulo_video[:60],
                                                   "ig": _id_zernio(status, "Instagram"),
                                                   "ig_status": next((l[:160] for l in status if l.startswith(
                                                       ("• Instagram", "• Reels"))), ""),
                                                   "tt": _id_zernio(status, "TikTok"),
                                                   **({"quero": automacao} if automacao else {})}])[-80:]
        supabase.gravar_config(CHAVE_HISTORICO, json.dumps(historico))
        try:
            from . import alertas
            alertas.depois_do_post(status)
        except Exception:  # noqa: BLE001
            pass
        enviar("\n".join([f"✅ Top {len(itens)} {titulo_video}", "", *status]))
        return status
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def _previa(categoria: tuple, itens: list[dict], modo: str = "avaliados", hora_post: int = HORA_POST) -> str:
    palavra, titulo, teto = categoria
    sem_preco = _sem_preco(itens)
    linhas = [f"🏆 Prévia do Top 5 de hoje (sai às {hora_post}h):", _titulo(titulo, None if sem_preco else teto, modo), ""]
    if sem_preco:
        linhas += ["(sem preço no vídeo: o Mercado Livre não libera o preço pela API)", ""]
    for p, it in enumerate(itens, 1):
        extra = f" · ★ {it['nota']:.1f}".replace(".", ",") if it.get("nota") else f" · {it['loja']}"
        valor = f" — {formatar_preco(it['preco'])}" if it.get("preco") else ""
        linhas.append(f"{p}. {it['nome'][:60]}{valor}{extra}")
        if it.get("motivo"):
            linhas.append(f"   ↳ {it['motivo']}" + (f" (fonte: {it['fonte']})" if it.get("fonte") else ""))
        if it.get("ofertas"):
            linhas.append("   💰 " + " · ".join(f"{o['loja']} {formatar_preco(o['preco'])}" for o in it["ofertas"])
                          + " (confiro de novo na hora do vídeo)")
    if modo == "selecao":
        linhas += ["", "Esses produtos e motivos vieram da pesquisa semanal. Confira antes: se algum motivo "
                       "estiver errado, cancele."]
    linhas += ["", "Não gostou? Mande /cancelar_top (o horário volta para os posts comuns)."]
    return "\n".join(linhas)


def se_for_hora(enviar) -> bool:
    """Chamado a cada rodada: em cada turno, prévia uma hora antes e publicação na hora do Top 5."""
    if not (config.VIDEO_TOP and supabase.ativo()):
        return False
    fez = False
    try:
        medir(enviar)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Top 5 medição: {str(erro)[:160]}")
    try:
        quero.fechar_se_acabou(enviar)
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Comente QUERO: {str(erro)[:160]}")
    for turno in turnos():
        try:
            fez = _turno_se_for_hora(turno, enviar) or fez
        except Exception as erro:  # noqa: BLE001 — um turno com erro não derruba o outro
            print(f"::warning::Top 5 das {turno[2]}h: {str(erro)[:160]}")
    return fez


def _turno_se_for_hora(turno: tuple, enviar) -> bool:
    sufixo, _hora_previa, hora_do_post, dias = turno
    chave_proximo, chave_estado = CHAVE_PROXIMO + sufixo, CHAVE_ESTADO + sufixo
    agora = datetime.now(FUSO)

    def marcar_proximo(depois: datetime) -> None:
        supabase.gravar_config(chave_proximo, str(int(_proximo_dia_util(depois, turno).timestamp())))

    valor = str((supabase.ler_config(chave_proximo) or {}).get("valor", ""))
    if not valor.isdigit():
        marcar_proximo(agora)
        return False
    if agora.timestamp() < int(valor):
        return False
    estado = estado_hoje(turno)
    # passou muito da hora (robô parado): não publica o do almoço à noite, colado no das 20h
    if agora.weekday() not in dias or agora.hour >= min(hora_do_post + 3, 23):
        marcar_proximo(agora)
        return False
    if not estado:
        grupo = dias[agora.weekday()]
        modo_da_vez = "custo" if len(_ler(CHAVE_HISTORICO, [])) % 2 == 0 else "avaliados"   # alterna os formatos
        itens, itens_ml, origem, tecnologia, modo_ml = [], [], "rodizio", True, "vendidos"
        usar_ml = ml_no_top()
        tema = _proximo_tema()
        if tema:                         # tema pesquisado (tendência) primeiro; sai da lista mesmo se não der certo
            _tirar_tema(tema["palavra"])
            if not tema["tecnologia"]:
                _fora_da_tecnologia.add(tema["palavra"])
            categoria = (tema["palavra"], tema["titulo"], tema["teto"])
            if usar_ml and tema.get("produtos"):          # produtos indicados pela pesquisa vêm na frente
                try:
                    itens_ml = buscar_ml_escolhidos(tema)
                except Exception as erro:  # noqa: BLE001
                    print(f"::warning::Top 5 escolhidos: {str(erro)[:150]}")
                modo_ml = "selecao" if itens_ml else "vendidos"
                if itens_ml:
                    juntar_ofertas(itens_ml, categoria[0])
            if not itens_ml:
                itens_ml = _buscar_ml_seguro(categoria) if usar_ml else []
            modo, itens = _buscar_itens(categoria, modo_da_vez)
            origem, tecnologia = tema["origem"], tema["tecnologia"]
        if len(itens) < 3 and len(itens_ml) < 3:      # sem tema, ou o tema não achou produtos: rodízio fixo
            categoria = escolher_categoria(grupo)
            itens_ml = _buscar_ml_seguro(categoria) if usar_ml else []
            modo, itens = _buscar_itens(categoria, modo_da_vez)
            origem, tecnologia, modo_ml = "rodizio", True, "vendidos"
        if len(itens_ml) >= 3:           # Mercado Livre na frente; a lista da Shopee fica de reserva
            _pedir_links_ml(itens_ml, f"{_hoje()}:{hora_do_post}")
            if modo_ml == "selecao":
                _pedir_amazon(itens_ml, f"{_hoje()}:{hora_do_post}")
            supabase.gravar_config(chave_estado, json.dumps({
                "data": _hoje(), "fase": "previa", "categoria": categoria, "itens": itens if len(itens) >= 3 else [],
                "modo": modo, "ml": itens_ml, "modo_ml": modo_ml, "origem": origem, "tecnologia": tecnologia},
                ensure_ascii=False))
            hora_post = agora.replace(hour=hora_do_post, minute=0, second=0, microsecond=0)
            supabase.gravar_config(chave_proximo, str(int(max(hora_post, agora + timedelta(minutes=30)).timestamp())))
            enviar(_previa(categoria, itens_ml, modo_ml, hora_do_post)
                   + ("\n(tema da lista de pesquisa)" if origem != "rodizio" else "")
                   + "\n\n🧩 Pedi os links meli.la ao ajudante. Se não chegarem até a hora do vídeo, "
                   + ("sai a lista da Shopee no lugar." if len(itens) >= 3 else "o vídeo não sai."))
            return True
        if len(itens) < 3:
            supabase.gravar_config(chave_estado, json.dumps({"data": _hoje(), "fase": "sem_produtos"}))
            marcar_proximo(agora + timedelta(hours=5))
            enviar(f"🏆 Top 5 das {hora_do_post}h: não achei produtos suficientes em \"{categoria[1]}\". "
                   "Fica para a próxima.")
            return False
        supabase.gravar_config(chave_estado, json.dumps({"data": _hoje(), "fase": "previa", "categoria": categoria,
                                                         "itens": itens, "modo": modo, "origem": origem,
                                                         "tecnologia": tecnologia}, ensure_ascii=False))
        hora_post = agora.replace(hour=hora_do_post, minute=0, second=0, microsecond=0)
        supabase.gravar_config(chave_proximo, str(int(max(hora_post, agora + timedelta(minutes=30)).timestamp())))
        enviar(_previa(categoria, itens, modo, hora_do_post)
               + ("\n(tema da lista de pesquisa)" if origem != "rodizio" else "")
               + _porque_sem_ml(usar_ml, categoria[0]))
        return True
    if estado.get("fase") == "previa":
        supabase.gravar_config(chave_estado, json.dumps({**estado, "fase": "postado"}, ensure_ascii=False))
        marcar_proximo(agora + timedelta(hours=5))
        palavra, titulo, teto = estado["categoria"]
        if estado.get("tecnologia") is False:
            _fora_da_tecnologia.add(palavra)
        if estado.get("ml"):
            com_link = _receber_links_ml(estado["ml"])
            if estado.get("modo_ml") == "selecao" and len(com_link) < len(estado["ml"]):
                chegaram = len(com_link)
                try:
                    com_link = _completar_com_outras_lojas(estado["ml"], com_link, palavra)
                except Exception as erro:  # noqa: BLE001
                    print(f"::warning::Top 5 seleção, outras lojas: {str(erro)[:150]}")
                if len(com_link) > chegaram:
                    enviar(f"🏆 Top 5 das {hora_do_post}h: o ajudante devolveu só {chegaram} link(s) meli.la; "
                           f"{len(com_link) - chegaram} produto(s) entram com o seu link de outra loja.")
            if len(com_link) >= 3:
                if estado.get("modo_ml") == "selecao":
                    juntar_ofertas(com_link, palavra)          # preço das outras lojas visto na hora do vídeo
                publicar(palavra, titulo, teto, com_link, enviar, reservado=True,
                         modo=estado.get("modo_ml", "vendidos"),
                         origem=estado.get("origem", "rodizio"), hora_do_post=hora_do_post)
                return True
            if len(estado.get("itens") or []) < 3:
                enviar(f"🏆 Top 5 das {hora_do_post}h: o ajudante devolveu só {len(com_link)} link(s) meli.la e não "
                       "havia lista de reserva da Shopee. O vídeo não saiu. Veja se o Chrome do servidor está aberto "
                       "e logado no Mercado Livre.")
                return False
            enviar(f"🏆 Top 5 das {hora_do_post}h: o ajudante devolveu só {len(com_link)} link(s) meli.la. "
                   "Vou publicar a lista de reserva da Shopee.")
        publicar(palavra, titulo, teto, estado["itens"], enviar, reservado=True,
                 modo=estado.get("modo", "avaliados"), origem=estado.get("origem", "rodizio"),
                 hora_do_post=hora_do_post)
        return True
    marcar_proximo(agora + timedelta(hours=5))
    return False


# ---------------------------------------------------------------------------
# Medição: visualizações de cada Top 5 (Zernio), para saber quais temas rendem
# ---------------------------------------------------------------------------
CHAVE_MEDIDO = "ranking_medido"
MEDIR_DEPOIS_DIAS, MEDIR_ATE_DIAS = 2, 10


def _id_zernio(status: list[str], rede: str) -> str:
    """Id do post no Zernio, tirado da linha de status ('• Instagram: Reels publicado ✅ via Zernio published 66ab…')."""
    for linha in status:
        if linha.startswith(f"• {rede}") and "✅" in linha:
            ultimo = linha.split()[-1]          # o id é a última palavra da linha
            return ultimo if re.fullmatch(r"[0-9A-Za-z_-]{12,40}", ultimo) else ""
    return ""


def _metricas(post_id: str) -> dict | None:
    """{views, curtidas, envios} do post; None = ainda não disponível. Levanta PermissionError se o plano não dá acesso."""
    from . import zernio
    r = requests.get(f"{zernio.API}/analytics", headers=zernio.cabecalhos(), params={"postId": post_id}, timeout=30)
    if r.status_code == 402:
        raise PermissionError(zernio.erro(r))
    if r.status_code != 200:
        return None
    a = (r.json() or {}).get("analytics") or {}
    if a.get("views") is None and a.get("impressions") is None:
        return None
    return {"views": int(a.get("views") or a.get("impressions") or 0), "curtidas": int(a.get("likes") or 0),
            "envios": int(a.get("shares") or 0), "comentarios": int(a.get("comments") or 0)}


def medir(enviar=None) -> int:
    """Uma vez por dia: lê as visualizações dos Top 5 de 2 a 10 dias atrás. Devolve quantos foram medidos."""
    from . import zernio
    if not (supabase.ativo() and zernio.ativo()):
        return 0
    marca = str((supabase.ler_config(CHAVE_MEDIDO) or {}).get("valor", ""))
    if marca in (_hoje(), "sem_acesso"):
        return 0
    supabase.gravar_config(CHAVE_MEDIDO, _hoje())
    hoje = datetime.now(FUSO).date()
    historico, medidos = _ler(CHAVE_HISTORICO, []), 0
    for h in historico:
        try:
            idade = (hoje - datetime.strptime(str(h.get("data")), "%Y-%m-%d").date()).days
        except ValueError:
            continue
        if not MEDIR_DEPOIS_DIAS <= idade <= MEDIR_ATE_DIAS:
            continue
        for rede in ("ig", "tt"):
            if not h.get(rede):
                continue
            try:
                m = _metricas(h[rede])
            except PermissionError as erro:
                supabase.gravar_config(CHAVE_MEDIDO, "sem_acesso")
                if enviar:
                    enviar("📊 Top 5: o Zernio não liberou as visualizações neste plano "
                           f"({str(erro)[:80]}). A medição fica desligada; o resto segue normal.")
                return medidos
            except Exception as erro:  # noqa: BLE001
                print(f"::warning::Top 5 medição: {str(erro)[:120]}")
                continue
            if m:
                h[f"{rede}_views"], h[f"{rede}_curtidas"], h[f"{rede}_envios"] = m["views"], m["curtidas"], m["envios"]
                h[f"{rede}_comentarios"] = m["comentarios"]
                medidos += 1
    if medidos:
        atual = _ler(CHAVE_HISTORICO, [])         # outro Top 5 pode ter entrado enquanto media
        por_chave = {(h.get("palavra"), h.get("data")): h for h in historico}
        supabase.gravar_config(CHAVE_HISTORICO, json.dumps(
            [{**h, **{k: v for k, v in por_chave.get((h.get("palavra"), h.get("data")), {}).items()
                      if k.endswith(("_views", "_curtidas", "_envios", "_comentarios"))}} for h in atual], ensure_ascii=False))
    return medidos


def resumo_temas() -> str:
    """/temas — fila de temas pesquisados e o resultado dos últimos Top 5."""
    linhas = ["🗂️ Temas na fila do Top 5 (usados antes do rodízio fixo):"]
    fila_temas = temas()
    linhas += [f"{i}. {t['titulo']}" + (f" até R$ {int(t['teto'])}" if t["teto"] else "") + f" · {t['origem']}"
               + (f" · {len(t['produtos'])} produtos indicados" if t.get("produtos") else "")
               for i, t in enumerate(fila_temas, 1)] or ["(vazia: o robô usa o rodízio fixo)"]
    linhas += ["", "📊 Últimos Top 5 (visualizações no Instagram · TikTok):"]
    ultimos = _ler(CHAVE_HISTORICO, [])[-14:]
    for h in reversed(ultimos):
        ig = h.get("ig_views", "–")
        tt = h.get("tt_views", "–")
        linhas.append(f"{str(h.get('data', ''))[5:]} · {h.get('titulo') or h.get('palavra')} · {ig} · {tt}")
    linhas += ["", "Pôr um tema: /tema mouse sem fio até 120", "Os números aparecem 2 dias depois do post."]
    return "\n".join(linhas)


def tema_do_comando(texto: str) -> str:
    """/tema mouse sem fio até 120"""
    m = re.search(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*(\d+)", texto, re.I)
    palavra = re.sub(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*\d+", "", texto, flags=re.I).strip()
    if not palavra:
        return "Use assim: /tema mouse sem fio até 120"
    tema = {"palavra": palavra, "titulo": palavra, "teto": float(m.group(1)) if m else None,
            "tecnologia": bool(sugestoes.RE_TECNOLOGIA.search(palavra) or sugestoes.RE_HARDWARE.search(palavra))}
    if not _tema_valido(tema):
        return "Não entendi o tema. Use até 40 letras e um preço entre 10 e 5000."
    if not adicionar_temas([tema], origem="pedido"):
        return f"\"{palavra}\" já está na fila."
    return f"✅ \"{palavra}\" entrou na fila de temas do Top 5. Veja a fila com /temas."


def cancelar() -> str:
    """Cancela o próximo Top 5 de hoje que ainda está esperando (primeiro o do almoço, depois o da noite)."""
    ja_cancelado = False
    for turno in turnos():
        estado = estado_hoje(turno)
        if estado.get("fase") == "previa":
            supabase.gravar_config(CHAVE_ESTADO + turno[0],
                                   json.dumps({**estado, "fase": "cancelado"}, ensure_ascii=False))
            return f"🛑 Top 5 das {turno[2]}h cancelado. O horário volta para os posts comuns."
        ja_cancelado = ja_cancelado or estado.get("fase") == "cancelado"
    return "O Top 5 de hoje já estava cancelado." if ja_cancelado else "Não tem Top 5 esperando hoje."


def sob_demanda(texto: str, enviar) -> None:
    """/video_top fone bluetooth até 100"""
    m = re.search(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*(\d+)", texto, re.I)
    teto = float(m.group(1)) if m else None
    palavra = re.sub(r"(?:at[eé]|ate|<=?)\s*r?\$?\s*\d+", "", texto, flags=re.I).strip()
    if not palavra:
        enviar("Use assim: /video_top fone bluetooth até 100\n(ou /video_top ssd nvme)")
        return
    enviar(f"🏆 Montando o Top 5 de \"{palavra}\"" + (f" até R$ {int(teto)}" if teto else "") + "… (uns 3 min)")
    itens = buscar_produtos(palavra, teto)
    if len(itens) < 3:
        enviar("Não achei produtos suficientes com nota boa nessa busca. Tente outra palavra ou um preço maior.")
        return
    publicar(palavra, palavra, teto, itens, enviar, reservado=False)


def custo_sob_demanda(texto: str, enviar) -> None:
    """/custo fone com dongle até 300"""
    palavra, teto, requisitos = separar_pedido(texto)
    if not palavra:
        enviar("Use assim: /custo fone com dongle até 300\n(ou /custo ssd nvme 1tb até 400)")
        return
    desc = palavra + (f" com {', '.join(requisitos)}" if requisitos else "") + (f" até R$ {int(teto)}" if teto else "")
    enviar(f"💡 Montando o Top 5 custo-benefício: {desc}… (uns 3 min)")
    itens = buscar_custo(palavra, teto, requisitos)
    if len(itens) < 3:
        if itens:     # poucos para um vídeo Top 5, mas vale mostrar para você
            linhas = [f"Só achei {len(itens)} que cumprem o pedido com nota boa (pouco para um vídeo):", ""]
            for i, it in enumerate(itens, 1):
                linhas += [f"{i}. {it['nome'][:70]} — {formatar_preco(it['preco'])} ({it['loja']})",
                           f"   ↳ {it.get('motivo', '')}", f"   🔗 {it['link']}", ""]
            linhas.append("Para postar um, mande o link para mim. Para um vídeo, tente um preço maior.")
            enviar("\n".join(linhas))
        else:
            enviar("Não achei produtos que cumpram o pedido com nota boa. "
                   "Tente sem o requisito ou com um preço maior.")
        return
    titulo = palavra + (f" com {', '.join(requisitos)}" if requisitos else "")
    publicar(palavra, titulo, teto, itens, enviar, reservado=False, modo="custo")
