"""Fila automática: quando a fila de posts acaba, o robô coloca ofertas novas sozinho.

• Shopee: produtos que vendem bem, nota alta e boa comissão, já com o SEU link
  de afiliada (gerado pela API oficial).
• Mercado Livre: mais vendidos com desconto real (API oficial), com o SEU código
  de afiliada (matt_word/matt_tool dos seus links meli.la).
• Só marcas conhecidas (AMD, Kingston, Logitech, Rise Mode…); prioridade para peças de PC
  e para o que está no menor preço em 30 dias; nunca repete produto já sugerido.

Só reabastece dentro da janela de posts (10h–23h) e no máximo a cada 2 horas.
Você recebe no Telegram a lista do que entrou — /limpar cancela tudo.
Desligar: variável FILA_AUTOMATICA = false no GitHub.
"""
from __future__ import annotations

import json
import random
import time
from itertools import zip_longest
from datetime import datetime, timedelta

from . import ajudante, awin, config, fila, marcas, mercadolivre, nota, precos, shopee, sugestoes, supabase
from .produto import Produto, formatar_preco

CHAVE = "reabastecer_proximo"
CHAVE_LOJAS = "reabastecer_lojas_proximo"     # próximo reforço das outras lojas (KaBuM, Amazon, Terabyte, ML)
INTERVALO_MIN_H = 2


def _nota_previa(nome: str, preco: float | None, desconto: float, chave: str, extras: dict) -> int:
    """Nota da oferta já na hora de pôr na fila (no pico o robô posta a de maior nota primeiro)."""
    antigo = round(preco / (1 - desconto / 100), 2) if preco and 0 < desconto < 95 else None
    p = Produto(link="", nome=nome, preco=preco, preco_antigo=antigo)
    info = precos.analise(chave, preco) if chave else {}
    falso = bool(nota.desconto_falso(p, info))
    return nota.calcular(p, info, extras, falso=falso)[0]


def agendar(daqui_min: int = 20) -> None:
    """Marca a próxima tentativa (chamado quando a fila esvazia)."""
    if not (config.FILA_AUTOMATICA and supabase.ativo()):
        return
    alvo = datetime.now(fila.FUSO) + timedelta(minutes=daqui_min)
    if alvo.hour < config.POSTAR_DAS:
        alvo = alvo.replace(hour=config.POSTAR_DAS, minute=0)
    elif alvo.hour >= config.POSTAR_ATE - 1:
        alvo = (alvo + timedelta(days=1)).replace(hour=config.POSTAR_DAS, minute=0)
    supabase.gravar_config(CHAVE, str(int(alvo.timestamp())))


