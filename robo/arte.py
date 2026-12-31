"""Arte do post (feed 1080x1350) e quadros do vídeo (1080x1920)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import config
from .produto import Produto, formatar_preco

PESOS = {
    "semibold": "Inter-SemiBold.otf",
    "bold": "Inter-Bold.otf",
    "extrabold": "Inter-ExtraBold.otf",
    "black": "Inter-Black.otf",
}
CINZA = "#9AA4B2"
MASCOTE = Path(__file__).parent / "recursos" / "mascote.jpg"


# Onde procurar a fonte Inter: pasta do projeto, Linux (GitHub) e Windows
PASTAS_FONTES = [
    config.PASTA_FONTES,
    Path("/usr/share/fonts/opentype/inter"),
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
    Path("C:/Windows/Fonts"),
]
# Reserva no Windows, caso a Inter não esteja instalada
RESERVA_WINDOWS = {"semibold": "seguisb.ttf", "bold": "arialbd.ttf",
                   "extrabold": "ariblk.ttf", "black": "ariblk.ttf"}
_cache: dict = {}


def _arquivo_fonte(peso: str) -> str:
    if peso not in _cache:
        candidatos = [p / PESOS[peso] for p in PASTAS_FONTES]
        candidatos += [Path("C:/Windows/Fonts") / RESERVA_WINDOWS[peso]]
        _cache[peso] = next((str(c) for c in candidatos if c.exists()), None)
        if not _cache[peso]:
            raise FileNotFoundError("Fonte Inter não encontrada. No Linux: sudo apt install fonts-inter")
    return _cache[peso]


def fonte(peso: str, tamanho: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_arquivo_fonte(peso), tamanho)


def _rgb(hexa: str) -> tuple[int, int, int]:
    hexa = hexa.lstrip("#")
    return tuple(int(hexa[i : i + 2], 16) for i in (0, 2, 4))


def quebrar(draw, texto: str, f, largura: int, max_linhas: int) -> list[str]:
    palavras = [w for w in texto.replace("R$ ", "R$\u00a0").split(" ") if w]
    linhas, atual = [], ""
    for p in palavras:
        teste = f"{atual} {p}".strip()
        if draw.textlength(teste, font=f) <= largura:
            atual = teste
        else:
            if atual:
                linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    if len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        while linhas[-1] and draw.textlength(linhas[-1] + "…", font=f) > largura:
            linhas[-1] = linhas[-1].rsplit(" ", 1)[0] if " " in linhas[-1] else linhas[-1][:-1]
        linhas[-1] += "…"
    return linhas


def texto_bloco(draw, xy, texto, f, cor, largura, max_linhas, espaco=1.18, centro=False) -> int:
    """Desenha texto quebrado em linhas; devolve o y final."""
    x, y = xy
    altura = int(f.size * espaco)
    for linha in quebrar(draw, texto, f, largura, max_linhas):
        lx = x + (largura - draw.textlength(linha, font=f)) / 2 if centro else x
        draw.text((lx, y), linha, font=f, fill=cor)
        y += altura
    return y


def fundo(largura: int, altura: int) -> Image.Image:
    base = Image.new("RGB", (largura, altura), _rgb(config.COR_FUNDO))
    brilho = Image.new("L", (largura, altura), 0)
    d = ImageDraw.Draw(brilho)
    d.ellipse((-largura * 0.3, -altura * 0.25, largura * 1.3, altura * 0.45), fill=34)
    brilho = brilho.filter(ImageFilter.GaussianBlur(180))
    cor = Image.new("RGB", (largura, altura), _rgb(config.COR_DESTAQUE))
    return Image.composite(cor, base, brilho)


def _aparar_branco(img: Image.Image) -> Image.Image:
    """Tira só a borda branca em volta do produto (o produto em si não muda)."""
    diferente = ImageOps.invert(img.convert("L")).point(lambda v: 255 if v > 14 else 0)
    caixa = diferente.getbbox()
    if not caixa or min(caixa[2] - caixa[0], caixa[3] - caixa[1]) < 80:
        return img
    return img.crop(caixa)


def cartao_produto(canvas: Image.Image, foto: Path | None, caixa, raio: int = 48, ocupa: float = 0.86,
                   aparar: bool = False, base: int = 0) -> None:
    """Cartão branco com a foto. `aparar` tira a borda branca da foto (produto maior); `base` = faixa livre embaixo."""
    x0, y0, x1, y1 = caixa
    w, h = x1 - x0, y1 - y0
    cartao = Image.new("RGB", (w, h), "white")
    if foto:
        try:
            img = ImageOps.exif_transpose(Image.open(foto)).convert("RGB")
            if aparar:
                img = _aparar_branco(img)
            img = ImageOps.contain(img, (int(w * ocupa), int((h - base) * ocupa)), Image.LANCZOS)
            cartao.paste(img, ((w - img.width) // 2, (h - base - img.height) // 2))
        except OSError:
            foto = None
    if not foto:
        d = ImageDraw.Draw(cartao)
        f = fonte("black", 72)
        d.text((w / 2, h / 2), config.MARCA, font=f, fill=_rgb(config.COR_FUNDO), anchor="mm")
    mascara = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, w, h), raio, fill=255)
    sombra = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(sombra).rounded_rectangle((x0, y0 + 18, x1, y1 + 18), raio, fill=110)
    sombra = sombra.filter(ImageFilter.GaussianBlur(28))
    canvas.paste(Image.new("RGB", canvas.size, "black"), (0, 0), sombra)
    canvas.paste(cartao, (x0, y0), mascara)


def selo_desconto(draw, centro, desconto: int, raio: int = 92) -> None:
    cx, cy = centro
    draw.ellipse((cx - raio, cy - raio, cx + raio, cy + raio), fill=config.COR_DESTAQUE)
    draw.text((cx, cy - 14), f"-{desconto}%", font=fonte("black", int(raio * 0.62)),
              fill=config.COR_FUNDO, anchor="mm")
    draw.text((cx, cy + raio * 0.45), "OFF", font=fonte("extrabold", int(raio * 0.3)),
              fill=config.COR_FUNDO, anchor="mm")


def pilula(draw, xy, texto, f, cor_fundo, cor_texto, pad=(28, 14)) -> int:
    x, y = xy
    w = draw.textlength(texto, font=f)
    alt = f.size + pad[1] * 2
    draw.rounded_rectangle((x, y, x + w + pad[0] * 2, y + alt), alt // 2, fill=cor_fundo)
    draw.text((x + pad[0], y + alt / 2), texto, font=f, fill=cor_texto, anchor="lm")
    return int(x + w + pad[0] * 2)


def bloco_preco(draw, x, y, p: Produto, tam: int, centro_largura: int | None = None) -> int:
    """Preço antigo riscado + preço atual. Devolve o y final."""
    if p.preco_antigo and p.desconto:
        f = fonte("semibold", int(tam * 0.36))
        txt = f"de {formatar_preco(p.preco_antigo)}"
        lx = x + (centro_largura - draw.textlength(txt, font=f)) / 2 if centro_largura else x
        draw.text((lx, y), txt, font=f, fill=CINZA)
        larg = draw.textlength(txt, font=f)
        meio = y + f.size * 0.62
        draw.line((lx + draw.textlength("de ", font=f), meio, lx + larg, meio), fill=CINZA, width=4)
        y += int(f.size * 1.35)
    if p.preco:
        f = fonte("black", tam)
        txt = formatar_preco(p.preco)
        while draw.textlength(txt, font=f) > (centro_largura or 960) and f.size > 40:
            f = fonte("black", f.size - 6)
        lx = x + (centro_largura - draw.textlength(txt, font=f)) / 2 if centro_largura else x
        draw.text((lx, y), txt, font=f, fill=config.COR_DESTAQUE)
        y += int(f.size * 1.15)
    else:
        f = fonte("extrabold", int(tam * 0.5))
        txt = "Confira o preço no link"
        lx = x + (centro_largura - draw.textlength(txt, font=f)) / 2 if centro_largura else x
        draw.text((lx, y), txt, font=f, fill=config.COR_DESTAQUE)
        y += int(f.size * 1.3)
    return y


def selo_cupom(draw, x, y, p: Produto, tam: int = 40, centro_largura: int | None = None) -> int:
    """Tíquete tracejado "CUPOM: CODIGO". Devolve o y final."""
    if not p.cupom:
        return y
    f = fonte("black", tam)
    txt = f"CUPOM: {p.cupom}"
    larg = draw.textlength(txt, font=f) + tam * 1.4
    alt = tam * 1.9
    x0 = x + (centro_largura - larg) / 2 if centro_largura else x
    draw.rounded_rectangle((x0, y, x0 + larg, y + alt), int(alt / 3), fill=config.COR_DESTAQUE)
    passo = 18
    for xi in range(int(x0 + 14), int(x0 + larg - 14), passo):       # tracejado de tíquete
        draw.line((xi, y + 7, xi + passo / 2, y + 7), fill=config.COR_FUNDO, width=3)
        draw.line((xi, y + alt - 7, xi + passo / 2, y + alt - 7), fill=config.COR_FUNDO, width=3)
    draw.text((x0 + larg / 2, y + alt / 2), txt, font=f, fill=config.COR_FUNDO, anchor="mm")
    return int(y + alt)


# ---------------------------------------------------------------------------
# Arte do feed (1080 x 1350)
# ---------------------------------------------------------------------------
def arte_feed(p: Produto, t: dict, fotos: list[Path], destino: Path) -> Path:
    W, H, M = 1080, 1350, 64
    img = fundo(W, H)
    d = ImageDraw.Draw(img)

    pilula(d, (M, 56), "ACHADO DO DIA", fonte("black", 30), config.COR_DESTAQUE, config.COR_FUNDO)
    f_marca = fonte("black", 34)
    d.text((W - M, 56 + 29), config.MARCA, font=f_marca, fill=config.COR_TEXTO, anchor="rm")

    cartao_produto(img, fotos[0] if fotos else None, (M, 150, W - M, 830))
    if p.desconto:
        selo_desconto(d, (W - M - 100, 250), p.desconto, raio=86)

    y = texto_bloco(d, (M, 880), t.get("titulo_curto") or p.nome, fonte("bold", 54),
                    config.COR_TEXTO, W - 2 * M, 2)
    fim = bloco_preco(d, M, y + 14, p, 118 if not p.cupom else 96)
    if p.cupom:
        selo_cupom(d, M, min(fim + 20, H - 120 - 90), p, 38)

    d.rectangle((0, H - 120, W, H), fill=config.COR_DESTAQUE)
    d.text((M, H - 74), f"LINK NA BIO  •  {config.ARROBA}", font=fonte("black", 38),
           fill=config.COR_FUNDO, anchor="lm")
    d.text((M, H - 30), config.AVISO_LEGAL, font=fonte("semibold", 24),
           fill=config.COR_FUNDO, anchor="lm")

    img.save(destino, quality=92)
    return destino


# ---------------------------------------------------------------------------
# Quadros do vídeo (1080 x 1920)
# ---------------------------------------------------------------------------
VW, VH, VM = 1080, 1920, 72


# Capa do vídeo: a grade do perfil corta o 9:16 no centro (3:4, y 240 a 1680). Tudo que importa fica dentro disso.
# Medido nas grades reais: o ícone do Reels cobre x > 860 entre y 300 e 465; o contador de visualizações cobre
# x < 440 entre y 1480 (TikTok) e 1640 (Instagram). Nada de texto, foto nem mascote nesses dois cantos.
CAPA_X_ICONE = 850                 # até onde o título pode ir na altura do ícone
CAPA_Y_ICONE = 480                 # abaixo disso o título pode usar a largura toda
MASCOTE_CAPA = (742, 1290, 290)    # x, y e diâmetro do círculo onde o mascote acena

LEGENDA_Y = 1335   # topo da faixa de legendas animadas (altura ~200 px)


def _rodape_video(d) -> None:
    d.text((VW / 2, 1575), config.AVISO_TELA, font=fonte("semibold", 32),
           fill=CINZA, anchor="mm")


def _fundo_capa() -> Image.Image:
    """Fundo na cor de destaque, mais claro atrás do produto: chama mais atenção na grade que o fundo escuro."""
    cor = _rgb(config.COR_DESTAQUE)
    luz = Image.new("L", (VW // 4, VH // 4), 0)
    ImageDraw.Draw(luz).ellipse((-20, 90, VW // 4 + 20, 390), fill=150)
    luz = luz.filter(ImageFilter.GaussianBlur(45)).resize((VW, VH))
    claro = Image.new("RGB", (VW, VH), tuple(int(c + (255 - c) * 0.75) for c in cor))
    return Image.composite(claro, Image.new("RGB", (VW, VH), cor), luz)


def _linhas_capa(d, texto: str, f, y: int) -> list[str]:
    """Quebra o título: as linhas na altura do ícone do Reels são mais curtas; as de baixo usam a largura toda."""
    linhas, resto, alt = [], texto.split(), int(f.size * 1.06)
    while resto:
        largura = (CAPA_X_ICONE if y < CAPA_Y_ICONE else VW - VM) - VM
        n = 1
        while n < len(resto) and d.textlength(" ".join(resto[:n + 1]), font=f) <= largura:
            n += 1
        # "R$" nunca fica separado do valor
        if n > 1 and n < len(resto) and resto[n - 1] == "R$":
            n -= 1
        linha = " ".join(resto[:n])
        if d.textlength(linha, font=f) > largura:
            return []                                 # uma palavra só já não cabe: precisa de letra menor
        linhas.append(linha)
        resto = resto[n:]
        y += alt
    return linhas


def _titulo_capa(d, texto: str, y: int, y_max: int, tamanho: int = 116) -> None:
    """Frase grande à esquerda (longe do ícone do Reels); diminui até caber inteira em 3 linhas, sem cortar palavra."""
    while True:
        f = fonte("black", tamanho)
        linhas = _linhas_capa(d, texto, f, y)
        alt = int(tamanho * 1.06)
        if (linhas and len(linhas) <= 3 and alt * len(linhas) <= y_max - y) or tamanho <= 44:
            break
        tamanho -= 4
    linhas = linhas or quebrar(d, texto, f, CAPA_X_ICONE - VM, 3)
    y += max((y_max - y - alt * len(linhas)) // 2, 0)
    for linha in linhas[:3]:
        d.text((VM, y), linha, font=f, fill=config.COR_FUNDO)
        y += alt


def _mascote_na_capa(img: Image.Image) -> None:
    """Mascote parado no círculo (no vídeo, a animação dele acenando entra no mesmo lugar)."""
    if not MASCOTE.exists():
        return
    x, y, lado = MASCOTE_CAPA
    foto = Image.open(MASCOTE).convert("RGB")
    corte = int(foto.width * 0.94)
    topo = int(foto.height * 0.24)
    x0 = (foto.width - corte) // 2
    foto = foto.crop((x0, topo, x0 + corte, topo + corte)).resize((lado, lado), Image.LANCZOS)
    img.paste(foto, (x, y), mascara_mascote())


def mascara_mascote() -> Image.Image:
    lado = MASCOTE_CAPA[2]
    grande = Image.new("L", (lado * 4, lado * 4), 0)
    ImageDraw.Draw(grande).ellipse((0, 0, lado * 4 - 1, lado * 4 - 1), fill=255)
    return grande.resize((lado, lado), Image.LANCZOS)


def capa_produto(p: Produto, gancho: str, nome: str, foto: Path, destino: Path,
                 sem_preco: str = "Veja o preço no link") -> Path:
    """Capa do vídeo (também é o 1º quadro): frase, produto grande, preço e o mascote pequeno no canto.

    `sem_preco` = o que vai no lugar do preço quando o produto não tem preço."""
    img = _fundo_capa()
    d = ImageDraw.Draw(img)
    _titulo_capa(d, (gancho or "Olha esse achado!").upper(), 270, 556)
    cartao_produto(img, foto, (VM, 570, VW - VM, 1224), raio=60, ocupa=0.92, aparar=True, base=68)
    if p.desconto:
        cx, cy, raio = VW - VM - 105, 675, 108
        d.ellipse((cx - raio, cy - raio, cx + raio, cy + raio), fill=config.COR_FUNDO)
        d.text((cx, cy - 14), f"-{p.desconto}%", font=fonte("black", 66), fill=config.COR_DESTAQUE, anchor="mm")
        d.text((cx, cy + 48), "OFF", font=fonte("extrabold", 34), fill=config.COR_DESTAQUE, anchor="mm")

    mx, my, lado = MASCOTE_CAPA
    x0, x1 = 48, mx - 26                             # coluna da esquerda: preço e nome
    if p.preco:
        txt, tam = formatar_preco(p.preco), 124
        while d.textlength(txt, font=fonte("black", tam)) > x1 - x0 - 70:
            tam -= 4
    else:
        txt, tam = sem_preco, 56
    d.rounded_rectangle((x0, 1142, x1, 1296), 50, fill=config.COR_FUNDO)
    d.text(((x0 + x1) / 2, 1219), txt, font=fonte("black", tam), fill=config.COR_DESTAQUE, anchor="mm")
    y = 1308
    if p.preco and p.desconto:
        f = fonte("bold", 40)
        antes = f"de {formatar_preco(p.preco_antigo)}"
        d.text((x0 + 10, y), antes, font=f, fill=config.COR_FUNDO)
        meio = y + 25
        d.line((x0 + 10 + d.textlength("de ", font=f), meio, x0 + 10 + d.textlength(antes, font=f), meio),
               fill=config.COR_FUNDO, width=4)
        y += 50
    texto_bloco(d, (x0 + 10, y), nome, fonte("extrabold", 46), config.COR_FUNDO, x1 - x0 - 20, 2, espaco=1.12)

    d.ellipse((mx - 10, my - 10, mx + lado + 10, my + lado + 10), fill="white")
    _mascote_na_capa(img)
    _aviso_capa(d, 560)
    img.save(destino, quality=93)
    return destino


def _aviso_capa(d, centro: float) -> None:
    d.text((centro, 1592), config.AVISO_TELA, font=fonte("bold", 32), fill=config.COR_FUNDO, anchor="mm")


def cena_gancho(p: Produto, t: dict, foto: Path | None, destino: Path) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    pilula(d, (VM, 200), "ACHADO DO DIA", fonte("black", 36), config.COR_DESTAQUE, config.COR_FUNDO)
    texto_bloco(d, (VM, 290), t["gancho"].upper(), fonte("black", 92), config.COR_TEXTO,
                VW - 2 * VM, 3, espaco=1.06)
    cartao_produto(img, foto, (VM + 60, 640, VW - VM - 60, 1290), raio=56)
    if p.desconto:
        selo_desconto(d, (VW - VM - 110, 720), p.desconto, raio=100)
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_beneficios(p: Produto, t: dict, foto: Path | None, destino: Path) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    cartao_produto(img, foto, (VM + 40, 190, VW - VM - 40, 760), raio=56)
    y = texto_bloco(d, (VM, 800), t.get("titulo_curto") or p.nome, fonte("extrabold", 60),
                    config.COR_TEXTO, VW - 2 * VM, 2)
    y += 30
    f = fonte("bold", 50)
    for b in t["beneficios"][:3]:
        d.ellipse((VM, y + 12, VM + 40, y + 52), fill=config.COR_DESTAQUE)
        d.line((VM + 10, y + 33, VM + 18, y + 42), fill=config.COR_FUNDO, width=6)
        d.line((VM + 18, y + 42, VM + 31, y + 22), fill=config.COR_FUNDO, width=6)
        y = texto_bloco(d, (VM + 70, y), b, f, config.COR_TEXTO, VW - 2 * VM - 70, 1) + 22
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_preco(p: Produto, t: dict, foto: Path | None, destino: Path) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    cartao_produto(img, foto, (VM + 110, 190, VW - VM - 110, 850), raio=56)
    if p.desconto:
        selo_desconto(d, (VW - VM - 100, 270), p.desconto, raio=110)
    d.text((VW / 2, 945), "SAINDO POR", font=fonte("black", 54), fill=config.COR_TEXTO, anchor="mm")
    fim = bloco_preco(d, 0, 1000, p, 160 if not p.cupom else 140, centro_largura=VW)
    if p.cupom:
        selo_cupom(d, 0, min(fim + 34, LEGENDA_Y - 110), p, 46, centro_largura=VW)
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_cta(p: Produto, t: dict, foto: Path | None, destino: Path) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    d.text((VW / 2, 480), config.MARCA, font=fonte("black", 110), fill=config.COR_TEXTO, anchor="mm")
    d.text((VW / 2, 600), "achados que valem a pena", font=fonte("semibold", 46),
           fill=CINZA, anchor="mm")
    f = fonte("black", 72)
    txt = "LINK NA BIO"
    w = d.textlength(txt, font=f)
    d.rounded_rectangle((VW / 2 - w / 2 - 60, 760, VW / 2 + w / 2 + 60, 900), 70,
                        fill=config.COR_DESTAQUE)
    d.text((VW / 2, 830), txt, font=f, fill=config.COR_FUNDO, anchor="mm")
    numero = int(t.get("achado") or 0)
    if numero:           # link não é clicável no vídeo: endereço curto do site + número para achar o produto lá
        site = config.SITE_URL.split("//")[-1].strip("/")
        d.text((VW / 2, 985), "ou digite no navegador", font=fonte("semibold", 40), fill=CINZA, anchor="mm")
        d.text((VW / 2, 1065), site, font=fonte("extrabold", 60), fill=config.COR_TEXTO, anchor="mm")
        fa = fonte("black", 66)
        rotulo = f"ACHADO Nº {numero}"
        wa = d.textlength(rotulo, font=fa)
        d.rounded_rectangle((VW / 2 - wa / 2 - 54, 1160, VW / 2 + wa / 2 + 54, 1290), 65,
                            outline=config.COR_DESTAQUE, width=6)
        d.text((VW / 2, 1225), rotulo, font=fa, fill=config.COR_DESTAQUE, anchor="mm")
    else:
        d.text((VW / 2, 1010), config.ARROBA, font=fonte("extrabold", 64), fill=config.COR_DESTAQUE,
               anchor="mm")
        d.text((VW / 2, 1120), "Siga para mais achados", font=fonte("semibold", 44),
               fill=config.COR_TEXTO, anchor="mm")
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_foto(p: Produto, t: dict, foto: Path | None, destino: Path, rotulo: str = "") -> Path:
    """Cena só com a foto do produto, grande, sobre a própria foto desfocada."""
    img = fundo(VW, VH)
    if foto:
        try:
            base = ImageOps.exif_transpose(Image.open(foto)).convert("RGB")
            borrada = ImageOps.fit(base, (VW, VH), Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
            escuro = Image.new("RGB", (VW, VH), _rgb(config.COR_FUNDO))
            img = Image.blend(borrada, escuro, 0.55)
        except OSError:
            foto = None
    cartao_produto(img, foto, (VM, 230, VW - VM, 1250), raio=60)
    d = ImageDraw.Draw(img)
    if rotulo:
        f = fonte("black", 44)
        w = d.textlength(rotulo, font=f)
        pilula(d, ((VW - w) / 2 - 30, 120), rotulo, f, config.COR_DESTAQUE, config.COR_FUNDO, pad=(30, 14))
    _rodape_video(d)
    img.save(destino)
    return destino


def quadro_legenda(palavras: list[str], ativa: int, destino: Path) -> Path:
    """Faixa transparente com a frase falada; a palavra da vez em destaque (estilo Reels)."""
    larg_max = VW - 2 * VM - 40
    tam = 70
    f = fonte("black", tam)
    rascunho = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    espaco = rascunho.textlength(" ", font=f)
    # monta até 2 linhas
    linhas, atual, larg = [], [], 0.0
    for i, w in enumerate(palavras):
        lw = rascunho.textlength(w, font=f)
        if atual and larg + espaco + lw > larg_max:
            linhas.append(atual)
            atual, larg = [], 0.0
        atual.append((i, w, lw))
        larg += (espaco if len(atual) > 1 else 0) + lw
    if atual:
        linhas.append(atual)
    alt_linha = int(tam * 1.18)
    img = Image.new("RGBA", (VW, 210), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = (210 - alt_linha * len(linhas)) // 2
    for linha in linhas:
        total = sum(lw for _, _, lw in linha) + espaco * (len(linha) - 1)
        x = (VW - total) / 2
        for i, w, lw in linha:
            if i == ativa:
                d.rounded_rectangle((x - 12, y - 4, x + lw + 12, y + alt_linha - 2), 16,
                                    fill=_rgb(config.COR_DESTAQUE) + (255,))
                d.text((x, y + 2), w, font=f, fill=_rgb(config.COR_FUNDO) + (255,))
            else:
                d.text((x, y + 2), w, font=f, fill=(255, 255, 255, 255),
                       stroke_width=7, stroke_fill=(0, 0, 0, 235))
            x += lw + espaco
        y += alt_linha
    img.save(destino)
    return destino


# ---------------------------------------------------------------------------
# Vídeo "Top 5" (ranking por nota/vendas)
# ---------------------------------------------------------------------------
def capa_ranking(titulo: str, fotos: list[Path | None], destino: Path, criterio: str = "") -> Path:
    """Capa do Top 5 com as fotos dos produtos (sem dizer a posição de cada um: isso fica para o vídeo).

    `criterio` vai no selo ("TOP 5 MAIS VENDIDOS"); assim o título fica curto e com letra grande."""
    boas = []
    for foto in fotos:
        try:
            with Image.open(foto) as im:
                im.verify()
            boas.append(foto)
        except Exception:  # noqa: BLE001 - sem foto ou arquivo que não é imagem
            continue
    if len(boas) < 3:                                 # poucas fotos: a capa só com texto fica melhor
        return cena_ranking_capa(f"{titulo} {criterio}".strip(), destino)
    img = _fundo_capa()
    d = ImageDraw.Draw(img)
    selo, tam = f"TOP {len(fotos)} {criterio.upper()}".strip(), 78
    while d.textlength(selo, font=fonte("black", tam)) > CAPA_X_ICONE - VM - 80:
        tam -= 2
    f = fonte("black", tam)
    w = d.textlength(selo, font=f)
    d.rounded_rectangle((VM, 286, VM + w + 80, 392), 53, fill=config.COR_FUNDO)
    d.text((VM + 40 + w / 2, 339), selo, font=f, fill=config.COR_DESTAQUE, anchor="mm")
    _titulo_capa(d, titulo.upper(), 406, 640, 112)
    # 3 em cima e o resto embaixo (3 fotos: uma linha só, maior)
    linhas = [boas] if len(boas) == 3 else [boas[:2], boas[2:]] if len(boas) == 4 else [boas[:3], boas[3:5]]
    vao, topo, fim = 22, 656, 1468
    alt = min((fim - topo - vao * (len(linhas) - 1)) // len(linhas), 520)
    for i, linha in enumerate(linhas):
        larg = min((VW - 2 * 48 - vao * (len(linha) - 1)) // len(linha), 470)
        x = (VW - larg * len(linha) - vao * (len(linha) - 1)) // 2
        for foto in linha:
            y = topo + i * (alt + vao)
            cartao_produto(img, foto, (x, y, x + larg, y + alt), raio=40, ocupa=0.88, aparar=True)
            x += larg + vao
    _aviso_capa(d, VW / 2)
    img.save(destino, quality=93)
    return destino


def cena_ranking_capa(titulo: str, destino: Path) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    pilula(d, (VM, 300), "TOP 5", fonte("black", 64), config.COR_DESTAQUE, config.COR_FUNDO, pad=(40, 18))
    texto_bloco(d, (VM, 440), titulo.upper(), fonte("black", 96), config.COR_TEXTO, VW - 2 * VM, 5, espaco=1.05)
    d.text((VM, 1180), config.MARCA, font=fonte("black", 52), fill=config.COR_DESTAQUE)
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_ranking_item(posicao: int, nome: str, preco: float | None, nota: float | None,
                      vendas: int | None, loja: str, foto: Path | None, destino: Path,
                      motivo: str = "") -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    # número grande da posição
    d.text((VM, 120), f"#{posicao}", font=fonte("black", 170), fill=config.COR_DESTAQUE)
    d.text((VM + 300, 185), loja.upper(), font=fonte("extrabold", 40), fill=CINZA)
    cartao_produto(img, foto, (VM + 40, 360, VW - VM - 40, 900), raio=56)
    y = texto_bloco(d, (VM, 950), nome, fonte("extrabold", 58), config.COR_TEXTO, VW - 2 * VM, 2)
    y += 10
    if preco:
        d.text((VM, y), formatar_preco(preco), font=fonte("black", 104), fill=config.COR_DESTAQUE)
        y += 125
    detalhes = []
    if nota:
        detalhes.append(f"★ {nota:.1f}".replace(".", ","))
    if vendas:
        detalhes.append(f"{vendas:,} vendidos".replace(",", "."))
    if detalhes:
        d.text((VM, y), "  ·  ".join(detalhes), font=fonte("bold", 46), fill=config.COR_TEXTO)
        y += 70
    if motivo:
        texto_bloco(d, (VM, y), f"✓ {motivo}".replace("✓", "+"), fonte("semibold", 40), CINZA,
                    VW - 2 * VM, 2)
    _rodape_video(d)
    img.save(destino)
    return destino


def cena_ranking_fim(destino: Path, quero: bool = False) -> Path:
    img = fundo(VW, VH)
    d = ImageDraw.Draw(img)
    d.text((VW / 2, 470), "Qual você levaria?", font=fonte("black", 78), fill=config.COR_TEXTO, anchor="mm")
    pedido = "e receba os links no direct" if quero else "comenta o número"
    d.text((VW / 2, 890 if quero else 570), pedido, font=fonte("semibold", 48),
           fill=CINZA, anchor="mm")
    f = fonte("black", 66)
    txt = "COMENTE QUERO" if quero else "LINKS NO CANAL E NA BIO"
    w = d.textlength(txt, font=f)
    d.rounded_rectangle((VW / 2 - w / 2 - 50, 720, VW / 2 + w / 2 + 50, 850), 65, fill=config.COR_DESTAQUE)
    d.text((VW / 2, 785), txt, font=f, fill=config.COR_FUNDO, anchor="mm")
    if quero:
        d.text((VW / 2, 650), "Quer os links?", font=fonte("semibold", 48), fill=config.COR_TEXTO, anchor="mm")
        d.text((VW / 2, 960), "ou pegue no canal e na bio", font=fonte("semibold", 40), fill=CINZA, anchor="mm")
    d.text((VW / 2, 1070 if quero else 960), config.ARROBA, font=fonte("extrabold", 64), fill=config.COR_DESTAQUE,
           anchor="mm")
    d.text((VW / 2, 1170 if quero else 1070), "Siga para o próximo Top 5", font=fonte("semibold", 44),
           fill=config.COR_TEXTO, anchor="mm")
    _rodape_video(d)
    img.save(destino)
    return destino
