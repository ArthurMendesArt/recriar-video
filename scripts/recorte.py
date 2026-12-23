#!/usr/bin/env python3
"""recorte.py: recorta a pessoa do vídeo (máscara) para o texto passar ATRÁS dela, como nos reels de "título atrás".

Usa o modelo de segmentação de pessoa do MediaPipe (selfie_segmentation.tflite, licença Apache-2.0, 250 KB), rodando
no OpenCV que a skill já tem: nada de rede, nada pago, nada de IA que gera imagem. O instalar.sh baixa o modelo uma
vez (de dentro do pacote do MediaPipe no PyPI, versão fixa e conferida pelo SHA-256).

Uso (com o Python do ambiente da skill):
  recorte.py mascara <video> <saida.mp4> --janelas 0.2-1.65,4.0-5.2
      -> vídeo em tons de cinza do mesmo tamanho e ritmo: branco onde está a pessoa, só dentro das janelas
  recorte.py texto <video> <receita.json>
      -> marca "atras": true nos textos que, na referência, passam atrás da pessoa (e junta as metades de um título
         que a pessoa corta no meio, como TRAINI + VLOG)
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

BASE = Path(os.environ.get("RECRIAR_VIDEO_HOME") or Path.home() / ".recriar-video")
MODELO = BASE / "modelos" / "selfie_segmentation.tflite"
_NET = []


def disponivel():
    return MODELO.exists()


def rede():
    if not _NET:
        _NET.append(cv2.dnn.readNetFromTFLite(str(MODELO)))
    return _NET[0]


def pessoa(img):
    """máscara da pessoa de 0 a 1, do tamanho da imagem."""
    net = rede()
    blob = cv2.dnn.blobFromImage(cv2.resize(img, (256, 256), interpolation=cv2.INTER_AREA), 1 / 255.0, (256, 256), swapRB=True)
    net.setInput(blob)
    m = net.forward().reshape(256, 256)
    return cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)


def janelas_de(txt):
    out = []
    for parte in (txt or "").split(","):
        if "-" in parte:
            a, b = parte.split("-", 1)
            out.append((float(a), float(b)))
    return out


def mascara(video, saida, janelas):
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ff = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
                           "-r", f"{fps:.5f}", "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(saida)],
                          stdin=subprocess.PIPE)
    ant, n, mini_ant = None, 0, None
    zero = np.zeros((H, W), np.uint8)
    while True:
        ok, f = cap.read()
        if not ok:
            break
        t = n / fps
        n += 1
        if not any(a - 0.1 <= t <= b + 0.1 for a, b in janelas):
            ant = mini_ant = None
            ff.stdin.write(zero.tobytes())
            continue
        m = pessoa(f)
        # suaviza no tempo (a máscara não treme) e na borda (sem serrilhado); no corte de plano a suavização recomeça
        # (a pessoa do plano anterior não pode ficar "fantasma" por cima do texto no plano novo)
        mini = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (48, 85)).astype(np.float32)
        if mini_ant is not None and float(np.abs(mini - mini_ant).mean()) > 25:
            ant = None
        mini_ant = mini
        m = m if ant is None else 0.6 * m + 0.4 * ant
        ant = m
        a = np.clip((m - 0.5) * 6 + 0.5, 0, 1)
        a = cv2.GaussianBlur(a, (0, 0), max(1.0, W / 540))
        ff.stdin.write((a * 255).astype(np.uint8).tobytes())
    cap.release()
    ff.stdin.close()
    ff.wait()
    return ff.returncode == 0


def quadro(video, t):
    o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
                        "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60).stdout
    return cv2.imdecode(np.frombuffer(o, np.uint8), cv2.IMREAD_COLOR) if o else None


def _caixa_px(c, w, h):
    return int(c["x"] * w), int(c["y"] * h), int((c["x"] + c["largura"]) * w), int((c["y"] + c["altura"]) * h)


def atras(img, caixa, cor):
    """o texto passa atrás da pessoa quando a pessoa cobre parte da caixa e, nessa parte, não aparece letra."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = _caixa_px(caixa, w, h)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return False
    m = pessoa(img)[y0:y1, x0:x1] > 0.5
    if m.mean() < 0.1 or m.mean() > 0.85:
        return False
    try:
        hx = str(cor).lstrip("#")
        alvo = np.array([int(hx[4:6], 16), int(hx[2:4], 16), int(hx[0:2], 16)], np.float32)
    except (ValueError, TypeError):
        alvo = np.array([255, 255, 255], np.float32)
    letra = np.linalg.norm(img[y0:y1, x0:x1].astype(np.float32) - alvo, axis=2) < 60
    fora, dentro = letra[~m].mean(), letra[m].mean()
    return fora > 0.08 and dentro < 0.3 * fora


