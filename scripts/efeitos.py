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
    h = y.shape[0]
    # preto = linha escura e lisa; correção de cor costuma levantar o preto, então < 20 com pouca variação
    linhas = (y.mean(axis=1) < 20) & (y.std(axis=1) < 4)
    top = int(np.argmax(~linhas)) if (~linhas).any() else h
    bot = int(np.argmax(~linhas[::-1])) if (~linhas).any() else h
    return round((top + bot) / h, 3)


def mede(video, saida, cortes_s=None):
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
        cantos = np.concatenate([y[:h // 6, :w // 6].ravel(), y[:h // 6, -w // 6:].ravel(),
                                 y[-h // 6:, :w // 6].ravel(), y[-h // 6:, -w // 6:].ravel()]).mean()
        q = {"q": i, "luma": round(float(y.mean()), 2), "sat": round(float(hsv[..., 1].mean() / 255), 4),
             "contraste": round(float(y.std()), 2),
             "nitidez": round(float(cv2.Laplacian(y, cv2.CV_64F).var()), 1),
             "grao": round(float(np.abs(np.float32(y) - cv2.GaussianBlur(np.float32(y), (0, 0), 1.2)).mean()), 3),
             "rgb_split": round(rgb_split(f), 2), "barras": br,
             "vinheta": round(float(cantos / max(c, 1)), 3), "corte": 0.0, "mov": None, "fluxo": 0.0}
        if ant is not None:
            hb = float(cv2.compareHist(ant["hist"], hist, cv2.HISTCMP_BHATTACHARYYA))
            eb = float(np.abs(np.float32(bordas) - np.float32(ant["bordas"])).mean() / 64)
            q["corte"] = round(max(hb, eb), 3)
            mv = movimento(ant["y"], y, orb, bf)
            q["mov"] = [round(v, 5) for v in mv] if mv else None
            a, b = cv2.resize(ant["y"], (180, round(h * 180 / w))), cv2.resize(y, (180, round(h * 180 / w)))
            fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
            q["fluxo"] = round(float(np.linalg.norm(fl, axis=2).mean()), 3)
        ant = {"y": y, "hist": hist, "bordas": bordas}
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
    eventos = [eventos_do_plano(Q, p, fps, cinzas) for p in planos]
    res = {"video": str(video), "fps": fps, "quadros": len(Q), "cortes_forcados": cortes_s is not None,
           "cortes_detectados_s": [round(p[0] / fps, 3) for p in detectados[1:]],
           "planos": eventos, "por_quadro": Q}
    (saida / "efeitos.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    (saida / "efeitos.txt").write_text(texto(res), encoding="utf-8")
    curvas([res], saida / "curvas.png")
    folhas(thumbs, Q, saida, {p[0] for p in planos})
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
    if len(sat_l) > 3 and sat_l.max() > 0.09 and (sat_l.max() - sat_l.min()) / max(sat_l.max(), 1e-3) > 0.5 \
            and sat_l.max() - sat_l.min() > 0.12 and not pb.any():
        idx = np.where(acesa)[0] if acesa.sum() > 3 else np.arange(len(sat))
        qx = a + int(idx[int(np.argmax(np.abs(np.diff(sat_l))))]) + 1
        E.append({"tipo": "rampa_saturacao", "q": qx, "t": round(qx / fps, 3),
                  "txt": f"saturação varia {sat_l.min():.2f} para {sat_l.max():.2f} dentro do plano (animação de cor)"})
    # flash e fade
    if len(luma) > 2:
        d = np.diff(luma)
        for j in np.where(d > 35)[0]:
            qx = a + int(j) + 1
            E.append({"tipo": "flash", "q": qx, "t": round(qx / fps, 3), "txt": f"flash: luz +{d[j]:.0f} no quadro {qx} ({qx / fps:.2f} s)"})
        if luma[0] < 12 and luma.max() > 40:
            nq = int(np.argmax(luma > 0.8 * luma.max()))
            E.append({"tipo": "fade_in", "valor": nq, "txt": f"entra do preto em {nq} quadros"})
        if luma[-1] < 12 and luma.max() > 40:
            nq = len(luma) - 1 - int(np.where(luma > 0.8 * luma.max())[0][-1])
            E.append({"tipo": "fade_out", "valor": nq, "txt": f"sai para o preto em {nq} quadros"})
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
        baixos = np.where(nit < 0.35 * med)[0]
        if baixos.size:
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
        E.append({"tipo": "congelado", "txt": "imagem parada (quadro congelado ou foto)"})
    rgb = np.array([q["rgb_split"] for q in seg])
    if (rgb > 1.5).sum() >= 2:
        E.append({"tipo": "rgb_split", "valor": int((rgb > 1.5).sum()), "txt": f"RGB split (aberração de cor) em {(rgb > 1.5).sum()} quadros"})
    br = np.array([q["barras"] for q in seg])
    if br.mean() > 0.04:
        E.append({"tipo": "barras", "valor": round(float(br.mean()), 3), "txt": f"barras pretas ({br.mean() * 100:.0f}% da altura)"})
    vin = np.array([q["vinheta"] for q in seg])
    if vin.mean() < 0.55:
        E.append({"tipo": "vinheta", "valor": round(float(vin.mean()), 2), "txt": f"cantos escuros (vinheta, {vin.mean():.2f})"})
    return {**base, "eventos": E}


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
MOVIMENTO = {"zoom_in", "zoom_out", "pan", "rotacao", "tremida", "rampa_velocidade", "mov_nao_medido", "congelado"}
# Medidas que o conteúdo do take engana: viram CONFERIR, não reprovam.
FRACOS = {"vinheta", "congelado", "desfoque", "rotacao", "mov_nao_medido", "barras", "rampa_velocidade"}


def cortes_da_receita(caminho):
    r = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return [p["inicio"] for p in r["planos"][1:]]


def confere_cortes(rc, R, N, k, L, efeitos_t=()):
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
        if not perto(t, nd):
            if not perto(t, rd):
                L.append(f"   CONFERIR corte da receita em {t:.2f} s: o detector não vê corte aqui nem na referência (transição suave?)")
            else:
                L.append(f"   FALTOU   corte da receita em {t:.2f} s não aparece na recriação (planos vizinhos parecidos demais?)")
                falhas += 1
    for t in nd:
        if not perto(t, rck) and not perto(t, rd):
            if perto(t, efeitos_t, 3.5 / N["fps"]):
                continue   # é o flash ou o desfoque que a receita pediu
            L.append(f"   SOBRA    corte em {t:.2f} s na recriação que a referência não tem (clipe com corte dentro?)")
            falhas += 1
    for t in rd:
        if not perto(t, rck):
            L.append(f"   CONFERIR a referência parece ter um corte ou flash em {t:.2f} s que a receita não tem")
    if not falhas:
        L.append("   PASSOU   todos os cortes da receita estão na recriação, sem corte sobrando")
    L.append("")
    return falhas


def compara(ref, nossa, saida, receita=None, movimento_conta=False):
    saida = Path(saida)
    L = [f"REFERÊNCIA {Path(ref).name}\nRECRIAÇÃO  {Path(nossa).name}\n"]
    falhas = 0
    if receita:
        rc = cortes_da_receita(receita)
        rj = json.loads(Path(receita).read_text(encoding="utf-8"))
        # a montagem segue os quadros da receita: os cortes ficam no mesmo segundo nos dois vídeos
        R = mede(ref, saida / "ref", rc)
        N = mede(nossa, saida / "recriacao", rc)
        d_ref = rj["planos"][-1]["quadro_fim"] / R["fps"]
        d_nossa = N["quadros"] / N["fps"]
        if abs(d_ref - d_nossa) > 1.5 / min(R["fps"], N["fps"]):
            L.append(f"Duração: receita {d_ref:.2f} s, recriação {d_nossa:.2f} s  <- FALTOU: duração diferente")
            falhas += 1
        else:
            L.append(f"Duração: {d_ref:.2f} s nos dois  PASSOU")
        efeitos_t = [p_["inicio"] + e["t_no_plano"] for p_ in rj["planos"] for e in p_.get("efeitos", []) if "t_no_plano" in e]
        efeitos_t += [p_["inicio"] for p_ in rj["planos"] if p_.get("transicao_entrada") in ("flash", "fade")]
        falhas += confere_cortes(rc, R, N, 1.0, L, efeitos_t)
    else:
        R = mede(ref, saida / "ref")
        N = mede(nossa, saida / "recriacao")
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
        tn = {e["tipo"]: e for e in pn["eventos"]}
        for e in pr["eventos"]:
            o = tn.get(e["tipo"])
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
            elif "valor" in e and "valor" in o and e["tipo"] in ("zoom_in", "zoom_out", "pan", "tremida", "rampa_velocidade") \
                    and not (0.6 <= (abs(o["valor"] - (1 if e["tipo"].startswith("zoom") else 0)) + 1e-6)
                             / (abs(e["valor"] - (1 if e["tipo"].startswith("zoom") else 0)) + 1e-6) <= 1.6):
                L.append(f"   ABAIXO   {e['txt']}  | recriação: {o['txt']}")
                falhas += 1
            elif e["tipo"] in ("fade_in", "fade_out") and e.get("valor") and o.get("valor") \
                    and not (0.6 <= o["valor"] / e["valor"] <= 1.6):
                L.append(f"   CONFERIR {e['txt']}  | recriação: {o['txt']} (a luz do clipe também conta: olhar o lado a lado)")
            else:
                L.append(f"   PASSOU   {e['txt']}  | recriação: {o['txt']}")
        tr = {e["tipo"] for e in pr["eventos"]}
        for e in pn["eventos"]:
            if e["tipo"] in MOVIMENTO and not movimento_conta:
                continue
            if e["tipo"] not in tr:
                L.append(f"   SOBRA    {e['txt']} (a referência não tem)")
    L.append(f"\nVEREDITO: {'PASSOU' if not falhas else f'FALTOU ({falhas} item(ns))'}")
    (saida / "comparacao.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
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
        print(texto(mede(a.video, a.saida, cortes)))
    else:
        falhas, _, _ = compara(a.ref, a.recriacao, a.saida, a.receita, a.movimento)
        sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
