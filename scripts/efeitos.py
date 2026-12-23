#!/usr/bin/env python3
"""efeitos.py: mede os efeitos de vídeo de um reel quadro a quadro e compara uma recriação com a referência.

Um quadro parado por plano não mostra efeito. Aqui cada quadro vira números (luz, cor, nitidez, movimento) e cada plano
vira uma lista de eventos: P&B, P&B que vira cor, flash, entrada e saída do preto, desfoque, RGB split, barras,
vinheta, zoom, deslocamento, rotação e tremida da câmera.

Uso (com o Python do ambiente da skill, ~/.recriar-video/venv/bin/python):
  efeitos.py mede <video> <pasta_saida> [--cortes 1.20,3.45,...]
      -> efeitos.json, efeitos.txt (eventos por plano), curvas.png, quadros-NN.jpg (folhas com todos os quadros)
         --cortes força os cortes (em segundos) em vez de detectar
  efeitos.py compara <ref> <recriacao> <pasta_saida> [--receita receita.json] [--movimento]
      -> mede os dois + comparacao.txt (PASSOU / FALTOU por plano) e curvas-comp.png; sai com código 1 se faltar algo
         --receita usa os cortes da receita na referência (os mesmos cortes que a montagem seguiu)
         --movimento conta zoom, deslocamento e tremida como efeito a conferir (padrão: só informação)

Métricas por quadro (em 360 px de largura): luma, saturação, contraste, nitidez (Laplaciano), corte (histograma e
bordas), movimento global (escala, rotação e deslocamento por ORB + afim parcial), fluxo óptico, RGB split, barras
pretas, vinheta.
"""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

LARG = 360
SEMENTE = 20261218
cv2.setRNGSeed(SEMENTE)   # o RANSAC sorteia pontos: sem semente fixa o mesmo vídeo dá zoom diferente a cada rodada

FONTES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc", "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "C:/Windows/Fonts/arial.ttf",
]


def fonte(tamanho):
    for f in FONTES:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, tamanho)
            except OSError:
                pass
    try:
        return ImageFont.load_default(size=tamanho)
    except TypeError:
        return ImageFont.load_default()


def fps_de(video):
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                        "-of", "default=nw=1:nk=1", str(video)], capture_output=True, text=True).stdout.strip().splitlines()[0].rstrip(",")
    # alguns arquivos de celular devolvem "30/1," por causa de metadados extras
    a, b = (o.split("/") + ["1"])[:2]
    return float(a) / float(b or 1)


def cenas_ffmpeg(video):
    """pontuação de cena do ffmpeg, 1 por quadro (corte entre takes parecidos e texto parado na tela não enganam)."""
    o = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "select='gte(scene,0)',metadata=print",
                        "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    return [float(x) for x in re.findall(r"scene_score=([0-9.]+)", o)]


def le_quadros(video):
    cap = cv2.VideoCapture(str(video))
    while True:
        ok, f = cap.read()
        if not ok:
            break
        h, w = f.shape[:2]
        yield cv2.resize(f, (LARG, round(h * LARG / w)), interpolation=cv2.INTER_AREA)
    cap.release()


def movimento(g0, g1, orb, bf):
    """escala, rotação (graus), dx, dy (px em 360) de g0 para g1."""
    cv2.setRNGSeed(SEMENTE)
    k0, d0 = orb.detectAndCompute(g0, None)
    k1, d1 = orb.detectAndCompute(g1, None)
    if d0 is None or d1 is None or len(k0) < 12 or len(k1) < 12:
        return None
    m = sorted(bf.match(d0, d1), key=lambda x: x.distance)[:200]
    if len(m) < 12:
        return None
    p0 = np.float32([k0[x.queryIdx].pt for x in m])
    p1 = np.float32([k1[x.trainIdx].pt for x in m])
    A, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if A is None or inl is None or inl.sum() < 20 or inl.sum() < 0.3 * len(m):
        return None
    s = math.hypot(A[0, 0], A[1, 0])
    # implausível entre 2 quadros vizinhos (água e névoa casam pontos errados)
    if abs(s - 1) > 0.06 or abs(A[0, 2]) > 60 or abs(A[1, 2]) > 60:
        return None
    return s, math.degrees(math.atan2(A[1, 0], A[0, 0])), float(A[0, 2]), float(A[1, 2])


def rgb_split(f):
    b, _, r = cv2.split(np.float32(f))
    (dx, dy), resp = cv2.phaseCorrelate(r, b)
    return math.hypot(dx, dy) if resp > 0.2 else 0.0


def barras(y):
    """altura das faixas pretas (cinemascope) somadas, de 0 a 1. Faixa de edição é preta lisa, em cima E embaixo com
    alturas parecidas, e termina numa borda reta (a imagem começa de uma vez). Céu escuro ou teto no topo do quadro
    não tem par embaixo nem borda reta, então não conta."""
    h = y.shape[0]
    # preto = linha escura e lisa; correção de cor costuma levantar o preto, então < 20 com pouca variação
    medias = y.mean(axis=1)
    linhas = (medias < 20) & (y.std(axis=1) < 4)
    if not (~linhas).any():
        return 1.0
    top = int(np.argmax(~linhas))
    bot = int(np.argmax(~linhas[::-1]))
    if min(top, bot) < 0.015 * h or abs(top - bot) > 0.35 * max(top, bot):
        return 0.0
    # borda reta: logo depois da faixa a imagem já tem luz (a média das 3 linhas seguintes sobe de uma vez)
    dentro_t = float(medias[top: top + 3].mean())
    dentro_b = float(medias[h - bot - 3: h - bot].mean())
    fora_t, fora_b = float(medias[:top].mean()), float(medias[h - bot:].mean())
    if dentro_t - fora_t < 12 or dentro_b - fora_b < 12:
        return 0.0
    return round((top + bot) / h, 3)


_RAIO = {}


def medidas_extras(f):
    """borrão radial (zoom blur: o detalhe some na direção do centro e fica atravessado), rasgos de fita (linhas onde a
    imagem pula de lado de uma vez) e a cor das sombras e das luzes (filtro de duas cores)."""
    p = cv2.resize(f, (90, 160), interpolation=cv2.INTER_AREA)
    g = np.float32(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY))
    if g.shape not in _RAIO:
        yy, xx = np.mgrid[0:g.shape[0], 0:g.shape[1]].astype(np.float32)
        dx, dy = xx - g.shape[1] / 2, yy - g.shape[0] / 2
        n = np.hypot(dx, dy) + 1e-3
        _RAIO[g.shape] = (dx / n, dy / n, n > 0.12 * g.shape[0])
    ux, uy, longe = _RAIO[g.shape]
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    rad = np.abs(gx * ux + gy * uy)[longe].mean()
    tan = np.abs(-gx * uy + gy * ux)[longe].mean()
    # rasgo: linha que difere muito da de baixo E vira o desenho de lado (a média por coluna muda)
    dl = np.abs(np.diff(g, axis=0)).mean(axis=1)
    rasgos = int(np.sum(dl > max(25.0, 4 * float(np.median(dl)) + 1e-3)))
    desloc = desloc_fita(f) if rasgos >= 12 else []
    yv = g.ravel()
    px = p.reshape(-1, 3).astype(np.float32)
    lo, hi = np.percentile(yv, 20), np.percentile(yv, 90)
    som = px[yv <= lo].mean(axis=0) if (yv <= lo).any() else px.mean(axis=0)
    luz_ = px[yv >= hi].mean(axis=0) if (yv >= hi).any() else px.mean(axis=0)
    hexa = lambda c: "#%02x%02x%02x" % (int(c[2]), int(c[1]), int(c[0]))  # noqa: E731
    return {"radial": round(float(tan / max(rad, 1e-3)), 2), "rasgos": rasgos, "tons": [hexa(som), hexa(luz_)],
            "desloc_fita": desloc}


