#!/usr/bin/env python3
"""montar.py: monta um rascunho com os clipes da pessoa seguindo a receita (mesmos cortes, mesmos textos no mesmo
lugar e tempo, efeitos simples) e grava rascunho.mp4.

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
  --movimento             também imita zoom e tremida da câmera da referência (zoom digital); padrão: não mexe
  --sem-efeitos           não aplica efeito de vídeo nenhum
  --fonte ARQUIVO.ttf     fonte dos textos (padrão: uma fonte sem serifa do sistema)
  -o SAIDA                padrão: <pasta da receita>/montagem/rascunho.mp4
Sempre grava ao lado um montagem.json dizendo qual clipe entrou em cada plano e o que foi ou não aplicado.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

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


def roda(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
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
        try:
            return ImageFont.truetype(caminho, tamanho)
        except OSError:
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
    w100 = max(max(1.0, f100.getlength(ln)) for ln in linhas)
    # a caixa do leitor de texto tem folga: a letra ocupa ~70% da altura dela (medido em reels com legenda)
    s_h = 100 * (float(t["altura_linha"]) * H * 0.7) / h100
    larg = float((t.get("caixa") or {}).get("largura") or 0) * W
    letras = sum(ch.isalnum() for ch in "".join(linhas))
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


def img_texto(t, texto, W, H, caminho_fonte):
    """desenha o texto numa imagem transparente justa e devolve (imagem, centro em pixels)."""
    tam = tamanho_fonte(caminho_fonte, t, W, H)
    fnt = carrega_fonte(caminho_fonte, tam)
    # bloco de várias linhas na referência: quebra na mesma largura, para o texto novo ficar com o mesmo desenho
    n_orig = len([ln for ln in (t.get("linhas") or [t["texto"]]) if ln.strip()])
    larg_caixa = float((t.get("caixa") or {}).get("largura") or 0) * W
    larg_max = min(W * 0.92, larg_caixa * 1.05) if n_orig >= 2 and larg_caixa > W * 0.2 else W * 0.92
    linhas = quebra(texto, fnt, larg_max)
    cor = clareia(cor_rgb(t.get("cor")))
    contorno = cor_rgb(t["contorno"], None) if t.get("contorno") else None
    # contorno medido muito parecido com a cor do texto é só serrilhado da compressão: não desenha
    if contorno and abs(luz(contorno) - luz(cor)) < 90:
        contorno = None
    esp = max(1, round(tam * 0.06)) if contorno else 0
    passo = round(tam * 1.22)
    larguras = [fnt.getlength(ln) for ln in linhas]
    w = int(max(larguras) + 2 * esp + 8)
    h = int(passo * (len(linhas) - 1) + tam * 1.25 + 2 * esp + 8)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(linhas):
        x = (w - larguras[i]) / 2
        d.text((x, 4 + esp + i * passo), ln, font=fnt, fill=cor + (255,),
               stroke_width=esp, stroke_fill=(contorno + (255,)) if contorno else None)
    bb = img.getbbox()
    if bb:
        img = img.crop((max(0, bb[0] - 2), max(0, bb[1] - 2), min(w, bb[2] + 2), min(h, bb[3] + 2)))
    if abs(float(t.get("inclinacao") or 0)) >= 3:
        img = img.rotate(-float(t["inclinacao"]), expand=True, resample=Image.BICUBIC)
    cx = float(t["centro"]["x"]) * W
    cy = float(t["centro"]["y"]) * H
    return img, (cx, cy)


def trilha_de_textos(textos, total, fps, W, H, fonte_escolhida, tmp):
    """desenha todos os textos numa trilha só: uma imagem transparente do tamanho do vídeo para cada momento em que o
    que está na tela muda (entrada animada vira alguns quadros), e uma lista de concat do ffmpeg com a duração de cada.
    Um overlay só no final: muitos overlays separados travam o ffmpeg."""
    itens = []
    for t in textos:
        t0, t1 = float(t["inicio"]), min(float(t["fim"]), total)
        if t1 - t0 < 1.0 / fps:
            continue
        # legenda de reel quase sempre é negrito ou seminegrito; fonte fina só quando o traço medido é bem fino
        caminho_f = acha_fonte(t.get("peso") is None or t["peso"] >= 0.07, fonte_escolhida)
        texto = t.get("texto_novo", t["texto"])
        partes = [(texto, t0, t1)]
        if t.get("entrada") == "reveal":
            pr = palavras_progressivas(texto)
            janela = min(0.6, (t1 - t0) / 2)
            passo = janela / max(1, len(pr))
            partes = [(x, t0 + i * passo, (t0 + (i + 1) * passo) if i < len(pr) - 1 else t1) for i, x in enumerate(pr)]
        for j, (txt, a0, a1) in enumerate(partes):
            img, (cx, cy) = img_texto(t, txt, W, H, caminho_f)
            itens.append({"id": f"{t['n']}-{j}", "img": img, "cx": cx, "cy": cy, "a0": a0, "a1": a1,
                          "entrada": t.get("entrada") if j == 0 else "cut",
                          "saida": t.get("saida") if j == len(partes) - 1 else "cut_out"})
    if not itens:
        return None, 0
    D_IN, D_OUT = 0.18, 0.25
    nq = int(round(total * fps))
    estados = []   # (chave, inicio_quadro)
    for f in range(nq):
        tt = f / fps
        chave = []
        for it in itens:
            if not (it["a0"] <= tt < it["a1"]):
                continue
            p_in = 1.0
            if it["entrada"] in ("fade", "pop", "slide"):
                p_in = min(1.0, (tt - it["a0"]) / D_IN)
            p_out = 1.0
            if it["saida"] in ("fade_out", "pop_out", "slide_out"):
                p_out = min(1.0, (it["a1"] - tt) / D_OUT)
            chave.append((it["id"], round(p_in, 3), round(p_out, 3)))
        chave = tuple(chave)
        if not estados or estados[-1][0] != chave:
            estados.append((chave, f))
    por_id = {it["id"]: it for it in itens}
    linhas = []
    for k, (chave, f0) in enumerate(estados):
        f1 = estados[k + 1][1] if k + 1 < len(estados) else nq
        tela = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for iid, p_in, p_out in chave:
            it = por_id[iid]
            img = it["img"]
            esc, dy, alfa = 1.0, 0.0, min(p_in if it["entrada"] == "fade" else 1.0, p_out if it["saida"] == "fade_out" else 1.0)
            if it["entrada"] == "pop" and p_in < 1:
                esc = 0.6 + 0.4 * p_in
            if it["saida"] == "pop_out" and p_out < 1:
                esc = min(esc, 0.6 + 0.4 * p_out)
            if it["entrada"] == "slide" and p_in < 1:
                dy = H * 0.04 * (1 - p_in)
            if it["saida"] == "slide_out" and p_out < 1:
                dy = -H * 0.04 * (1 - p_out)
            if esc != 1.0:
                img = img.resize((max(1, round(img.width * esc)), max(1, round(img.height * esc))), Image.BICUBIC)
            if alfa < 1.0:
                a_ = img.getchannel("A").point(lambda v: int(v * max(0.0, alfa)))
                img = img.copy()
                img.putalpha(a_)
            tela.alpha_composite(img, (int(round(it["cx"] - img.width / 2)), int(round(it["cy"] - img.height / 2 + dy))))
        arq = tmp / f"trilha_{k:05d}.png"
        tela.save(arq, compress_level=1)
        linhas.append(f"file '{arq.as_posix()}'\nduration {(f1 - f0) / fps:.6f}\n")
    # o concat do ffmpeg ignora a duração do último arquivo se ele não se repetir no fim
    linhas.append(f"file '{(tmp / f'trilha_{len(estados) - 1:05d}.png').as_posix()}'\n")
    lista = tmp / "trilha.txt"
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

def filtros_do_plano(p, fps, W, H, movimento, sem_efeitos, aplicados, pulados):
    f = []
    dur = p["quadros"] / fps
    if sem_efeitos:
        return f
    tr = p.get("transicao_entrada")
    if tr == "flash":
        f.append("eq=brightness='0.85*exp(-t/0.07)':eval=frame")
        aplicados.append("transição flash")
    elif tr == "fade":
        f.append(f"fade=t=in:st=0:d={min(0.3, dur / 2):.3f}")
        aplicados.append("transição fade")
    for e in p.get("efeitos", []):
        tp = e["tipo"]
        tl = float(e.get("t_no_plano", 0) or 0)
        if tp == "pb":
            f.append("hue=s=0")
        elif tp in ("pb_para_cor", "cor_para_pb"):
            d = max(1, int(e.get("valor") or 1)) / fps
            if tp == "pb_para_cor":
                f.append(f"hue=s='clip((t-{tl - d:.3f})/{d:.3f},0,1)'")
            else:
                f.append(f"hue=s='clip(1-(t-{tl:.3f})/{d:.3f},0,1)'")
        elif tp == "flash":
            f.append(f"eq=brightness='0.7*exp(-pow((t-{tl:.3f})/0.05,2))':eval=frame")
        elif tp == "fade_in":
            n = max(1, int(e.get("valor") or round(0.3 * fps)))
            f.append(f"fade=t=in:st=0:d={n / fps:.3f}")
        elif tp == "fade_out":
            n = max(1, int(e.get("valor") or round(0.3 * fps)))
            f.append(f"fade=t=out:st={max(0, dur - n / fps):.3f}:d={n / fps:.3f}")
        elif tp == "rgb_split":
            s = max(2, round(W * 0.006))
            f.append(f"rgbashift=rh=-{s}:bh={s}")
        elif tp == "vinheta":
            f.append("vignette=PI/4.5")
        elif tp == "barras":
            hb = int(round(float(e.get("valor") or 0.1) * H / 2))
            if hb > 0:
                f.append(f"drawbox=x=0:y=0:w=iw:h={hb}:color=black:t=fill,drawbox=x=0:y=ih-{hb}:w=iw:h={hb}:color=black:t=fill")
        elif tp == "desfoque":
            n = max(1, int(e.get("valor") or 3))
            f.append(f"gblur=sigma={max(4, W / 100):.1f}:enable='between(t,{tl:.3f},{tl + n / fps:.3f})'")
        elif tp == "tela_preta":
            continue
        else:
            pulados.append(f"plano {p['n']}: {e['txt']}")
            continue
        aplicados.append(f"plano {p['n']}: {e['txt']}")
    if movimento:
        for e in p.get("movimento", []):
            tp = e["tipo"]
            n = max(2, p["quadros"])
            if tp in ("zoom_in", "zoom_out"):
                z = max(1.01, float(e["valor"]) if tp == "zoom_in" else 1 / max(0.5, float(e["valor"])))
                expr = f"1+({z - 1:.4f})*on/{n - 1}" if tp == "zoom_in" else f"{z:.4f}-({z - 1:.4f})*on/{n - 1}"
                f.append(f"scale={W * 2}:{H * 2},zoompan=z='{expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={fps:.5f}")
                aplicados.append(f"plano {p['n']}: zoom digital ({e['txt']})")
            elif tp == "tremida":
                a = max(2, round(float(e.get("valor") or 2) * W / 360))
                f.append(f"scale={W + 4 * a}:{H + 4 * a},crop={W}:{H}:x='2*{a}+{a}*sin(t*41)':y='2*{a}+{a}*cos(t*37)'")
                aplicados.append(f"plano {p['n']}: tremida digital")
    return f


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
    mapa = json.loads(Path(a.mapa).read_text(encoding="utf-8")) if a.mapa else {}
    enc = codificador()
    tmp = Path(tempfile.mkdtemp(prefix="recriar-video-"))
    relatorio = {"receita": str(rec_path), "saida": str(saida), "planos": [], "efeitos_aplicados": [],
                 "efeitos_nao_feitos": [], "avisos": []}
    usado = {}   # clipe -> segundos já usados
    segs = []
    k_clipe = 0
    try:
        for p in R["planos"]:
            nq = int(p["quadros"])
            dur = nq / fps
            aplicados, pulados = [], []
            filtros = filtros_do_plano(p, fps, W, H, a.movimento, a.sem_efeitos, aplicados, pulados)
            relatorio["efeitos_aplicados"] += aplicados
            relatorio["efeitos_nao_feitos"] += pulados
            if p.get("transicao_entrada") not in (None, "start", "cut", "jump", "flash", "fade"):
                relatorio["efeitos_nao_feitos"].append(f"plano {p['n']}: transição {p['transicao_entrada']} (faça no editor)")
            seg = tmp / f"seg_{p['n']:03d}.mp4"
            tela_preta = any(e["tipo"] == "tela_preta" for e in p.get("efeitos", []))
            base = f"scale={W}:{H}:force_original_aspect_ratio=increase:out_range=tv,crop={W}:{H},setsar=1,fps={fps_r},setpts=PTS-STARTPTS"
            if tela_preta and not a.sem_efeitos:
                cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={fps_r}",
                       "-frames:v", str(nq)]
                info = {"plano": p["n"], "clipe": "(tela preta)", "inicio": 0}
                vf = "format=yuv420p"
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
                    ini = float(m.get("inicio", 0))
                else:
                    cp = clipes[k_clipe % len(clipes)]
                    k_clipe += 1
                    ini = usado.get(cp, 0.0)
                    if ini + dur > duracoes[cp] and duracoes[cp] != float("inf"):
                        ini = 0.0
                usado[cp] = ini + dur
                if duracoes[cp] != float("inf") and duracoes[cp] - ini < dur - 1e-3:
                    relatorio["avisos"].append(f"plano {p['n']}: {cp.name} tem só {max(0, duracoes[cp] - ini):.2f} s a partir de {ini:.2f} s; "
                                               f"o plano pede {dur:.2f} s, então o último quadro fica parado")
                if cp.suffix.lower() in IMAGEM_EXT:
                    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", fps_r, "-i", str(cp), "-frames:v", str(nq)]
                else:
                    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ini:.3f}", "-i", str(cp), "-frames:v", str(nq)]
                vf = ",".join([base, f"tpad=stop_mode=clone:stop_duration={dur + 1:.3f}"] + filtros + ["format=yuv420p"])
                info = {"plano": p["n"], "clipe": cp.name, "inicio": round(ini, 3)}
            info.update({"duracao": round(dur, 3), "quadros": nq})
            relatorio["planos"].append(info)
            roda(cmd + ["-vf", vf, "-an", "-color_range", "tv"] + enc + ["-r", fps_r, str(seg)])
            segs.append(seg)

        lista = tmp / "lista.txt"
        lista.write_text("".join(f"file '{s.as_posix()}'\n" for s in segs), encoding="utf-8")
        base_mp4 = tmp / "base.mp4"
        roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", str(base_mp4)])
        total = sum(int(p["quadros"]) for p in R["planos"]) / fps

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
                for k in ("inicio", "fim", "cor"):
                    if k in m:
                        t2[k] = m[k]
                novos.append(t2)
            textos = novos
        entradas = ["-i", str(base_mp4)]
        grafo = []
        atual = "[0:v]"
        k_in = 1
        trilha, n_itens = trilha_de_textos(textos, total, fps, W, H, a.fonte, tmp)
        if trilha:
            # a lista de imagens vira um vídeo com transparência e quadros regulares; o overlay direto na lista de
            # imagens (tempo irregular) deixa de mostrar os textos depois de alguns segundos
            trilha_mov = tmp / "trilha.mov"
            roda(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(trilha),
                  "-vf", f"fps={fps_r},format=rgba", "-c:v", "png", "-t", f"{total:.3f}", str(trilha_mov)])
            entradas += ["-i", str(trilha_mov)]
            grafo.append("[1:v]format=rgba[tx]")
            grafo.append("[0:v][tx]overlay=x=0:y=0:eof_action=pass:format=auto[v1]")
            atual = "[v1]"
            k_in = 2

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
        if atual == "[0:v]":
            grafo.append("[0:v]null[vout]")
        else:
            grafo.append(f"{atual}null[vout]")
        script = tmp / "grafo.txt"
        script.write_text(";\n".join(grafo), encoding="utf-8")
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y"] + entradas + ["-filter_complex_script", str(script), "-map", "[vout]", "-map", "[aout]",
                                                           "-r", fps_r, "-pix_fmt", "yuv420p", "-color_range", "tv"] + enc + \
              ["-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(saida)]
        roda(cmd)
    finally:
        if os.environ.get("RECRIAR_VIDEO_DEBUG") == "1":
            print(f"(depuração: arquivos temporários mantidos em {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    relatorio["textos"] = len(textos)
    relatorio["duracao"] = round(total, 3)
    (saida.parent / "montagem.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rascunho pronto: {saida} ({total:.2f} s, {len(R['planos'])} planos, {len(textos)} textos)")
    for x in relatorio["avisos"]:
        print(f"aviso: {x}")
    if relatorio["efeitos_nao_feitos"]:
        print("não feito automaticamente (fazer no editor):")
        for x in relatorio["efeitos_nao_feitos"]:
            print(f"  - {x}")


if __name__ == "__main__":
    main()