def se_for_hora(enviar) -> int:
    """Reabastece se a fila estiver vazia e chegou a hora. Devolve quantas ofertas entraram."""
    if not (config.FILA_AUTOMATICA and supabase.ativo() and fila.ativa()):
        return 0
    valor = str((supabase.ler_config(CHAVE) or {}).get("valor", ""))
    agora = datetime.now(fila.FUSO)
    na_janela = config.POSTAR_DAS <= agora.hour < config.POSTAR_ATE - 1
    so_outras = False        # reforço por relógio: a fila tem ofertas (dos canais), mas quase só de uma loja
    if valor.isdigit() and time.time() >= int(valor) and not fila.itens():
        if not na_janela:
            agendar(0)
            return 0
        # tenta de novo em 2 h se não achar nada agora
        supabase.gravar_config(CHAVE, str(int(time.time() + INTERVALO_MIN_H * 3600)))
    else:
        if valor.isdigit() and time.time() >= int(valor):
            supabase.gravar_config(CHAVE, "")      # ainda tem fila: o reabastecimento completo não é preciso
        proximo = str((supabase.ler_config(CHAVE_LOJAS) or {}).get("valor", ""))
        if not config.FILA_LOJAS_HORAS or not na_janela or (proximo.isdigit() and time.time() < int(proximo)):
            return 0
        supabase.gravar_config(CHAVE_LOJAS, str(int(time.time() + config.FILA_LOJAS_HORAS * 3600)))
        so_outras = True

    textos, linhas = [], []
    if shopee.ativo() and config.FILA_AUTO_SHOPEE and not so_outras:
        try:
            for n in sugestoes.buscar_shopee(quantas=config.FILA_AUTO_SHOPEE, so_marca=True):
                if n.get("_link"):
                    preco = sugestoes._num(n.get("priceMin"), None)
                    pontos = _nota_previa(str(n.get("productName", "")), preco,
                                          sugestoes._num(n.get("priceDiscountRate")), n.get("_id", ""),
                                          {"comissao": sugestoes._num(n.get("commissionRate"), None),
                                           "nota_loja": sugestoes._num(n.get("ratingStar"), None),
                                           "vendas": sugestoes._num(n.get("sales"), None)})
                    textos.append(f"{n['_link']}\norigem: auto\nnota: {pontos}")
                    linhas.append(f"🛍️ {str(n.get('productName', ''))[:55]} — {formatar_preco(preco)} · nota {pontos}")
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Fila automática Shopee: {str(erro)[:150]}")
    if mercadolivre.ativo() and config.FILA_AUTO_ML and config.ML_MATT_WORD:
        try:
            achados_ml = sugestoes.buscar_ml(quantas=config.FILA_AUTO_ML, so_marca=True)
            if len(achados_ml) < config.FILA_AUTO_ML:     # poucas de marca: completa (a nota decide se vai às redes)
                ids_ml = {n.get("_id") for n in achados_ml}
                achados_ml += [n for n in sugestoes.buscar_ml(quantas=config.FILA_AUTO_ML)
                               if n.get("_id") not in ids_ml][:config.FILA_AUTO_ML - len(achados_ml)]
            for n in achados_ml:
                pontos = _nota_previa(str(n["nome"]), n["preco"], float(n.get("desconto") or 0),
                                      n.get("_id", ""), {})
                textos.append(f"{n['link']}\norigem: auto\nnota: {pontos}")
                linhas.append(f"🛒 {str(n['nome'])[:55]} — {formatar_preco(n['preco'])} "
                              f"(-{round(n['desconto'])}%) · nota {pontos}")
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Fila automática ML: {str(erro)[:150]}")
    # Mercado Livre: só com o ajudante do PC (ele gera o meli.la de verdade). Aqui o robô só PEDE os links;
    # quando o ajudante devolver, as ofertas entram na fila sozinhas (ajudante.importar).
    pedidos_ml, buscas_pedidas = 0, []
    try:
        ajudante_livre = ajudante.ativo() and ajudante.usado_recentemente() and ajudante.pendentes() == 0
    except Exception:  # noqa: BLE001
        ajudante_livre = False
    # Terabyte e Amazon: o ajudante faz 1 busca em cada loja; as melhores entram na fila quando ele devolver
    if ajudante_livre:
        for qual, quantas, palavras in (("terabyte", config.FILA_AUTO_TERABYTE, config.PALAVRAS_TERABYTE),
                                        ("amazon", config.FILA_AUTO_AMAZON, config.PALAVRAS_AMAZON)):
            termos = [p.strip() for p in palavras.split(",") if p.strip()]
            if not (quantas and termos):
                continue
            try:
                termo = random.choice(termos)
                if ajudante.pedir_busca(qual, termo, auto=quantas):
                    buscas_pedidas.append(f"{ajudante.BUSCAS[qual]['nome']} ({termo})")
            except Exception as erro:  # noqa: BLE001
                print(f"::warning::Fila automática {qual} (ajudante): {str(erro)[:150]}")
    try:
        if mercadolivre.ativo() and config.FILA_AUTO_ML_AJUDANTE and ajudante_livre:
            quantas = config.FILA_AUTO_ML_AJUDANTE
            achados_ml = sugestoes.buscar_ml(quantas=quantas, so_marca=True)
            if len(achados_ml) < quantas:
                ids_ml = {n.get("_id") for n in achados_ml}
                from . import canais
                achados_ml += [n for n in sugestoes.buscar_ml(quantas=quantas * 3)
                               if n.get("_id") not in ids_ml and canais.RE_NICHO.search(str(n.get("nome") or ""))
                               ][:quantas - len(achados_ml)]
            for n in achados_ml:
                url = str(n["link"]).split("?")[0]            # página do produto, sem código montado
                pontos = _nota_previa(str(n["nome"]), n["preco"], float(n.get("desconto") or 0), n.get("_id", ""), {})
                if ajudante.pedir(str(n.get("_id") or url), url, {
                        "texto": f"{url}\norigem: auto\nnota: {pontos}", "link_original": url,
                        "nome": str(n["nome"])[:120]}):
                    pedidos_ml += 1
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::Fila automática ML (ajudante): {str(erro)[:150]}")
    if awin.feed_ativo() and config.FILA_AUTO_AWIN:
        try:
            ja = set(sugestoes._vistas())
            escolhidos = []
            # O feed da KaBuM não traz o preço "de": vale marca conhecida; desconto (feed ou histórico) sobe na ordem
            for palavra in [p.strip() for p in config.PALAVRAS_AWIN.split(",") if p.strip()]:
                candidatos = awin.buscar_produtos(palavra, limite=6)
                for it in candidatos:
                    info = precos.analise(f"awin:{it['id']}", it["preco"]) if it["id"] else {}
                    queda = round((1 - it["preco"] / info["mediana"]) * 100) if info.get("mediana") else 0
                    it["_ordem"] = max(it["desconto"], queda) + (10 if info.get("menor30") else 0)
                for it in sorted(candidatos, key=lambda c: -c["_ordem"]):
                    chave = f"awin:{it['id']}"
                    if chave in ja or not (it["marca"] or marcas.conhecida(it["nome"])):
                        continue
                    ja.add(chave)
                    escolhidos.append((chave, it))
                    break
                if len(escolhidos) >= config.FILA_AUTO_AWIN:
                    break
            for chave, it in escolhidos:
                pontos = _nota_previa(it["nome"], it["preco"], float(it["desconto"]), chave, {})
                textos.append(f"{awin.texto_fila(it)}\norigem: auto\nnota: {pontos}")
                linhas.append(f"🏬 {it['nome'][:55]} — {formatar_preco(it['preco'])} (-{it['desconto']}%) "
                              f"· {it['loja']} · nota {pontos}")
            if escolhidos and supabase.ativo():
                supabase.gravar_config(sugestoes.CHAVE_VISTAS,
                                       json.dumps((sugestoes._vistas() + [c for c, _ in escolhidos])[-400:]))
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::Fila automática Awin: {str(erro)[:150]}")
    aviso_ml = (f"\n🧩 Pedi {pedidos_ml} link(s) do Mercado Livre ao ajudante do PC — entram na fila quando "
                "ele gerar o seu meli.la.") if pedidos_ml else ""
    if buscas_pedidas:
        aviso_ml += ("\n🧩 Pedi ao ajudante para procurar ofertas em: " + ", ".join(buscas_pedidas)
                     + " — as melhores entram na fila quando ele devolver.")
    if so_outras:
        if textos:
            fila.adicionar(textos)
        if textos or aviso_ml:
            enviar("🤖 Reforço de outras lojas na fila (para não sair só Shopee)"
                   + (f" — coloquei {len(textos)}:\n\n" + "\n".join(linhas) if textos else ".") + aviso_ml)
        return len(textos)
    if not textos:
        enviar("🤖 A fila acabou e não achei ofertas novas boas agora. Tento de novo em 2 h "
               "(ou mande links / use /ofertas_pc)." + aviso_ml)
        return 0
    # intercala as lojas para variar o feed
    grupos: dict[str, list[int]] = {}
    for i, linha in enumerate(linhas):            # 🛍️ Shopee · 🛒 Mercado Livre · 🏬 KaBuM (Awin)
        grupos.setdefault(linha.split(" ", 1)[0], []).append(i)
    ordem = [i for rodada in zip_longest(*grupos.values()) for i in rodada if i is not None]
    textos = [textos[i] for i in ordem]
    linhas = [linhas[i] for i in ordem]
    total, proxima, ignorados = fila.adicionar(textos)
    supabase.gravar_config(CHAVE, "")
    enviar("🤖 A fila tinha acabado — coloquei ofertas novas sozinho "
           f"({len(textos) - ignorados}):\n\n" + "\n".join(linhas) +
           f"\n\n⏰ Próximo post: {proxima.strftime('%d/%m às %H:%M')}\n"
           f"No pico sai primeiro a de maior nota; nota abaixo de {config.NOTA_MINIMA} vai só para o site.\n"
           "Mande /fila para ver · /limpar para cancelar tudo." + aviso_ml)
    return len(textos) - ignorados
