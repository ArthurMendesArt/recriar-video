#!/usr/bin/env python3
"""montar.py: monta um rascunho com os clipes da pessoa seguindo a receita (mesmos cortes, transições, efeitos de
edição e textos no mesmo lugar e tempo) e grava rascunho.mp4.

Uso (com o Python do ambiente da skill):
  montar.py --receita <receita.json> --clipes <pasta ou arquivos...> [opções] [-o rascunho.mp4]

Opções:
  --clipes PASTA | A.mp4 B.mov foto.jpg ...   clipes em ordem; uma pasta é lida em ordem de nome (1, 2, 10...)
  --mapa mapa.json        escolhe o clipe e o ponto de início de cada plano: {"1": {"clipe": "a.mp4", "inicio": 2.5}, ...}
  --textos meus-textos.json   textos da pessoa (padrão: os da referência); "texto": "" tira aquele texto
  --sem-textos            não escreve texto nenhum
  --todos-os-textos       escreve também os textos marcados "rascunho: não" na receita (placas, telas do cenário)
  --musica ARQUIVO | ref | ref-original   música da pessoa; "ref" usa a música separada da referência como guia
  --musica-inicio S       começa a música no segundo S
  --movimento             também imita zoom e tremida DA CÂMERA da referência (zoom digital); padrão: não mexe
  --sem-efeitos           não aplica efeito de vídeo nenhum
  --sem-transicoes        todas as transições viram corte seco
  --fonte ARQUIVO.ttf     fonte dos textos (padrão: uma fonte sem serifa do sistema)
  -o SAIDA                padrão: <pasta da receita>/montagem/rascunho.mp4
Sempre grava ao lado um montagem.json dizendo qual clipe entrou em cada plano e o que foi ou não aplicado.

Como as transições funcionam: cada plano é renderizado com uma sobra antes e depois (o pedaço do clipe que aparece
durante a transição). Depois, o trecho de cada transição é montado com os dois planos (xfade do ffmpeg e efeitos
feitos com filtros) e todos os pedaços são emendados. A duração total e o instante de cada corte ficam iguais aos
da referência.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".3gp"}
IMAGEM_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}

FONTES_NEGRITO = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
]
FONTES_NORMAL = [
    "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "C:/Windows/Fonts/arial.ttf",
]


def roda(cmd, tentativas=2, limite=900, **kw):
    """roda o ffmpeg; se ele travar (acontece raramente em grafo com várias entradas), mata e tenta de novo."""
    for k in range(tentativas):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=limite, **kw)
            break
        except subprocess.TimeoutExpired:
            if k == tentativas - 1:
                raise SystemExit(f"montar.py: o ffmpeg travou ({' '.join(str(c) for c in cmd[:6])} ...)")
    if r.returncode != 0:
        sys.stderr.write("\n".join(r.stderr.strip().splitlines()[-15:]) + "\n")
        raise SystemExit(f"montar.py: o ffmpeg falhou ({' '.join(str(c) for c in cmd[:6])} ...)")
    return r


def chave_natural(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def lista_clipes(entradas):
    out = []
    for e in entradas:
        p = Path(e).expanduser()
        if p.is_dir():
            out += sorted([x for x in p.iterdir() if x.suffix.lower() in VIDEO_EXT | IMAGEM_EXT and not x.name.startswith(".")],
                          key=chave_natural)
        elif p.is_file():
            out.append(p)
        else:
            raise SystemExit(f"montar.py: não achei o clipe {p}")
    if not out:
        raise SystemExit("montar.py: nenhum clipe de vídeo ou foto encontrado")
    return out


def luz_do_clipe(arq, t):
    """luz média e contraste (0 a 255) de um quadro do clipe em t: decide a força do negativo."""
    try:
        o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(arq), "-frames:v", "1",
                            "-vf", "scale=48:-2,format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=60).stdout
    except (subprocess.SubprocessError, OSError):
        return None, None
    if not o:
        return None, None
    v = list(o)
    m = sum(v) / len(v)
    return m, (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5


def sat_do_negativo(arq, t, extra=None):
    """saturação média (0 a 1, como o OpenCV mede) do quadro do clipe em t depois de invertido (e do filtro extra)."""
    try:
        o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(arq), "-frames:v", "1",
                            "-vf", "scale=48:-2,negate," + (extra + "," if extra else "") + "format=rgb24", "-f", "rawvideo", "-"], capture_output=True, timeout=60).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    if not o:
        return None
    px = [o[k:k + 3] for k in range(0, len(o) - 2, 3)]
    return sum((max(c) - min(c)) / max(1, max(c)) for c in px) / len(px)


def duracao(arq):
    if arq.suffix.lower() in IMAGEM_EXT:
        return float("inf")
    o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(arq)],
                       capture_output=True, text=True).stdout.strip()
    try:
        return float(o)
    except ValueError:
        return 0.0


def codificador():
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if " libx264 " in enc:
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "17"]
    if "h264_videotoolbox" in enc:
        return ["-c:v", "h264_videotoolbox", "-b:v", "16M"]
    return ["-c:v", "mpeg4", "-q:v", "2"]


def acha_fonte(negrito, escolhida=None):
    if escolhida:
        return escolhida
    for f in (FONTES_NEGRITO if negrito else FONTES_NORMAL) + FONTES_NORMAL:
        if Path(f).exists():
            return f
    return None


def carrega_fonte(caminho, tamanho):
    if caminho:
        idx, var = 0, None
        m = re.fullmatch(r"(.+?)@([^@/]+)", str(caminho))
        if m:   # peso dentro de uma fonte variável (ex.: o Bold da Quicksand)
            caminho, var = m.group(1), m.group(2)
        m = re.fullmatch(r"(.+)#(\d+)", str(caminho))
        if m:   # estilo dentro de um .ttc (ex.: o itálico da Helvetica)
            caminho, idx = m.group(1), int(m.group(2))
        try:
            fnt = ImageFont.truetype(caminho, tamanho, index=idx)
            if var:
                fnt.set_variation_by_name(var)
            return fnt
        except (OSError, ValueError):
            pass
    try:
        return ImageFont.load_default(size=tamanho)
    except TypeError:
        return ImageFont.load_default()


def cor_rgb(hexa, padrao=(255, 255, 255)):
    if not hexa or not isinstance(hexa, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", hexa.strip()):
        return padrao
    h = hexa.strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def clareia(rgb):
    """OCR mede a cor com a borda serrilhada e a compressão: texto branco vira cinza claro. Puxa cores quase neutras
    e claras de volta para o branco."""
    r, g, b = rgb
    if max(rgb) - min(rgb) < 28 and min(rgb) > 150:
        return (255, 255, 255)
    return rgb


def luz(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


# ---------------------------------------------------------------- textos

def tamanho_fonte(caminho, t, W, H):
    """tamanho da fonte para o texto original ocupar o mesmo espaço da referência.
    A largura medida pelo leitor de texto é a medida mais firme; a altura da linha serve de trava e de reserva
    para texto curto ou mal lido."""
    f100 = carrega_fonte(caminho, 100)
    linhas = [ln for ln in (t.get("linhas") or [t["texto"]]) if ln.strip()] or ["Ag"]
    h100 = max(max(1, f100.getbbox(ln)[3] - f100.getbbox(ln)[1]) for ln in linhas)
    w100 = max(max(1.0, f100.getlength(ln) + float(t.get("espaco") or 0) * 100 * max(0, len(ln) - 1)) for ln in linhas)
    # a caixa do leitor de texto tem folga: a letra ocupa ~70% da altura dela (medido em reels com legenda)
    s_h = 100 * (float(t["altura_linha"]) * H * 0.7) / h100
    larg = float((t.get("caixa") or {}).get("largura") or 0) * W
    letras = sum(ch.isalnum() for ch in "".join(linhas))
    if t.get("tamanho") == "altura":
        # bloco de palavras com a mesma letra (cartão, lista): todas no mesmo tamanho, pela altura da linha medida com
        # a altura cheia da fonte ("Hg"), não da palavra ("work" não tem perna nem haste e sairia maior)
        hg = max(1, f100.getbbox("Hg")[3] - f100.getbbox("Hg")[1])
        return max(10, int(round(100 * (float(t["altura_linha"]) * H * 0.7) / hg)))
    if larg > 0 and letras >= 4 and float(t.get("confianca") or 0) >= 0.8:
        s = 100 * larg * 0.97 / w100
        s = min(max(s, 0.8 * s_h), 1.2 * s_h)
    else:
        s = s_h
    return max(10, int(round(s)))


def quebra(texto, fnt, larg_max):
    linhas = []
    for par in texto.split("\n"):
        palavras, atual = par.split(), ""
        for p in palavras:
            teste = (atual + " " + p).strip()
            if fnt.getlength(teste) <= larg_max or not atual:
                atual = teste
            else:
                linhas.append(atual)
                atual = p
        linhas.append(atual)
    return [ln for ln in linhas if ln.strip()] or [""]



def _chave_palavra(w):
    return "".join(ch for ch in w.lower() if ch.isalnum())


def _render_texto(t, linhas, tam, fnt, W, letras=None):
    """desenha as linhas (com destaque por palavra, caixa atrás, contorno e sombra) e devolve a imagem inteira."""
    cor = clareia(cor_rgb(t.get("cor")))
    contorno = cor_rgb(t["contorno"], None) if t.get("contorno") else None
    # contorno medido muito parecido com a cor do texto é só serrilhado da compressão: não desenha
    if contorno and abs(luz(contorno) - luz(cor)) < 90:
        contorno = None
    if t.get("contorno_forcar") and t.get("contorno"):
        contorno = cor_rgb(t["contorno"], (0, 0, 0))
    esp = max(1, round(tam * 0.06)) if contorno else 0
    destaque = {_chave_palavra(d["palavra"]): cor_rgb(d.get("cor"), cor)
                for d in (t.get("destaques") or []) if isinstance(d, dict) and d.get("palavra")}
    fundo = cor_rgb(t["fundo"], None) if isinstance(t.get("fundo"), str) else None
    sombra = t.get("sombra")
    padx, pady = (round(tam * 0.45), round(tam * 0.22)) if fundo else (0, 0)
    som = max(2, round(tam * 0.07)) if sombra else 0
    passo = round(tam * 1.22)
    trk = float(t.get("espaco") or 0) * tam   # espaço entre letras medido na referência (negativo = letras juntas)
    comp = lambda s_: fnt.getlength(s_) + trk * max(0, len(s_) - 1) if trk else fnt.getlength(s_)  # noqa: E731
    larguras = [comp(ln) for ln in linhas]
    w = int(max(larguras) + 2 * esp + 8 + 2 * padx + 3 * som)
    h = int(passo * (len(linhas) - 1) + tam * 1.25 + 2 * esp + 8 + 2 * pady + 3 * som)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if fundo:
        ImageDraw.Draw(img).rounded_rectangle([som, som, w - 2 * som - 1, h - 2 * som - 1], radius=round(tam * 0.22),
                                              fill=fundo + (255,))
    camada = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    resta = letras if letras is not None else 10 ** 9
    for i, ln in enumerate(linhas):
        x = (w - 2 * som - larguras[i]) / 2 + som
        y = 4 + esp + pady + som + i * passo
        for pedaco in re.findall(r"\S+\s*", ln):
            mostra = pedaco[:max(0, resta)]
            resta -= len(pedaco)
            c = destaque.get(_chave_palavra(pedaco), cor)
            if mostra.strip():
                if trk:
                    xc = x
                    for ch in mostra:
                        d.text((xc, y), ch, font=fnt, fill=c + (255,), stroke_width=esp,
                               stroke_fill=(contorno + (255,)) if contorno else None)
                        xc += fnt.getlength(ch) + trk
                else:
                    d.text((x, y), mostra, font=fnt, fill=c + (255,), stroke_width=esp,
                           stroke_fill=(contorno + (255,)) if contorno else None)
            x += comp(pedaco) + (trk if trk else 0)
    if sombra:
        sc = cor_rgb(sombra, (0, 0, 0)) if isinstance(sombra, str) else (0, 0, 0)
        a = camada.getchannel("A").point(lambda v: int(v * 0.65))
        s_img = Image.new("RGBA", (w, h), sc + (0,))
        s_img.putalpha(a)
        s_img = s_img.filter(ImageFilter.GaussianBlur(max(1, tam * 0.05)))
        img.alpha_composite(s_img, (som, som))
    img.alpha_composite(camada)
    return img


def img_texto(t, texto, W, H, caminho_fonte, letras=None):
    """desenha o texto numa imagem transparente justa e devolve (imagem, centro em pixels).
    letras: quantas letras aparecem (máquina de escrever); as outras ocupam o lugar sem aparecer."""
    tam = tamanho_fonte(caminho_fonte, t, W, H)
    fnt = carrega_fonte(caminho_fonte, tam)
    # bloco de várias linhas na referência: quebra na mesma largura, para o texto novo ficar com o mesmo desenho
    n_orig = len([ln for ln in (t.get("linhas") or [t["texto"]]) if ln.strip()])
    larg_caixa = float((t.get("caixa") or {}).get("largura") or 0) * W
    larg_max = min(W * 0.92, larg_caixa * 1.05) if n_orig >= 2 and larg_caixa > W * 0.2 else W * 0.92
    linhas = quebra(texto, fnt, larg_max)
    cheia = _render_texto(t, linhas, tam, fnt, W)
    bb = cheia.getbbox()
    img = cheia if letras is None else _render_texto(t, linhas, tam, fnt, W, letras)
    if bb:
        img = img.crop((max(0, bb[0] - 2), max(0, bb[1] - 2), min(img.width, bb[2] + 2), min(img.height, bb[3] + 2)))
    if abs(float(t.get("inclinacao") or 0)) >= 3:
        img = img.rotate(-float(t["inclinacao"]), expand=True, resample=Image.BICUBIC)
    cx = float(t["centro"]["x"]) * W
    cy = float(t["centro"]["y"]) * H
    if t.get("alinhamento") == "esquerda" and t.get("caixa"):
        cx = float(t["caixa"]["x"]) * W + img.width / 2   # coluna alinhada à esquerda (a palavra começa no x da caixa)
    return img, (cx, cy)


ENTRADAS_ANIMADAS = {"fade", "pop", "slide", "piscar"}
SAIDAS_ANIMADAS = {"fade_out", "pop_out", "slide_out", "piscar_out"}
DESLIZE = {"de_baixo": (0, 1), "de_cima": (0, -1), "da_esquerda": (-1, 0), "da_direita": (1, 0)}
SAI_PARA = {"para_cima": (0, -1), "para_baixo": (0, 1), "para_esquerda": (-1, 0), "para_direita": (1, 0)}


def trilha_de_textos(textos, total, fps, W, H, fonte_escolhida, tmp, neg=frozenset(), prefixo="trilha", cartao=None):
    """desenha todos os textos numa trilha só: uma imagem transparente do tamanho do vídeo para cada momento em que o
    que está na tela muda (animação vira um estado por quadro), e uma lista de concat do ffmpeg com a duração de cada.
    Um overlay só no final: muitos overlays separados travam o ffmpeg."""
    itens = []
    for t in textos:
        t0, t1 = float(t["inicio"]), min(float(t["fim"]), total)
        if t1 - t0 < 1.0 / fps:
            continue
        # legenda de reel quase sempre é negrito ou seminegrito; fonte fina só quando o traço medido é bem fino
        caminho_f = t.get("fonte") if t.get("fonte") and Path(str(t["fonte"])).exists() else \
            acha_fonte(t.get("peso") is None or t["peso"] >= 0.07, fonte_escolhida)
        if caminho_f == t.get("fonte") and t.get("fonte_indice"):
            caminho_f = f"{caminho_f}#{int(t['fonte_indice'])}"
        if t.get("fonte") and str(caminho_f).startswith(str(t["fonte"])) and t.get("fonte_variacao"):
            caminho_f = f"{caminho_f}@{t['fonte_variacao']}"
        texto = t.get("texto_novo", t["texto"])
        entrada = t.get("entrada") or "cut"
        partes = [(texto, t0, t1, None)]
        if entrada in ("reveal", "palavra"):
            pr = palavras_progressivas(texto)
            janela = float(t.get("entrada_dur") or min(0.6, (t1 - t0) / 2))
            passo = janela / max(1, len(pr))
            partes = [(x, t0 + i * passo, (t0 + (i + 1) * passo) if i < len(pr) - 1 else t1, None) for i, x in enumerate(pr)]
        elif entrada in ("maquina", "letra"):
            n_letras = len(texto.replace("\n", ""))
            janela = float(t.get("entrada_dur") or min(0.8, (t1 - t0) / 2, 0.045 * max(1, n_letras)))
            nq = max(1, int(round(janela * fps)))
            partes = []
            for k in range(nq):
                a0 = t0 + k / fps
                partes.append((texto, a0, (a0 + 1 / fps) if k < nq - 1 else t1, max(1, round(n_letras * (k + 1) / nq))))
        for j, (txt, a0, a1, letras) in enumerate(partes):
            img, (cx, cy) = img_texto(t, txt, W, H, caminho_f, letras)
            itens.append({"id": f"{t['n']}-{j}", "img": img, "cx": cx, "cy": cy, "a0": a0, "a1": a1,
                          "entrada": entrada if j == 0 else "cut",
                          "saida": (t.get("saida") or "cut_out") if j == len(partes) - 1 else "cut_out",
                          "d_in": float(t.get("entrada_dur") or 0.18) if entrada in ENTRADAS_ANIMADAS else 0.18,
                          "d_out": float(t.get("saida_dur") or 0.25),
                          "dir_in": DESLIZE.get(t.get("entrada_direcao") or "de_baixo", (0, 1)),
                          "dir_out": SAI_PARA.get(t.get("saida_direcao") or "para_cima", (0, -1)),
                          # texto claro some quase todo no quadro em negativo (na referência o negativo pega o texto
                          # junto e o branco vira fundo); texto de cor continua
                          "obedece_neg": luz(clareia(cor_rgb(t.get("cor")))) > 170 and not t.get("ignora_negativo"),
                          # palavra do cartão anda junto com a caixa da foto, a "folga" medida à direita dela
                          "segue": (cartao, cx - img.width / 2, cartao(a0)[1]) if cartao and t.get("no_cartao") else None})
    if not itens:
        return None, 0
    nq = int(round(total * fps))
    estados = []   # (chave, inicio_quadro)
    for f in range(nq):
        tt = f / fps
        chave = []
        for it in itens:
            if not (it["a0"] - 1e-6 <= tt < it["a1"] - 1e-6):
                continue
            p_in = 1.0
            if it["entrada"] in ENTRADAS_ANIMADAS:
                p_in = min(1.0, (tt - it["a0"]) / it["d_in"])
            p_out = 1.0
            if it["saida"] in SAIDAS_ANIMADAS:
                p_out = min(1.0, (it["a1"] - tt) / it["d_out"])
            mov = (0, 0)
            if it["segue"]:
                fn_, x_esq, y0_ = it["segue"]
                bx_, by_ = fn_(tt)
                mov = (int(round(bx_ * W - x_esq)), int(round((by_ - y0_) * H)))
            chave.append((it["id"], round(p_in, 3), round(p_out, 3), bool(it["obedece_neg"] and f in neg), mov))
        chave = tuple(chave)
        if not estados or estados[-1][0] != chave:
            estados.append((chave, f))
    por_id = {it["id"]: it for it in itens}
    linhas = []
    for k, (chave, f0) in enumerate(estados):
        f1 = estados[k + 1][1] if k + 1 < len(estados) else nq
        tela = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for iid, p_in, p_out, no_neg, mov in chave:
            it = por_id[iid]
            img = it["img"]
            esc, dx, dy = 1.0, float(mov[0]), float(mov[1])
            alfa = min(p_in if it["entrada"] == "fade" else 1.0, p_out if it["saida"] == "fade_out" else 1.0)
            if no_neg:
                alfa = min(alfa, 0.15)
            if it["entrada"] == "piscar" and p_in < 1:
                alfa = 1.0 if int(p_in * 6) % 2 == 0 else 0.0
            if it["saida"] == "piscar_out" and p_out < 1:
                alfa = 1.0 if int(p_out * 6) % 2 == 0 else 0.0
            if it["entrada"] == "pop" and p_in < 1:
                # cresce passando um pouco do tamanho e volta (como os apps fazem)
                esc = 0.5 + 0.62 * p_in if p_in < 0.8 else 1.0 + 0.12 * (1 - p_in) / 0.2
            if it["saida"] == "pop_out" and p_out < 1:
                esc = min(esc, 0.5 + 0.5 * p_out)
            if it["entrada"] == "slide" and p_in < 1:
                resta = (1 - p_in) ** 3   # chega rápido e assenta devagar
                dx += it["dir_in"][0] * W * 0.08 * resta
                dy += it["dir_in"][1] * H * 0.04 * resta
                alfa = min(alfa, 0.3 + 0.7 * p_in)
            if it["saida"] == "slide_out" and p_out < 1:
                dx += it["dir_out"][0] * W * 0.08 * (1 - p_out)
                dy += it["dir_out"][1] * H * 0.04 * (1 - p_out)
                alfa = min(alfa, 0.3 + 0.7 * p_out)
            if alfa <= 0:
                continue
            if esc != 1.0:
                img = img.resize((max(1, round(img.width * esc)), max(1, round(img.height * esc))), Image.BICUBIC)
            if alfa < 1.0:
                a_ = img.getchannel("A").point(lambda v: int(v * max(0.0, alfa)))
                img = img.copy()
                img.putalpha(a_)
            tela.alpha_composite(img, (int(round(it["cx"] - img.width / 2 + dx)), int(round(it["cy"] - img.height / 2 + dy))))
        arq = tmp / f"{prefixo}_{k:05d}.png"
        tela.save(arq, compress_level=1)
        linhas.append(f"file '{arq.as_posix()}'\nduration {(f1 - f0) / fps:.6f}\n")
    # o concat do ffmpeg ignora a duração do último arquivo se ele não se repetir no fim
    linhas.append(f"file '{(tmp / f'{prefixo}_{len(estados) - 1:05d}.png').as_posix()}'\n")
    lista = tmp / f"{prefixo}.txt"
    lista.write_text("".join(linhas), encoding="utf-8")
    return lista, len(itens)


def palavras_progressivas(texto):
    ps = texto.replace("\n", " \n ").split(" ")
    out, acc = [], []
    for p in ps:
        if not p:
            continue
        acc.append(p)
        if p != "\n":
            out.append(" ".join(acc).replace(" \n ", "\n"))
    return out or [texto]


# ---------------------------------------------------------------- efeitos por plano

def _curva(p, curva):
    """expressão de progresso 0..1 com a curva pedida (p já é uma expressão entre 0 e 1)."""
    if curva == "suave":
        return f"(0.5-0.5*cos(PI*{p}))"
    if curva == "desacelera":
        return f"(1-pow(1-{p},2))"
    if curva == "acelera":
        return f"pow({p},2)"
    return p


def _tempos_no_plano(p):
    """"t" (no vídeo todo) manda sobre "t_no_plano" (a receita pode ter sido dividida à mão)."""
    for e in p.get("efeitos", []):
        if "t" in e:
            e["t_no_plano"] = round(float(e["t"]) - float(p["inicio"]), 4)


def filtros_do_plano(p, fps, W, H, pre, movimento, sem_efeitos, aplicados, pulados):
    """lista de filtros do ffmpeg para os efeitos de edição do plano. O vídeo do plano começa `pre` segundos antes do
    plano (sobra para a transição de entrada), então todo instante vira T = t - pre."""
    f = []
    dur = p["quadros"] / fps
    if sem_efeitos:
        return f
    T = f"(t-{pre:.4f})"
    efs = list(p.get("efeitos", []))
    tipos = {e["tipo"] for e in efs}
    tr = (p.get("transicao") or {}).get("tipo") or p.get("transicao_entrada")
    nome = lambda e: f"plano {p['n']}: {e.get('txt') or e['tipo']}"  # noqa: E731

    # 1) geometria: escala fixa (punch-in), zoom de edição, espelho, tremida de edição
    k_fixo = 1.0
    cx_f, cy_f = 0.5, 0.5
    for e in efs:
        if e["tipo"] in ("punch_in", "escala"):
            k_fixo = max(1.0, float(e.get("escala_aplicada") or e.get("valor") or 1.0))
            c = e.get("centro") or {}
            cx_f, cy_f = float(c.get("x", 0.5)), float(c.get("y", 0.5))
            aplicados.append(nome(e))
    ze = next((e for e in efs if e["tipo"] == "zoom_edicao"), None)
    zm = None
    if movimento and not ze:
        zm = next((e for e in p.get("movimento", []) if e["tipo"] in ("zoom_in", "zoom_out")), None)
    if ze or zm:
        if ze:
            de, para = float(ze.get("de") or 1.0), float(ze.get("para") or ze.get("valor") or 1.0)
            t0 = float(ze.get("t_no_plano", 0) or 0)
            d = max(1.0 / fps, float(ze.get("dur") or dur - t0))
            curva = ze.get("curva") or "linear"
            c = ze.get("centro") or {}
            cx, cy = float(c.get("x", cx_f)), float(c.get("y", cy_f))
            aplicados.append(nome(ze))
        else:
            v = float(zm["valor"])
            de, para = (1.0, max(1.01, v)) if zm["tipo"] == "zoom_in" else (1 / max(0.5, v), 1.0)
            t0, d, curva, cx, cy = 0.0, dur, "linear", 0.5, 0.5
            aplicados.append(f"plano {p['n']}: zoom digital imitando a câmera ({zm['txt']})")
        de, para = max(1.0, de * k_fixo), max(1.0, para * k_fixo)
        prog = _curva(f"clip((on/{fps:.5f}-{pre:.4f}-{t0:.4f})/{d:.4f},0,1)", curva)
        z = f"({de:.4f}+({para - de:.4f})*{prog})"
        # o "centro" medido é o ponto que fica parado na tela enquanto a imagem cresce (não o meio do quadro novo)
        f.append(f"scale={W * 2}:{H * 2},zoompan=z='{z}':d=1:s={W}x{H}:fps={fps:.5f}"
                 f":x='max(0,min(iw-iw/zoom,{cx:.4f}*(iw-iw/zoom)))':y='max(0,min(ih-ih/zoom,{cy:.4f}*(ih-ih/zoom)))'")
    elif k_fixo > 1.0:
        sw, sh = int(math.ceil(W * k_fixo / 2) * 2), int(math.ceil(H * k_fixo / 2) * 2)
        # ponto parado da ampliação (o "centro" medido no corte): fica no mesmo lugar da tela
        x = int(min(max(cx_f * (sw - W), 0), sw - W))
        y = int(min(max(cy_f * (sh - H), 0), sh - H))
        f.append(f"scale={sw}:{sh},crop={W}:{H}:{x}:{y}")
    if "espelhado" in tipos:
        f.append("hflip")
        aplicados.append(f"plano {p['n']}: espelhado")
    te = next((e for e in efs if e["tipo"] == "tremida_edicao"), None)
    tm = None
    if movimento and not te:
        tm = next((e for e in p.get("movimento", []) if e["tipo"] == "tremida"), None)
    if te or tm:
        if te:
            amp = max(2, round(float(te.get("valor") or 0.02) * W))
            t0 = float(te.get("t_no_plano", 0) or 0)
            t1 = t0 + float(te.get("dur") or 0.3)
            liga = f"between({T},{t0:.4f},{t1:.4f})"
            aplicados.append(nome(te))
        else:
            amp = max(2, round(float(tm.get("valor") or 2) * W / 360))
            liga = "1"
            aplicados.append(f"plano {p['n']}: tremida digital imitando a câmera")
        m = 2 * amp
        f.append(f"scale={W + 2 * m}:{H + 2 * m},crop={W}:{H}:x='{m}+{liga}*{amp}*sin(n*2.39)*cos(n*0.7)'"
                 f":y='{m}+{liga}*{amp}*cos(n*1.91)*sin(n*1.3+1)'")

    # 2) cor
    for e in efs:
        tp = e["tipo"]
        tl = float(e.get("t_no_plano", 0) or 0)
        if tp == "pb" and e.get("dur"):
            d = float(e["dur"])
            f.append(f"hue=s=0:enable='between({T},{tl - 0.4 / fps:.4f},{tl + d - 0.6 / fps:.4f})'")
        elif tp == "pb":
            f.append("hue=s=0")
        elif tp in ("pb_para_cor", "cor_para_pb"):
            d = max(1, int(e.get("valor") or 1)) / fps
            d = max(d, float(e.get("dur") or 0))
            if tp == "pb_para_cor":
                f.append(f"hue=s='clip(({T}-{tl - d:.4f})/{d:.4f},0,1)'")
            else:
                f.append(f"hue=s='clip(1-({T}-{tl:.4f})/{d:.4f},0,1)'")
        elif tp == "negativo":
            d = max(1.0 / fps, float(e.get("dur") or 1.0 / fps))
            liga = f"between({T},{tl - 0.4 / fps:.4f},{tl + d - 0.6 / fps:.4f})"
            s_neg = 0.0 if e.get("sem_cor") else e.get("saturacao")
            # força pelo contraste do clipe: o negativo de um clipe claro sai escuro e pisca fraco. Puxa a luz do
            # quadro invertido para a luz que o negativo tem na referência ("luz") e dá contraste
            eq_neg = None
            alvo, luz_clipe = e.get("luz"), p.get("_luz_clipe")
            if alvo is not None and luz_clipe is not None:
                br = max(-0.6, min(0.6, (float(alvo) - (255 - float(luz_clipe))) / 255))
                ct = 1.5 if (p.get("_contraste_clipe") or 50) < 45 else 1.2
                eq_neg = f"eq=brightness={br:.3f}:contrast={ct}"
            if not e.get("sem_cor") and e.get("sat_quadro") is not None and p.get("_clipe_src"):
                # a cor do quadro invertido igual à da referência (o negativo de pele vira ciano forte; a ref sai desbotada),
                # medida no quadro do clipe que cai no negativo, já com a luz acertada (escurecer sobe a saturação)
                cp_, ini_ = p["_clipe_src"]
                sn_ = sat_do_negativo(cp_, ini_ + tl, eq_neg)
                if sn_:
                    s_neg = min(1.0, float(e["sat_quadro"]) / max(0.02, sn_))
            f.append(f"negate=enable='{liga}'")
            if eq_neg:
                f.append(f"{eq_neg}:enable='{liga}'")
            if s_neg is not None:
                f.append(f"hue=s={float(s_neg):.2f}:enable='{liga}'")
        elif tp == "tingido":
            d = max(1.0 / fps, float(e.get("dur") or dur))
            # imagem em tons de uma cor só: a luz de cada ponto vira a cor do filtro (mais clara onde era claro)
            # "forca" 1 = cor pura (filtro vermelho forte), 0,5 = tingido leve (visão noturna, sépia)
            fz = min(1.0, max(0.1, float(e.get("forca") or 0.85)))
            cr, cg, cb = ((1 - fz) + fz * v / 255 * 1.35 for v in cor_rgb(e.get("cor"), (255, 0, 0)))
            m = ":".join(f"{k}{c2}={w * c1:.4f}" for k, c1 in (("r", cr), ("g", cg), ("b", cb))
                         for c2, w in (("r", 0.299), ("g", 0.587), ("b", 0.114)))
            # no quadro em negativo o filtro de cor não entra (na referência o negativo sai do quadro sem o filtro)
            fora_neg = "".join(f"*not(between({T},{float(x.get('t_no_plano', 0) or 0) - 0.4 / fps:.4f},"
                               f"{float(x.get('t_no_plano', 0) or 0) + float(x.get('dur') or 1 / fps) - 0.6 / fps:.4f}))"
                               for x in efs if x["tipo"] == "negativo")
            liga = f"between({T},{tl - 0.4 / fps:.4f},{tl + d - 0.6 / fps:.4f}){fora_neg}"
            if e.get("sombra") and e.get("luz"):
                # duas cores (duotone): a sombra vira uma cor e a luz outra, o meio é a mistura (mapa de gradiente)
                # 3 pontos: sombra, a cor do filtro no meio (é ela que domina a imagem) e luz
                s0, l0 = cor_rgb(e["sombra"], (60, 0, 0)), cor_rgb(e["luz"], (255, 220, 0))
                m0 = cor_rgb(e.get("cor"), tuple((x + y) // 2 for x, y in zip(s0, l0)))
                lut = ":".join(f"{k}='if(lt(val,128),{a_}+({m_ - a_})*val/128,{m_}+({b_ - m_})*(val-128)/127)'"
                               for k, a_, m_, b_ in zip("rgb", s0, m0, l0))
                f.append(f"hue=s=0:enable='{liga}',lutrgb={lut}:enable='{liga}'")
            else:
                f.append(f"colorchannelmixer={m}:enable='{liga}'")
        elif tp == "rampa_saturacao" and e.get("pontos") and len(e["pontos"]) >= 2:
            # a mesma curva de saturação da referência, ponto a ponto (interpolação linear entre os pontos)
            pts = [(float(x) + 0.0, max(0.0, min(2.0, float(y)))) for x, y in e["pontos"]]
            expr = f"{pts[-1][1]:.3f}"
            for (x0, y0), (x1, y1) in reversed(list(zip(pts[:-1], pts[1:]))):
                dx = max(1e-3, x1 - x0)
                expr = f"if(lt({T},{x1:.4f}),{y0:.3f}+({y1 - y0:.3f})*({T}-{x0:.4f})/{dx:.4f},{expr})"
            f.append(f"hue=s='if(lt({T},{pts[0][0]:.4f}),{pts[0][1]:.3f},{expr})'")
        elif tp == "rampa_saturacao":
            de = float(e.get("de", 0.0) if e.get("de") is not None else 0.0)
            para = float(e.get("para", 1.0) if e.get("para") is not None else 1.0)
            d = max(1.0 / fps, float(e.get("dur") or 0.3))
            f.append(f"hue=s='{de:.3f}+({para - de:.3f})*clip(({T}-{tl:.4f})/{d:.4f},0,1)'")
        else:
            continue
        aplicados.append(nome(e))

    # 3) desfoque, glitch, RGB
    for e in efs:
        tp = e["tipo"]
        tl = float(e.get("t_no_plano", 0) or 0)
        if tp == "desfoque":
            n = max(1, int(e.get("valor") or 3))
            f.append(f"gblur=sigma={max(4, W / 100):.1f}:enable='between({T},{tl - 0.5 / fps:.4f},{tl + n / fps:.4f})'")
        elif tp == "rgb_split":
            s = max(2, round(W * 0.006))
            f.append(f"rgbashift=rh=-{s}:bh={s}")
        elif tp == "borrao_velocidade":
            d = max(1.0 / fps, float(e.get("dur") or 0.15))
            liga = f"between({T},{tl - 0.5 / fps:.4f},{tl + d - 0.5 / fps:.4f})"
            ang = int(e.get("valor") or 0)
            # rastro: a imagem corre e borra forte (borrão direcional grande + giro leve), como câmera chicoteando
            r = max(30, round(W / 9))
            f.append(f"dblur=angle={ang}:radius={r}:enable='{liga}',dblur=angle={(ang + 35) % 180}:radius={r // 2}:enable='{liga}'")
        elif tp == "glitch" and e.get("modo") == "fita":
            d = max(1.0 / fps, float(e.get("dur") or 0.3))
            liga = f"between({T},{tl - 0.5 / fps:.4f},{tl + d - 0.5 / fps:.4f})"
            fx = round(W * 0.012)
            # fita rasgando: a tela em 3 faixas que rolam na vertical; cada faixa pula de lado e de altura a cada
            # quadro (pedaços da imagem fora do lugar), com uma faixa grossa de chiado colorido em cada emenda, canais
            # de cor separados (a cor sangra) e contraste alto de fita gasta
            yy = "mod(Y+N*H*0.137,H)"
            fb = f"floor({yy}/(H/3))"
            amp_ = min(0.5, max(0.08, float(e.get("amplitude") or 0.25)))
            off = f"(W*{amp_:.3f}*2.0*sin({fb}*7.13+N*1.71))"   # pico 2x a amplitude medida (o meio dela fica perto)
            voff = f"(H*0.18*sin({fb}*3.1+N*2.3))"   # a faixa mostra outro pedaço da imagem (pula de altura também)
            pb_ = bool(e.get("sem_cor"))
            # fita em preto e branco (r10): faixa de chiado mais larga (1/11 da altura) e estourada de branco
            chiado = f"lt(mod({yy},H/3),H/{11 if pb_ else 20})"
            # chiado em linhas: cada linha fina (1/160 da altura) e cada pedaço dela (1/45 da largura) com um valor
            # sorteado por quadro, como a fita perdendo o sinal
            sorteio = "floor(Y/(H/160))*131+floor(X/(W/45))"
            ruido_ = "mod(abs(sin(({s_})*12.9898+N*7.13+{k_}*1.7)*43758.5453),1)"
            # P&B: o mesmo sorteio nos 3 canais (chiado branco e preto, como na ref), mais branco que preto
            valor_ = (lambda sem: f"255*gt({ruido_.format(s_=sorteio, k_=1)},0.3)") if pb_ else \
                (lambda sem: f"255*{ruido_.format(s_=sorteio, k_=sem)}")
            px = lambda c, dx, sem: (f"if({chiado},{valor_(sem)},"  # noqa: E731
                                     f"{c}(mod(X+{off}+{dx}+W,W),clip(Y+{voff},0,H-1)))")
            satf = "0" if e.get("sem_cor") else "0.6"   # fita em preto e branco: só o chiado guarda cor
            f.append(f"eq=saturation={satf}:contrast={2.4 if pb_ else 1.35}:brightness={0.1 if pb_ else 0}:enable='{liga}',"
                     f"format=gbrp,geq=r='{px('r', fx, 1)}':g='{px('g', 0, 2)}':b='{px('b', -fx, 3)}':enable='{liga}',"
                     f"noise=alls=25:allf=t:enable='{liga}',format=yuv420p")
        elif tp == "glitch":
            s = max(4, round(W * 0.018))
            d = max(1.0 / fps, float(e.get("dur") or 0.15))
            liga = f"between({T},{tl - 0.5 / fps:.4f},{tl + d:.4f})"
            m = max(4, round(W * 0.03))
            # canais separados, ruído, cor piscando e a imagem pulando de lado (fita ou sinal digital falhando)
            f.append(f"rgbashift=rh=-{s}:bh={s}:gv={s // 2}:enable='{liga}',noise=alls=45:allf=t:enable='{liga}',"
                     f"eq=brightness='if({liga},0.35*gt(sin(n*4.3),0.75),0)':eval=frame,"
                     f"hue=h='if({liga},70*sin(n*2.7),0)':s='if({liga},1.6,1)',"
                     f"scale={W + 2 * m}:{H},crop={W}:{H}:x='{m}+if({liga},{m}*sin(n*5.1)*gt(sin(n*1.7),0.2),0)':y=0")
        else:
            continue
        aplicados.append(nome(e))

    # 4) camadas por cima: barras, vinheta, grão
    for e in efs:
        tp = e["tipo"]
        tl = float(e.get("t_no_plano", 0) or 0)
        if tp == "barras" and "barras_animadas" not in tipos:
            hb = int(round(float(e.get("valor") or 0.1) * H / 2))
            if hb <= 0:
                continue
            f.append(f"drawbox=x=0:y=0:w=iw:h={hb}:color=black:t=fill,drawbox=x=0:y=ih-{hb}:w=iw:h={hb}:color=black:t=fill")
        elif tp == "barras_animadas":
            de, para = float(e.get("de") or 0), float(e.get("para") or 0)
            d = max(1.0 / fps, float(e.get("dur") or 0.5))
            hx = f"(ih*({de:.4f}+({para - de:.4f})*clip(({T}-{tl:.4f})/{d:.4f},0,1))/2)"
            f.append(f"drawbox=x=0:y=0:w=iw:h='{hx}':color=black:t=fill,drawbox=x=0:y='ih-{hx}':w=iw:h='{hx}':color=black:t=fill")
        elif tp == "vinheta":
            v = float(e.get("valor") or 0.5)
            ang = "PI/3" if v < 0.3 else ("PI/4" if v < 0.45 else "PI/5")
            f.append(f"vignette={ang}")
        elif tp == "grao":
            if e.get("_na_fonte"):
                aplicados.append(nome(e))
                continue
            f.append(f"noise=alls={min(30, max(6, round(float(e.get('valor') or 2.5) * 5)))}:allf=t")
        else:
            continue
        aplicados.append(nome(e))

    # 5) luz: flash, entra e sai do preto ou do branco
    if tr == "flash" and not p.get("_flash_na_janela"):
        lq = max(1, int((p.get("transicao") or {}).get("largura_q") or 2))
        f.append(f"eq=brightness='if(between({T},0,{(lq - 0.5) / fps:.4f}),0.95,if(between({T},0,{(lq + 0.5) / fps:.4f}),0.2,0))':eval=frame")
        aplicados.append(f"plano {p['n']}: transição flash")
    for e in efs:
        tp = e["tipo"]
        tl = float(e.get("t_no_plano", 0) or 0)
        cor = "white" if e.get("cor") == "branco" else "black"
        if tp == "flash" and e.get("forma") in ("radial", "oval"):
            lq = max(1, int(e.get("largura_q") or 1))
            liga = f"between({T},{tl - 0.5 / fps:.4f},{tl + (lq - 0.5) / fps:.4f})"
            u = f"f{p['n']}_{len(f)}"
            if e["forma"] == "radial":
                # zoom radial: cópias cada vez mais ampliadas em volta do centro, misturadas (riscos saindo do meio),
                # clareadas e sem cor, por cima do quadro só no instante do flash
                # zoom radial contínuo em 2 etapas: 6 cópias de 1,0 a 1,25 (passo 5%) e depois 5 cópias da mistura em
                # escala geométrica 1,25x (1 a 2,44): os riscos ficam contínuos do centro até a borda, sem anéis
                a0, a1 = pre + tl - 0.5 / fps, pre + tl + (lq + 0.5) / fps
                cam = [f"split=2[{u}o][{u}z];[{u}z]trim=start={max(0.0, a0):.4f}:end={a1:.4f}[{u}t]"]
                ent = f"[{u}t]"
                for etapa, ks in enumerate(((1.0, 1.05, 1.1, 1.15, 1.2, 1.25), (1.0, 1.25, 1.5625, 1.953, 2.441))):
                    ramos = "".join(f"[{u}{etapa}z{k}]" for k in range(len(ks)))
                    cam.append(f"{ent}split={len(ks)}{ramos}")
                    for k, z in enumerate(ks):
                        sw, sh = int(math.ceil(W * z / 2) * 2), int(math.ceil(H * z / 2) * 2)
                        cam.append(f"[{u}{etapa}z{k}]scale={sw}:{sh},crop={W}:{H}[{u}{etapa}y{k}]")
                    cam.append("".join(f"[{u}{etapa}y{k}]" for k in range(len(ks))) + f"mix=inputs={len(ks)}[{u}m{etapa}]")
                    ent = f"[{u}m{etapa}]"
                cam.append(f"{ent}hue=s=0,eq=brightness=0.22:contrast=1.15[{u}r];[{u}o][{u}r]overlay=eof_action=pass:enable='{liga}'")
                f.append(";".join(cam))
            else:
                # oval: quadro claro com o miolo estourado e a borda caindo para cinza claro, nas luzes medidas na
                # referência ("luz_miolo" e "luz_canto", 0 a 255); a elipse segue a proporção da tela
                mi = float(e.get("luz_miolo") or 251)
                ca = float(e.get("luz_canto") or 189)
                y_mi, y_ca = 16 + mi * 219 / 255, 16 + ca * 219 / 255   # vídeo em faixa de TV (16 a 235)
                r_ = "hypot((X-W/2)/(W/2),(Y-H/2)/(H/2))"
                lum = f"{y_ca:.1f}+({y_mi - y_ca:.1f})*(1-clip(({r_}-0.45)/0.9,0,1))"
                f.append(f"split=2[{u}o][{u}z];[{u}z]format=yuv420p,geq=lum='{lum}':cb=128:cr=128[{u}r];"
                         f"[{u}o][{u}r]overlay=enable='{liga}'")
        elif tp == "flash":
            # clarão com a largura medida (padrão 1 quadro), meia luz fraca nas bordas
            lq = max(1, int(e.get("largura_q") or 1))
            f.append(f"eq=brightness='if(between({T},{tl - 0.5 / fps:.4f},{tl + (lq - 0.5) / fps:.4f}),0.95,"
                     f"if(between({T},{tl - 1.5 / fps:.4f},{tl + (lq + 0.5) / fps:.4f}),0.2,0))':eval=frame")
        elif tp == "fade_in":
            n = max(1, int(e.get("valor") or round(0.3 * fps)))
            f.append(f"fade=t=in:st={pre:.4f}:d={n / fps:.4f}:color={cor}")
        elif tp == "fade_out":
            n = max(1, int(e.get("valor") or round(0.3 * fps)))
            f.append(f"fade=t=out:st={pre + max(0, dur - n / fps):.4f}:d={n / fps:.4f}:color={cor}")
        else:
            continue
        aplicados.append(nome(e))

    feitos = {"punch_in", "escala", "zoom_edicao", "espelhado", "tremida_edicao", "pb", "pb_para_cor", "cor_para_pb",
              "rampa_saturacao", "desfoque", "rgb_split", "glitch", "barras", "barras_animadas", "vinheta", "grao",
              "flash", "fade_in", "fade_out", "tela_preta", "congelado", "velocidade", "tela_dividida", "negativo", "tingido",
              "borrao_velocidade", "cartao", "silhueta", "fundo_liso"}
    for e in efs:
        if e["tipo"] not in feitos:
            pulados.append(f"plano {p['n']}: {e.get('txt') or e['tipo']}")
    return f


def partes_de_velocidade(p, dur, fps=None):
    """mesmas partes, com as bordas presas na grade de quadros (senão o arredondamento desloca o congelado)."""
    out = _partes(p, dur)
    if not fps:
        return out
    q, acc, res = 0, 0.0, []
    for d, f in out:
        acc += d
        q1 = int(round(acc * fps))
        if q1 > q:
            res.append(((q1 - q) / fps, f))
            q = q1
    return res or out


def _partes(p, dur):
    """trechos do plano com a velocidade de cada um: [(duração na saída, fator)]. fator 1 = normal, 0.5 = câmera
    lenta, 2 = rápido, 0 = congelado, negativo = de trás para a frente."""
    vel = p.get("velocidade")
    if isinstance(vel, list) and vel:
        out, ant = [], 0.0
        for v in vel:
            ate = min(dur, float(v.get("ate", dur)))
            if ate > ant + 1e-6:
                out.append((ate - ant, float(v.get("fator", 1.0))))
                ant = ate
        if ant < dur - 1e-6:
            out.append((dur - ant, float(vel[-1].get("fator", 1.0))))
        return out
    cong = [e for e in p.get("efeitos", []) if e["tipo"] == "congelado" and e.get("dur")]
    if cong:
        out, ant = [], 0.0
        for e in sorted(cong, key=lambda e: float(e.get("t_no_plano", 0) or 0)):
            t0 = max(ant, float(e.get("t_no_plano", 0) or 0))
            t1 = min(dur, t0 + float(e["dur"]))
            if t0 > ant:
                out.append((t0 - ant, 1.0))
            if t1 > t0:
                out.append((t1 - t0, 0.0))
            ant = t1
        if ant < dur:
            out.append((dur - ant, 1.0))
        return out
    return [(dur, 1.0)]


def consumo(partes):
    return sum(abs(f) * d for d, f in partes)


# ---------------------------------------------------------------- transições

MISTURA = {"dissolve", "fade", "wipe", "slide", "glitch"}                    # os dois planos aparecem juntos (xfade)
ESCONDE_CORTE = {"zoom", "spin", "blur", "shake", "flash", "whip"}           # o efeito esconde um corte seco
JANELA_PADRAO = {"dissolve": 0.33, "fade": 0.33, "flash": 0.2, "wipe": 0.33, "slide": 0.3, "whip": 0.2, "glitch": 0.2,
                 "zoom": 0.27, "spin": 0.3, "blur": 0.3, "shake": 0.27}


def xfade_disponiveis():
    o = subprocess.run(["ffmpeg", "-hide_banner", "-h", "filter=xfade"], capture_output=True, text=True).stdout
    return set(re.findall(r"^\s+([a-z]+)\s+-?\d+\s", o, re.M))


def nome_xfade(tr, xf):
    tipo, dr, modo = tr["tipo"], tr.get("direcao"), tr.get("modo")
    dr = dr if dr in ("left", "right", "up", "down") else None
    if tipo == "dissolve":
        return "fade"
    if tipo == "fade":
        return "fadewhite" if tr.get("via") == "white" else "fadeblack"
    if tipo == "flash":
        return "fadewhite"
    if tipo == "wipe":
        if tr.get("direcao") == "center_out":
            return "circleopen" if "circleopen" in xf else "fade"
        if tr.get("direcao") == "edges_in":
            return "circleclose" if "circleclose" in xf else "fade"
        return f"wipe{dr or 'left'}"
    if tipo in ("slide", "whip"):
        base = {"cover": "cover", "reveal": "reveal"}.get(modo, "slide") if tipo == "slide" else "slide"
        nome = f"{base}{dr or 'left'}"
        return nome if nome in xf else f"slide{dr or 'left'}"
    if tipo == "glitch":
        return "fade"
    return "fade"


def grafo_transicao(tr, na, nb, W, H, fps, fps_r, xf):
    """filter_complex que junta [0:v] (sobra do plano que sai, na quadros) e [1:v] (começo do plano que entra, nb
    quadros) e grava [v]. Para as transições de mistura na = nb = tamanho da janela; nas que escondem um corte,
    [0:v] é o fim do plano anterior e [1:v] o começo do seguinte."""
    tipo = tr["tipo"]
    prep = f"setpts=PTS-STARTPTS,fps={fps_r},settb=AVTB,format=yuv420p"
    D = na / fps
    if tipo in MISTURA:
        xn = nome_xfade(tr, xf)
        a, b = f"[0:v]{prep}", f"[1:v]{prep}"
        extra = ""
        if tipo == "whip":
            ang = 90 if tr.get("direcao") in ("up", "down") else 0
            r = max(12, round(W / 18))
            a += f",dblur=angle={ang}:radius={r}:enable='gte(t,{D * 0.25:.4f})'"
            b += f",dblur=angle={ang}:radius={r}:enable='lte(t,{D * 0.75:.4f})'"
        if tipo == "glitch":
            s = max(4, round(W * 0.02))
            extra = (f",rgbashift=rh=-{s}:bh={s}:gv={s // 2},noise=alls=40:allf=t,"
                     f"scale={W + 2 * s}:{H},crop={W}:{H}:x='{s}+{s}*sin(n*3.7)*mod(n,2)':y=0")
        return f"{a}[a];{b}[b];[a][b]xfade=transition={xn}:duration={D:.4f}:offset=0{extra},format=yuv420p[v]"
    # esconde um corte: parte A com o efeito subindo, parte B com o efeito descendo, emendadas
    DA, DB = na / fps, nb / fps
    if tipo == "whip":
        # chicote: a câmera "vira" rápido. Nos poucos quadros do borrão a imagem desliza forte para o lado (sem
        # ampliar: o tamanho fica o mesmo do plano), o plano que sai acelerando e o que entra freando, com borrão de
        # movimento. A borda que fica descoberta repete a última coluna (vira rastro no borrão), sem dar a volta na tela
        # (não aparece cópia dobrada). "right": a imagem corre para a direita
        dr = tr.get("direcao") or "right"
        horiz = dr in ("left", "right")
        sinal = 1 if dr in ("right", "down") else -1
        r = max(24, round((W if horiz else H) / 10))
        ang = 0 if horiz else 90
        da = f"({sinal}*0.38*pow((N+1)/{max(1, na)},1.5))"
        db = f"({-sinal}*0.38*pow(max(0,1-(N+1)/{max(1, nb)}),1.5))"
        if horiz:
            ex = lambda d: f"p(clip(X-{d}*W,0,W-1),Y)"  # noqa: E731
        else:
            ex = lambda d: f"p(X,clip(Y-{d}*H,0,H-1))"  # noqa: E731
        fa = f"geq=lum='{ex(da)}':cb='{ex(da)}':cr='{ex(da)}',dblur=angle={ang}:radius={r}"
        fb = f"geq=lum='{ex(db)}':cb='{ex(db)}':cr='{ex(db)}',dblur=angle={ang}:radius={r}"
    elif tipo == "flash":
        # flash: estouro branco em volta do corte com a largura medida na referência ("largura_q", em quadros);
        # metade no fim do plano que sai, metade no começo do que entra, e 1 quadro de meia luz em cada borda
        lq = max(1, int(tr.get("largura_q") or round((na + nb) / 2)))
        la, lb = (lq + 1) // 2, lq // 2
        fa = (f"eq=brightness='if(gte(n,{na - la}),0.95,if(gte(n,{na - la - 1}),0.2,0))':eval=frame")
        fb = (f"eq=brightness='if(lt(n,{lb}),0.95,if(lt(n,{lb + 1}),0.2,0))':eval=frame")
    elif tipo == "zoom":
        sai = tr.get("direcao") in ("out",)
        if not sai:
            fa = (f"scale=w='trunc({W}*(1+0.9*pow(t/{DA:.4f},2))/2)*2':h=-2:eval=frame,crop={W}:{H},"
                  f"gblur=sigma=6:enable='gte(t,{DA * 0.4:.4f})'")
            fb = (f"scale=w='trunc({W}*(1+0.9*pow(1-t/{DB:.4f},2))/2)*2':h=-2:eval=frame,crop={W}:{H},"
                  f"gblur=sigma=6:enable='lte(t,{DB * 0.6:.4f})'")
        else:
            fa = (f"scale=w='trunc({W}*(1.9-0.9*t/{DA:.4f})/2)*2':h=-2:eval=frame,crop={W}:{H},"
                  f"gblur=sigma=6:enable='gte(t,{DA * 0.4:.4f})'")
            fb = (f"scale=w='trunc({W}*(1+0.9*pow(1-t/{DB:.4f},2))/2)*2':h=-2:eval=frame,crop={W}:{H}")
    elif tipo == "spin":
        sinal = -1 if tr.get("direcao") in ("ccw", "left") else 1
        esc = f"scale={round(W * 1.6 / 2) * 2}:{round(H * 1.6 / 2) * 2}"
        fa = f"{esc},rotate=a='{sinal}*PI/2*pow(t/{DA:.4f},2)':ow={W}:oh={H},gblur=sigma=5:enable='gte(t,{DA * 0.5:.4f})'"
        fb = f"{esc},rotate=a='{-sinal}*PI/2*pow(1-t/{DB:.4f},2)':ow={W}:oh={H},gblur=sigma=5:enable='lte(t,{DB * 0.5:.4f})'"
    elif tipo == "blur":
        fa = f"scale=w='trunc(max(16,{W}*(1-0.94*t/{DA:.4f}))/2)*2':h=-2:eval=frame,scale={W}:{H}"
        fb = f"scale=w='trunc(max(16,{W}*(0.06+0.94*t/{DB:.4f}))/2)*2':h=-2:eval=frame,scale={W}:{H}"
    else:   # shake
        m = max(6, round(W * 0.035))
        jit = f"scale={W + 2 * m}:{H + 2 * m},crop={W}:{H}:x='{m}+{m}*sin(n*2.39)*cos(n*0.7)':y='{m}+{m}*cos(n*1.91)'"
        fa, fb = jit, jit
    return (f"[0:v]{prep},{fa},setsar=1,format=yuv420p[a];[1:v]{prep},{fb},setsar=1,format=yuv420p[b];"
            f"[a][b]concat=n=2:v=1:a=0,format=yuv420p[v]")


def janelas(R, fps, sem_transicoes, relatorio, xf=None):
    """quadros (inicio, fim) da janela de cada transição de entrada, no tempo do vídeo final. A janela de uma
    transição de mistura cobre os dois planos; a de uma que esconde corte também (metade de cada lado)."""
    planos = R["planos"]
    q0s, acc = [], 0
    for p in planos:
        q0s.append(acc)
        acc += int(p["quadros"])
    out = [None] * len(planos)
    if sem_transicoes:
        return q0s, out
    fim_ant = 0
    for i, p in enumerate(planos):
        if i == 0:
            continue
        tr = dict(p.get("transicao") or {"tipo": p.get("transicao_entrada") or "cut"})
        tr["tipo"] = tr.get("tipo") or p.get("transicao_entrada") or "cut"
        if tr["tipo"] not in MISTURA | ESCONDE_CORTE:
            continue
        if tr["tipo"] in MISTURA and xf is not None and not xf:
            relatorio["efeitos_nao_feitos"].append(f"plano {p['n']}: transição {tr['tipo']} (o ffmpeg instalado é antigo e "
                                                   f"não tem o filtro xfade; saiu corte seco)")
            continue
        q0 = q0s[i]
        rel = q0s[0] - int(planos[0].get("quadro_inicio", 0))   # receita pode não começar no quadro 0
        a = int(round(float(tr.get("inicio", p["inicio"])) * fps)) + rel
        z = int(round(float(tr.get("fim", p["inicio"])) * fps)) + rel
        estimada = False
        # janela mínima para o efeito aparecer (o detector mede o chicote só pelos quadros mais borrados)
        minimo = {"whip": 2, "zoom": 6, "spin": 6, "glitch": 4}.get(tr["tipo"], 3)
        if tr["tipo"] == "whip":
            # chicote: a janela é a largura do borrão ("largura_q", quadros), metade de cada lado do corte
            n_w = max(2, int(tr.get("largura_q") or max(2, z - a)))
            a, z = q0 - (n_w + 1) // 2, q0 + n_w // 2
            if tr.get("quadros_antes") is not None:
                # o borrão fica do lado medido (no r04 o chicote é todo no plano que entra); 1 quadro de cada lado no mínimo
                qa_ = min(max(1, int(tr["quadros_antes"])), n_w - 1)
                a, z = q0 - qa_, q0 + (n_w - qa_)
        if z - a < minimo:
            if tr["tipo"] == "flash":
                continue   # flash de 1 ou 2 quadros: vira clarão no começo do plano
            n = max(4, int(round(JANELA_PADRAO.get(tr["tipo"], 0.3) * fps)))
            a, z = q0 - n // 2, q0 + (n - n // 2)
            estimada = True
        # quadro congelado colado no corte manda: a transição não pode mexer nos quadros parados (na referência eles
        # estão parados). Encolhe o lado do congelado e passa o tamanho para o outro lado
        if tr["tipo"] in ESCONDE_CORTE | MISTURA:
            def cong(pl, fim):
                out = 0
                for e in pl.get("efeitos", []):
                    if e["tipo"] != "congelado" or e.get("t_no_plano") is None:
                        continue
                    t0 = float(e["t_no_plano"]); t1 = t0 + float(e.get("dur") or 0)
                    dur_p = int(pl["quadros"]) / fps
                    if not fim and t0 <= 2 / fps:
                        out = max(out, int(round(t1 * fps)))
                    if fim and t1 >= dur_p - 2 / fps:
                        out = max(out, int(round((dur_p - t0) * fps)))
                return out
            cb, ca = cong(p, False), cong(planos[i - 1], True)
            if cb and z - q0 > 1:
                extra = z - q0 - 1
                z, a = q0 + 1, a - extra
            if ca and q0 - a > 1:
                extra = q0 - a - 1
                a, z = q0 - 1, z + extra
        # a janela tem que conter o corte, não invadir a transição anterior e deixar 1 quadro de cada plano
        a = max(a, fim_ant, q0s[i - 1] + 1)
        z = min(z, q0 + int(p["quadros"]) - 1)
        a, z = min(a, q0), max(z, q0)
        if tr["tipo"] in ESCONDE_CORTE and (q0 - a < 1 or z - q0 < 1):
            continue
        if z - a < 2:
            continue
        out[i] = {"a": a, "z": z, "tr": tr, "estimada": estimada}
        fim_ant = z
        if tr["tipo"] == "flash":
            p["_flash_na_janela"] = True
        if estimada:
            relatorio["avisos"].append(f"plano {p['n']}: a receita não diz quanto dura a transição {tr['tipo']}; usei {(z - a) / fps:.2f} s")
    return q0s, out


# ---------------------------------------------------------------- principal

def main():
    ap = argparse.ArgumentParser(description="Monta um rascunho seguindo a receita.")
    ap.add_argument("--receita", required=True)
    ap.add_argument("--clipes", nargs="+", required=True)
    ap.add_argument("--mapa")
    ap.add_argument("--textos")
    ap.add_argument("--sem-textos", action="store_true")
    ap.add_argument("--todos-os-textos", action="store_true")
    ap.add_argument("--musica")
    ap.add_argument("--musica-inicio", type=float, default=0.0)
    ap.add_argument("--movimento", action="store_true")
    ap.add_argument("--sem-efeitos", action="store_true")
    ap.add_argument("--sem-conferir", action="store_true", help="não confere texto gravado e troca brusca nos clipes")
    ap.add_argument("--sem-transicoes", action="store_true")
    ap.add_argument("--fonte")
    ap.add_argument("-o", "--saida")
    a = ap.parse_args()

    rec_path = Path(a.receita).resolve()
    R = json.loads(rec_path.read_text(encoding="utf-8"))
    ref = R["ref"]
    W = int(ref["largura"]) // 2 * 2
    H = int(ref["altura"]) // 2 * 2
    fps_r = ref.get("fps_racional") or str(ref["fps"])
    n_, d_ = (fps_r.split("/") + ["1"])[:2]
    fps = float(n_) / float(d_ or 1)
    if fps > 60:
        fps_r, fps = "60", 60.0
    saida = Path(a.saida).resolve() if a.saida else rec_path.parent / "montagem" / "rascunho.mp4"
    saida.parent.mkdir(parents=True, exist_ok=True)
    if a.fonte and not Path(a.fonte).exists():
        raise SystemExit(f"montar.py: não achei a fonte {a.fonte}")

    clipes = lista_clipes(a.clipes)
    duracoes = {c: duracao(c) for c in clipes}
    # confere os clipes antes: texto já gravado na imagem, troca brusca de imagem (clipes.py; o resultado fica em cache)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import clipes as clipes_mod
    conferidos = {}
    if not a.sem_conferir:
        try:
            print("conferindo os clipes (texto já gravado, troca brusca de imagem)...")
            conferidos = clipes_mod.confere_varios([c for c in clipes if c.suffix.lower() in VIDEO_EXT])
        except Exception as exc:  # noqa: BLE001
            print(f"aviso: não consegui conferir os clipes ({exc}); sigo sem pular trecho")
            conferidos = {}
    mapa = json.loads(Path(a.mapa).read_text(encoding="utf-8")) if a.mapa else {}
    enc = codificador()
    # pedaços intermediários sem quadros B: assim a emenda (concat sem recodificar) não desloca nenhum quadro
    enc_meio = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-bf", "0"] if enc[1] == "libx264" else enc
    xf = xfade_disponiveis()
    tmp = Path(tempfile.mkdtemp(prefix="recriar-video-"))
    relatorio = {"receita": str(rec_path), "saida": str(saida), "planos": [], "transicoes_aplicadas": [],
                 "efeitos_aplicados": [], "efeitos_nao_feitos": [], "avisos": []}
    planos = R["planos"]
    for p_ in planos:
        _tempos_no_plano(p_)
    q0s, jan = janelas(R, fps, a.sem_transicoes, relatorio, xf)
    total_q = sum(int(p["quadros"]) for p in planos)
    usado = {}   # clipe -> segundos já usados
    k_clipe = 0
    segs = []    # (arquivo, quadro do vídeo final em que o segmento começa)
    ant_info = None
    try:
        for i, p in enumerate(planos):
            nq = int(p["quadros"])
            dur = nq / fps
            q0 = q0s[i]
            pre_q = (q0 - jan[i]["a"]) if jan[i] else 0
            pos_q = (jan[i + 1]["z"] - (q0 + nq)) if i + 1 < len(planos) and jan[i + 1] else 0
            pre, pos = pre_q / fps, pos_q / fps
            n_seg = pre_q + nq + pos_q
            aplicados, pulados = [], []
            efs = p.get("efeitos", [])
            tipos = {e["tipo"] for e in efs}
            tr_tipo = (p.get("transicao") or {}).get("tipo") or p.get("transicao_entrada")
            if i > 0 and tr_tipo not in (None, "start", "cut", "jump") and not jan[i] and tr_tipo != "flash":
                if a.sem_transicoes or tr_tipo not in MISTURA | ESCONDE_CORTE:
                    relatorio["efeitos_nao_feitos"].append(f"plano {p['n']}: transição {tr_tipo} (saiu corte seco; faça no editor)")
            seg = tmp / f"seg_{p['n']:03d}.mp4"
            tela_preta = "tela_preta" in tipos and not a.sem_efeitos
            partes = partes_de_velocidade(p, dur, fps) if not a.sem_efeitos else [(dur, 1.0)]
            precisa = pre + consumo(partes) + pos
            if any(f_ != 1.0 for _, f_ in partes):
                aplicados.append(f"plano {p['n']}: velocidade " + " / ".join(
                    f"{d_:.2f} s a {'congelado' if f_ == 0 else ('%gx' % f_)}" for d_, f_ in partes))
            if tela_preta:
                # tela de uma cor só (preta por padrão; "cor" muda: a tela azul de fita VHS, um cartão branco)
                tp_cor = next((e.get("cor") for e in efs if e["tipo"] == "tela_preta" and e.get("cor")), None)
                c_ = "0x%02x%02x%02x" % cor_rgb(tp_cor, (0, 0, 0))
                cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={c_}:s={W}x{H}:r={fps_r}"]
                info = {"plano": p["n"], "clipe": "(tela preta)" if not tp_cor else f"(tela {tp_cor})", "inicio": 0}
                # a tela de cor também recebe os efeitos (um negativo na tela preta vira um quadro branco)
                f_tp = filtros_do_plano(p, fps, W, H, pre, False, a.sem_efeitos, aplicados, pulados)
                fc = f"[0:v]trim=end_frame={n_seg},setpts=PTS-STARTPTS," + ",".join(f_tp + ["format=yuv420p"]) + "[v]"
            else:
                m = mapa.get(str(p["n"])) or {}
                if m.get("clipe"):
                    cp = Path(m["clipe"]).expanduser()
                    if not cp.is_absolute():
                        cand = [c for c in clipes if c.name == cp.name]
                        cp = cand[0] if cand else (rec_path.parent / cp)
                    if not cp.exists():
                        raise SystemExit(f"montar.py: o mapa pede {cp}, que não existe")
                    duracoes.setdefault(cp, duracao(cp))
                    ini = float(m.get("inicio", pre))
                    inf_m = conferidos.get(str(cp))
                    if inf_m and not clipes_mod.livre(inf_m, ini - pre, ini + consumo(partes) + pos):
                        relatorio["avisos"].append(f"plano {p['n']}: o clipe do mapa ({cp.name}) tem texto gravado ou troca brusca "
                                                   "nesse trecho; o texto da edição pode ficar por cima")
                elif "punch_in" in tipos and ant_info and ant_info.get("arq"):
                    # punch-in: o mesmo take do plano anterior, continuando de onde parou, ampliado
                    cp = ant_info["arq"]
                    ini = ant_info["fim_src"]
                    if duracoes[cp] != float("inf") and ini + consumo(partes) + pos > duracoes[cp]:
                        ini = max(pre, duracoes[cp] - consumo(partes) - pos)
                else:
                    # próximo clipe da fila, pulando o trecho com texto gravado ou troca brusca de imagem (clipes.py);
                    # se nenhum clipe tem um trecho limpo do tamanho do plano, usa o da vez e avisa
                    escolha = None
                    for tentativa in range(len(clipes)):
                        cp_ = clipes[(k_clipe + tentativa) % len(clipes)]
                        ini_ = max(usado.get(cp_, 0.0), pre)
                        if ini_ + consumo(partes) + pos > duracoes[cp_] and duracoes[cp_] != float("inf"):
                            ini_ = min(pre, max(0.0, duracoes[cp_] - consumo(partes) - pos))
                        inf_ = conferidos.get(str(cp_))
                        # clipe com a mesma cara do plano anterior: o corte entre os dois some; tenta o próximo
                        if tentativa < len(clipes) - 1 and ant_info and ant_info.get("arq") and ant_info["arq"] != cp_ \
                                and clipes_mod.parecidos(inf_, conferidos.get(str(ant_info["arq"]))):
                            continue
                        if not inf_ or clipes_mod.livre(inf_, ini_ - pre, ini_ + consumo(partes) + pos):
                            escolha = (tentativa, cp_, ini_)
                            break
                        # tenta outro ponto do mesmo clipe
                        fim_c = duracoes[cp_] if duracoes[cp_] != float("inf") else ini_ + 30
                        x = pre
                        while x + consumo(partes) + pos <= fim_c:
                            if clipes_mod.livre(inf_, x - pre, x + consumo(partes) + pos):
                                escolha = (tentativa, cp_, x)
                                break
                            x += 0.25
                        if escolha:
                            break
                    if escolha is None:
                        cp_ = clipes[k_clipe % len(clipes)]
                        escolha = (0, cp_, max(usado.get(cp_, 0.0), pre))
                        if conferidos.get(str(cp_)):
                            relatorio["avisos"].append(f"plano {p['n']}: nenhum clipe tem trecho limpo do tamanho do plano; "
                                                       f"{cp_.name} entra com texto gravado ou troca brusca (veja clipes.py)")
                    pulo, cp, ini = escolha
                    k_clipe += 1 + pulo
                    if ini + consumo(partes) + pos > duracoes[cp] and duracoes[cp] != float("inf"):
                        ini = min(pre, max(0.0, duracoes[cp] - consumo(partes) - pos))
                fim_src = ini + consumo(partes)
                usado[cp] = fim_src + pos
                if duracoes[cp] != float("inf") and duracoes[cp] - (ini - pre) < precisa - 1e-3:
                    relatorio["avisos"].append(f"plano {p['n']}: {cp.name} é curto para este plano ({precisa:.2f} s com as sobras de "
                                               f"transição); o último quadro fica parado")
                s0 = max(0.0, ini - pre)
                faltou_antes = max(0.0, pre - ini)
                if cp.suffix.lower() in IMAGEM_EXT:
                    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", fps_r, "-t", f"{precisa + 1:.3f}", "-i", str(cp)]
                else:
                    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{s0:.3f}", "-i", str(cp)]
                base = f"scale={W}:{H}:force_original_aspect_ratio=increase:out_range=tv,crop={W}:{H},setsar=1"
                if any(e["tipo"] == "negativo" and e.get("luz") is not None for e in efs) and not a.sem_efeitos:
                    p["_luz_clipe"], p["_contraste_clipe"] = luz_do_clipe(cp, ini)
                if any(e["tipo"] == "negativo" and e.get("sat_quadro") is not None for e in efs) and not a.sem_efeitos:
                    p["_clipe_src"] = (cp, ini)   # para medir a cor do quadro invertido no instante de cada negativo
                ca = next((e for e in efs if e["tipo"] == "cartao" and e.get("caixa")), None) if not a.sem_efeitos else None
                if ca:
                    # cartão: fundo liso com o clipe dentro da caixa medida (no lugar e no tamanho da referência)
                    cx_ = ca["caixa"]
                    bw_, bh_ = max(2, int(round(cx_["largura"] * W / 2) * 2)), max(2, int(round(cx_["altura"] * H / 2) * 2))
                    bx_, by_ = int(round(cx_["x"] * W)), int(round(cx_["y"] * H))
                    c_ = "0x%02x%02x%02x" % cor_rgb(ca.get("cor"), (255, 255, 255))
                    base = (f"scale={bw_}:{bh_}:force_original_aspect_ratio=increase:out_range=tv,crop={bw_}:{bh_},"
                            f"pad={W}:{H}:{bx_}:{by_}:color={c_},setsar=1")
                    pts_ = sorted(ca.get("caixas") or [], key=lambda k_: k_["t"])
                    if len(pts_) >= 2:
                        # o cartão anda (câmera na mão): a caixa segue os pontos medidos, em linha reta entre eles
                        def trilha_(chave, tam):
                            ex = f"{pts_[-1][chave] * tam:.1f}"
                            for k0, k1 in reversed(list(zip(pts_[:-1], pts_[1:]))):
                                a0, a1 = k0["t"] - p["inicio"] + pre, k1["t"] - p["inicio"] + pre
                                ex = (f"if(lt(t,{a1:.3f}),{k0[chave] * tam:.1f}+({(k1[chave] - k0[chave]) * tam:.1f})"
                                      f"*clip((t-{a0:.3f})/{max(1e-3, a1 - a0):.3f},0,1),{ex})")
                            return ex
                        base = (f"scale={bw_}:{bh_}:force_original_aspect_ratio=increase:out_range=tv,crop={bw_}:{bh_},setsar=1[cc];"
                                f"color=c={c_}:s={W}x{H}:r={fps_r}[bg];[bg][cc]overlay=x='{trilha_('x', W)}':y='{trilha_('y', H)}'"
                                f":shortest=1,setsar=1")
                    aplicados.append(f"plano {p['n']}: {ca.get('txt') or 'cartão'}")
                td = next((e for e in efs if e["tipo"] == "tela_dividida"), None) if not a.sem_efeitos else None
                outro = None
                if td and len(clipes) > 1:
                    outro = clipes[k_clipe % len(clipes)]
                    k_clipe += 1
                    cmd += ["-ss", f"{usado.get(outro, 0.0):.3f}", "-i", str(outro)]
                    usado[outro] = usado.get(outro, 0.0) + precisa
                    pos_div = float(td.get("posicao") or 0.5)
                    if td.get("orientacao") == "horizontal":
                        h1 = int(round(H * pos_div / 2) * 2)
                        b1 = f"scale={W}:{h1}:force_original_aspect_ratio=increase:out_range=tv,crop={W}:{h1},setsar=1"
                        b2 = f"scale={W}:{H - h1}:force_original_aspect_ratio=increase:out_range=tv,crop={W}:{H - h1},setsar=1"
                        pilha = "vstack"
                    else:
                        w1 = int(round(W * pos_div / 2) * 2)
                        b1 = f"scale={w1}:{H}:force_original_aspect_ratio=increase:out_range=tv,crop={w1}:{H},setsar=1"
                        b2 = f"scale={W - w1}:{H}:force_original_aspect_ratio=increase:out_range=tv,crop={W - w1}:{H},setsar=1"
                        pilha = "hstack"
                    aplicados.append(f"plano {p['n']}: tela dividida com {outro.name}")
                else:
                    b1 = base
                g_fonte = next((e for e in efs if e["tipo"] == "grao"), None) if not a.sem_efeitos else None
                if g_fonte and "congelado" in tipos:
                    # grão entra antes do congelado: o quadro parado fica com o grão parado, como na referência
                    b1 += f",noise=alls={min(30, max(6, round(float(g_fonte.get('valor') or 2.5) * 5)))}:allf=t"
                    g_fonte["_na_fonte"] = True
                # monta a fonte do plano: sobra antes (velocidade normal), trechos com velocidade, sobra depois
                itens = []
                src = 0.0   # o clipe foi aberto em s0 = ini - pre (ou no começo, se não tinha sobra antes)
                if pre > 0:
                    itens.append((src, pre - faltou_antes, 1.0))
                    src += pre - faltou_antes
                for d_out, f_ in partes:
                    itens.append((src, d_out, f_))
                    src += abs(f_) * d_out
                if pos > 0:
                    itens.append((src, pos, 1.0))
                # trecho de duração zero (o clipe começa no ponto exato, sem sobra antes) não entra no split
                itens = [x for x in itens if x[1] > 1e-6]
                grafo = [f"[0:v]{b1}" + (f",split={len(itens)}" + "".join(f"[s{k}]" for k in range(len(itens))) if len(itens) > 1 else "[s0]")]
                rot = []
                for k, (st, d_out, f_) in enumerate(itens):
                    if d_out <= 1e-6:
                        continue
                    if f_ == 0:
                        nq_ = max(1, int(round(d_out * fps)))
                        g = (f"[s{k}]trim=start={st:.4f}:duration={1.5 / fps:.4f},setpts=PTS-STARTPTS,fps={fps_r},"
                             f"trim=end_frame=1,tpad=stop_mode=clone:stop={nq_ - 1}")
                    elif f_ < 0:
                        g = (f"[s{k}]trim=start={max(0.0, st - abs(f_) * d_out):.4f}:duration={abs(f_) * d_out + 2 / fps:.4f},"
                             f"setpts=PTS-STARTPTS,reverse,setpts=PTS/{abs(f_):.4f}")
                    else:
                        g = f"[s{k}]trim=start={st:.4f}:duration={f_ * d_out + 2 / fps:.4f},setpts=(PTS-STARTPTS)/{f_:.4f}"
                    nq_ = max(1, int(round(d_out * fps)))
                    if f_ != 0:
                        # cada trecho com o número exato de quadros (a conversão de 24 para 30 quadros soma sobras)
                        g += f",fps={fps_r},tpad=stop_mode=clone:stop={nq_},trim=end_frame={nq_},setpts=PTS-STARTPTS"
                    grafo.append(g + f",fps={fps_r}[p{k}]")
                    rot.append(f"[p{k}]")
                if faltou_antes > 1e-6:
                    # o clipe não tem o pedaço antes do ponto de início: repete o primeiro quadro
                    grafo.append(f"{rot[0]}tpad=start_mode=clone:start_duration={faltou_antes:.4f}[p0x]")
                    rot[0] = "[p0x]"
                juntar = f"{''.join(rot)}concat=n={len(rot)}:v=1:a=0" if len(rot) > 1 else rot[0] + "null"
                cola = [juntar, f"fps={fps_r}", f"tpad=stop_mode=clone:stop_duration={dur + pre + pos + 1:.3f}",
                        f"trim=end_frame={n_seg}", "setpts=PTS-STARTPTS"]
                if outro is not None:
                    grafo.append(",".join(cola) + "[m]")
                    grafo.append(f"[1:v]{b2},fps={fps_r},tpad=stop_mode=clone:stop_duration={precisa + 1:.3f},trim=end_frame={n_seg},setpts=PTS-STARTPTS[o]")
                    grafo.append(f"[m][o]{pilha}=inputs=2[mm]")
                    cauda = "[mm]"
                else:
                    grafo.append(",".join(cola) + "[mm]")
                    cauda = "[mm]"
                filtros = filtros_do_plano(p, fps, W, H, pre, a.movimento, a.sem_efeitos, aplicados, pulados)
                grafo.append(f"{cauda}" + ",".join(filtros + ["format=yuv420p"]) + "[v]")
                fc = ";\n".join(grafo)
                info = {"plano": p["n"], "clipe": cp.name, "inicio": round(ini, 3)}
                ant_info = {"arq": cp, "fim_src": fim_src}
            if tela_preta:
                ant_info = None
            relatorio["efeitos_aplicados"] += aplicados
            relatorio["efeitos_nao_feitos"] += pulados
            info.update({"duracao": round(dur, 3), "quadros": nq, "sobra_antes_s": round(pre, 3), "sobra_depois_s": round(pos, 3)})
            relatorio["planos"].append(info)
            script = tmp / f"seg_{p['n']:03d}.txt"
            script.write_text(fc, encoding="utf-8")
            roda(cmd + ["-filter_complex_script", str(script), "-map", "[v]", "-an", "-frames:v", str(n_seg),
                        "-color_range", "tv"] + enc_meio + ["-r", fps_r, str(seg)])
            camada = next((e for e in efs if e["tipo"] in ("silhueta", "fundo_liso")), None) if not a.sem_efeitos else None
            if camada:
                # silhueta: a pessoa vira uma cor chapada; fundo_liso: o fundo vira uma cor e a pessoa fica (recorte da
                # pessoa do próprio clipe, o mesmo do texto atrás da pessoa)
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                import recorte
                masc = tmp / f"masc_{p['n']:03d}.mp4"
                if recorte.disponivel() and recorte.mascara(seg, masc, [(0.0, 1e9)]):
                    c_ = "0x%02x%02x%02x" % cor_rgb(camada.get("cor"), (255, 255, 255) if camada["tipo"] == "silhueta" else (0, 0, 0))
                    inv = ",negate" if camada["tipo"] == "fundo_liso" else ""
                    seg2 = tmp / f"seg_{p['n']:03d}_camada.mp4"
                    roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(seg), "-i", str(masc), "-filter_complex",
                          f"[1:v]format=gray{inv},scale={W}:{H}[m];color=c={c_}:s={W}x{H}:r={fps_r}[c];[c][m]alphamerge[cm];"
                          f"[0:v][cm]overlay=shortest=1:format=auto,format=yuv420p[v]", "-map", "[v]", "-frames:v", str(n_seg),
                          "-color_range", "tv"] + enc_meio + ["-r", fps_r, str(seg2)])
                    seg = seg2
                    relatorio["efeitos_aplicados"].append(f"plano {p['n']}: {camada.get('txt') or camada['tipo']}")
                else:
                    relatorio["efeitos_nao_feitos"].append(f"plano {p['n']}: {camada['tipo']} (falta o modelo de recorte)")
            segs.append((seg, q0 - pre_q, n_seg))

        # pedaços do vídeo final: corpo de cada plano e janela de cada transição
        pedacos = []
        for i, p in enumerate(planos):
            seg, s_ini, n_seg = segs[i]
            if jan[i]:
                ja = jan[i]
                sp, sp_ini, _ = segs[i - 1]
                tr = ja["tr"]
                arq = tmp / f"tr_{p['n']:03d}.mp4"
                q0 = q0s[i]
                if tr["tipo"] in MISTURA:
                    na = nb = ja["z"] - ja["a"]
                    trim_a = f"trim=start_frame={ja['a'] - sp_ini}:end_frame={ja['z'] - sp_ini}"
                    trim_b = f"trim=start_frame={ja['a'] - s_ini}:end_frame={ja['z'] - s_ini}"
                else:
                    na, nb = q0 - ja["a"], ja["z"] - q0
                    trim_a = f"trim=start_frame={ja['a'] - sp_ini}:end_frame={q0 - sp_ini}"
                    trim_b = f"trim=start_frame={q0 - s_ini}:end_frame={ja['z'] - s_ini}"
                g = grafo_transicao(tr, na, nb, W, H, fps, fps_r, xf)
                g = g.replace("[0:v]", f"[0:v]{trim_a},", 1).replace("[1:v]", f"[1:v]{trim_b},", 1)
                script = tmp / f"tr_{p['n']:03d}.txt"
                script.write_text(g, encoding="utf-8")
                roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(sp), "-i", str(seg), "-filter_complex_script", str(script),
                      "-map", "[v]", "-frames:v", str(ja["z"] - ja["a"]), "-color_range", "tv"] + enc_meio + ["-r", fps_r, str(arq)])
                pedacos.append(arq)
                desc = tr["tipo"] + (f" {tr['direcao']}" if tr.get("direcao") else "") + (f" pelo {tr['via']}" if tr.get("via") else "")
                relatorio["transicoes_aplicadas"].append(f"plano {p['n']}: {desc} de {(ja['z'] - ja['a']) / fps:.2f} s"
                                                         + (" (duração estimada)" if ja["estimada"] else ""))
                corpo_ini = ja["z"]
            else:
                corpo_ini = q0s[i]
            corpo_fim = jan[i + 1]["a"] if i + 1 < len(planos) and jan[i + 1] else q0s[i] + int(p["quadros"])
            if corpo_fim > corpo_ini:
                arq = tmp / f"corpo_{p['n']:03d}.mp4"
                roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(seg), "-vf",
                      f"trim=start_frame={corpo_ini - s_ini}:end_frame={corpo_fim - s_ini},setpts=PTS-STARTPTS,format=yuv420p",
                      "-frames:v", str(corpo_fim - corpo_ini), "-color_range", "tv"] + enc_meio + ["-r", fps_r, str(arq)])
                pedacos.append(arq)

        lista = tmp / "lista.txt"
        lista.write_text("".join(f"file '{s.as_posix()}'\n" for s in pedacos), encoding="utf-8")
        base_mp4 = tmp / "base.mp4"
        roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", str(base_mp4)])
        total = total_q / fps

        # textos
        textos = [] if a.sem_textos else list(R.get("textos") or [])
        por_n = {}
        if a.textos and not a.sem_textos:
            meus = json.loads(Path(a.textos).read_text(encoding="utf-8"))
            por_n = {int(m["n"]): m for m in meus if "n" in m}
        if not a.todos_os_textos:
            # só os textos de edição (usar = sim na receita) e os que a pessoa pôs no meus-textos.json
            textos = [t for t in textos if t.get("usar", True) or int(t["n"]) in por_n]
        if por_n:
            novos = []
            for t in textos:
                m = por_n.get(int(t["n"]))
                if m is None:
                    novos.append(t)
                    continue
                if not str(m.get("texto", "")).strip():
                    continue
                t2 = dict(t)
                t2["texto_novo"] = str(m["texto"])
                for k in ("inicio", "fim", "cor", "destaques"):
                    if k in m:
                        t2[k] = m[k]
                novos.append(t2)
            textos = novos
        entradas = ["-i", str(base_mp4)]
        grafo = []
        atual = "[0:v]"
        k_in = 1
        # quadros em negativo no vídeo final (o texto claro obedece ao negativo)
        neg = set()
        if not a.sem_efeitos:
            for p in planos:
                for e in p.get("efeitos", []):
                    if e["tipo"] == "negativo" and e.get("t") is not None:
                        q_ = int(round(float(e["t"]) * fps))
                        neg |= set(range(q_, q_ + max(1, int(round(float(e.get("dur") or 1 / fps) * fps)))))
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import recorte
            tem_recorte = recorte.disponivel()
        except Exception:   # noqa: BLE001 (sem o modelo, o texto fica na frente)
            tem_recorte = False
        atras = [t for t in textos if t.get("atras")] if tem_recorte and not a.sem_efeitos else []
        if any(t.get("atras") for t in textos) and not atras and not a.sem_efeitos:
            relatorio["avisos"].append("texto atrás da pessoa: falta o modelo de recorte (rode o instalar.sh); o texto ficou na frente")
        frente = [t for t in textos if t not in atras]

        def trilha_em_video(lista_tx, prefixo):
            from fontes import caixa_do_cartao   # a mesma conta da caixa andando que a comparação de fonte usa
            tl, _ = trilha_de_textos(lista_tx, total, fps, W, H, a.fonte, tmp, frozenset(neg), prefixo,
                                     None if a.sem_efeitos else caixa_do_cartao(planos))
            if not tl:
                return None
            # a lista de imagens vira um vídeo com transparência e quadros regulares; o overlay direto na lista de
            # imagens (tempo irregular) deixa de mostrar os textos depois de alguns segundos
            mov = tmp / f"{prefixo}.mov"
            roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tl),
                  "-vf", f"fps={fps_r},format=rgba", "-c:v", "png", "-t", f"{total:.3f}", str(mov)])
            return mov

        if atras:
            tr_atras = trilha_em_video(atras, "trilha_atras")
            masc = tmp / "pessoa.mp4"
            jan_ = ",".join(f"{float(t['inicio']):.3f}-{float(t['fim']):.3f}" for t in atras)
            if tr_atras and recorte.mascara(base_mp4, masc, recorte.janelas_de(jan_)):
                # texto de trás, depois a pessoa recortada do próprio vídeo por cima dele
                entradas += ["-i", str(tr_atras), "-i", str(masc)]
                grafo.append("[0:v]split=2[b0][b1]")
                grafo.append(f"[{k_in}:v]format=rgba[ta]")
                grafo.append("[b0][ta]overlay=x=0:y=0:eof_action=pass:format=auto[va]")
                grafo.append(f"[{k_in + 1}:v]format=gray,scale={W}:{H}[mk]")
                grafo.append("[b1]format=rgba[bp];[bp][mk]alphamerge[pp]")
                grafo.append("[va][pp]overlay=x=0:y=0:format=auto[vb]")
                atual, k_in = "[vb]", k_in + 2
                relatorio["efeitos_aplicados"].append(f"{len(atras)} texto(s) atrás da pessoa (recorte automático)")
            else:
                frente = textos
        tr_frente = trilha_em_video(frente, "trilha")
        if tr_frente:
            entradas += ["-i", str(tr_frente)]
            grafo.append(f"[{k_in}:v]format=rgba[tx]")
            grafo.append(f"{atual}[tx]overlay=x=0:y=0:eof_action=pass:format=auto[v1]")
            atual = "[v1]"
            k_in += 1

        # áudio
        audio_in = k_in
        musica = None
        if a.musica in ("ref", "ref-original"):
            fx = (R.get("audio") or {}).get("faixas") or {}
            musica = fx.get("musica" if a.musica == "ref" else "original") or (R["ref"].get("caminho") if a.musica == "ref-original" else None)
            if not musica or not Path(musica).exists():
                relatorio["avisos"].append("não achei a faixa de música da referência; o rascunho saiu sem som")
                musica = None
        elif a.musica:
            musica = str(Path(a.musica).expanduser().resolve())
            if not Path(musica).exists():
                raise SystemExit(f"montar.py: não achei a música {musica}")
        if musica:
            entradas += ["-ss", f"{max(0.0, a.musica_inicio):.3f}", "-i", musica]
            grafo.append(f"[{audio_in}:a]aresample=48000,apad,atrim=0:{total:.3f},afade=t=out:st={max(0, total - 0.6):.3f}:d=0.6[aout]")
        else:
            entradas += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            grafo.append(f"[{audio_in}:a]atrim=0:{total:.3f}[aout]")
        grafo.append(f"{atual}null[vout]")
        # em 2 passos: imagem (vídeo + trilha de textos) e depois o som por cima, copiando a imagem. Um grafo só com
        # vídeo, textos e música às vezes travava o ffmpeg esperando uma das entradas
        so_video = tmp / "video.mp4"
        g_v = [g for g in grafo if "[aout]" not in g]
        script = tmp / "grafo.txt"
        script.write_text(";\n".join(g_v), encoding="utf-8")
        n_v = k_in
        roda(["ffmpeg", "-nostdin", "-v", "error", "-y"] + entradas[:2 * n_v] + ["-filter_complex_script", str(script), "-map", "[vout]",
             "-r", fps_r, "-pix_fmt", "yuv420p", "-color_range", "tv"] + enc + ["-t", f"{total:.3f}", "-an", str(so_video)])
        g_a = next(g for g in grafo if "[aout]" in g).replace(f"[{audio_in}:a]", "[1:a]")
        roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(so_video)] + entradas[2 * n_v:] +
             ["-filter_complex", g_a, "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
              "-t", f"{total:.3f}", "-movflags", "+faststart", str(saida)])
    finally:
        if os.environ.get("RECRIAR_VIDEO_DEBUG") == "1":
            print(f"(depuração: arquivos temporários mantidos em {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    relatorio["textos"] = len(textos)
    relatorio["duracao"] = round(total, 3)
    (saida.parent / "montagem.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rascunho pronto: {saida} ({total:.2f} s, {len(planos)} planos, {len(relatorio['transicoes_aplicadas'])} transições, "
          f"{len(textos)} textos)")
    for x in relatorio["avisos"]:
        print(f"aviso: {x}")
    if relatorio["efeitos_nao_feitos"]:
        print("não feito automaticamente (fazer no editor):")
        for x in relatorio["efeitos_nao_feitos"]:
            print(f"  - {x}")


if __name__ == "__main__":
    main()
