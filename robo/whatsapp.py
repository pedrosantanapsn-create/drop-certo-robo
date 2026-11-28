"""Canal do WhatsApp: o robô decide o que vai e o ajudante do servidor publica pelo WhatsApp Web.

Regras (pedidas pela dona): até WHATSAPP_MAX_DIA ofertas boas por dia, espaçadas; oferta muito boa
(pontuação alta ou desconto grande) e cupom entram a mais, sem descontar do limite. Nada sai em rajada.
"""
from __future__ import annotations

import html as _html
import json
import re
import time
from datetime import datetime
from pathlib import Path

from . import ajudante, config, fila, supabase

CHAVE = "whatsapp_dia"
LOJA = "whatsapp"


def ligado() -> bool:
    """Só publica depois que o teste do WhatsApp passou no navegador do ajudante."""
    try:
        return bool(config.WHATSAPP and supabase.ativo() and ajudante.ativo() and ajudante.ligado()
                    and (ajudante.sinal() or {}).get("whatsapp"))
    except Exception:  # noqa: BLE001
        return False


def _estado() -> dict:
    hoje = datetime.now(fila.FUSO).strftime("%y%m%d")
    try:
        e = json.loads((supabase.ler_config(CHAVE) or {}).get("valor") or "{}")
    except ValueError:
        e = {}
    if e.get("dia") != hoje:
        e = {"dia": hoje, "n": 0, "extras": 0, "ultimo": e.get("ultimo", 0)}
    return e


def texto_de_html(h: str) -> str:
    """HTML do Telegram → texto do WhatsApp (*negrito*, _itálico_, ~riscado~, link à vista para ser clicável)."""
    t = re.sub(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', lambda m: f"{m.group(2).strip()}:\n{m.group(1)}", h, flags=re.S | re.I)
    for tag, marca in (("b", "*"), ("strong", "*"), ("i", "_"), ("em", "_"), ("s", "~"), ("code", "")):
        t = re.sub(rf"<{tag}>\s*(.*?)\s*</{tag}>", lambda m, k=marca: f"{k}{m.group(1)}{k}" if m.group(1) else "", t,
                   flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\n{3,}", "\n\n", _html.unescape(t)).strip()


def _pedir(texto: str, foto: Path | None) -> bool:
    url = ""
    if foto:
        try:
            url = supabase.enviar_imagem(foto, f"wa_{int(time.time())}.jpg")
        except Exception as erro:  # noqa: BLE001
            print(f"::warning::WhatsApp (foto): {str(erro)[:100]}")
    return ajudante.pedir(f"wa:{int(time.time() * 1000)}", url, {"canal": config.WHATSAPP_CANAL, "texto": texto[:3500]},
                          loja=LOJA)


def oferta(produto, foto: Path | None, nota: int, legenda_html: str) -> str:
    """Manda a oferta ao canal do WhatsApp se ela couber nas regras. Devolve a linha de status (ou "")."""
    if not ligado():
        return ""
    from . import roteiros
    pontos, _ = roteiros._pontuar(produto.nome or "", produto.preco, produto.preco_antigo, bool(foto), nota)
    excepcional = (pontos >= config.WHATSAPP_EXCEPCIONAL_PONTOS
                   or (produto.desconto or 0) >= config.WHATSAPP_EXCEPCIONAL_DESCONTO or produto.alerta == "bug")
    e = _estado()
    desde = (time.time() - float(e.get("ultimo") or 0)) / 60
    if desde < config.WHATSAPP_FOLGA_MIN:
        return f"• WhatsApp: pulado — a última mensagem saiu há {int(desde)} min"
    if not excepcional:
        if pontos < config.WHATSAPP_PONTOS:
            return ""
        if e["n"] >= config.WHATSAPP_MAX_DIA:
            return f"• WhatsApp: pulado — as {config.WHATSAPP_MAX_DIA} do dia já saíram (só entra oferta muito boa ou cupom)"
        if desde < config.WHATSAPP_INTERVALO_MIN:
            return f"• WhatsApp: pulado — menos de {config.WHATSAPP_INTERVALO_MIN} min desde a última"
    if not _pedir(texto_de_html(legenda_html), foto):
        return ""
    e["ultimo"] = int(time.time())
    e["extras" if excepcional else "n"] = int(e.get("extras" if excepcional else "n") or 0) + 1
    supabase.gravar_config(CHAVE, json.dumps(e))
    return ("• WhatsApp: oferta muito boa — pedi ao ajudante (não conta no limite)" if excepcional
            else f"• WhatsApp: pedi ao ajudante ({e['n']} de {config.WHATSAPP_MAX_DIA} hoje)")


def cupom(cupom_html: str) -> None:
    """Cupom que foi para o canal do Telegram também vai para o WhatsApp (não conta no limite)."""
    try:
        if not ligado():
            return
        e = _estado()
        if (time.time() - float(e.get("ultimo") or 0)) / 60 < 3:      # dois cupons colados: o segundo espera a próxima
            return
        if _pedir(texto_de_html(cupom_html), None):
            e["ultimo"] = int(time.time())
            e["extras"] = int(e.get("extras") or 0) + 1
            supabase.gravar_config(CHAVE, json.dumps(e))
    except Exception as erro:  # noqa: BLE001
        print(f"::warning::WhatsApp (cupom): {str(erro)[:120]}")
