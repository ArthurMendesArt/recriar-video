#!/usr/bin/env python3
"""comparar.py: compara a recriação com a referência, plano a plano.

Uso (com o Python do ambiente da skill):
  comparar.py --receita <receita.json> --recriacao <rascunho.mp4> [-o pasta] [--movimento] [--sem-video]

Grava na pasta (padrão: <pasta da receita>/comparacao):
  comparacao.txt           PASSOU / FALTOU por plano (cortes, duração e efeitos medidos quadro a quadro)
  planos-lado-a-lado.jpg   para cada plano, o quadro do meio da referência (esquerda) e da recriação (direita)
  textos-lado-a-lado.jpg   para cada texto, o mesmo instante nos dois vídeos (posição, tamanho e cor do texto)
  efeitos-lado-a-lado.jpg  para cada transição e efeito com instante, uma tira de quadros em volta dele nos dois
                           vídeos (referência em cima, recriação embaixo): é aqui que se vê se o efeito saiu parecido
  lado-a-lado.mp4          os dois vídeos tocando juntos (som da recriação)
Sai com código 1 se algum item FALTOU.
"""
import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from efeitos import compara, fonte  # noqa: E402


def quadro(video, t, largura):
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        dest = f.name
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, t):.3f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={largura}:-2", "-q:v", "3", dest], check=False)
    try:
        im = Image.open(dest).convert("RGB")
        im.load()
    except Exception:
        im = Image.new("RGB", (largura, round(largura * 9 / 16)), (40, 0, 0))
    Path(dest).unlink(missing_ok=True)
    return im