def desloc_fita(f):
    """fita rasgada: quanto cada faixa pulou de lado (fração da largura). Em cada linha de quebra, compara o perfil da
    faixa logo acima com o da faixa logo abaixo e acha o deslocamento que mais casa os dois."""
    g = cv2.cvtColor(cv2.resize(f, (180, 320), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    dl = np.abs(np.diff(g, axis=0)).mean(axis=1)
    out = []
    for r in np.where(dl > max(25.0, 4 * float(np.median(dl))))[0][:12]:
        if r < 8 or r > g.shape[0] - 9:
            continue
        a_ = g[r - 7:r - 2].mean(axis=0)
        b_ = g[r + 3:r + 8].mean(axis=0)
        a_, b_ = a_ - a_.mean(), b_ - b_.mean()
        if a_.std() < 5 or b_.std() < 5:
            continue
        cs = [(float(np.dot(a_, np.roll(b_, s_)) / (np.linalg.norm(a_) * np.linalg.norm(b_) + 1e-6)), s_) for s_ in range(-80, 81)]
        c_, s_ = max(cs)
        if c_ > 0.5:
            out.append(round(abs(s_) / 180, 3))
    return out


def tipo_tela(q):
    """quadro de tela lisa (cor só, texto por cima vale): 'preto', 'branco', 'cor' ou None."""
    if q.get("lisa", 0) < 0.9:
        return None
    h = q.get("cor_mediana", "#000000").lstrip("#")
    r, g, b = (int(h[k:k + 2], 16) for k in (0, 2, 4))
    y = 0.299 * r + 0.587 * g + 0.114 * b
    if y < 25:
        return "preto"
    if y > 225 and max(r, g, b) - min(r, g, b) < 40:
        return "branco"
    if max(r, g, b) - min(r, g, b) > 80:
        return "cor"
    return None


def cortes_de_tela(Q, planos):
    """quadros de tela lisa (piscada preta, tela azul de VHS, tela preta com texto) que o detector de cortes juntou com
    o plano vizinho viram plano próprio. Branco só conta colado numa tela preta ou de cor (o branco solto é flash).
    A entrada tem que ser de uma vez (a luz pula): escurecer aos poucos é fade, não tela."""
    tipos = [tipo_tela(q) for q in Q]
    for i, t in enumerate(tipos):
        if t == "branco":
            viz = [tipos[j] for j in (i - 1, i + 1) if 0 <= j < len(tipos)]
            if not any(v in ("preto", "cor") for v in viz):
                tipos[i] = None
    inicios = {a for a, _ in planos}
    novos = set()
    i = 0
    while i < len(Q):
        if tipos[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < len(Q) and tipos[j + 1] == tipos[i]:
            j += 1
        a, b = i, j + 1
        de_uma_vez = (a == 0 or abs(Q[a]["luma"] - Q[a - 1]["luma"]) > 20 or tipos[a - 1] is not None) and \
                     (b >= len(Q) or abs(Q[b]["luma"] - Q[b - 1]["luma"]) > 20 or tipos[b] is not None)
        # 1 ou 2 quadros pretos no fim ou no começo do vídeo são da exportação, não da edição
        if (b >= len(Q) or a == 0) and b - a < 3:
            de_uma_vez = False
        if de_uma_vez:
            for c in (a, b):
                if 0 < c < len(Q) and not any(abs(c - x) <= 0 for x in inicios):
                    novos.add(c)
        i = j + 1
    return sorted(novos)


def mede(video, saida, cortes_s=None, dividir_telas=False):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    fps = fps_de(video)
    orb = cv2.ORB_create(600)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    Q, thumbs, cinzas = [], [], []
    ant = None
    for i, f in enumerate(le_quadros(video)):
        inteiro = f
        yfull = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        br = barras(yfull)
        # cor, luz e textura medidas só na área de imagem: faixa preta derruba a média e pareceria P&B
        medias = yfull.mean(axis=1)
        lin = np.where(medias >= 6)[0]
        # só recorta faixa de verdade (bloco contínuo de imagem); texto claro sobre tela preta não é faixa
        if lin.size > yfull.shape[0] * 0.2 and (medias[lin[0]: lin[-1] + 1] >= 6).mean() >= 0.9:
            f = f[lin[0]: lin[-1] + 1]
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        y = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        h, w = y.shape
        # corte medido no cinza (histograma + bordas): fade de cor e P&B que vira cor no mesmo take não contam
        hist = cv2.calcHist([y], [0], None, [32], [0, 256])
        cv2.normalize(hist, hist)
        # tamanho fixo: o recorte da área de imagem pode mudar de altura entre quadros
        bordas = cv2.resize(cv2.Canny(y, 60, 140), (45, 80), interpolation=cv2.INTER_AREA)
        c = y[h // 3: 2 * h // 3, w // 3: 2 * w // 3].mean()
        miolo = float(y[int(h * .35):int(h * .65), int(w * .3):int(w * .7)].mean())
        cantos = np.concatenate([y[:h // 6, :w // 6].ravel(), y[:h // 6, -w // 6:].ravel(),
                                 y[-h // 6:, :w // 6].ravel(), y[-h // 6:, -w // 6:].ravel()]).mean()
        yf = np.float32(y)
        liso = cv2.GaussianBlur(yf, (0, 0), 1.2)
        hp = yf - liso
        q = {"q": i, "luma": round(float(y.mean()), 2), "sat": round(float(hsv[..., 1].mean() / 255), 4),
             "contraste": round(float(y.std()), 2),
             "nitidez": round(float(cv2.Laplacian(y, cv2.CV_64F).var()), 1),
             "grao": round(float(np.abs(hp).mean()), 3),
             # borrão direcional: na horizontal some o detalhe vertical (gx) e fica o horizontal (gy)
             "gx": round(float(np.abs(cv2.Sobel(yf, cv2.CV_32F, 1, 0)).mean()), 2),
             "gy": round(float(np.abs(cv2.Sobel(yf, cv2.CV_32F, 0, 1)).mean()), 2),
             "rgb_split": round(rgb_split(f), 2), "barras": br,
             "vinheta": round(float(cantos / max(c, 1)), 3), "miolo": round(miolo, 1), "canto": round(float(cantos), 1),
             "corte": 0.0, "mov": None, "fluxo": 0.0,
             "dif": 0.0, "ruido": None, "ruido_claro": None, "inv": False, "tinta": None}
        # tela lisa (preta, azul, branca...): fração do quadro com a mesma cor da mediana; texto por cima ocupa pouco
        pq = cv2.resize(inteiro, (45, 80), interpolation=cv2.INTER_AREA).reshape(-1, 3).astype(np.int16)
        med = np.median(pq, axis=0)
        q["lisa"] = round(float((np.abs(pq - med).max(axis=1) < 16).mean()), 3)
        q["cor_mediana"] = "#%02x%02x%02x" % (int(med[2]), int(med[1]), int(med[0]))
        q.update(medidas_extras(inteiro))
        sat_m = hsv[..., 1] > 64
        if sat_m.mean() > 0.05:
            ang = np.deg2rad(hsv[..., 0][sat_m].astype(np.float32) * 2)
            c_, s_ = float(np.cos(ang).mean()), float(np.sin(ang).mean())
            q["tinta"] = [round(math.hypot(c_, s_), 3), round(math.degrees(math.atan2(s_, c_)) % 360, 1), round(float(sat_m.mean()), 3)]
        if ant is not None and ant["y"].shape == y.shape:
            # quadro em negativo: é o anterior com as cores invertidas (o desenho bate, a luz é o contrário)
            d_dir = float(np.abs(yf - ant["yf"]).mean())
            d_inv = float(np.abs(yf - (255 - ant["yf"])).mean())
            q["inv"] = bool(d_dir > 25 and d_inv < 0.5 * d_dir and d_inv < 45)
            # diferença crua entre quadros vizinhos (quadro congelado = quase zero) e ruído que muda a cada quadro
            # nas áreas paradas (grão de filme adicionado muda sempre; compressão quase não)
            q["dif"] = round(float(np.abs(yf - ant["yf"]).mean()), 3)
            parado = np.abs(liso - ant["liso"]) < 1.5
            if parado.mean() > 0.05:
                q["ruido"] = round(float(np.abs(hp - ant["hp"])[parado].mean()), 3)
            # grão de filme posto na edição aparece também nas partes claras; ruído de sensor fica nas escuras
            claro = parado & (liso > 110)
            if claro.mean() > 0.02:
                q["ruido_claro"] = round(float(np.abs(hp - ant["hp"])[claro].mean()), 3)
        if ant is not None:
            hb = float(cv2.compareHist(ant["hist"], hist, cv2.HISTCMP_BHATTACHARYYA))
            eb = float(np.abs(np.float32(bordas) - np.float32(ant["bordas"])).mean() / 64)
            q["corte"] = round(max(hb, eb), 3)
            mv = movimento(ant["y"], y, orb, bf)
            q["mov"] = [round(v, 5) for v in mv] if mv else None
            a, b = cv2.resize(ant["y"], (180, round(h * 180 / w))), cv2.resize(y, (180, round(h * 180 / w)))
            fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
            q["fluxo"] = round(float(np.linalg.norm(fl, axis=2).mean()), 3)
        ant = {"y": y, "hist": hist, "bordas": bordas, "yf": yf, "liso": liso, "hp": hp}
        cinzas.append(y)
        Q.append(q)
        thumbs.append(cv2.resize(inteiro, (120, round(inteiro.shape[0] * 120 / inteiro.shape[1]))))
    if not Q:
        raise SystemExit(f"efeitos.py: não consegui ler nenhum quadro de {video}")
    cenas = cenas_ffmpeg(video)
    for q in Q:
        q["cena"] = round(cenas[q["q"]], 4) if q["q"] < len(cenas) else 0.0
    detectados = segmenta(Q, cenas)
    planos = planos_de_cortes(cortes_s, fps, len(Q)) if cortes_s is not None else detectados
    extras = []
    if dividir_telas:
        extras = cortes_de_tela(Q, planos)
        if extras:
            todos = sorted({p[0] for p in planos[1:]} | set(extras))
            planos = [(c0, c1) for c0, c1 in zip([0] + todos, todos + [len(Q)]) if c1 > c0]
    eventos = [eventos_do_plano(Q, p, fps, cinzas) for p in planos]
    estilo_do_video(Q, planos, eventos)
    negativos(Q, planos, eventos, fps, cinzas)
    for k in range(1, len(planos)):
        lado = lado_do_chicote(cinzas, planos[k][0])
        if lado:
            eventos[k]["lado_entrada"] = lado
        pi = punch_in(cinzas, planos[k][0], fps)
        if pi:
            eventos[k]["eventos"].insert(0, pi)
    res = {"video": str(video), "fps": fps, "quadros": len(Q), "cortes_forcados": cortes_s is not None,
           "cortes_extras_s": [round(c / fps, 3) for c in extras],
           "cortes_detectados_s": [round(p[0] / fps, 3) for p in detectados[1:]],
           "planos": eventos, "por_quadro": Q}
    (saida / "efeitos.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    (saida / "efeitos.txt").write_text(texto(res), encoding="utf-8")
    curvas([res], saida / "curvas.png")
    folhas(thumbs, Q, saida, {p[0] for p in planos})
    res["_cinzas"] = cinzas   # só em memória (a comparação mede escala direto nos quadros)
    return res


def planos_de_cortes(cortes_s, fps, n):
    qs = sorted({int(round(float(t) * fps)) for t in cortes_s if 0 < float(t) * fps < n - 1})
    cortes = [0] + qs + [n]
    return [(cortes[i], cortes[i + 1]) for i in range(len(cortes) - 1) if cortes[i + 1] > cortes[i]]


def segmenta(Q, cenas=None):
    """corte = pico local da pontuação de cena do ffmpeg (> 0,08 e > 4x a mediana dos 12 quadros em volta).
    Fade de cor e P&B que vira cor no mesmo take ficam perto de zero e não viram corte."""
    n = len(Q)
    s = list(cenas or [])[:n] + [0.0] * max(0, n - len(cenas or []))
    cortes = [0]
    for i in range(1, n):
        viz = [s[j] for j in range(max(1, i - 6), min(n, i + 7)) if j != i]
        med = float(np.median(viz)) if viz else 0.0
        # 2ª regra, corte limpo entre planos escuros (pontua só 0,05 a 0,08): pico isolado, 50x a vizinhança sem os
        # quadros repetidos (vídeo convertido de fps tem quadros iguais) e imagem que muda de verdade
        nz = [v for v in viz if v > 0.00005]
        med_nz = float(np.median(nz)) if nz else 0.0001
        perto = [s[j] for j in range(max(1, i - 2), min(n, i + 3)) if j != i]
        isolado = all(v < 0.15 * s[i] for v in perto)
        escuro = s[i] > 0.03 and s[i] > 50 * med_nz + 0.001 and isolado and Q[i]["corte"] > 0.2
        # 3ª regra: corte escuro com borrão espalha a pontuação em 2 quadros, mas a imagem muda inteira
        c_perto = [Q[j]["corte"] for j in range(max(1, i - 2), min(n, i + 3)) if j != i]
        forte = s[i] > 0.03 and Q[i]["corte"] > 0.6 and Q[i]["corte"] >= max(c_perto) * 1.5
        # vídeo convertido de 24 para 30 quadros repete 1 quadro a cada 4: o quadro depois do repetido junta 2 passos de
        # movimento e parece corte. Depois de quadro repetido, só conta corte forte
        dup = i >= 1 and (s[i - 1] < 0.002 and Q[i - 1]["corte"] < 0.01 or Q[i - 1].get("dif", 9) < 0.6)
        if dup and s[i] < 0.25 and Q[i]["corte"] < 0.4:
            continue
        if ((s[i] > 0.08 and s[i] > 4 * med + 0.02) or escuro or forte) and i - cortes[-1] >= 2:
            cortes.append(i)
    cortes.append(n)
    return [(cortes[i], cortes[i + 1]) for i in range(len(cortes) - 1)]


ORB_D = cv2.ORB_create(1500)
BF_D = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)


def direto(g0, g1):
    """escala, rotação, dx, dy medidos direto entre 2 quadros distantes do mesmo plano (sem somar erro quadro a quadro)."""
    cv2.setRNGSeed(SEMENTE)
    if g0.shape != g1.shape:
        g1 = cv2.resize(g1, (g0.shape[1], g0.shape[0]))
    k0, d0 = ORB_D.detectAndCompute(g0, None)
    k1, d1 = ORB_D.detectAndCompute(g1, None)
    if d0 is None or d1 is None or len(k0) < 30 or len(k1) < 30:
        return None
    m = sorted(BF_D.match(d0, d1), key=lambda x: x.distance)[:300]
    if len(m) < 30:
        return None
    p0 = np.float32([k0[x.queryIdx].pt for x in m])
    p1 = np.float32([k1[x.trainIdx].pt for x in m])
    # texto preso na tela gruda o medidor nas letras e dá "câmera parada": tira os pontos que não andaram nada;
    # se o resto da imagem tem movimento coerente, vale o resto
    desl = np.linalg.norm(p1 - p0, axis=1)
    mov = desl >= 0.6
    if (~mov).sum() >= 0.15 * len(m) and mov.sum() >= 30:
        B, inlb = cv2.estimateAffinePartial2D(p0[mov], p1[mov], method=cv2.RANSAC, ransacReprojThreshold=2.0)
        if B is not None and inlb is not None and inlb.sum() >= 25 and inlb.sum() >= 0.4 * mov.sum():
            sb = math.hypot(B[0, 0], B[1, 0])
            if abs(sb - 1) > 0.005 or math.hypot(B[0, 2], B[1, 2]) > 2:
                return float(sb), math.degrees(math.atan2(B[1, 0], B[0, 0])), float(B[0, 2]), float(B[1, 2])
    A, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if A is None or inl is None or inl.sum() < 40 or inl.sum() < 0.35 * len(m):
        return None
    return float(math.hypot(A[0, 0], A[1, 0])), math.degrees(math.atan2(A[1, 0], A[0, 0])), float(A[0, 2]), float(A[1, 2])


def eventos_do_plano(Q, p, fps, cinzas=None):
    a, b = p
    seg = Q[a:b]
    E = []
    sat = np.array([q["sat"] for q in seg])
    luma = np.array([q["luma"] for q in seg])
    nit = np.array([q["nitidez"] for q in seg])
    flx = np.array([q["fluxo"] for q in seg[1:]] or [0])
    base = {"de": a, "ate": b, "dur_q": b - a, "dur_s": round((b - a) / fps, 3),
            "inicio_s": round(a / fps, 3), "fim_s": round(b / fps, 3),
            "luma": round(float(luma.mean()), 1), "sat": round(float(sat.mean()), 3)}
    preto = luma < 5
    if preto.all():
        return {**base, "eventos": [{"tipo": "tela_preta", "txt": "tela preta"}]}
    ca = cartao(seg, cinzas[a:b] if cinzas else [])
    if ca:
        E.append(ca)
    tts = [tipo_tela(q) for q in seg]
    if not ca and all(tts) and len(set(tts)) == 1:
        cor = seg[len(seg) // 2].get("cor_mediana", "#000000")
        com_texto = float(np.median([q["lisa"] for q in seg])) < 0.985
        nome = {"preto": "tela preta", "branco": "tela branca", "cor": f"tela de cor ({cor})"}[tts[0]]
        e = {"tipo": "tela_preta", "txt": nome + (" com texto" if com_texto else "")}
        if tts[0] != "preto":
            e["cor"] = cor
        ev = [e]
        if tts[0] != "cor" and float(sat.max()) < 0.06:
            ev.append({"tipo": "pb", "txt": "plano inteiro sem cor"})
        return {**base, "eventos": ev}
    # P&B e transição de cor
    pb = sat < 0.09
    # P&B para cor só conta se a troca for grande (lado colorido > 0,15) e durar 4+ quadros de cada lado:
    # céu e mar acinzentados ficam perto de 0,08 sem ser P&B
    if pb.any() and not pb.all():
        j = int(np.where(pb[:-1] != pb[1:])[0][0])
        lado_cor = sat[j + 1:] if pb[0] else sat[:j + 1]
        if lado_cor.size < 4 or j + 1 < 4 or float(np.median(lado_cor)) < 0.15:
            pb = np.zeros_like(pb)
    if pb.all() and float(sat.max()) >= 0.06:
        pb = np.zeros_like(pb)
    if pb.any() and not pb.all() and cinzas:
        # troca de cor no mesmo take: a imagem dos dois lados é a mesma (parede branca que entra no quadro não é P&B)
        j = int(np.where(pb[:-1] != pb[1:])[0][0])
        g0, g1 = cinzas[a + max(0, j - 2)], cinzas[a + min(len(pb) - 1, j + 3)]
        if g0.shape == g1.shape and float(np.abs(np.float32(g0) - np.float32(g1)).mean()) > 22:
            pb = np.zeros_like(pb)
    if pb.all():
        E.append({"tipo": "pb", "txt": "plano inteiro em preto e branco"})
    elif pb.any():
        qx = a + int(np.where(~pb)[0][0] if pb[0] else np.where(pb)[0][0])
        E.append({"tipo": "pb_para_cor" if pb[0] else "cor_para_pb", "q": qx, "t": round(qx / fps, 3),
                  "txt": f"{'P&B para cor' if pb[0] else 'cor para P&B'} no quadro {qx} ({qx / fps:.2f} s)"})
        j = np.where(pb[:-1] != pb[1:])[0][0]
        k0, k1 = max(0, j - 6), min(len(sat) - 1, j + 7)
        dur = int(np.sum((sat[k0:k1] > 0.09) & (sat[k0:k1] < 0.85 * sat[k1])))
        E[-1]["txt"] += f", transição em ~{max(dur, 1)} quadros no mesmo take"
        E[-1]["valor"] = max(dur, 1)
    # texto branco entrando derruba a saturação média um pouco: animação de cor de verdade pede variação > 50% e > 0,12
    # só nos quadros com luz: entrada e saída do preto também mexem na saturação medida
    acesa = luma >= 0.6 * luma.max()
    sat_l = sat[acesa] if acesa.sum() > 3 else sat
    # degrau (a cor muda de um quadro para o outro) é corte, flash ou negativo, não cor animada
    degrau = len(sat_l) > 1 and float(np.abs(np.diff(sat_l)).max()) >= 0.6 * float(sat_l.max() - sat_l.min())
    if len(sat_l) > 3 and sat_l.max() > 0.09 and (sat_l.max() - sat_l.min()) / max(sat_l.max(), 1e-3) > 0.5 \
            and sat_l.max() - sat_l.min() > 0.12 and not pb.any() and not degrau:
        idx = np.where(acesa)[0] if acesa.sum() > 3 else np.arange(len(sat))
        sm = np.convolve(sat_l, np.ones(3) / 3, "same") if len(sat_l) > 5 else sat_l
        s0, s1, smax = float(np.median(sm[:3])), float(np.median(sm[-3:])), float(sm.max())
        lim0, lim1 = s0 + 0.15 * (s1 - s0), s0 + 0.85 * (s1 - s0)
        sobe = s1 > s0
        j0 = int(np.argmax(sm >= lim0)) if sobe else int(np.argmax(sm <= lim0))
        j1 = int(np.argmax(sm >= lim1)) if sobe else int(np.argmax(sm <= lim1))
        if abs(s1 - s0) < 0.5 * (sm.max() - sm.min()):
            # sobe e desce (ou o contrário) dentro do plano: pulso de cor; mede só o lado que muda mais
            j0, j1 = int(np.argmin(sm)), int(np.argmax(sm))
            if j0 > j1:
                j0, j1 = j1, j0
            s0, s1 = float(sm[j0]), float(sm[j1])
            sobe = s1 > s0
        j1 = max(j1, j0 + 1)
        qx = a + int(idx[min(j0, len(idx) - 1)])
        qz = a + int(idx[min(j1, len(idx) - 1)])
        # curva quadro a quadro (relativa ao máximo do plano): a montagem refaz a mesma forma, não só uma rampa reta
        pontos = [[round(k / fps, 3), round(float(sat[k]) / max(float(sat.max()), 1e-3), 2)] for k in range(len(sat))]
        if len(pontos) > 40:
            pontos = pontos[::int(math.ceil(len(pontos) / 40))]
        E.append({"tipo": "rampa_saturacao", "q": qx, "t": round(qx / fps, 3), "dur": round(max(1, qz - qx) / fps, 3),
                  "de": round(s0 / max(smax, 1e-3), 2), "para": round(s1 / max(smax, 1e-3), 2), "pontos": pontos,
                  "txt": f"a cor {'cresce' if sobe else 'some'} dentro do plano: saturação {s0:.2f} para {s1:.2f} "
                         f"em {max(1, qz - qx) / fps:.2f} s a partir de {qx / fps:.2f} s (cor animada)"})
    # flash e fade
    if len(luma) > 2:
        d = np.diff(luma)
        ult = -99
        for j in np.where(d > 35)[0]:
            if luma[j] < 8:
                continue   # volta de um quadro preto: é piscada preta, não flash
            # flash é pico: a luz sobe e volta (pelo menos metade da subida) em até 8 quadros. Luz que sobe e fica é
            # troca de cena ou de exposição
            pico = luma[j + 1]
            depois = luma[j + 2: j + 10]
            # degrau de luz numa imagem parada (foto ou quadro congelado que clareia de uma vez): o desenho não muda,
            # só a luz; isso é flash de edição mesmo que a luz fique
            difs = [q.get("dif", 9) for q in seg]
            parado_antes = j >= 2 and max(difs[j - 1], difs[j]) < 1.0
            parado_depois = j + 3 < len(seg) and max(difs[j + 2], difs[j + 3]) < 1.0
            if parado_antes and parado_depois and j + 1 - ult >= int(0.3 * fps):
                ult = j + 1
                qx = a + int(j) + 1
                E.append({"tipo": "flash", "q": qx, "t": round(qx / fps, 3),
                          "txt": f"flash: a imagem parada clareia de uma vez (+{d[j]:.0f}) no quadro {qx} ({qx / fps:.2f} s)"})
                continue
            # flash colado no fim do plano (o corte vem logo depois do estouro) também vale
            no_fim = len(luma) - (j + 1) <= 3
            if (depois.size and float(depois.min()) > pico - 0.5 * d[j] and not no_fim) or j + 1 - ult < int(0.3 * fps):
                continue
            ult = j + 1
            qx = a + int(j) + 1
            E.append({"tipo": "flash", "q": qx, "t": round(qx / fps, 3), "txt": f"flash: luz +{d[j]:.0f} no quadro {qx} ({qx / fps:.2f} s)"})
        # flash no 1º quadro do plano: o plano já entra estourado e a luz cai logo
        if len(luma) > 6 and luma[0] > 150 and luma[0] - float(np.median(luma[2:8])) > 40 and luma[1] < luma[0]:
            E.append({"tipo": "flash", "q": a, "t": round(a / fps, 3), "txt": f"flash: o plano entra estourado ({luma[0]:.0f}) no quadro {a}"})
        if luma[0] < 12 and luma.max() > 40:
            nq = int(np.argmax(luma > 0.8 * luma.max()))
            E.append({"tipo": "fade_in", "valor": nq, "txt": f"entra do preto em {nq} quadros"})
        if luma[-1] < 12 and luma.max() > 40:
            nq = len(luma) - 1 - int(np.where(luma > 0.8 * luma.max())[0][-1])
            E.append({"tipo": "fade_out", "valor": nq, "txt": f"sai para o preto em {nq} quadros"})
        if luma[0] > 235 and luma.min() < 190 and len(luma) > 4:
            nq = max(1, int(np.argmax(luma < luma.min() + 0.2 * (255 - luma.min()))))
            E.append({"tipo": "fade_in", "valor": nq, "cor": "branco", "txt": f"entra do branco em {nq} quadros"})
        if luma[-1] > 235 and luma.min() < 190 and len(luma) > 4:
            nq = len(luma) - 1 - int(np.where(luma < luma.min() + 0.2 * (255 - luma.min()))[0][-1])
            E.append({"tipo": "fade_out", "valor": max(1, nq), "cor": "branco", "txt": f"sai para o branco em {max(1, nq)} quadros"})
    # movimento de câmera (acumulado no plano)
    movs = [q["mov"] for q in seg[1:] if q["mov"]]
    medidos = len(movs) / max(1, len(seg) - 1)
    if len(seg) > 8 and medidos < 0.6:
        E.append({"tipo": "mov_nao_medido",
                  "txt": f"movimento de câmera não medível em {100 - medidos * 100:.0f}% dos quadros (água, névoa, borrão): conferir nas folhas"})
    if movs and medidos >= 0.6:
        esc_q = np.array([m[0] for m in movs])
        rot_q = np.array([m[1] for m in movs])
        dx_q = np.array([m[2] for m in movs])
        dy_q = np.array([m[3] for m in movs])
        # plano longo: somar o plano inteiro acumula erro. Acima de 2 s, mede por janela de 1 s e fica com a de maior
        # movimento, medida direto entre o 1º e o último quadro da janela (a soma quadro a quadro só se o direto falhar)
        jan = int(round(fps)) if len(movs) > 2 * fps else len(movs)
        melhor = None
        for k in range(0, max(1, len(movs) - jan + 1), max(1, jan // 2)):
            dd = direto(cinzas[a + k + 1], cinzas[min(b - 1, a + k + jan)]) if cinzas else None
            if dd:
                e, r, x, y_ = dd
            else:
                e = float(np.prod(esc_q[k:k + jan]))
                r = float(rot_q[k:k + jan].sum())
                x = float(dx_q[k:k + jan].sum())
                y_ = float(dy_q[k:k + jan].sum())
            mag = abs(math.log(e)) * 4 + math.hypot(x, y_) / LARG + abs(r) / 30
            if melhor is None or mag > melhor[0]:
                melhor = (mag, e, r, x, y_, k)
        _, z, rot_t, dxt, dyt, k0 = melhor
        esc = np.cumprod(esc_q[k0:k0 + jan])
        sufixo = " (janela de 1 s com mais movimento)" if jan < len(movs) else ""
        if abs(z - 1) > 0.03:
            v = np.abs(np.diff(np.log(esc))) if len(esc) > 3 else np.array([0])
            suave = len(v) > 6 and v[len(v) // 3: 2 * len(v) // 3].mean() > 1.6 * (v[:len(v) // 6].mean() + v[-len(v) // 6:].mean()) / 2 + 1e-6
            E.append({"tipo": "zoom_in" if z > 1 else "zoom_out", "valor": round(float(z), 3),
                      "txt": f"zoom {'in' if z > 1 else 'out'} de {abs(z - 1) * 100:.0f}% ({'com aceleração suave' if suave else 'linear'}){sufixo}"})
        pan = math.hypot(dxt, dyt)
        if pan > 0.06 * LARG:
            E.append({"tipo": "pan", "valor": round(pan / LARG, 3),
                      "txt": f"deslocamento de {pan / LARG * 100:.0f}% da largura (dx {dxt:+.0f}, dy {dyt:+.0f} px em 360){sufixo}"})
        if abs(rot_t) > 1.5:
            E.append({"tipo": "rotacao", "valor": round(float(rot_t), 2), "txt": f"rotação de {rot_t:+.1f} graus{sufixo}"})
        dx = np.cumsum(dx_q)
        dy = np.cumsum(dy_q)
        if len(dx) > 6:
            tr = np.hypot(dx - np.convolve(dx, np.ones(5) / 5, "same"), dy - np.convolve(dy, np.ones(5) / 5, "same"))[2:-2]
            if tr.size and tr.mean() > 1.2:
                E.append({"tipo": "tremida", "valor": round(float(tr.mean()), 2),
                          "txt": f"tremida: {tr.mean():.1f} px de vai e vem por quadro"})
    # desfoque e velocidade
    if len(nit) > 4:
        med = np.median(nit)
        gxs = np.array([max(0.1, q.get("gx", 1)) for q in seg])
        gys = np.array([max(0.1, q.get("gy", 1)) for q in seg])
        fl_q = np.array([0.0] + [q["fluxo"] for q in seg[1:]])
        baixos = np.where((nit < 0.35 * med) & (np.maximum(gxs / gys, gys / gxs) < 1.3) & (fl_q < 0.8) & (luma > 20))[0]
        if baixos.size >= 3:
            qx = a + int(baixos[0])
            E.append({"tipo": "desfoque", "q": qx, "t": round(qx / fps, 3), "valor": int(baixos.size),
                      "txt": f"desfoque em {baixos.size} quadro(s), a partir do {qx} ({qx / fps:.2f} s)"})
    if len(flx) > 6 and flx.mean() > 0.3:
        t = len(flx) // 3
        r = (flx[-t:].mean() + 1e-3) / (flx[:t].mean() + 1e-3)
        if r > 2.2 or r < 0.45:
            E.append({"tipo": "rampa_velocidade", "valor": round(float(r), 2),
                      "txt": f"o movimento na cena muda {r:.1f}x do início para o fim do plano (pode ser speed ramp: conferir nas folhas)"})
    if len(flx) > 4 and flx.max() < 0.04 and len(seg) > 8:
        E.append({"tipo": "imagem_parada", "txt": "imagem parada o plano todo (foto ou quadro congelado)"})
    rgb = np.array([q["rgb_split"] for q in seg])
    if (rgb > 1.5).sum() >= 2:
        rajadas = _rajadas(rgb > 1.5, folga=1)
        curtas = [(i, j) for i, j in rajadas if j - i <= max(2, int(0.5 * fps))]
        if (rgb > 1.5).mean() > 0.5 or not curtas:
            E.append({"tipo": "rgb_split", "valor": int((rgb > 1.5).sum()),
                      "txt": f"RGB split (aberração de cor) em {(rgb > 1.5).sum()} quadros"})
        else:
            for i, j in curtas[:4]:
                E.append({"tipo": "glitch", "q": a + i, "t": round((a + i) / fps, 3), "dur": round((j - i) / fps, 3),
                          "txt": f"glitch (canais de cor separados) de {(a + i) / fps:.2f} s por {j - i} quadro(s)"})
    br = np.array([q["barras"] for q in seg])
    if br.mean() > 0.04:
        E.append({"tipo": "barras", "valor": round(float(br.mean()), 3), "txt": f"barras pretas ({br.mean() * 100:.0f}% da altura)"})
    if len(br) > 6 and br.max() - br.min() > 0.05:
        b0, b1 = float(np.median(br[:3])), float(np.median(br[-3:]))
        if abs(b1 - b0) > 0.05:
            muda = np.where(np.abs(np.diff(br)) > 0.004)[0]
            j0, j1 = (int(muda[0]), int(muda[-1]) + 1) if muda.size else (0, len(br) - 1)
            E.append({"tipo": "barras_animadas", "q": a + j0, "t": round((a + j0) / fps, 3), "dur": round(max(1, j1 - j0) / fps, 3),
                      "de": round(b0, 3), "para": round(b1, 3),
                      "txt": f"barras pretas {'entram' if b1 > b0 else 'saem'}: de {b0 * 100:.0f}% para {b1 * 100:.0f}% da altura "
                             f"em {max(1, j1 - j0) / fps:.2f} s"})
    # trechos curtos em preto e branco dentro do plano (micro-planos P&B, P&B que pisca): sem cor nenhuma por 3+
    # quadros. Eles explicam melhor que "cor animada" ou "P&B para cor" medidos na borda do trecho
    if not any(e["tipo"] == "pb" for e in E):
        cinza = sat < 0.06
        trechos = [(i, j) for i, j in _rajadas(cinza) if j - i >= 3 and not (i == 0 and j == len(sat))]
        for i, j in trechos[:6]:
            E.append({"tipo": "pb", "q": a + i, "t": round((a + i) / fps, 3), "dur": round((j - i) / fps, 3),
                      "txt": f"trecho em preto e branco de {(a + i) / fps:.2f} a {(a + j) / fps:.2f} s"})
        if trechos:
            bordas = {a + k for i, j in trechos for k in (i, j)}
            E = [e for e in E if not (e["tipo"] in ("pb_para_cor", "cor_para_pb") or
                                      (e["tipo"] == "rampa_saturacao" and any(abs(e["q"] - b_) <= 3 for b_ in bordas)))]
    # efeitos de edição que parecem movimento de câmera: zoom digital e tremida adicionada
    ze = zoom_edicao(seg, a, fps, cinzas)
    if ze:
        E = [e for e in E if e["tipo"] not in ("zoom_in", "zoom_out")]
        E.append(ze)
    te = tremida_edicao(seg, a, fps)
    if te:
        E = [e for e in E if e["tipo"] != "tremida"]
        E.append(te)
    E += congelado_parcial(seg, a, fps)
    E += tingidos(seg, a, fps)
    if not any(e["tipo"] == "tingido" for e in E):
        E += visao_noturna(seg, a, fps)
    E += glitch_de_fita(seg, a, fps)
    # dentro da fita rasgando, o clarão faz parte do glitch
    fitas = [(e["q"], e["q"] + int(round(e["dur"] * fps))) for e in E if e.get("modo") == "fita"]
    E = [e for e in E if not (e["tipo"] == "flash" and any(x0 <= e["q"] <= x1 for x0, x1 in fitas))]
    for e in E:
        if e["tipo"] == "flash":
            e.update(forma_do_flash(Q, e["q"]))
    td = tela_dividida(cinzas[a:b] if cinzas else [])
    if td:
        E.append(td)
    return {**base, "eventos": E}


def _saturacao_neg(Q, a, b, i, j, neg):
    """quanto de cor o quadro em negativo guarda, comparado com os quadros normais vizinhos do mesmo plano (o negativo
    da referência costuma sair meio desbotado; a montagem repete a proporção)."""
    viz = [Q[k]["sat"] for k in list(range(max(a, i - 3), i)) + list(range(j, min(b, j + 3))) if not neg[k]]
    if not viz or float(np.mean(viz)) < 0.08:
        return {}
    s_abs = float(np.mean([Q[k]["sat"] for k in range(i, j)]))
    r = s_abs / float(np.mean(viz))
    return {"saturacao": round(min(1.0, max(0.0, r)), 2), "sat_quadro": round(s_abs, 3)} if r < 0.9 else {}


def negativos(Q, planos, eventos, fps, cinzas):
    """quadros em negativo (cores invertidas). Um quadro é negativo quando, entre os vizinhos (até 6 quadros para cada
    lado), há mais quadros que são o inverso dele (mesmo desenho, luz ao contrário) do que quadros parecidos com ele.
    O "flash" medido nesses quadros sai da lista (era o negativo)."""
    if not cinzas:
        return
    # correlação (não a diferença): o negativo costuma vir mais claro ou mais contrastado que o original
    mini = []
    for g in cinzas:
        m = np.float32(cv2.resize(g, (48, max(8, round(g.shape[0] * 48 / g.shape[1]))), interpolation=cv2.INTER_AREA)).ravel()
        mini.append((m - m.mean()) / (m.std() + 1e-3) if m.std() > 4 else None)
    n = len(mini)
    neg = np.zeros(n, bool)
    for i in range(n):
        if mini[i] is None:
            continue
        d_ok = d_inv = 0
        for j in range(max(0, i - 6), min(n, i + 7)):
            if j == i or mini[j] is None or mini[j].shape != mini[i].shape:
                continue
            c = float((mini[i] * mini[j]).mean())
            if c > 0.6:
                d_ok += 1
            elif c < -0.45:
                d_inv += 1
        neg[i] = d_inv > d_ok
    # quadro colado num vizinho normal parecido com ele não é negativo: é a troca de cor ou o borrão de uma transição
    # (r01 2,33 s: o filtro vermelho vira laranja e o quadro "parecia" o inverso de dois negativos de verdade ao lado)
    def _parecido_normal(i, j):
        return (0 <= j < n and not neg[j] and mini[i] is not None and mini[j] is not None
                and mini[j].shape == mini[i].shape and float((mini[i] * mini[j]).mean()) > 0.6)
    neg = np.array([bool(neg[i]) and not (_parecido_normal(i, i - 1) or _parecido_normal(i, i + 1)) for i in range(n)], bool)
    for (a, b), ev in zip(planos, eventos):
        runs = [(i, j) for i, j in _rajadas(neg[a:b]) if j - i <= max(2, int(0.5 * fps))]
        if not runs:
            continue
        qs = set()
        for i, j in runs[:10]:
            ev["eventos"].append({"tipo": "negativo", "q": a + i, "t": round((a + i) / fps, 3), "dur": round((j - i) / fps, 3),
                                  "luz": round(float(np.mean([Q[k]["luma"] for k in range(a + i, a + j)])), 1),
                                  # negativo sem cor (o quadro invertido sai cinza, como nos reels de "flash negativo")
                                  **({"sem_cor": True} if float(np.mean([Q[k]["sat"] for k in range(a + i, a + j)])) < 0.06 else {}),
                                  **_saturacao_neg(Q, a, b, a + i, a + j, neg),
                                  "txt": f"negativo (cores invertidas) em {(a + i) / fps:.2f} s por {j - i} quadro(s)"})
            qs |= set(range(a + i, a + j))
        novos = []
        for e in ev["eventos"]:
            if e["tipo"] == "tingido":
                q0, q1 = e["q"], e["q"] + int(round(e["dur"] * fps))
                dentro = sorted(q for q in qs if q0 < q < q1)
                if dentro:
                    cortes_ = [q0] + dentro + [q1]
                    for u, v in zip(cortes_[:-1], cortes_[1:]):
                        u2 = u + 1 if u in qs else u
                        if v - u2 >= 3:
                            novos.append({**e, "q": u2, "t": round(u2 / fps, 3), "dur": round((v - u2) / fps, 3)})
                    continue
            novos.append(e)
        ev["eventos"] = novos
        # o clarão e o desfoque medidos nos quadros em negativo eram o negativo; troca de cor só se cair dentro dele
        ev["eventos"] = [e for e in ev["eventos"] if not (e["tipo"] in ("flash", "desfoque") and e.get("q", -1) in qs | {max(qs) + 1})
                         and not (e["tipo"] in ("pb_para_cor", "cor_para_pb") and e.get("q", -1) in qs)]


NOMES_COR = [(0, "vermelho"), (25, "laranja"), (50, "amarelo"), (75, "verde-limão"), (120, "verde"), (170, "ciano"),
             (210, "azul"), (260, "roxo"), (300, "magenta"), (340, "rosa"), (360, "vermelho")]


def nome_cor(h):
    return min(NOMES_COR, key=lambda x: abs(x[0] - h % 360))[1]


def hue_medio(hs):
    """média circular (vermelho fica perto de 0 e de 360 ao mesmo tempo: a mediana simples erra)."""
    r = np.deg2rad(np.array(hs))
    return float(np.degrees(np.arctan2(np.sin(r).mean(), np.cos(r).mean())) % 360)


def tingidos(seg, a, fps):
    """trechos com a imagem toda de uma cor só, forte (filtro de cor por cima: vermelho, amarelo...). Troca de cor
    no meio (vermelho para amarelo) vira dois trechos."""
    tt = [q.get("tinta") for q in seg]
    # quadro escuro não carrega filtro de cor (a cor medida é a da luz da tela, do poste...)
    marca = np.array([bool(x) and x[0] > 0.85 and x[2] > 0.5 and q["luma"] > 35 for x, q in zip(tt, seg)])
    out = []
    if marca.sum() < 3:
        return out
    trechos = []
    for i, j in _rajadas(marca, folga=1):
        k0 = i
        for k in range(i + 1, j):
            if tt[k] and tt[k - 1] and abs((tt[k][1] - tt[k - 1][1] + 180) % 360 - 180) > 30:
                trechos.append((k0, k)); k0 = k
        trechos.append((k0, j))
    import colorsys
    for i, j in trechos:
        # filtro de cor entra no meio do take; cena que já é de uma cor (céu, tela, luz de neon) começa no corte
        if j - i < 3 or i < 2:
            continue
        # antes do trecho, no mesmo plano, a imagem aparece normal (sem a cor, sem negativo, com luz) por 2+ quadros
        normais = sum(1 for k in range(0, i) if not marca[k] and seg[k]["luma"] > 20 and not seg[k].get("inv")
                      and seg[k].get("sat", 0) > 0.06)
        if normais < 2:
            continue
        h = hue_medio([tt[k][1] for k in range(i, j) if tt[k]])
        # antes do trecho (pulando até 3 quadros escuros ou em negativo) a imagem não tinha essa cor: sem cor dominante
        # ou de outra cor. Cena que vai ficando colorida aos poucos (a câmera virando para a luz) não conta
        k = i - 1
        while k > 0 and i - k <= 3 and seg[k]["luma"] < 30:
            k -= 1
        x = tt[k] if k >= 0 else None
        if x and x[0] > 0.6 and x[2] > 0.3 and abs((x[1] - h + 180) % 360 - 180) <= 40:
            continue
        if k >= 1 and tt[k - 1] and tt[k - 1][0] > 0.85 and tt[k - 1][2] > 0.5 and abs((tt[k - 1][1] - h + 180) % 360 - 180) <= 40:
            continue
        r, g, b_ = colorsys.hsv_to_rgb(h / 360, 1, 1)
        cor = f"#{int(r * 255):02x}{int(g * 255):02x}{int(b_ * 255):02x}"
        tons = [seg[k].get("tons") for k in range(i, j) if seg[k].get("tons")]
        extra = {}
        if tons:
            med_hex = lambda hs: "#" + "".join("%02x" % int(np.median([int(x.lstrip("#")[c:c + 2], 16) for x in hs]))  # noqa: E731
                                               for c in (0, 2, 4))
            extra = {"sombra": med_hex([t_[0] for t_ in tons]), "luz": med_hex([t_[1] for t_ in tons])}
        out.append({"tipo": "tingido", "q": a + i, "t": round((a + i) / fps, 3), "dur": round((j - i) / fps, 3),
                    "cor": cor, "valor": round(h, 1), "nome_cor": nome_cor(h), **extra,
                    "txt": f"imagem tingida de {nome_cor(h)} ({cor}) de {(a + i) / fps:.2f} s por {(j - i) / fps:.2f} s"})
    return out[:4]


GRAO_CLARO_MIN = 1.2   # ruído temporal nas partes claras e paradas, mediana do vídeo: celular comprimido fica < 0,9
VINHETA_MAX = 0.6      # cantos / centro abaixo disso = cantos escuros


def estilo_do_video(Q, planos, eventos):
    """grão e vinheta postos na edição valem para o vídeo todo (um "look"). Medidos plano a plano, confundem com o
    ruído da câmera no escuro e com cena de cantos escuros; medidos no vídeo inteiro, só passa o que é constante."""
    vivos = [k for k, ev in enumerate(eventos) if not any(e["tipo"] == "tela_preta" for e in ev["eventos"])]
    if not vivos:
        return
    rc = [q["ruido_claro"] for q in Q if q.get("ruido_claro") is not None]
    if len(rc) >= 8 and float(np.median(rc)) > GRAO_CLARO_MIN:
        v = round(float(np.median([q["ruido"] for q in Q if q.get("ruido") is not None] or [0])), 2)
        for k in vivos:
            eventos[k]["eventos"].append({"tipo": "grao", "valor": v, "video_todo": True,
                                          "txt": f"grão de filme no vídeo todo (ruído nas partes claras {np.median(rc):.2f})"})
    vins = [float(np.mean([Q[i]["vinheta"] for i in range(planos[k][0], planos[k][1])])) for k in vivos]
    if len(vins) >= 2 and np.mean(np.array(vins) < VINHETA_MAX) >= 0.7:
        v = round(float(np.median(vins)), 2)
        for k in vivos:
            eventos[k]["eventos"].append({"tipo": "vinheta", "valor": v, "video_todo": True,
                                          "txt": f"cantos escuros no vídeo todo (vinheta, {v:.2f})"})


def _rajadas(mask, folga=0):
    """trechos contínuos de True (aceita buracos de até `folga` quadros): lista de (inicio, fim_exclusivo)."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j, buraco = i + 1, 0
        while j < n and (mask[j] or buraco < folga):
            buraco = 0 if mask[j] else buraco + 1
            j += 1
        j -= buraco
        out.append((i, j))
        i = j + 1
    return out


def zoom_edicao(seg, a, fps, cinzas):
    """zoom feito na edição (escala que muda sem paralaxe, sem giro e com o centro parado), separado do movimento da
    câmera. Devolve o evento com escala inicial/final, curva e centro, ou None."""
    movs = [q["mov"] for q in seg[1:]]
    if len(movs) < 5:
        return None
    ativo = np.array([bool(m) and abs(math.log(max(m[0], 1e-6))) > 0.0012 for m in movs])
    melhor = None
    for i, j in _rajadas(ativo, folga=1):
        ms = [m for m in movs[i:j] if m]
        if len(ms) < 4:
            continue
        ls = np.array([math.log(m[0]) for m in ms])
        if not (np.all(ls > -0.0005) or np.all(ls < 0.0005)):
            continue
        z = float(np.exp(ls.sum()))
        if abs(math.log(z)) < 0.03:
            continue
        rot = np.array([abs(m[1]) for m in ms])
        if rot.mean() > 0.15:
            continue
        w = cinzas[a].shape[1] if cinzas else LARG
        h = cinzas[a].shape[0] if cinzas else LARG * 16 / 9
        fx = np.array([m[2] / (1 - m[0]) for m in ms if abs(1 - m[0]) > 1e-4]) / w
        fy = np.array([m[3] / (1 - m[0]) for m in ms if abs(1 - m[0]) > 1e-4]) / h
        if fx.size < 3:
            continue
        cx, cy = float(np.median(fx)), float(np.median(fy))
        if not (-0.1 <= cx <= 1.1 and -0.1 <= cy <= 1.1):
            continue
        if float(np.median(np.abs(fx - cx))) > 0.2 or float(np.median(np.abs(fy - cy))) > 0.2:
            continue
        # paralaxe: no zoom digital a imagem toda escala igual; com a câmera andando, perto e longe escalam diferente
        if cinzas:
            g0, g1 = cinzas[a + 1 + i], cinzas[min(a + j, len(cinzas) - 1)]
            if not _sem_paralaxe(g0, g1):
                continue
        v = np.abs(ls)
        t3 = max(1, len(v) // 3)
        ini, meio, fim = v[:t3].mean(), v[t3:-t3].mean() if len(v) > 2 * t3 else v.mean(), v[-t3:].mean()
        if meio > 1.3 * (ini + fim) / 2:
            curva = "suave"
        elif ini > 1.6 * fim:
            curva = "desacelera"
        elif fim > 1.6 * ini:
            curva = "acelera"
        else:
            curva = "linear"
        if melhor is None or abs(math.log(z)) > abs(math.log(melhor[0])):
            melhor = (z, i, j, curva, cx, cy)
    if not melhor:
        return None
    z, i, j, curva, cx, cy = melhor
    de, para = (1.0, z) if z > 1 else (1 / z, 1.0)
    q0 = a + 1 + i
    return {"tipo": "zoom_edicao", "q": q0, "t": round(q0 / fps, 3), "dur": round((j - i) / fps, 3),
            "de": round(de, 3), "para": round(para, 3), "curva": curva,
            "centro": {"x": round(min(max(cx, 0), 1), 3), "y": round(min(max(cy, 0), 1), 3)},
            "valor": round(z, 3),
            "txt": f"zoom de edição {'in' if z > 1 else 'out'} de {abs(z - 1) * 100:.0f}% em {(j - i) / fps:.2f} s ({curva}), "
                   f"a partir de {q0 / fps:.2f} s"}


def _sem_paralaxe(g0, g1):
    cv2.setRNGSeed(SEMENTE)
    if g0.shape != g1.shape:
        g1 = cv2.resize(g1, (g0.shape[1], g0.shape[0]))
    k0, d0 = ORB_D.detectAndCompute(g0, None)
    k1, d1 = ORB_D.detectAndCompute(g1, None)
    if d0 is None or d1 is None or len(k0) < 30 or len(k1) < 30:
        return False
    m = sorted(BF_D.match(d0, d1), key=lambda x: x.distance)[:300]
    if len(m) < 30:
        return False
    p0 = np.float32([k0[x.queryIdx].pt for x in m])
    p1 = np.float32([k1[x.trainIdx].pt for x in m])
    A, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=1.2)
    return A is not None and inl is not None and inl.sum() >= 0.6 * len(m)


def tremida_edicao(seg, a, fps):
    """tremida adicionada na edição: rajada curta de vai e vem forte e rápido (a mão tremendo é mais lenta e menor)."""
    movs = [q["mov"] for q in seg[1:]]
    dx = np.array([m[2] if m else np.nan for m in movs])
    dy = np.array([m[3] if m else np.nan for m in movs])
    if len(dx) < 6:
        return None
    # quadros sem medida no meio de uma rajada são comuns (borrão): conta como movimento forte
    perdidos = np.isnan(dx)
    dx, dy = np.nan_to_num(dx), np.nan_to_num(dy)
    hp = np.hypot(dx - np.convolve(dx, np.ones(5) / 5, "same"), dy - np.convolve(dy, np.ones(5) / 5, "same"))
    forte = (hp > 5.0) | (perdidos & (np.array([q["fluxo"] for q in seg[1:]]) > 3))
    for i, j in _rajadas(forte, folga=1):
        if j - i < 4 or perdidos[i:j].mean() > 0.3:
            continue
        sx = np.sign(dx[i:j])
        trocas = int(np.sum(sx[1:] * sx[:-1] < 0))
        if trocas < 4:
            continue
        amp = float(np.nanmax(hp[i:j]))
        q0 = a + 1 + i
        return {"tipo": "tremida_edicao", "q": q0, "t": round(q0 / fps, 3), "dur": round((j - i) / fps, 3),
                "valor": round(amp / LARG, 4),
                "txt": f"tremida de edição de {(j - i) / fps:.2f} s a partir de {q0 / fps:.2f} s "
                       f"(vai e vem de {amp / LARG * 100:.1f}% da largura)"}
    return None


def congelado_parcial(seg, a, fps):
    """quadro congelado no meio do plano: a imagem andava e para de vez (4+ quadros idênticos)."""
    dif = np.array([q.get("dif", 1.0) for q in seg])
    if len(dif) < 8:
        return []
    out = []
    # quadro repetido de verdade decodifica igual (diferença ~0); cena parada ainda tem ruído de compressão
    parado = dif < 0.35
    parado[0] = False
    # congelado logo no começo do plano: entra parado e depois a imagem anda
    k = 1
    while k < len(dif) and parado[k]:
        k += 1
    # e depois anda de verdade (quadros seguidos mudando), não o vídeo de fita que repete quadro o tempo todo
    if k >= 5 and k < len(dif) - 2 and int(np.sum(dif[k:k + 6] > 0.6)) >= 5:
        out.append({"tipo": "congelado", "q": a, "t": round(a / fps, 3), "dur": round(k / fps, 3),
                    "txt": f"o plano entra congelado por {k / fps:.2f} s e depois anda"})
        parado[:k] = False
    for i, j in _rajadas(parado):
        if j - i < 4 or (i < 2 and j > len(dif) - 2):
            continue
        antes = dif[max(1, i - 6):i]
        if antes.size and float(np.median(antes)) > 0.6:
            q0 = a + i - 1
            out.append({"tipo": "congelado", "q": q0, "t": round(q0 / fps, 3), "dur": round((j - i + 1) / fps, 3),
                        "txt": f"quadro congelado em {q0 / fps:.2f} s por {(j - i + 1) / fps:.2f} s"})
    return out[:3]


def forma_do_flash(Q, q):
    """o clarão é branco liso, um zoom radial (riscos saindo do centro) ou oval (claro no meio, cantos escuros)."""
    ks = [k for k in range(q, min(len(Q), q + 3)) if Q[k]["luma"] > 0.6 * Q[q]["luma"]] or [q]
    rad = max(Q[k].get("radial", 1) for k in ks)
    vin = min(Q[k]["vinheta"] for k in ks)
    if rad > 1.8:
        return {"forma": "radial"}
    # oval: claro (luz > 170) com os cantos bem mais escuros que o meio (branco liso fica perto de 1)
    if vin < 0.8 and max(Q[k]["luma"] for k in ks) > 170:
        k = max(ks, key=lambda k_: Q[k_]["luma"])
        return {"forma": "oval", "luz_miolo": Q[k].get("miolo"), "luz_canto": Q[k].get("canto")}
    return {}


def cartao(seg, cz):
    """cartão de abertura: fundo liso claro com uma foto ou vídeo pequeno numa caixa (e texto do lado)."""
    if len(seg) < 4 or not cz:
        return None
    claros = [q for q in seg if q.get("lisa", 0) >= 0.55 and tipo_tela({**q, "lisa": 1}) == "branco"]
    if len(claros) < 0.8 * len(seg):
        return None
    g = cz[len(cz) // 2]
    fundo = float(np.median(g))
    m = (np.abs(np.float32(g) - fundo) > 30).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, area = st[k]
    H, W = g.shape
    if area < 0.03 * H * W or area > 0.6 * H * W:
        return None
    cor = seg[len(seg) // 2].get("cor_mediana", "#ffffff")
    return {"tipo": "cartao", "cor": cor,
            "caixa": {"x": round(x / W, 3), "y": round(y / H, 3), "largura": round(w / W, 3), "altura": round(h / H, 3)},
            "txt": f"cartão: fundo {cor} com a imagem numa caixa ({w / W * 100:.0f}% x {h / H * 100:.0f}% da tela)"}


def visao_noturna(seg, a, fps):
    """plano inteiro em verde quase sem cor (visão noturna de câmera antiga): matiz verde parada, concentrada, pouca
    saturação. Verde de planta é mais amarelado e mais saturado."""
    tt = [q.get("tinta") for q in seg]
    if len(seg) < 6 or not all(tt):
        return []
    conc = float(np.median([t_[0] for t_ in tt]))
    hue = float(np.median([t_[1] for t_ in tt]))
    sat = float(np.median([q["sat"] for q in seg]))
    if conc >= 0.95 and 105 <= hue <= 150 and sat < 0.3:
        import colorsys
        r_, g_, b_ = colorsys.hsv_to_rgb(hue / 360, 1, 1)
        return [{"tipo": "tingido", "q": a, "t": round(a / fps, 3), "dur": round(len(seg) / fps, 3), "forca": 0.5,
                 "cor": f"#{int(r_ * 255):02x}{int(g_ * 255):02x}{int(b_ * 255):02x}", "valor": round(hue, 1), "nome_cor": nome_cor(hue),
                 "txt": f"visão noturna: plano inteiro verde e quase sem cor ({hue:.0f} graus)"}]
    return []


def glitch_de_fita(seg, a, fps):
    """fita rasgando (VHS): faixas da imagem pulam de lado, com linhas de ruído entre elas, por vários quadros."""
    # imagem comum tem até ~15 linhas de quebra forte (horizonte, borda de mesa); a fita rasgada passa de 16 em quase
    # todos os quadros por vários quadros seguidos
    ras = np.array([q.get("rasgos", 0) >= 16 for q in seg])
    out = []
    for i, j in _rajadas(ras, folga=2):
        if j - i >= 4:
            amps = [x for k in range(i, j) for x in seg[k].get("desloc_fita") or []]
            sat_ = float(np.median([seg[k]["sat"] for k in range(i, j)]))
            extra = {"amplitude": round(float(np.percentile(amps, 75)), 2) if len(amps) >= 3 else 0.25}
            if sat_ < 0.25:
                extra["sem_cor"] = True   # fita gasta em preto e branco (o chiado colorido não conta)
            out.append({"tipo": "glitch", "modo": "fita", "q": a + i, "t": round((a + i) / fps, 3), "dur": round((j - i) / fps, 3),
                        **extra,
                        "txt": f"glitch de fita (faixas pulando de lado, linhas de ruído) de {(a + i) / fps:.2f} s por {(j - i) / fps:.2f} s"})
    return out[:3]


def tela_dividida(cinzas):
    """linha reta parada que corta a tela inteira no plano todo: tela dividida em 2 (lado a lado ou em cima e embaixo)."""
    if len(cinzas) < 6:
        return None
    idx = np.linspace(0, len(cinzas) - 1, num=min(10, len(cinzas))).astype(int)
    for eixo, nome in ((1, "lado a lado"), (0, "em cima e embaixo")):
        votos = None
        h0, w0 = cinzas[idx[0]].shape[:2]
        for k in idx:
            g = np.float32(cv2.resize(cinzas[k], (w0, h0)) if cinzas[k].shape[:2] != (h0, w0) else cinzas[k])
            d = np.abs(np.diff(g, axis=eixo))
            frac = (d > 25).mean(axis=1 - eixo)   # em quantas linhas (ou colunas) a borda aparece
            votos = frac if votos is None else np.minimum(votos, frac)
        n = len(votos)
        lo, hi = int(0.2 * n), int(0.8 * n)
        p = lo + int(np.argmax(votos[lo:hi]))
        if votos[p] > 0.8:
            return {"tipo": "tela_dividida", "orientacao": "vertical" if eixo == 1 else "horizontal",
                    "posicao": round(p / n, 3), "txt": f"tela dividida em 2 ({nome}, divisa em {p / n * 100:.0f}%)"}
    return None


def punch_in(cinzas, b, fps):
    """corte que é o mesmo take ampliado (punch-in) ou afastado: escala instantânea entre o último quadro de um plano
    e o primeiro do seguinte."""
    if not cinzas or b <= 0 or b >= len(cinzas):
        return None
    dd = direto(cinzas[b - 1], cinzas[b])
    if not dd:
        return None
    s, rot, dx, dy = dd
    if abs(rot) > 1.0 or not (1.06 <= s <= 2.5 or 0.4 <= s <= 0.94):
        return None
    h, w = cinzas[b].shape[:2]
    cx = min(max(dx / (1 - s) / w, 0.0), 1.0)
    cy = min(max(dy / (1 - s) / h, 0.0), 1.0)
    return {"tipo": "punch_in", "q": b, "t": round(b / fps, 3), "valor": round(float(s), 3),
            "centro": {"x": round(cx, 3), "y": round(cy, 3)},
            "txt": f"punch-in: o mesmo take {'ampliado' if s > 1 else 'afastado'} {abs(s - 1) * 100:.0f}% no corte"}


def texto(res):
    L = [f"{Path(res['video']).name}\n{res['quadros']} quadros a {res['fps']:.3f} fps, {len(res['planos'])} planos\n"]
    for n, p in enumerate(res["planos"], 1):
        L.append(f"Plano {n}: {p['inicio_s']:.2f} a {p['fim_s']:.2f} s ({p['dur_s']} s, quadros {p['de']} a {p['ate'] - 1}), luz {p['luma']}, saturação {p['sat']}")
        for e in p["eventos"] or [{"txt": "sem efeito medido (corte seco, câmera parada)"}]:
            L.append(f"   - {e['txt']}")
    return "\n".join(L) + "\n"


def curvas(lista, destino, rotulos=("referência", "recriação")):
    W, H, M = 1800, 1100, 60
    img = Image.new("RGB", (W, H), (14, 14, 16))
    d = ImageDraw.Draw(img)
    fnt = fonte(18)
    series = [("luz", "luma", 0, 255), ("saturação", "sat", 0, 0.6), ("nitidez", "nitidez", None, None),
              ("fluxo", "fluxo", None, None), ("escala acum.", None, None, None)]
    cores = [(255, 255, 255), (80, 200, 255)]
    n = max(r["quadros"] for r in lista)
    alt = (H - 2 * M) / len(series)
    for k, (nome, chave, lo, hi) in enumerate(series):
        y0 = M + k * alt
        d.text((8, y0 + 4), nome, font=fnt, fill=(200, 200, 200))
        vals_all = []
        for r in lista:
            Q = r["por_quadro"]
            if chave is None:
                v, acc = [], 1.0
                inicios = {p["de"] for p in r["planos"]}
                for q in Q:
                    if q["q"] in inicios:
                        acc = 1.0
                    elif q["mov"]:
                        acc *= q["mov"][0]
                    v.append(acc)
            else:
                v = [q[chave] for q in Q]
            vals_all.append(v)
        flat = [x for v in vals_all for x in v]
        a = lo if lo is not None else min(flat)
        b = hi if hi is not None else (max(flat) if max(flat) > a else a + 1)
        for i, v in enumerate(vals_all):
            pts = [(M + 80 + j * (W - 2 * M - 80) / max(n - 1, 1), y0 + alt - 10 - (min(max(x, a), b) - a) / (b - a) * (alt - 30))
                   for j, x in enumerate(v)]
            if len(pts) > 1:
                d.line(pts, fill=cores[i], width=2)
    for i, r in enumerate(lista):
        for p in r["planos"][1:]:
            x = M + 80 + p["de"] * (W - 2 * M - 80) / max(n - 1, 1)
            d.line([(x, M if i == 0 else H / 2), (x, H / 2 if i == 0 else H - M)], fill=cores[i], width=1)
        d.text((W - 320, 10 + 24 * i), f"linha {'branca' if i == 0 else 'azul'}: {rotulos[i] if len(lista) > 1 else 'vídeo'}",
               font=fnt, fill=cores[i])
    img.save(destino, quality=90)


def folhas(thumbs, Q, saida, inicios, por=150, cols=15):
    fnt = fonte(13)
    for k in range(0, len(thumbs), por):
        bloco = thumbs[k:k + por]
        h = bloco[0].shape[0]
        rows = math.ceil(len(bloco) / cols)
        img = Image.new("RGB", (cols * 122, rows * (h + 18)), (0, 0, 0))
        d = ImageDraw.Draw(img)
        for j, t in enumerate(bloco):
            x, y = (j % cols) * 122, (j // cols) * (h + 18)
            img.paste(Image.fromarray(cv2.cvtColor(t, cv2.COLOR_BGR2RGB)), (x + 1, y + 16))
            qn = k + j
            # número em amarelo = primeiro quadro de um plano
            d.text((x + 3, y + 1), str(qn), font=fnt, fill=(255, 220, 60) if qn in inicios else (170, 170, 170))
        img.save(saida / f"quadros-{k // por + 1:02d}.jpg", quality=82)


# Movimento de câmera é do take, não é efeito de edição: só vira item a conferir com --movimento.
MOVIMENTO = {"zoom_in", "zoom_out", "pan", "rotacao", "tremida", "rampa_velocidade", "mov_nao_medido", "imagem_parada"}
# Medidas que o conteúdo do take engana: viram CONFERIR, não reprovam.
FRACOS = {"vinheta", "imagem_parada", "desfoque", "rotacao", "mov_nao_medido", "barras", "rampa_velocidade", "grao",
          "tela_dividida", "barras_animadas", "tremida_edicao", "tingido"}


def cortes_da_receita(caminho):
    r = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return [p["inicio"] for p in r["planos"][1:]]


TRANS_NOME = {"dissolve": "fusão", "fade": "fade", "flash": "flash", "wipe": "cortina", "slide": "deslizar",
              "whip": "chicote", "zoom": "zoom de transição", "spin": "giro", "blur": "desfoque de transição",
              "glitch": "glitch", "shake": "tremida de transição", "cut": "corte seco", "jump": "corte seco (jump)",
              "effect": "efeito de transição", "morph": "morph", "match": "match cut", "mg_transition": "troca de layout"}
PARECIDAS = [{"whip", "slide"}, {"dissolve", "blur"}, {"flash", "fade"}]


def transicoes_detectadas(video):
    """transições vistas pelo detector de planos do rea-video (o mesmo que fez a receita), para medir a recriação
    com a mesma régua. None se o rea-video não estiver disponível."""
    try:
        import logging
        logging.getLogger("rea_video").setLevel(logging.ERROR)
        from rea_video.media import video_info
        from rea_video.shots import build_track, detect_shots
    except Exception:  # noqa: BLE001
        return None
    info = video_info(str(video))
    sh = detect_shots(build_track(str(video), info))
    out = []
    for s in sh[1:]:
        d = s.transition_dict()
        out.append({"t": round(s.start, 3), "tipo": s.transition_in, "inicio": d.get("start", s.start),
                    "fim": d.get("end", s.start), "direcao": d.get("direction"), "via": d.get("via"), "modo": d.get("mode")})
    return out


def _desc_tr(d):
    if not d:
        return "corte seco"
    x = TRANS_NOME.get(d["tipo"], d["tipo"])
    if d.get("direcao"):
        x += f" {d['direcao']}"
    if d.get("via"):
        x += f" pelo {'branco' if d['via'] == 'white' else 'preto'}"
    dur = float(d.get("fim", 0) or 0) - float(d.get("inicio", 0) or 0)
    if dur > 0:
        x += f" {dur:.2f} s"
    return x


def _mesma_familia(a, b):
    if a["tipo"] == b["tipo"]:
        return True
    return any(a["tipo"] in g and b["tipo"] in g for g in PARECIDAS)


def _estouro(Q, t, fps):
    """há um estouro de luz (subida forte e volta) a até 2 quadros do instante t?"""
    q = int(round(t * fps))
    lum = [x["luma"] for x in Q]
    for k in range(max(1, q - 2), min(len(lum) - 1, q + 3)):
        base = min(lum[max(0, k - 3):k] or [lum[k]])
        if lum[k] - base > 35:
            return True
    return False


def _perfil(g):
    p = np.float32(cv2.resize(g, (180, 320), interpolation=cv2.INTER_AREA)).mean(axis=0)
    return p - p.mean()


def _desloc(a, b, maxs=60):
    melhor = (0, -9.0)
    for s_ in range(-maxs, maxs + 1):
        x, y = (a[s_:], b[:len(b) - s_]) if s_ >= 0 else (a[:s_], b[-s_:])
        if len(x) < 60 or x.std() < 1e-3 or y.std() < 1e-3:
            continue
        c = float(np.corrcoef(x, y)[0, 1])
        if c > melhor[1]:
            melhor = (s_, c)
    return melhor


def lado_do_chicote(C, q0):
    """para que lado a imagem corre no chicote: compara o perfil das colunas (média de cada coluna) dos quadros
    borrados antes do corte com o último quadro nítido do plano que sai. O borrão espalha o desenho, mas o perfil
    desliza para o lado do movimento. Devolve "left", "right" ou None (sem como medir)."""
    if q0 < 3 or q0 >= len(C):
        return None
    nit = [float(cv2.Laplacian(C[k], cv2.CV_64F).var()) for k in range(max(0, q0 - 12), q0)]
    base = max(0, q0 - 12)
    ref_n = float(np.median(nit[:max(1, len(nit) - 4)]))
    k = q0 - 1
    while k > base and nit[k - base] < 0.5 * ref_n:
        k -= 1
    if k >= q0 - 1 or C[k].shape != C[q0 - 1].shape:
        return None
    S = _perfil(C[k])
    soma, sinais = 0.0, []
    for j in range(k + 1, q0):
        d, c = _desloc(S, _perfil(C[j]))
        if c >= 0.7 and abs(d) >= 5:
            soma += np.sign(d) * c
            sinais.append(np.sign(d))
    # só afirma o lado com 2 quadros ou mais concordando e nenhum contra (clipe liso, sem textura, não dá medida)
    if len(sinais) < 2 or len(set(sinais)) > 1 or abs(soma) < 1.4:
        return None
    # deslocamento positivo: o desenho do quadro nítido aparece mais à esquerda no borrado (a imagem correu para a esquerda)
    return "left" if soma > 0 else "right"


def movimento_lateral(C, q0, fps):
    """chicote: em volta do corte q0, quantos quadros seguidos a imagem corre forte para o mesmo lado (correlação de
    fase entre vizinhos, ou o borrão direcional quando a imagem some no borrão). Devolve (lado, quadros)."""
    lado, n_max = None, 0
    seq = []
    for k in range(max(1, q0 - 8), min(len(C), q0 + 9)):
        a, b = C[k - 1], C[k]
        if a.shape != b.shape:
            seq.append(0); continue
        a32 = np.float32(cv2.resize(a, (160, round(a.shape[0] * 160 / a.shape[1]))))
        b32 = np.float32(cv2.resize(b, (160, round(b.shape[0] * 160 / b.shape[1]))))
        (dx, dy), resp = cv2.phaseCorrelate(a32, b32)
        gx = float(np.abs(cv2.Sobel(b32, cv2.CV_32F, 1, 0)).mean())
        gy = float(np.abs(cv2.Sobel(b32, cv2.CV_32F, 0, 1)).mean())
        # borrão horizontal: some o detalhe na horizontal e fica o vertical
        borrado = gy > 1.8 * gx
        seq.append(np.sign(dx) if (abs(dx) > 3 and abs(dx) > 2 * abs(dy)) else (9 if borrado else 0))
    run, sinal = 0, 0
    for v in seq:
        if v == 9 or (v != 0 and (sinal == 0 or v == sinal)):
            run += 1
            if v in (1, -1):
                sinal = v
            if run > n_max:
                n_max, lado = run, sinal
        else:
            run, sinal = (1, v) if v in (1, -1) else (0, 0)
    if n_max < 2:
        return None, 0
    return ("right" if lado > 0 else "left") if lado else "borrão", n_max


def _lado(M, t):
    """lado do chicote medido no plano que começa em t (efeitos.json, "lado_entrada")."""
    q0 = int(round(t * M["fps"]))
    return next((p.get("lado_entrada") for p in M["planos"] if abs(p["de"] - q0) <= 1), None)


def confere_transicoes(rj, ref, nossa, L, NQ=None, RQ=None, RC=None, NC=None, Rm=None, Nm=None):
    """cada transição da receita (que não é corte seco) procurada na recriação com o mesmo detector."""
    alvo = [p_ for p_ in rj["planos"][1:] if (p_.get("transicao") or {}).get("tipo", p_.get("transicao_entrada")) not in ("start", "cut", "jump")]
    TR = transicoes_detectadas(ref)
    fps = float(rj["ref"]["fps"])
    falhas, cobertos = 0, set()
    # direto: chicote na referência (o detector viu E tem borrão no corte) onde a receita pôs corte seco
    if TR is not None and Rm is not None and Nm is not None:
        for p_ in rj["planos"][1:]:
            tr_ = p_.get("transicao") or {}
            if tr_.get("tipo", p_.get("transicao_entrada")) not in ("cut", "jump"):
                continue
            t = float(p_["inicio"])
            r_ = min((d for d in TR if abs(d["t"] - t) <= 3.5 / fps), key=lambda d: abs(d["t"] - t), default=None)
            if not r_ or r_["tipo"] != "whip" or borrao_no_corte(Rm, t)[0] < 1:
                continue
            ign = next((x for x in p_.get("nao_e_edicao") or [] if x.get("tipo") == "whip"), None)
            w_n, e_n = borrao_no_corte(Nm, t)
            eixo_r = "vertical" if r_.get("direcao") in ("up", "down") else "horizontal"
            w_n = w_n if e_n == eixo_r else 0
            if ign:
                L.append(f"   IGNORADO (direto) chicote na referência em {t:.2f} s (revisão: {ign.get('motivo') or 'do take'})")
            elif w_n >= 1:
                L.append(f"   PASSOU   (direto) chicote na referência em {t:.2f} s e borrão na recriação")
            else:
                L.append(f"   FALTOU   (direto) chicote na referência em {t:.2f} s e CORTE SECO na recriação  <- a receita não tem isso: ponha transição whip no plano {p_['n']}")
                falhas += 1
            RESULTADOS.append({"plano": p_["n"], "item": "direto", "tipo": "whip", "t": t, "resultado": L[-1].split()[0]})
    if not alvo:
        return falhas, set()
    TN = transicoes_detectadas(nossa)
    if TN is None:
        L.append("Transições: o detector do rea-video não está disponível; confira na folha efeitos-lado-a-lado.jpg\n")
        return falhas, set()
    TR = TR or []
    L.append(f"Transições da receita: {len(alvo)} (medidas com o detector de planos nos dois vídeos)")
    for p_ in alvo:
        tr = p_.get("transicao") or {"tipo": p_["transicao_entrada"], "inicio": p_["inicio"], "fim": p_["inicio"]}
        t = float(p_["inicio"])
        cobertos.add(round(t, 3))
        tol = max(3.5 / fps, (float(tr.get("fim", t)) - float(tr.get("inicio", t))) / 2 + 2.5 / fps)
        perto = lambda lst: min((d for d in lst if abs(d["t"] - t) <= tol), key=lambda d: abs(d["t"] - t), default=None)  # noqa: E731
        n_, r_ = perto(TN), perto(TR)
        n_ef = n_ if n_ and n_["tipo"] not in ("cut", "jump") else None
        r_ef = r_ if r_ and r_["tipo"] not in ("cut", "jump") else None
        rot = f"   plano {p_['n']} ({t:.2f} s) receita: {_desc_tr(tr)} | recriação: {_desc_tr(n_ef)}"
        # duração-alvo: a que o MESMO detector mede na referência (a receita pode ter vindo de outra medida)
        alvo_d = (float(r_ef["fim"]) - float(r_ef["inicio"])) if r_ef and r_ef["tipo"] == tr["tipo"] else \
            (float(tr.get("fim", t)) - float(tr.get("inicio", t)))
        q2 = 2.5 / fps
        if tr["tipo"] == "flash" and NQ is not None:
            # flash: mede direto nos quadros (estouro de luz e quantos quadros ele dura), com a mesma régua nos dois
            t_f = float(tr.get("inicio", t))
            ok = _estouro(NQ, t, fps) or _estouro(NQ, t_f, fps)
            w_n = largura_flash(NQ, t, fps)
            w_r = largura_flash(RQ, t, fps) if RQ is not None else w_n
            if ok and abs(w_n - w_r) <= 2:
                L.append(f"   PASSOU   {rot[3:]} (estouro de luz de {w_n} quadro(s); a referência tem {w_r})")
            elif ok:
                L.append(f"   ABAIXO   {rot[3:]} (estouro de {w_n} quadro(s); a referência tem {w_r}; tolerância 2)")
                falhas += 1
            else:
                L.append(f"   FALTOU   {rot[3:]} (sem estouro de luz no corte)")
                falhas += 1
        elif tr["tipo"] == "whip" and Rm is not None and Nm is not None:
            # chicote medido pelo que aparece na tela: o borrão no corte (quantos quadros, em que eixo). O nome que o
            # detector dá muda com a textura do clipe, então não decide sozinho
            w_n, eixo_n = borrao_no_corte(Nm, t)
            w_r, _ = borrao_no_corte(Rm, t)
            alvo_w = int(tr.get("largura_q") or max(2, round((float(tr.get("fim", t)) - float(tr.get("inicio", t))) * fps)))
            eixo_alvo = "vertical" if tr.get("direcao") in ("up", "down") else "horizontal"
            na_ref = bool(r_ef and r_ef["tipo"] == "whip") or w_r >= 1
            info = f"borrão de {w_n} quadro(s) no eixo {eixo_n or '-'}; a receita pede {alvo_w}; na referência a mesma régua mede {w_r}"
            rot = f"   plano {p_['n']} ({t:.2f} s) receita: {_desc_tr(tr)} | recriação:"
            if not na_ref and not tr.get("conferido"):
                L.append(f"   ABAIXO   {rot[3:]} ({info}) <- a referência não mostra chicote nem borrão aqui: receita errada?")
                falhas += 1
            elif w_n == 0:
                L.append(f"   FALTOU   {rot[3:]} (sem borrão no corte da recriação)")
                falhas += 1
            elif eixo_n != eixo_alvo:
                # borrão sem direção é desfoque do clipe, não chicote: o chicote borra no eixo do movimento
                L.append(f"   FALTOU   {rot[3:]} ({info}: o borrão não tem a direção do chicote)")
                falhas += 1
            elif _lado(Rm, t) and _lado(Nm, t) and _lado(Rm, t) != _lado(Nm, t):
                # o lado também: a imagem corre para a esquerda numa e para a direita na outra
                L.append(f"   FALTOU   {rot[3:]} ({info}; a imagem corre para a {'esquerda' if _lado(Nm, t) == 'left' else 'direita'}"
                         f" na recriação e para a {'esquerda' if _lado(Rm, t) == 'left' else 'direita'} na referência)")
                falhas += 1
            elif abs(w_n - alvo_w) > 2:
                L.append(f"   ABAIXO   {rot[3:]} ({info}; tolerância 2 quadros)")
                falhas += 1
            else:
                lr_ = _lado(Rm, t)
                L.append(f"   PASSOU   {rot[3:]} ({info}" + (f"; corre para a {'esquerda' if lr_ == 'left' else 'direita'} como na referência"
                                                          if lr_ and _lado(Nm, t) == lr_ else "") + ")")
        elif n_ef and (n_ef["tipo"] == tr["tipo"] or (r_ef and n_ef["tipo"] == r_ef["tipo"])):
            d_n = float(n_ef["fim"]) - float(n_ef["inicio"])
            ok_dir = not (tr.get("direcao") and n_ef.get("direcao") and tr["direcao"] != n_ef["direcao"])
            ok_via = not (tr.get("via") and n_ef.get("via") and tr["via"] != n_ef["via"])
            ok_dur = alvo_d < 3 / fps or abs(d_n - alvo_d) <= q2
            if ok_dir and ok_via and ok_dur:
                L.append(f"   PASSOU   {rot[3:]}")
            else:
                motivo = "direção diferente" if not ok_dir else ("cor do fade diferente" if not ok_via else
                                                                  f"duração {d_n:.2f} s, a referência tem {alvo_d:.2f} s (tolerância 2 quadros)")
                L.append(f"   ABAIXO   {rot[3:]} ({motivo})")
                falhas += 1
        else:
            L.append(f"   FALTOU   {rot[3:]}" + (f" (o detector vê {_desc_tr(r_ef)} na referência)" if r_ef else ""))
            falhas += 1
        RESULTADOS.append({"plano": p_["n"], "item": "transicao", "tipo": tr["tipo"], "t": t, "resultado": L[-1].split()[0]})
    L.append("")
    return falhas, cobertos


# tipos que o medidor sabe achar num vídeo (os outros só se conferem olhando)
MEDIVEIS = {"pb", "pb_para_cor", "cor_para_pb", "rampa_saturacao", "flash", "fade_in", "fade_out", "tela_preta", "desfoque",
            "rgb_split", "glitch", "vinheta", "barras", "barras_animadas", "zoom_edicao", "punch_in", "tremida_edicao",
            "congelado", "grao", "tela_dividida", "negativo", "tingido", "cartao", "borrao_velocidade"}
# efeito que aparece na recriação sem estar na receita e salta aos olhos (o resto costuma ser do clipe da pessoa)
GRITANTES = {"pb", "pb_para_cor", "cor_para_pb", "flash", "negativo", "glitch", "tingido", "congelado", "tela_preta"}


def _na_janela(e, rj, fps):
    """o evento cai dentro de uma transição da receita (o clarão do flash, o borrão do desfoque) ou de um glitch."""
    if "t" not in e:
        return False
    for p_ in rj["planos"]:
        for g in p_.get("efeitos", []):
            if g["tipo"] == "glitch" and "t" in g and float(g["t"]) - 2.5 / fps <= e["t"] <= float(g["t"]) + float(g.get("dur") or 0) + 2.5 / fps:
                return True
    for p_ in rj["planos"]:
        tr = p_.get("transicao") or {}
        if tr.get("tipo") not in (None, "start", "cut", "jump"):
            a = min(float(tr.get("inicio", p_["inicio"])), p_["inicio"]) - 2.5 / fps
            z = max(float(tr.get("fim", p_["inicio"])), p_["inicio"]) + 2.5 / fps
            if a <= e["t"] <= z:
                return True
    return False


def _tinta_janela(Q, t, dur, fps):
    """matiz da recriação no trecho pedido, se a imagem estiver de uma cor só (média circular)."""
    a, b = int(round(t * fps)), int(round((t + dur) * fps))
    hs = [q["tinta"][1] for q in Q[a:max(a + 1, b)] if q.get("tinta") and q["tinta"][0] > 0.85 and q["tinta"][2] > 0.3]
    if len(hs) < max(1, 0.6 * (b - a)):
        return None
    return hue_medio(hs)


def _iou(a, b):
    ax1, ay1 = a["x"] + a["largura"], a["y"] + a["altura"]
    bx1, by1 = b["x"] + b["largura"], b["y"] + b["altura"]
    iw, ih = max(0.0, min(ax1, bx1) - max(a["x"], b["x"])), max(0.0, min(ay1, by1) - max(a["y"], b["y"]))
    inter = iw * ih
    uni = a["largura"] * a["altura"] + b["largura"] * b["altura"] - inter
    return inter / uni if uni > 0 else 0.0


def _tons_parecidos(Q, e, fps):
    """cor da sombra e da luz da recriação no trecho do tingido parecidas com as pedidas (matiz até 35 graus, ou as
    duas quase sem cor)."""
    import colorsys
    a, b = int(round(float(e["t"]) * fps)), int(round((float(e["t"]) + float(e.get("dur") or 0.2)) * fps))
    tons = [q.get("tons") for q in Q[a:max(a + 1, b)] if q.get("tons")]
    if not tons:
        return False
    def hsv(hx):
        h = hx.lstrip("#")
        return colorsys.rgb_to_hsv(*(int(h[k:k + 2], 16) / 255 for k in (0, 2, 4)))
    for i, alvo in ((0, e["sombra"]), (1, e["luz"])):
        hs = [hsv(t[i]) for t in tons]
        h_m = hue_medio([x[0] * 360 for x in hs])
        s_m = float(np.median([x[1] for x in hs]))
        ha, sa, _ = hsv(alvo)
        if sa < 0.2 and s_m < 0.25:
            continue
        if abs((h_m - ha * 360 + 180) % 360 - 180) > 35:
            return False
    return True


DIRETOS = {"pb", "pb_para_cor", "cor_para_pb", "rampa_saturacao", "flash", "negativo", "congelado", "tingido", "tela_preta"}


def _mini(g):
    # tamanho fixo: o recorte de faixa preta pode mudar a altura entre quadros
    m = np.float32(cv2.resize(g, (48, 48), interpolation=cv2.INTER_AREA)).ravel()
    return (m - m.mean()) / (m.std() + 1e-3)


def _plano_de(M, k):
    for p_ in M["planos"]:
        if p_["de"] <= k < p_["ate"]:
            return p_["de"], p_["ate"]
    return 0, M["quadros"]


def borrao_no_corte(M, t, lados=False):
    """largura do borrão de transição (chicote): a partir do corte, para cada lado, quantos quadros seguidos ficam com
    menos da metade da nitidez típica DO PRÓPRIO PLANO (mediana do plano longe do corte). Assim o borrão de câmera que
    o plano inteiro já tem não conta; só o que a transição acrescenta. Devolve (quadros, eixo do borrão)."""
    Q, fps = M["por_quadro"], M["fps"]
    q0 = int(round(t * fps))
    planos = M["planos"]
    ant = next((p for p in planos if p["de"] < q0 <= p["ate"] and abs(p["ate"] - q0) <= 1), None)
    dep = next((p for p in planos if abs(p["de"] - q0) <= 1), None)

    def an(k):   # quanto o detalhe some num eixo e fica no outro (borrão de movimento)
        gx, gy = max(0.1, Q[k].get("gx", 1)), max(0.1, Q[k].get("gy", 1))
        return max(gy / gx, gx / gy)

    def tipico(p, perto_fim):
        ks = list(range(p["de"], p["ate"]))
        # a régua é o próprio plano logo antes do borrão (6 a 14 quadros do corte): clipe que vai perdendo o foco aos
        # poucos não conta como borrão de chicote
        longe = [k for k in ks if (6 < p["ate"] - k <= 14 if perto_fim else 6 <= k - p["de"] < 14)]
        use = longe if len(longe) >= 3 else ks
        return (float(np.median([Q[k]["nitidez"] for k in use])) if use else 0.0,
                float(np.median([an(k) for k in use])) if use else 1.0)

    def borrado(k, typ):
        # menos da metade da nitidez do plano, ou detalhe sumindo num eixo bem mais que no resto do plano
        return Q[k]["nitidez"] < 0.5 * typ[0] or an(k) > max(1.6, 1.45 * typ[1])

    def razao_tipica(p, perto_fim):
        ks = list(range(p["de"], p["ate"]))
        longe = [k for k in ks if (p["ate"] - k > 6 if perto_fim else k - p["de"] >= 6)] or ks
        return float(np.median([max(0.1, Q[k].get("gy", 1)) / max(0.1, Q[k].get("gx", 1)) for k in longe]))

    largura, ks_b, rel = 0, [], []
    if ant:
        typ = tipico(ant, True)
        rt = razao_tipica(ant, True)
        k = min(q0, ant["ate"]) - 1
        while k >= ant["de"] and borrado(k, typ) and q0 - k <= 15:
            ks_b.append(k); rel.append(max(0.1, Q[k].get("gy", 1)) / max(0.1, Q[k].get("gx", 1)) / rt); k -= 1
    if dep:
        typ = tipico(dep, False)
        rt = razao_tipica(dep, False)
        k = max(q0, dep["de"])
        while k < dep["ate"] and borrado(k, typ) and k - q0 < 15:
            ks_b.append(k); rel.append(max(0.1, Q[k].get("gy", 1)) / max(0.1, Q[k].get("gx", 1)) / rt); k += 1
    largura = len(ks_b)
    q0_ = int(round(t * M["fps"]))
    n_antes = sum(1 for k in ks_b if k < q0_)
    if not largura:
        return (0, None, 0, 0) if lados else (0, None)
    gx = float(np.mean([Q[k].get("gx", 0) for k in ks_b]))
    gy = float(np.mean([Q[k].get("gy", 0) for k in ks_b]))
    eixo = "horizontal" if gy > 1.3 * gx else ("vertical" if gx > 1.3 * gy else "sem direção")
    if eixo == "sem direção" and rel:
        # clipe com pouca textura: o eixo aparece na MUDANÇA da proporção entre detalhe vertical e horizontal,
        # comparada com o próprio plano longe do corte
        r_ = float(np.median(rel))
        eixo = "horizontal" if r_ > 1.3 else ("vertical" if r_ < 1 / 1.3 else "sem direção")
    if lados:
        return largura, eixo, n_antes, largura - n_antes
    return largura, eixo


def largura_flash(Q, t, fps):
    """quantos quadros o clarão em volta de t fica acima da metade da subida (mesma régua nos dois vídeos)."""
    q = int(round(t * fps))
    lum = [x["luma"] for x in Q]
    if not lum:
        return 0
    k0 = max(0, q - 4)
    pico = max(range(k0, min(len(lum), q + 6)), key=lambda k: lum[k])
    base = min(lum[max(0, pico - 6):pico] or [lum[pico]])
    meio = base + (lum[pico] - base) / 2
    a = pico
    while a > 0 and lum[a - 1] > meio:
        a -= 1
    b = pico
    while b + 1 < len(lum) and lum[b + 1] > meio:
        b += 1
    return b - a + 1


def escala_bruta(A, B, cx=0.5, cy=0.5):
    """escala de A para B por busca direta (amplia A em volta do centro e acha a que mais parece B). Funciona em imagem
    com pouco detalhe e com cor trocada (compara as imagens normalizadas)."""
    h, w = A.shape[:2]
    A_ = cv2.resize(A, (160, round(h * 160 / w))).astype(np.float32)
    B_ = cv2.resize(B, (160, round(h * 160 / w))).astype(np.float32)
    nz = lambda x: (x - x.mean()) / (x.std() + 1e-3)  # noqa: E731
    Bn = nz(B_)
    melhor = (1e9, 1.0)
    hh, ww = A_.shape
    for s_ in np.exp(np.linspace(math.log(0.6), math.log(1.67), 81)):
        M = np.float32([[s_, 0, (1 - s_) * cx * ww], [0, s_, (1 - s_) * cy * hh]])
        W_ = cv2.warpAffine(A_, M, (ww, hh), borderMode=cv2.BORDER_REFLECT)
        m = 8
        d = float(np.abs(nz(W_[m:-m, m:-m]) - Bn[m:-m, m:-m]).mean())
        if d < melhor[0]:
            melhor = (d, float(s_))
    return melhor[1]


def _existe_na_ref(e, R):
    """o efeito da receita aparece na referência? (mesmas medidas usadas na recriação). None = não dá para dizer."""
    fps = R["fps"]
    Q, C = R["por_quadro"], R.get("_cinzas")
    if e["tipo"] in ("negativo", "flash", "pb"):
        ok, _ = _confere_janela(e, None, R, C, mesmo_plano=False)
        return ok
    a = int(round(float(e["t"]) * fps)) + 1
    b = int(round((float(e["t"]) + float(e.get("dur") or 0.2)) * fps))
    if e["tipo"] == "congelado":
        difs = [q["dif"] for q in Q[a:max(a + 1, b)]]
        return (sum(1 for d_ in difs if d_ < 0.35) / max(1, len(difs))) >= 0.8 if difs else None
    if e["tipo"] == "tingido":
        h = _tinta_janela(Q, float(e["t"]), float(e.get("dur") or 0.2), fps)
        return None if h is None else abs((h - float(e.get("valor") or 0) + 180) % 360 - 180) <= 25
    return None


def _confere_janela(e, R, N, NC, mesmo_plano=True):
    """mede o efeito direto nos quadros da recriação, no trecho que a receita pede (até 2 quadros de folga)."""
    fps = N["fps"]
    Q = N["por_quadro"]
    a = int(round(float(e["t"]) * fps))
    b = max(a + 1, int(round((float(e["t"]) + float(e.get("dur") or 1 / fps)) * fps)))
    if e["tipo"] == "flash":
        return (_estouro(Q, float(e["t"]), fps), "estouro de luz no instante" if _estouro(Q, float(e["t"]), fps) else "sem estouro de luz")
    if e["tipo"] == "pb":
        cin = [q["sat"] < 0.07 for q in Q[a:b]]
        f = sum(cin) / max(1, len(cin))
        return f >= 0.8, f"{f * 100:.0f}% dos quadros do trecho sem cor"
    if e["tipo"] == "negativo":
        if NC is None:
            return False, "sem quadros"
        # na recriação o negativo é do próprio clipe do plano; na referência pode ser o inverso do plano vizinho
        # (o quadro negativo fica no corte), então lá vale vizinho de qualquer lado
        p0, p1 = _plano_de(N, a) if mesmo_plano else (0, len(NC))
        fora = [k for k in (a - 1, a - 2, a - 3, b, b + 1, b + 2) if p0 <= k < p1 and not a <= k < b]
        if not fora:
            return None, "o plano inteiro está em negativo: sem quadro normal do mesmo clipe para comparar (olhar a folha)"
        corrs = []
        for k in range(a, min(b, len(NC))):
            if float(NC[k].std()) < 4:
                continue   # quadro chapado (tela branca ou preta): não dá para comparar o desenho
            m = _mini(NC[k])
            corrs.append(min(float((m * _mini(NC[j])).mean()) for j in fora if float(NC[j].std()) >= 4) if any(float(NC[j].std()) >= 4 for j in fora) else 0)
        if not corrs:
            return None, "quadro chapado (tela de uma cor): olhar a folha"
        ok = bool(corrs) and float(np.mean(corrs)) < -0.15
        return ok, f"correlação com os quadros vizinhos {np.mean(corrs) if corrs else 0:.2f} (negativo = abaixo de -0,15)"
    return False, "?"


def _curva_parecida(QR, QN, t, dur, fps):
    """correlação entre a saturação quadro a quadro da referência e da recriação no trecho da troca de cor (com 3
    quadros de folga de cada lado). Mede forma e tempo juntos; a saturação absoluta depende do clipe."""
    a, b = max(0, int(round(t * fps)) - 3), int(round((t + dur) * fps)) + 4
    r = np.array([q["sat"] for q in QR[a:b]])
    nn = np.array([q["sat"] for q in QN[a:b]])
    k = min(len(r), len(nn))
    if k < 4 or np.ptp(r[:k]) < 0.05:
        return None
    r, nn = r[:k], nn[:k]
    if np.ptp(nn) < 1e-4:
        return 0.0
    return float(np.corrcoef(r, nn)[0, 1])


def confere_direto(n, pr, pn, alvo, plano_rec, R, N, L):
    """referência x recriação direto, sem olhar a receita: todo evento de cor, luz e tempo medido na referência tem que
    estar na recriação. Se a receita não tem, FALTOU (a receita precisa ser corrigida) ou, se quem revisou confirmou nos
    quadros que é do take e não de edição, IGNORADO (lista "nao_e_edicao" do plano)."""
    fps = R["fps"]
    ign = plano_rec.get("nao_e_edicao") or []
    falhas = 0

    def ignorado(tipo, t):
        return next((x for x in ign if x.get("tipo") == tipo and (x.get("t") is None or t is None or abs(float(x["t"]) - t) <= 0.15)), None)

    def na_receita(e):
        tr_ = plano_rec.get("transicao") or {}
        if e["tipo"] == "flash" and tr_.get("tipo") in ("flash", "fade") and "t" in e and \
                float(tr_.get("inicio", plano_rec["inicio"])) - 3 / fps <= e["t"] <= max(float(tr_.get("fim", 0)), plano_rec["inicio"]) + 3 / fps:
            return True   # o clarão é a própria transição
        if e["tipo"] in ("flash", "pb_para_cor", "cor_para_pb", "rampa_saturacao") and "t" in e and any(
                a["tipo"] == "negativo" and "t" in a and float(a["t"]) - 2.5 / fps <= e["t"] <= float(a["t"]) + float(a.get("dur") or 0) + 2.5 / fps
                for a in alvo):
            return True   # o clarão (ou a troca de cor) medido é o próprio quadro em negativo da receita
        if e["tipo"] in ("flash", "rampa_saturacao", "tingido", "negativo") and "t" in e and any(
                a["tipo"] == "glitch" and "t" in a and float(a["t"]) - 2.5 / fps <= e["t"] <= float(a["t"]) + float(a.get("dur") or 0) + 2.5 / fps
                for a in alvo):
            return True   # clarão e cor piscando dentro do glitch fazem parte do glitch
        return any(a["tipo"] == e["tipo"] and ("t" not in e or "t" not in a or abs(float(a["t"]) - e["t"]) <= max(0.25, float(a.get("dur") or 0)))
                   for a in alvo)

    for e in pr["eventos"]:
        if e["tipo"] not in DIRETOS or na_receita(e):
            continue
        o, fora = _par(e, pn["eventos"], set(), fps)
        if e["tipo"] in ("rampa_saturacao", "pb_para_cor", "cor_para_pb") and "t" in e:
            c_ = _curva_parecida(R["por_quadro"], N["por_quadro"], e["t"], float(e.get("dur") or 0.1), fps)
            o, fora = (e, False) if c_ is not None and c_ >= 0.75 else (None, False)
        x = ignorado(e["tipo"], e.get("t"))
        if o and not fora:
            L.append(f"   PASSOU   (direto) {e['txt']} | recriação: {o['txt']}")
        elif x:
            L.append(f"   IGNORADO (direto) {e['txt']} (revisão: {x.get('motivo') or 'do take, não é edição'})")
        else:
            L.append(f"   FALTOU   (direto) {e['txt']}  <- a receita não tem isso: ponha no plano {n} ou, se for do take, em nao_e_edicao")
            falhas += 1
        RESULTADOS.append({"plano": n, "item": "direto", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
    # quadro a quadro: trecho preto e branco na referência que saiu colorido na recriação
    a0, a1, b0 = pr["de"], pr["ate"], pn["de"]
    cinza = [R["por_quadro"][k]["sat"] < 0.07 and (b0 + k - a0) < len(N["por_quadro"]) and N["por_quadro"][b0 + k - a0]["sat"] > 0.12
             for k in range(a0, a1)]
    for i, j in _rajadas(np.array(cinza, bool), folga=1):
        if j - i < 4:
            continue
        t0, t1 = (a0 + i) / fps, (a0 + j) / fps
        x = ignorado("pb", t0)
        if x:
            L.append(f"   IGNORADO (direto) trecho P&B de {t0:.2f} a {t1:.2f} s (revisão: {x.get('motivo') or 'do take'})")
        else:
            L.append(f"   FALTOU   (direto) trecho PRETO E BRANCO na referência de {t0:.2f} a {t1:.2f} s e COLORIDO na recriação"
                     f"  <- a receita não tem isso: ponha \"pb\" (ou pb_para_cor) no plano {n}")
            falhas += 1
        RESULTADOS.append({"plano": n, "item": "direto", "tipo": "pb_trecho", "t": round(t0, 3), "resultado": L[-1].split()[0]})
    return falhas


def _par(e, lista, usados, fps):
    """o evento da recriação que corresponde a `e`: mesmo tipo e, se tiver instante, o mais perto no tempo.
    Devolve (evento, fora_do_tempo)."""
    iguais = {"glitch": ("glitch", "rgb_split"), "rgb_split": ("rgb_split", "glitch")}.get(e["tipo"], (e["tipo"],))
    cands = [(k, o) for k, o in enumerate(lista) if o["tipo"] in iguais and k not in usados]
    if not cands:
        cands = [(k, o) for k, o in enumerate(lista) if o["tipo"] in iguais]
    if not cands:
        return None, False
    if "t" not in e:
        k, o = cands[0]
        usados.add(k)
        return o, False
    tol = 2.5 / fps   # o instante tem que bater em até 2 quadros
    perto = [(k, o) for k, o in cands if abs(o.get("t", e["t"]) - e["t"]) <= tol]
    if perto:
        k, o = min(perto, key=lambda ko: abs(ko[1].get("t", e["t"]) - e["t"]))
        usados.add(k)
        return o, False
    k, o = min(cands, key=lambda ko: abs(ko[1].get("t", e["t"]) - e["t"]))
    return o, True


def confere_cortes(rc, R, N, k, L, efeitos_t=(), pular=()):
    """cortes medidos com o MESMO detector nos dois vídeos. rc = cortes da receita (o que a montagem tinha que fazer).
    efeitos_t = instantes de flash, desfoque e troca de cor da receita: o detector também os vê como corte."""
    tol = 1.6 / min(R["fps"], N["fps"])
    perto = lambda t, lista, tl=tol: any(abs(t - u) <= tl for u in lista)
    nd = N["cortes_detectados_s"]
    rd = [t * k for t in R["cortes_detectados_s"]]
    rck = [t * k for t in rc]
    falhas = 0
    L.append(f"Cortes da receita: {len(rc)}. Cortes vistos pelo detector: referência {len(rd)}, recriação {len(nd)}")
    for t in rck:
        if any(abs(t - u) < 1e-3 for u in pular):
            continue   # corte com transição: conferido na seção de transições
        if not perto(t, nd):
            if not perto(t, rd):
                L.append(f"   CONFERIR corte da receita em {t:.2f} s: o detector não vê corte aqui nem na referência (transição suave?)")
            else:
                # o detector pode não ver corte entre 2 planos de mesma luz e mesmo enquadramento (a mesma pessoa
                # falando): mede direto se a imagem troca de um quadro para o outro no corte
                q_ = int(round(t * N["fps"]))
                C_ = N.get("_cinzas") or []
                troca = None
                if 1 <= q_ < len(C_):
                    troca = float((_mini(C_[q_ - 1]) * _mini(C_[q_])).mean())
                if troca is not None and troca < 0.5:
                    L.append(f"   PASSOU   corte da receita em {t:.2f} s (o detector não marcou, mas a imagem troca: semelhança "
                             f"{troca:.2f} entre os quadros vizinhos)")
                else:
                    L.append(f"   FALTOU   corte da receita em {t:.2f} s não aparece na recriação (planos vizinhos parecidos demais?)")
                    falhas += 1
    for t in nd:
        if not perto(t, rck) and not perto(t, rd):
            if perto(t, efeitos_t, 3.5 / N["fps"]):
                continue   # é o flash ou o desfoque que a receita pediu
            L.append(f"   SOBRA    corte em {t:.2f} s na recriação que a referência não tem (clipe com corte dentro?)")
            falhas += 1
    extras = [t for t in rd if not perto(t, rck) and not perto(t, efeitos_t, 3.5 / R["fps"])]
    for t in extras[:6]:
        L.append(f"   CONFERIR a referência parece ter um corte ou flash em {t:.2f} s que a receita não tem")
    if len(extras) > 6:
        L.append(f"   CONFERIR e mais {len(extras) - 6} instantes assim (flashes, borrões ou cortes que a receita juntou)")
    if not falhas:
        L.append("   PASSOU   todos os cortes da receita estão na recriação, sem corte sobrando")
    L.append("")
    return falhas


RESULTADOS = []


def compara(ref, nossa, saida, receita=None, movimento_conta=False):
    saida = Path(saida)
    RESULTADOS.clear()
    L = [f"REFERÊNCIA {Path(ref).name}\nRECRIAÇÃO  {Path(nossa).name}\n"]
    falhas = 0
    if receita:
        rc = cortes_da_receita(receita)
        rj = json.loads(Path(receita).read_text(encoding="utf-8"))
        # a montagem segue os quadros da receita: os cortes ficam no mesmo segundo nos dois vídeos
        R = mede(ref, saida / "ref", rc)
        N = mede(nossa, saida / "recriacao", rc)
        NC = N.get("_cinzas")
        d_ref = rj["planos"][-1]["quadro_fim"] / R["fps"]
        d_nossa = N["quadros"] / N["fps"]
        if abs(d_ref - d_nossa) > 1.5 / min(R["fps"], N["fps"]):
            L.append(f"Duração: receita {d_ref:.2f} s, recriação {d_nossa:.2f} s  <- FALTOU: duração diferente")
            falhas += 1
        else:
            L.append(f"Duração: {d_ref:.2f} s nos dois  PASSOU")
        efeitos_t = [p_["inicio"] + e["t_no_plano"] for p_ in rj["planos"] for e in p_.get("efeitos", []) if "t_no_plano" in e]
        # texto grande que entra ou sai muda a imagem de uma vez: o detector também vê "corte" ali
        efeitos_t += [float(t_[k]) for t_ in rj.get("textos") or [] if t_.get("usar") and float(t_.get("altura_linha") or 0) >= 0.12
                      for k in ("inicio", "fim")]
        # glitch pula a imagem de lado e pisca: o detector vê "cortes" dentro dele
        efeitos_t += [float(e["t"]) + k_ / R["fps"] for p_ in rj["planos"] for e in p_.get("efeitos", [])
                      if e["tipo"] == "glitch" and "t" in e for k_ in range(-2, int(float(e.get("dur") or 0) * R["fps"]) + 3)]
        efeitos_t += [p_["inicio"] for p_ in rj["planos"] if p_.get("transicao_entrada") in ("flash", "fade")]
        # transições (e quadros de efeito) também viram "corte" para o detector simples
        for p_ in rj["planos"]:
            tr = p_.get("transicao") or {}
            if tr.get("tipo") == "whip":
                # o chicote da montagem tem no mínimo 12 quadros em volta do corte
                efeitos_t += [p_["inicio"] + k_ / R["fps"] for k_ in range(-8, 9)]
            if tr.get("tipo") not in (None, "start", "cut", "jump"):
                efeitos_t += [float(tr.get("inicio", p_["inicio"])) + k_ / R["fps"]
                              for k_ in range(int((float(tr.get("fim", p_["inicio"])) - float(tr.get("inicio", p_["inicio"]))) * R["fps"]) + 1)]
        f_tr, cobertos = confere_transicoes(rj, ref, nossa, L, N["por_quadro"], R["por_quadro"], R.get("_cinzas"), N.get("_cinzas"), R, N)
        falhas += f_tr
        falhas += confere_cortes(rc, R, N, 1.0, L, efeitos_t, cobertos)
    else:
        R = mede(ref, saida / "ref")
        N = mede(nossa, saida / "recriacao")
        NC = N.get("_cinzas")
        L.append(f"Planos: referência {len(R['planos'])}, recriação {len(N['planos'])}"
                 + ("" if len(R["planos"]) == len(N["planos"]) else "  <- FALTOU: número de planos diferente"))
        L.append("")
        falhas += 0 if len(R["planos"]) == len(N["planos"]) else 1
    escala = N["quadros"] / max(R["quadros"], 1)
    for n, pr in enumerate(R["planos"], 1):
        # plano da recriação no mesmo instante relativo
        meio = (pr["de"] + pr["ate"]) / 2 * escala
        pn = min(N["planos"], key=lambda p: abs((p["de"] + p["ate"]) / 2 - meio))
        tol = 1.5 / min(R["fps"], N["fps"])   # +-1 quadro, em segundos
        ruim = abs(pr["dur_s"] - pn["dur_s"]) > tol
        L.append(f"Plano {n} (referência {pr['inicio_s']:.2f} a {pr['fim_s']:.2f} s | recriação {pn['inicio_s']:.2f} a {pn['fim_s']:.2f} s)"
                 + (f"  <- FALTOU: duração {pr['dur_s']} s x {pn['dur_s']} s" if ruim else ""))
        falhas += ruim
        if (pr["sat"] < 0.1 and pn["sat"] >= 0.15) or (pr["sat"] >= 0.3 and pn["sat"] < 0.1):
            L.append(f"   CONFERIR cor: plano {'quase sem cor' if pr['sat'] < 0.1 else 'colorido'} na referência (saturação {pr['sat']}), "
                     f"na recriação {pn['sat']}")
        usados = set()
        # com receita, o alvo é o que a receita (revisada) manda fazer; a medida crua da referência fica só como informação
        if receita and n <= len(rj["planos"]):
            alvo = [dict(e) for e in rj["planos"][n - 1].get("efeitos", [])] + [e for e in pr["eventos"] if e["tipo"] in MOVIMENTO]
            for e in alvo:
                e.setdefault("txt", e["tipo"])
        else:
            alvo = pr["eventos"]
        for e in alvo:
            if (e["tipo"] not in MEDIVEIS and e["tipo"] not in MOVIMENTO) or (e["tipo"] == "tela_preta" and e.get("cor")):
                L.append(f"   CONFERIR {e['txt']} (sem medida automática: olhar a folha de quadros)")
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": "CONFERIR"})
                continue
            if e["tipo"] == "tela_preta" and not e.get("cor") and receita and n <= len(rj["planos"]):
                # tela preta (ou branca, se a receita põe negativo nela): mede a luz do plano na recriação
                neg = any(x["tipo"] == "negativo" for x in rj["planos"][n - 1].get("efeitos", []))
                lz = float(pn["luma"])
                ok_ = lz > 200 if neg else lz < 8
                L.append(f"   {'PASSOU  ' if ok_ else 'FALTOU  '} {e['txt']} | recriação: luz média {lz:.0f} ({'branca' if neg else 'preta'} pedida)")
                falhas += 0 if ok_ else 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] in ("rampa_saturacao", "pb_para_cor", "cor_para_pb") and "t" in e:
                c_ = _curva_parecida(R["por_quadro"], N["por_quadro"], float(e["t"]), float(e.get("dur") or 0.1), R["fps"])
                if c_ is None:
                    L.append(f"   CONFERIR {e['txt']} (a referência quase não muda de cor nesse trecho: olhar a folha)")
                elif c_ >= 0.75:
                    L.append(f"   PASSOU   {e['txt']} | curva de saturação igual à da referência (correlação {c_:.2f})")
                else:
                    L.append(f"   ABAIXO   {e['txt']} | curva de saturação diferente da referência (correlação {c_:.2f})")
                    falhas += 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "zoom_edicao" and "t" in e and NC is not None:
                a_ = int(round(float(e["t"]) * N["fps"]))
                b_ = min(len(NC) - 1, int(round((float(e["t"]) + float(e.get("dur") or 0.3)) * N["fps"])))
                # escala esperada em cada instante (mesma curva que a montagem usa); mede entre pares de quadros do
                # trecho (quadro em negativo ou tingido no meio pode impedir a medida num par)
                de_, pa_ = float(e.get("de") or 1), float(e.get("para") or 1)
                t0_, d_ = float(e["t"]), max(1e-3, float(e.get("dur") or 0.3))
                cv_ = e.get("curva") or "linear"

                def z_(k):
                    u = min(1.0, max(0.0, (k / N["fps"] - t0_) / d_))
                    u = {"suave": 0.5 - 0.5 * math.cos(math.pi * u), "desacelera": 1 - (1 - u) ** 2, "acelera": u ** 2}.get(cv_, u)
                    return de_ + (pa_ - de_) * u
                c_ = e.get("centro") or {}
                aa, bb = max(0, a_), min(len(NC) - 1, b_)
                # mede de quadro em quadro (a imagem do clipe muda pouco entre vizinhos) e multiplica
                dd = (escala_bruta(NC[aa], NC[bb], float(c_.get("x", 0.5)), float(c_.get("y", 0.5))), 0, 0, 0) \
                    if bb > aa and NC[aa].shape == NC[bb].shape else None
                alvo_z = z_(bb) / z_(aa)
                if dd and (dd[0] - 1) * (alvo_z - 1) > 0 and 0.6 <= abs(math.log(dd[0])) / max(1e-3, abs(math.log(alvo_z))) <= 1.6:
                    L.append(f"   PASSOU   {e['txt']} | recriação: escala {dd[0]:.2f}x no trecho (pedido {alvo_z:.2f}x)")
                else:
                    L.append(f"   FALTOU   {e['txt']} | recriação: escala {dd[0]:.2f}x" if dd else f"   FALTOU   {e['txt']} | recriação: escala não medível")
                    falhas += 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "punch_in" and NC is not None and pn["de"] > 0:
                # punch-in medido direto: escala entre o último quadro do plano anterior e o primeiro deste (busca direta,
                # funciona em clipe de pouco detalhe)
                c_ = e.get("centro") or {}
                a_, b_ = NC[pn["de"] - 1], NC[pn["de"]]
                esc_ = escala_bruta(a_, b_, float(c_.get("x", 0.5)), float(c_.get("y", 0.5))) if a_.shape == b_.shape else None
                alvo_ = float(e.get("valor") or 1.0)
                if esc_ and (esc_ - 1) * (alvo_ - 1) > 0 and 0.6 <= abs(math.log(esc_)) / max(1e-3, abs(math.log(alvo_))) <= 1.6:
                    L.append(f"   PASSOU   {e['txt']} | recriação: escala {esc_:.2f}x no corte (pedido {alvo_:.2f}x)")
                else:
                    L.append(f"   FALTOU   {e['txt']} | recriação: escala " + (f"{esc_:.2f}x" if esc_ else "não medível") + f" (pedido {alvo_:.2f}x)")
                    falhas += 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] in ("negativo", "flash", "pb", "congelado", "tingido") and "t" in e:
                # a receita pode estar errada: o efeito pedido tem que existir na REFERÊNCIA nesse instante
                ok_r = _existe_na_ref(e, R)
                if ok_r is False and not e.get("conferido"):
                    L.append(f"   ABAIXO   {e['txt']} <- a referência não mostra isso nesse instante: receita errada? (olhe a tira e corrija)")
                    falhas += 1
                    RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": "ABAIXO"})
                    continue
            if e["tipo"] in ("negativo", "flash", "pb") and "t" in e:
                ok_, info_ = _confere_janela(e, R, N, NC)
                if ok_ and e["tipo"] == "flash" and e.get("forma") in ("radial", "oval"):
                    # a forma do clarão também conta: zoom radial (riscos saindo do centro) ou oval (cantos escuros)
                    q_ = int(round(float(e["t"]) * N["fps"]))
                    ks_ = range(max(0, q_ - 2), min(len(N["por_quadro"]), q_ + max(2, int(e.get("largura_q") or 1)) + 2))
                    rad_ = max(N["por_quadro"][k].get("radial", 1) for k in ks_)
                    vin_ = min(N["por_quadro"][k]["vinheta"] for k in ks_)
                    # na recriação o clipe da pessoa tem menos contraste que o da referência: 1,5 já é risco radial
                    # nítido (quadro comum fica entre 0,7 e 1,3)
                    if e["forma"] == "radial" and rad_ < 1.5:
                        ok_, info_ = False, f"{info_}, mas sem os riscos do zoom radial (medida {rad_:.1f}, pedido 1,5 ou mais)"
                    elif e["forma"] == "oval" and vin_ >= 0.8:
                        ok_, info_ = False, f"{info_}, mas sem a forma oval (cantos {vin_:.2f}, pedido abaixo de 0,8)"
                    else:
                        info_ += f", forma {e['forma']} ({'riscos ' + format(rad_, '.1f') if e['forma'] == 'radial' else 'cantos ' + format(vin_, '.2f')})"
                if ok_ is None:
                    L.append(f"   CONFERIR {e['txt']} | {info_}")
                elif ok_:
                    L.append(f"   PASSOU   {e['txt']} | recriação: {info_}")
                else:
                    L.append(f"   FALTOU   {e['txt']} | recriação: {info_}")
                    falhas += 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "congelado" and "t" in e:
                # mede direto: os quadros do trecho pedido estão parados na recriação?
                a_ = int(round(float(e["t"]) * N["fps"])) + 1
                b_ = int(round((float(e["t"]) + float(e.get("dur") or 0.2)) * N["fps"]))
                difs = [q["dif"] for q in N["por_quadro"][a_:max(a_ + 1, b_)]]
                parado = sum(1 for d_ in difs if d_ < 0.35) / max(1, len(difs))
                if difs and parado >= 0.8:
                    L.append(f"   PASSOU   {e['txt']} | recriação: {parado * 100:.0f}% dos quadros do trecho parados")
                else:
                    L.append(f"   FALTOU   {e['txt']} | recriação: só {parado * 100:.0f}% dos quadros do trecho parados")
                    falhas += 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "glitch" and e.get("modo") == "fita" and "t" in e:
                a_ = int(round(float(e["t"]) * N["fps"]))
                b_ = int(round((float(e["t"]) + float(e.get("dur") or 0.3)) * N["fps"]))
                ras_ = [q.get("rasgos", 0) for q in N["por_quadro"][a_:max(a_ + 1, b_)]]
                frac_ = sum(1 for x in ras_ if x >= 12) / max(1, len(ras_))
                ok_ = frac_ >= 0.6
                L.append(f"   {'PASSOU  ' if ok_ else 'FALTOU  '} {e['txt']} | recriação: faixas rasgadas em {frac_ * 100:.0f}% dos quadros do trecho")
                falhas += 0 if ok_ else 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "cartao" and e.get("caixa"):
                ca_ = next((x for x in pn["eventos"] if x["tipo"] == "cartao"), None)
                iou_ = _iou(e["caixa"], ca_["caixa"]) if ca_ else 0.0
                ok_ = iou_ >= 0.6
                L.append(f"   {'PASSOU  ' if ok_ else 'FALTOU  '} {e['txt']} | recriação: "
                         + (f"cartão com a imagem no mesmo lugar (sobreposição {iou_ * 100:.0f}%)" if ca_ else "sem cartão"))
                falhas += 0 if ok_ else 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "borrao_velocidade" and "t" in e:
                a_ = int(round(float(e["t"]) * N["fps"]))
                b_ = int(round((float(e["t"]) + float(e.get("dur") or 0.15)) * N["fps"]))
                dentro_ = [q["nitidez"] for q in N["por_quadro"][a_:max(a_ + 1, b_)]]
                fora_ = [q["nitidez"] for k, q in enumerate(N["por_quadro"][pn["de"]:pn["ate"]], pn["de"]) if not a_ <= k < b_]
                razao_ = float(np.median(dentro_)) / max(1e-3, float(np.median(fora_))) if dentro_ and fora_ else 1.0
                ok_ = razao_ <= 0.5
                L.append(f"   {'PASSOU  ' if ok_ else 'FALTOU  '} {e['txt']} | recriação: nitidez no trecho {razao_ * 100:.0f}% do resto do plano")
                falhas += 0 if ok_ else 1
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            if e["tipo"] == "tingido" and "t" in e:
                hm = _tinta_janela(N["por_quadro"], float(e["t"]), float(e.get("dur") or 0.2), N["fps"])
                alvo_h = float(e.get("valor") or 0)
                if hm is None:
                    L.append(f"   FALTOU   {e['txt']} (a recriação não ficou de uma cor só nesse trecho)")
                    falhas += 1
                elif abs((hm - alvo_h + 180) % 360 - 180) > 25:
                    L.append(f"   ABAIXO   {e['txt']} | recriação: {nome_cor(hm)} ({hm:.0f} graus), pedido {nome_cor(alvo_h)} ({alvo_h:.0f} graus)")
                    falhas += 1
                elif e.get("sombra") and e.get("luz") and not _tons_parecidos(N["por_quadro"], e, N["fps"]):
                    L.append(f"   ABAIXO   {e['txt']} | recriação: {nome_cor(hm)}, mas a cor da sombra ou da luz não bate "
                             f"(pedido sombra {e['sombra']} e luz {e['luz']})")
                    falhas += 1
                else:
                    L.append(f"   PASSOU   {e['txt']} | recriação: tingida de {nome_cor(hm)} ({hm:.0f} graus)"
                             + (", sombra e luz como na referência" if e.get("sombra") else ""))
                RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
                continue
            o, fora = _par(e, pn["eventos"], usados, R["fps"])
            if e["tipo"] in MOVIMENTO and not movimento_conta:
                L.append(f"   INFO     movimento da câmera na referência: {e['txt']} (é do take, não de edição)")
                continue
            pouca_cor = e["tipo"] in ("pb_para_cor", "cor_para_pb", "rampa_saturacao") and \
                float(np.percentile([q["sat"] for q in N["por_quadro"][pn["de"]:pn["ate"]]] or [0], 75)) < 0.2
            if not o and pouca_cor:
                L.append(f"   CONFERIR {e['txt']} (o clipe da recriação tem pouca cor; não dá para medir a troca de cor)")
            elif not o and e["tipo"] in FRACOS:
                L.append(f"   CONFERIR {e['txt']} (depende do conteúdo do take: olhar nas folhas de quadros)")
            elif not o:
                L.append(f"   FALTOU   {e['txt']}")
                falhas += 1
            elif fora:
                L.append(f"   {'CONFERIR' if e['tipo'] in FRACOS else 'ABAIXO  '} {e['txt']}  | recriação: {o['txt']} (fora do tempo)")
                falhas += e["tipo"] not in FRACOS
            elif e["tipo"] == "rampa_saturacao" and e.get("de") is not None and o.get("de") is not None and not (
                    (e["para"] - e["de"]) * (o["para"] - o["de"]) > 0
                    and 0.5 <= abs(o["para"] - o["de"]) / max(1e-3, abs(e["para"] - e["de"])) <= 2):
                L.append(f"   ABAIXO   {e['txt']}  | recriação: {o['txt']} (amplitude ou sentido diferente)")
                falhas += 1
            elif e["tipo"] == "barras_animadas" and (e["para"] - e["de"]) * (o["para"] - o["de"]) < 0:
                L.append(f"   CONFERIR {e['txt']}  | recriação: {o['txt']} (sentido contrário)")
            elif "valor" in e and "valor" in o and e["tipo"] in ("zoom_in", "zoom_out", "pan", "tremida", "rampa_velocidade",
                                                                    "zoom_edicao", "punch_in") \
                    and not (0.6 <= (abs(o["valor"] - (1 if e["tipo"] in ("zoom_in", "zoom_out", "zoom_edicao", "punch_in") else 0)) + 1e-6)
                             / (abs(e["valor"] - (1 if e["tipo"] in ("zoom_in", "zoom_out", "zoom_edicao", "punch_in") else 0)) + 1e-6) <= 1.6):
                L.append(f"   ABAIXO   {e['txt']}  | recriação: {o['txt']}")
                falhas += 1
            elif e["tipo"] in ("fade_in", "fade_out") and e.get("valor") and o.get("valor") \
                    and not (0.6 <= o["valor"] / e["valor"] <= 1.6):
                L.append(f"   CONFERIR {e['txt']}  | recriação: {o['txt']} (a luz do clipe também conta: olhar o lado a lado)")
            else:
                L.append(f"   PASSOU   {e['txt']}  | recriação: {o['txt']}")
            RESULTADOS.append({"plano": n, "item": "efeito", "tipo": e["tipo"], "t": e.get("t"), "resultado": L[-1].split()[0]})
        if receita and n <= len(rj["planos"]):
            falhas += confere_direto(n, pr, pn, alvo, rj["planos"][n - 1], R, N, L)
        tr = {e["tipo"] for e in alvo}
        for e in pn["eventos"]:
            if e["tipo"] in MOVIMENTO and not movimento_conta:
                continue
            if e["tipo"] not in tr and e["tipo"] in GRITANTES and not (receita and _na_janela(e, rj, R["fps"])):
                L.append(f"   SOBRA    {e['txt']} (a referência não tem)")
    # texto atrás da pessoa: na recriação, onde a pessoa cobre a caixa do texto não pode aparecer letra
    if receita:
        atras_ = [t for t in rj.get("textos") or [] if t.get("atras") and t.get("usar", True)]
        if atras_:
            try:
                import recorte
                pode = recorte.disponivel()
            except Exception:   # noqa: BLE001
                pode = False
            L.append("\nTexto atrás da pessoa:")
            for t in atras_:
                rot = f"texto {t['n']} '{t.get('texto_novo', t['texto'])[:30]}' atrás da pessoa"
                if not pode:
                    L.append(f"   CONFERIR {rot} (falta o modelo de recorte: olhar a folha de textos)")
                    continue
                vistos, atras_ok = 0, 0
                for fr in (0.06, 0.18, 0.3, 0.42, 0.54, 0.66, 0.78, 0.9):
                    img = recorte.quadro(nossa, t["inicio"] + (t["fim"] - t["inicio"]) * fr)
                    if img is None:
                        continue
                    h_, w_ = img.shape[:2]
                    x0, y0, x1, y1 = recorte._caixa_px(t["caixa"], w_, h_)
                    cob = float((recorte.pessoa(img)[y0:y1, x0:x1] > 0.5).mean()) if x1 > x0 and y1 > y0 else 0.0
                    if 0.1 <= cob <= 0.85:
                        vistos += 1
                        atras_ok += bool(recorte.atras(img, t["caixa"], t.get("cor")))
                if not vistos:
                    L.append(f"   CONFERIR {rot} (no seu clipe a pessoa não passa pela caixa do texto nesse trecho)")
                # roupa clara ou fundo branco dentro da pessoa parecem letra para a medida: decide a maioria dos quadros
                elif atras_ok >= 0.6 * vistos:
                    L.append(f"   PASSOU   {rot} | recriação: a pessoa cobre as letras em {atras_ok} de {vistos} quadros medidos")
                elif atras_ok > 0.4 * vistos:
                    L.append(f"   CONFERIR {rot} | recriação: a pessoa cobre as letras em {atras_ok} de {vistos} quadros (olhar a folha)")
                else:
                    L.append(f"   FALTOU   {rot} | recriação: letra por cima da pessoa em {vistos - atras_ok} de {vistos} quadros")
                    falhas += 1
                RESULTADOS.append({"plano": t.get("plano"), "item": "texto", "tipo": "atras", "t": t["inicio"], "resultado": L[-1].split()[0]})
    L.append(f"\nVEREDITO: {'PASSOU' if not falhas else f'FALTOU ({falhas} item(ns))'}")
    (saida / "comparacao.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
    (saida / "comparacao.json").write_text(json.dumps({"falhas": falhas, "itens": RESULTADOS}, ensure_ascii=False, indent=1),
                                           encoding="utf-8")
    curvas([R, N], saida / "curvas-comp.png")
    print("\n".join(L))
    return falhas, R, N


def main():
    ap = argparse.ArgumentParser(description="Mede efeitos de vídeo por quadro e compara recriação com referência.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mede")
    m.add_argument("video")
    m.add_argument("saida")
    m.add_argument("--cortes", help="cortes em segundos separados por vírgula, ou \"nenhum\" (força a segmentação)")
    c = sub.add_parser("compara")
    c.add_argument("ref")
    c.add_argument("recriacao")
    c.add_argument("saida")
    c.add_argument("--receita", help="receita.json: usa os cortes dela na referência")
    c.add_argument("--movimento", action="store_true", help="conta movimento de câmera como efeito a conferir")
    a = ap.parse_args()
    if a.cmd == "mede":
        cortes = None
        if a.cortes is not None:
            cortes = [] if a.cortes.strip() in ("", "nenhum") else [float(x) for x in a.cortes.split(",") if x.strip()]
        print(texto(mede(a.video, a.saida, cortes, dividir_telas=True)))
    else:
        falhas, _, _ = compara(a.ref, a.recriacao, a.saida, a.receita, a.movimento)
        sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