def _palavra(texto):
    al = [ch for ch in texto if ch.isalnum()]
    return len(al) >= 2 and all(ch.isalpha() for ch in al)


def marca_textos(video, receita, log=print):
    rj = json.loads(Path(receita).read_text(encoding="utf-8"))
    ts = rj.get("textos") or []
    # metades de um título cortado pela pessoa: mesma linha, mesmo tamanho, mesmo tempo, lado a lado
    juntos = set()
    for i, a in enumerate(ts):
        for b in ts[i + 1:]:
            if id(a) in juntos or id(b) in juntos:
                continue
            ca, cb = a["caixa"], b["caixa"]
            # só título grande, lido com segurança e feito de letras (placa e número da rua ficam fora)
            if min(ca["altura"], cb["altura"]) < 0.04 or min(a["confianca"], b["confianca"]) < 0.9 \
                    or not (_palavra(a["texto"]) and _palavra(b["texto"])):
                continue
            mesma_linha = abs(a["centro"]["y"] - b["centro"]["y"]) < 0.03 and 0.7 < ca["altura"] / max(1e-3, cb["altura"]) < 1.4
            tempo = min(a["fim"], b["fim"]) - max(a["inicio"], b["inicio"])
            if not mesma_linha or tempo < 0.7 * min(a["duracao"], b["duracao"]):
                continue
            esq, dir_ = (a, b) if ca["x"] < cb["x"] else (b, a)
            vao = dir_["caixa"]["x"] - (esq["caixa"]["x"] + esq["caixa"]["largura"])
            if not (0 <= vao < 0.25):
                continue
            img = quadro(video, max(a["inicio"], b["inicio"]) + tempo / 2)
            if img is None:
                continue
            h, w = img.shape[:2]
            gx0, gx1 = int((esq["caixa"]["x"] + esq["caixa"]["largura"]) * w), int(dir_["caixa"]["x"] * w)
            gy0, gy1 = int(min(ca["y"], cb["y"]) * h), int(max(ca["y"] + ca["altura"], cb["y"] + cb["altura"]) * h)
            if gx1 - gx0 < 2:
                continue
            if (pessoa(img)[gy0:gy1, gx0:gx1] > 0.5).mean() < 0.2:
                continue
            x0, y0 = min(ca["x"], cb["x"]), min(ca["y"], cb["y"])
            x1 = max(ca["x"] + ca["largura"], cb["x"] + cb["largura"])
            y1 = max(ca["y"] + ca["altura"], cb["y"] + cb["altura"])
            esq["texto"] = f"{esq['texto']} {dir_['texto']}"
            esq["linhas"] = [esq["texto"]]
            esq["caixa"] = {"x": round(x0, 4), "y": round(y0, 4), "largura": round(x1 - x0, 4), "altura": round(y1 - y0, 4)}
            esq["centro"] = {"x": round(x0 + (x1 - x0) / 2, 4), "y": round(y0 + (y1 - y0) / 2, 4)}
            esq["inicio"], esq["fim"] = min(a["inicio"], b["inicio"]), max(a["fim"], b["fim"])
            esq["duracao"] = round(esq["fim"] - esq["inicio"], 3)
            esq["atras"], esq["usar"] = True, True
            esq["a_conferir"] = "título cortado pela pessoa: as letras escondidas não foram lidas, confira o texto"
            dir_["usar"], dir_["juntado_em"] = False, esq["n"]
            juntos |= {id(a), id(b)}
            log(f"  textos {esq['n']} e {dir_['n']}: um título atrás da pessoa ('{esq['texto']}')")
    for t in ts:
        # leitura insegura (letra inventada pelo leitor) não decide recorte: fica para quem revisa
        if not t.get("usar") or t.get("atras") or float(t.get("confianca") or 0) < 0.9:
            continue
        img = quadro(video, (t["inicio"] + t["fim"]) / 2)
        if img is not None and atras(img, t["caixa"], t.get("cor")):
            t["atras"] = True
            log(f"  texto {t['n']} '{t['texto'][:30]}': passa atrás da pessoa")
    Path(receita).write_text(json.dumps(rj, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Recorte da pessoa para texto atrás dela.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mascara")
    m.add_argument("video")
    m.add_argument("saida")
    m.add_argument("--janelas", required=True)
    t = sub.add_parser("texto")
    t.add_argument("video")
    t.add_argument("receita")
    a = ap.parse_args()
    if not disponivel():
        sys.exit(f"recorte.py: falta o modelo {MODELO}. Rode o instalar.sh de novo")
    if a.cmd == "mascara":
        sys.exit(0 if mascara(a.video, a.saida, janelas_de(a.janelas)) else 1)
    marca_textos(a.video, a.receita)


if __name__ == "__main__":
    main()