def monta_folha(ref, rec, pares, destino, largura=360):
    if not pares:
        return False
    fnt = fonte(17)
    linhas = []
    for rot, tr, tn in pares:
        a = quadro(ref, tr, largura)
        b = quadro(rec, tn, largura)
        h = max(a.height, b.height)
        lin = Image.new("RGB", (2 * largura + 12, h + 26), (12, 12, 12))
        d = ImageDraw.Draw(lin)
        d.text((4, 3), f"{rot}  |  esquerda: referência   direita: recriação", font=fnt, fill=(255, 220, 60))
        lin.paste(a, (0, 24))
        lin.paste(b, (largura + 12, 24))
        linhas.append(lin)
    # até 2 linhas por fileira para a folha não ficar alta demais
    cols = 2 if len(linhas) > 6 else 1
    rows = math.ceil(len(linhas) / cols)
    W = max(x.width for x in linhas)
    Hs = max(x.height for x in linhas)
    img = Image.new("RGB", (cols * (W + 10), rows * (Hs + 6)), (0, 0, 0))
    for k, lin in enumerate(linhas):
        img.paste(lin, ((k % cols) * (W + 10), (k // cols) * (Hs + 6)))
    img.save(destino, quality=85)
    return True


def eventos_da_receita(R):
    """(rótulo, início, fim) de cada transição e de cada efeito com instante, para a folha de efeitos."""
    ev = []
    fps = float(R["ref"]["fps"])
    for p in R["planos"]:
        tr = p.get("transicao") or {}
        if tr.get("tipo") not in (None, "start", "cut", "jump"):
            a, z = float(tr.get("inicio", p["inicio"])), float(tr.get("fim", p["inicio"]))
            if z - a < 4 / fps:
                a, z = p["inicio"] - 4 / fps, p["inicio"] + 4 / fps
            nome = tr["tipo"] + (f" {tr['direcao']}" if tr.get("direcao") else "") + (f" pelo {tr['via']}" if tr.get("via") else "")
            ev.append((f"plano {p['n']}: transição {nome}", a - 2 / fps, z + 2 / fps))
        for e in p.get("efeitos", []):
            if "t" not in e or e["tipo"] not in FOLHA_EFEITOS:
                continue
            t0 = float(e["t"])
            d = float(e.get("dur") or 0)
            if e["tipo"] == "pb_para_cor" or e["tipo"] == "cor_para_pb":
                d = max(d, 6 / fps)
                t0 -= d / 2
            d = max(d, 5 / fps)
            ev.append((f"plano {p['n']}: {e['tipo']}", t0 - 2 / fps, t0 + d + 2 / fps))
    return ev[:36]


FOLHA_EFEITOS = {"flash", "glitch", "congelado", "punch_in", "zoom_edicao", "pb_para_cor", "cor_para_pb", "rampa_saturacao",
                 "tremida_edicao", "barras_animadas", "negativo", "tingido"}


def folha_eventos(ref, rec, eventos, k, destino, n=7, larg=150):
    """uma tira de n quadros em volta de cada evento, referência em cima e recriação embaixo."""
    if not eventos:
        return False
    import cv2

    def pega(video, tempos):
        cap = cv2.VideoCapture(str(video))
        fps_v = cap.get(cv2.CAP_PROP_FPS) or 30
        alvo = {}
        for tt in tempos:
            alvo.setdefault(max(0, int(round(tt * fps_v))), []).append(tt)
        out, i, ult = {}, 0, max(alvo) if alvo else -1
        while i <= ult:
            ok, f = cap.read()
            if not ok:
                break
            if i in alvo:
                h, w = f.shape[:2]
                im = Image.fromarray(cv2.cvtColor(cv2.resize(f, (larg, round(h * larg / w))), cv2.COLOR_BGR2RGB))
                for tt in alvo[i]:
                    out[tt] = im
            i += 1
        cap.release()
        return out

    tempos_r, tempos_n = [], []
    for _, a, z in eventos:
        ts = [a + (z - a) * j / (n - 1) for j in range(n)]
        tempos_r += ts
        tempos_n += [t * k for t in ts]
    QR, QN = pega(ref, tempos_r), pega(rec, tempos_n)
    if not QR:
        return False
    h = next(iter(QR.values())).height
    fnt = fonte(15)
    alt_lin = 22 + 2 * (h + 16)
    por_folha = max(1, min(len(eventos), int(2600 // alt_lin)))
    destinos = []
    for k0 in range(0, len(eventos), por_folha):
        bloco = eventos[k0:k0 + por_folha]
        dest = destino if len(eventos) <= por_folha else destino.with_name(f"{destino.stem}-{k0 // por_folha + 1:02d}{destino.suffix}")
        _desenha_bloco(bloco, QR, QN, k, n, larg, h, alt_lin, fnt, dest)
        destinos.append(dest)
    return destinos


def _desenha_bloco(eventos, QR, QN, k, n, larg, h, alt_lin, fnt, destino):
    img = Image.new("RGB", (n * (larg + 3) + 4, alt_lin * len(eventos)), (8, 8, 8))
    d = ImageDraw.Draw(img)
    for r, (rot, a, z) in enumerate(eventos):
        y = r * alt_lin
        d.text((4, y + 3), f"{rot}  ({a:.2f} a {z:.2f} s)  em cima: referência, embaixo: recriação", font=fnt, fill=(255, 220, 60))
        for j in range(n):
            t = a + (z - a) * j / (n - 1)
            x = 2 + j * (larg + 3)
            for lin, (Q, tt) in enumerate(((QR, t), (QN, t * k))):
                im = Q.get(tt)
                yy = y + 22 + lin * (h + 16)
                if im is not None:
                    img.paste(im.resize((larg, h)), (x, yy + 14))
                d.text((x + 2, yy), f"{tt:.2f}", font=fonte(12), fill=(180, 180, 180))
    img.save(destino, quality=85)


def main():
    ap = argparse.ArgumentParser(description="Compara recriação e referência plano a plano.")
    ap.add_argument("--receita", required=True)
    ap.add_argument("--recriacao", required=True)
    ap.add_argument("-o", "--saida")
    ap.add_argument("--movimento", action="store_true", help="conta zoom e tremida da câmera como efeito a conferir")
    ap.add_argument("--sem-video", action="store_true", help="não grava o lado-a-lado.mp4")
    a = ap.parse_args()
    rp = Path(a.receita).resolve()
    R = json.loads(rp.read_text(encoding="utf-8"))
    ref = Path(R["ref"]["caminho"])
    rec = Path(a.recriacao).resolve()
    if not ref.exists():
        raise SystemExit(f"comparar.py: a referência sumiu de {ref}")
    if not rec.exists():
        raise SystemExit(f"comparar.py: não achei a recriação {rec}")
    saida = Path(a.saida).resolve() if a.saida else rp.parent / "comparacao"
    saida.mkdir(parents=True, exist_ok=True)

    falhas, Rm, Nm = compara(ref, rec, saida, rp, a.movimento)

    # mesma posição relativa no tempo (a recriação pode ter duração um pouco diferente)
    dref = R["ref"]["duracao"]
    drec = Nm["quadros"] / Nm["fps"]
    k = drec / max(dref, 1e-6)
    pares = [(f"plano {p['n']} ({p['inicio']:.2f} a {p['fim']:.2f} s)", (p["inicio"] + p["fim"]) / 2, (p["inicio"] + p["fim"]) / 2 * k)
             for p in R["planos"]]
    monta_folha(ref, rec, pares, saida / "planos-lado-a-lado.jpg")
    tx = [t for t in R.get("textos") or [] if t.get("usar", True)]
    pares_t = [(f"texto {t['n']} ({t['inicio']:.2f} a {t['fim']:.2f} s)", (t["inicio"] + t["fim"]) / 2, (t["inicio"] + t["fim"]) / 2 * k) for t in tx]
    tem_textos = monta_folha(ref, rec, pares_t, saida / "textos-lado-a-lado.jpg")
    tem_efeitos = folha_eventos(ref, rec, eventos_da_receita(R), k, saida / "efeitos-lado-a-lado.jpg")

    if not a.sem_video:
        alt = 720
        filtro = (f"[0:v]scale=-2:{alt},setsar=1[a];[1:v]scale=-2:{alt},setsar=1[b];[a][b]hstack=inputs=2,format=yuv420p[v]")
        enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        cv = ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast"] if " libx264 " in enc else (
            ["-c:v", "h264_videotoolbox", "-b:v", "8M"] if "h264_videotoolbox" in enc else ["-c:v", "mpeg4", "-q:v", "3"])
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ref), "-i", str(rec), "-filter_complex", filtro,
                            "-map", "[v]", "-map", "1:a?"] + cv + ["-c:a", "aac", "-shortest", str(saida / "lado-a-lado.mp4")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("aviso: não consegui gravar o lado-a-lado.mp4:", r.stderr.strip().splitlines()[-1:] or "")
    print(f"\nArquivos em {saida}:")
    print("  comparacao.txt, planos-lado-a-lado.jpg" + (", textos-lado-a-lado.jpg" if tem_textos else "")
          + (f", efeitos-lado-a-lado ({len(tem_efeitos)} folha(s))" if tem_efeitos else "")
          + ("" if a.sem_video else ", lado-a-lado.mp4"))
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
