#!/usr/bin/env python3
"""fontes.py: acha a fonte instalada que mais se parece com a letra de um texto da referência.

Recorta o texto no quadro da referência, separa a letra do fundo e desenha o mesmo texto com cada fonte instalada
(pastas de fontes do sistema e do usuário). Fica a que mais coincide com o desenho recortado. Sugere também uma
fonte livre parecida (Google Fonts, licença aberta) para quem quiser instalar.

Uso (com o Python do ambiente da skill):
  fontes.py <video> <receita.json> [--todos]
      grava em cada texto usado: "fonte" (caminho), "fonte_nome", "fonte_nota" (0 a 1) e "fonte_livre"
      --todos também nos textos que não vão para o rascunho
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PASTAS = ["/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", str(Path.home() / "Library/Fonts"),
          "/usr/share/fonts", "/usr/local/share/fonts", str(Path.home() / ".fonts"), str(Path.home() / ".local/share/fonts"),
          "C:/Windows/Fonts",
          # fontes livres (OFL) que o instalar.sh baixa para a pasta da skill: manuscrita fina, redonda, serifa itálica leve
          str(Path(os.environ.get("RECRIAR_VIDEO_HOME") or Path.home() / ".recriar-video") / "fontes")]
PASTA_LIVRES = Path(PASTAS[-1])
# fontes de símbolo, de língua sem letra latina ou de enfeite não servem para legenda
FORA = ("emoji", "symbol", "wingding", "webding", "dingbat", "braille", "lastresort", "keyboard", "noto sans", "sinhala",
        "tamil", "telugu", "kannada", "malayalam", "gurmukhi", "gujarati", "oriya", "bangla", "devanagari", "myanmar",
        "khmer", "lao", "tibet", "mongol", "hebrew", "arab", "kufi", "naskh", "nastaliq", "thai", "georgian", "armenian",
        "ethiopic", "cherokee", "chinese", "pingfang", "hiragino", "songti", "heiti", "kaiti", "stsong", "apple sd", "applegothic",
        "applemyungjo", "nanum", "mshtakan", "kokonor", "bodoni ornaments", "zapfdingbats", "webdings", "farisi", "diwan",
        "muna", "sana", "mishafi", "baghdad", "beirut", "damascus", "decotype", "corsiva hebrew", "raanana", "kailasa",
        "inaimathi", "mukta", "sukhumvit", "ayuthaya", "krungthep", "silom", "plantagenet", "stix", "numeric", "variants",
        "lastresort", "bradley", "luminari", "party", "papyrus", "herculanum", "trattatello", "chalkduster", "phosphate")
# fonte livre sugerida por estilo (Google Fonts, licença OFL): para quem não tem a fonte parecida instalada
LIVRES = {"serifa_italico": "Cormorant Garamond Italic", "serifa_condensada": "Playfair Display", "serifa": "Libre Baskerville",
          "condensada": "Oswald", "italico": "Open Sans Italic", "manuscrita": "Dancing Script", "mono": "JetBrains Mono",
          "negrito": "Montserrat Black", "normal": "Inter", "redonda": "Varela Round"}


def lista_fontes():
    vistos, out = set(), []
    for pasta in PASTAS:
        p = Path(pasta)
        if not p.is_dir():
            continue
        for f in sorted(p.rglob("*")):
            if f.suffix.lower() not in (".ttf", ".otf", ".ttc") or f.name in vistos:
                continue
            if f.name.startswith(".") or any(x in f.name.lower() for x in FORA):
                continue
            vistos.add(f.name)
            out.append(f)
    return out


def faces(caminho):
    """cada estilo de um arquivo .ttc (Helvetica tem regular, negrito, itálico...) vira um candidato; numa fonte variável
    (um arquivo com vários pesos), cada peso com nome vira um candidato. Candidato = (arquivo, índice, nome, peso)."""
    out = []
    for i in range(8 if caminho.suffix.lower() == ".ttc" else 1):
        try:
            fnt = ImageFont.truetype(str(caminho), 40, index=i)
        except (OSError, ValueError):
            break
        nome = " ".join(x for x in fnt.getname() if x)
        if nome.startswith(".") or any(x in nome.lower() for x in FORA):
            continue
        variacoes = []
        if caminho.parent == PASTA_LIVRES:   # só nas fontes livres da skill (a fonte do sistema variável vira dezenas de larguras)
            try:
                variacoes = [v.decode() if isinstance(v, bytes) else str(v) for v in fnt.get_variation_names()]
            except (OSError, ValueError, AttributeError):
                variacoes = []
        if variacoes:
            fam = fnt.getname()[0]
            out += [(caminho, i, f"{fam} {v}", v) for v in variacoes]
        else:
            out.append((caminho, i, nome, None))
    return out


def abre(face, tamanho):
    caminho, idx, _, var = face
    fnt = ImageFont.truetype(str(caminho), tamanho, index=idx)
    if var:
        fnt.set_variation_by_name(var)
    return fnt


def cand_do_texto(cands, t):
    return next(f for f in cands if str(f[0]) == t["fonte"] and f[1] == t.get("fonte_indice", 0)
                and f[3] == t.get("fonte_variacao"))


def quadro(video, t):
    o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
                        "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60).stdout
    if not o:
        return None
    return cv2.imdecode(np.frombuffer(o, np.uint8), cv2.IMREAD_COLOR)


def mascara_do_texto(img, caixa, cor=None):
    """recorta a caixa do texto e separa a letra do fundo: limiar de Otsu na luz; o lado que domina a borda do recorte
    é o fundo. Pedaço que encosta na borda (outra palavra, fundo) sai."""
    h, w = img.shape[:2]
    x, y, bw, bh = caixa["x"] * w, caixa["y"] * h, caixa["largura"] * w, caixa["altura"] * h
    x0, y0 = int(max(0, x - 0.12 * bw)), int(max(0, y - 0.25 * bh))
    x1, y1 = int(min(w, x + bw * 1.12)), int(min(h, y + bh * 1.25))
    rec = img[y0:y1, x0:x1]
    if rec.size == 0 or rec.shape[0] < 8 or rec.shape[1] < 8:
        return None
    # letra pequena (30 a 60 pixels) sai em escada no limiar e a diferença de peso e de desenho entre fontes some no
    # serrilhado: amplia o recorte (até 4x, letra com uns 120 pixels) antes de separar a letra do fundo
    amp = max(1.0, min(4.0, 120.0 / max(1.0, bh)))
    if amp > 1.05:
        rec = cv2.resize(rec, None, fx=amp, fy=amp, interpolation=cv2.INTER_CUBIC)
        x, y, bw, bh = (x - x0) * amp, (y - y0) * amp, bw * amp, bh * amp
        x0 = y0 = 0
    g = cv2.cvtColor(rec, cv2.COLOR_BGR2GRAY)
    _, m = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    borda = np.concatenate([m[0], m[-1], m[:, 0], m[:, -1]])
    if borda.mean() > 0.5:
        m = 1 - m
    # letra de cor forte (vermelho, amarelo): separa pela cor, que a luz sozinha não separa do fundo escuro
    try:
        hx = str(cor or "").lstrip("#")
        alvo = np.array([int(hx[4:6], 16), int(hx[2:4], 16), int(hx[0:2], 16)], np.float32)
        if alvo.max() - alvo.min() > 90:
            mc = (np.linalg.norm(rec.astype(np.float32) - alvo, axis=2) < 90).astype(np.uint8)
            if 0.02 < mc.mean() < 0.6:
                m = mc
    except (ValueError, TypeError):
        pass
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    H, W = m.shape
    fica = np.zeros_like(m)
    # caixa do leitor dentro do recorte: fica o pedaço cujo centro cai nela (a letra que passa da caixa fica inteira;
    # a palavra vizinha e o fundo que encosta na borda saem)
    bx0, by0, bx1, by1 = x - x0, y - y0, x - x0 + bw, y - y0 + bh
    comps = []
    for k in range(1, n):
        xk, yk, wk, hk, ak = st[k]
        cxk, cyk = xk + wk / 2, yk + hk / 2
        encosta = xk == 0 or yk == 0 or xk + wk >= W or yk + hk >= H
        # fora: pedaço que não cai na caixa, mancha grande de fundo (larga, encostada na borda) e sujeira
        if ak < 4 or not (bx0 <= cxk <= bx1 and by0 <= cyk <= by1) or wk > 0.6 * W or hk > 0.95 * H \
                or (encosta and ak > 0.05 * W * H):
            continue
        comps.append((k, hk))
    # a palavra medida tem as letras maiores da caixa: palavra pequena do lado ("you", "and") fica de fora
    if comps:
        hmax = sorted(h_ for _, h_ in comps)[int(0.8 * (len(comps) - 1))]
        for k, hk in comps:
            if hk >= 0.45 * hmax:
                fica[lab == k] = 1
    return fica if fica.sum() >= 20 else None


def justo(m):
    ys, xs = np.where(m > 0)
    if ys.size < 20:
        return None
    m = m[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    return m


ESPACOS = (0.0, -0.07)   # espaço entre letras testado (em fração do tamanho): legenda de reel costuma vir apertada


def desenho(texto, face, altura, espaco=0.0):
    try:
        fnt = abre(face, max(12, int(altura * 1.3)))
    except (OSError, ValueError):
        return None
    linhas = texto.split("\n")
    trk = espaco * fnt.size
    try:
        larg = max(int(fnt.getlength(ln) + max(0.0, trk) * len(ln)) for ln in linhas) + 20
        alt = int(fnt.size * 1.4 * len(linhas)) + 20
        im = Image.new("L", (max(8, larg), max(8, alt)), 0)
        dr = ImageDraw.Draw(im)
        y = 10
        for ln in linhas:
            if trk:
                x = 10.0
                for ch in ln:
                    dr.text((x, y), ch, font=fnt, fill=255)
                    x += fnt.getlength(ch) + trk
            else:
                dr.text((10, y), ln, font=fnt, fill=255)
            y += int(fnt.size * 1.25)
    except (OSError, ValueError):   # fonte quebrada ou sem as letras
        return None
    m = (np.array(im) > 127).astype(np.uint8)
    return justo(m)


def nota(alvo, rend):
    """quanto o texto desenhado com a fonte coincide com a letra recortada: o desenho passeia pelo recorte (3 alturas em
    volta da medida; largura livre deixava a fonte condensada caber em tudo) e, no melhor lugar, conta o F1
    com tolerância de 1 pixel entre o desenho e a letra dentro da área que ele ocupa (traço fino deslocado meio pixel
    não zera a nota). Sujeira do recorte fora dessa área (outra palavra, um pedaço de fundo) não atrapalha."""
    if alvo is None or rend is None:
        return 0.0
    M = alvo.astype(np.float32)
    ys = np.where(M.sum(axis=1) > 0)[0]
    if ys.size < 4:
        return 0.0
    Md = cv2.dilate(M, np.ones((3, 3), np.uint8))
    h_m = ys.max() - ys.min() + 1
    melhor = 0.0
    for esc in (0.85, 1.0, 1.15):
        hh = max(6, int(round(h_m * esc)))
        ww = max(4, int(round(rend.shape[1] * hh / rend.shape[0])))
        if hh > M.shape[0] or ww > M.shape[1]:
            continue
        Rr = (cv2.resize(rend.astype(np.float32), (ww, hh), interpolation=cv2.INTER_AREA) > 0.4).astype(np.float32)
        rp = float(Rr.sum())
        if rp < 10:
            continue
        sob = cv2.matchTemplate(M, Rr, cv2.TM_CCORR)
        _, _, _, (px, py) = cv2.minMaxLoc(sob)
        dentro = float(M[py:py + hh, px:px + ww].sum())
        if dentro <= 0:
            continue
        prec = float((Md[py:py + hh, px:px + ww] * Rr).sum()) / rp
        rec = float((M[py:py + hh, px:px + ww] * cv2.dilate(Rr, np.ones((3, 3), np.uint8))).sum()) / dentro
        if prec + rec:
            melhor = max(melhor, 2 * prec * rec / (prec + rec))
    return melhor


def _classe_cor(hexa):
    """claro, escuro ou de cor (a palavra vermelha no meio das brancas é outro jeito de texto)."""
    try:
        h = str(hexa).lstrip("#")
        r, g, b = (int(h[k:k + 2], 16) for k in (0, 2, 4))
    except (ValueError, TypeError):
        return "?"
    if max(r, g, b) - min(r, g, b) > 90:
        return "cor"
    return "claro" if 0.299 * r + 0.587 * g + 0.114 * b > 128 else "escuro"


def estilo(nome):
    n = nome.lower()
    serif = any(x in n for x in ("serif", "times", "georgia", "garamond", "baskerville", "bodoni", "didot", "caslon",
                                 "palatino", "cochin", "hoefler", "charter", "big caslon", "playfair", "new york", "cormorant")) and "sans" not in n
    ital = any(x in n for x in ("italic", "oblique"))
    cond = any(x in n for x in ("condensed", "narrow", "compressed", "impact", "oswald", "bebas"))
    if any(x in n for x in ("script", "brush", "snell", "zapfino", "chalkboard", "marker", "handwriting", "savoye", "vibes",
                            "pinyon", "chancery")):
        return "manuscrita"
    if any(x in n for x in ("round", "quicksand", "nunito", "fredoka", "comfortaa")):
        return "redonda"
    if "mono" in n or "courier" in n or "menlo" in n:
        return "mono"
    if serif and ital:
        return "serifa_italico"
    if serif and cond:
        return "serifa_condensada"
    if serif:
        return "serifa"
    if cond:
        return "condensada"
    if ital:
        return "italico"
    if any(x in n for x in ("black", "heavy", "bold")):
        return "negrito"
    return "normal"


def caixa_do_cartao(planos):
    """posição da caixa da foto do cartão em cada instante (x, y, largura em fração da tela), em linha reta entre os
    pontos medidos; None se não há cartão andando."""
    for p in planos:
        for e in p.get("efeitos", []):
            pts = sorted(e.get("caixas") or [], key=lambda k: k["t"])
            if e["tipo"] == "cartao" and e.get("caixa") and len(pts) >= 2:
                larg, folga = float(e["caixa"]["largura"]), float(e.get("folga", 0.006))

                def em(t, pts=pts, larg=larg, folga=folga):
                    if t <= pts[0]["t"]:
                        k0 = k1 = pts[0]
                    elif t >= pts[-1]["t"]:
                        k0 = k1 = pts[-1]
                    else:
                        k0, k1 = next((a, b) for a, b in zip(pts[:-1], pts[1:]) if a["t"] <= t <= b["t"])
                    u = 0.0 if k1["t"] == k0["t"] else (t - k0["t"]) / (k1["t"] - k0["t"])
                    return k0["x"] + (k1["x"] - k0["x"]) * u + larg + folga, k0["y"] + (k1["y"] - k0["y"]) * u
                return em
    return None


def acha(video, receita, todos=False, log=print):
    rj = json.loads(Path(receita).read_text(encoding="utf-8"))
    cands = [f for c in lista_fontes() for f in faces(c)]
    if not cands:
        log("fontes.py: não achei fontes instaladas para comparar")
        return rj
    feitos, medidos = {}, []
    cartao = caixa_do_cartao(rj.get("planos") or [])
    for t in rj.get("textos") or []:
        if not (t.get("usar") or todos):
            continue
        texto = t.get("texto") or ""
        chave = (texto, round(t["inicio"], 1))
        if not texto.strip() or chave in feitos:
            continue
        # 3 momentos do texto: fica o recorte com a palavra mais inteira (texto entrando aos poucos ou com algo na frente)
        alvo, larg_max = None, 0
        for fr in (0.3, 0.5, 0.8):
            tq = t["inicio"] + (t["fim"] - t["inicio"]) * fr
            img = quadro(video, tq)
            caixa = t["caixa"]
            if cartao and t.get("no_cartao"):
                # palavra do cartão anda com a caixa da foto: recorta onde ela está nesse instante (a caixa da
                # receita é de outro momento e cortava a palavra pela metade)
                bx, by = cartao(tq)
                caixa = dict(caixa, x=bx, y=caixa["y"] + by - cartao(t["inicio"])[1])
            m_ = mascara_do_texto(img, caixa, t.get("cor")) if img is not None else None
            if m_ is not None:
                xs_ = np.where(m_.sum(axis=0) > 0)[0]
                if xs_.size and xs_.max() - xs_.min() > larg_max:
                    alvo, larg_max = m_, xs_.max() - xs_.min()
        if alvo is None:
            continue
        ys_ = np.where(alvo.sum(axis=1) > 0)[0]
        alt = (ys_.max() - ys_.min() + 1) / max(1, len(texto.split("\n")))
        notas, espacos = {}, {}
        for f in cands:
            # cada fonte com o espaço entre letras que mais coincide (letra apertada não favorece a fonte condensada)
            notas[f], espacos[f] = max((nota(alvo, desenho(texto, f, alt, e)), e) for e in ESPACOS)
        t["_espacos"] = espacos
        medidos.append((t, notas))
        feitos[chave] = True

    def aplica(t, f, n, notas):
        t["fonte"], t["fonte_nome"], t["fonte_nota"] = str(f[0]), f[2], round(n, 3)
        esp_ = (t.get("_espacos") or {}).get(f, 0.0)
        if esp_:
            t["espaco"] = esp_
        else:
            t.pop("espaco", None)
        if f[1]:
            t["fonte_indice"] = f[1]
        else:
            t.pop("fonte_indice", None)
        if f[3]:
            t["fonte_variacao"] = f[3]   # peso dentro da fonte variável
        else:
            t.pop("fonte_variacao", None)
        t["fonte_livre"] = LIVRES[estilo(f[2])]
        t["fontes_parecidas"] = [{"nome": g[2], "nota": round(m, 3)} for g, m in
                                 sorted(notas.items(), key=lambda x: -x[1]) if g != f][:3]

    # cada texto fica com a fonte que mais coincide com ele; depois, textos do mesmo jeito (mesmo lugar, mesma cor e o
    # mesmo estilo de letra: serifa itálica, sem serifa...) ficam com uma fonte só, a mais votada entre eles (pesa a nota)
    grupos = {}
    for t, notas in medidos:
        f1 = max(notas, key=notas.get)
        aplica(t, f1, notas[f1], notas)
        k = (round(t["centro"]["y"] / 0.08), str(t.get("cor", ""))[:2], estilo(f1[2]))
        grupos.setdefault(k, []).append((t, notas, f1))
    for membros in grupos.values():
        votos = {}
        for _, notas, f1 in membros:
            votos[f1] = votos.get(f1, 0.0) + notas[f1]
        fg = max(votos, key=votos.get)
        for t, notas, _ in membros:
            aplica(t, fg, notas[fg], notas)
    # palavra que ficou sozinha num estilo diferente do resto do mesmo jeito de texto (mesma faixa da tela, mesmo
    # tamanho de letra): se a fonte da maioria coincide quase tanto com ela (até 0,25 a menos), fica a da maioria.
    # Letra branca em fundo claro sai cortada no recorte e engana a comparação ("game" no meio do mato)
    # tamanho de letra em 2 turmas (letra pequena x letra grande): o corte que deixa cada turma mais parecida por dentro
    # (em escala de razão); só vale se a turma grande tem letra 1,4x maior ou mais. O maior salto isolado errava
    # (r04: uma palavra pequena um pouco menor que as outras virava a turma de uma só)
    alts = sorted(t["altura_linha"] for t, _ in medidos) or [0.04]
    corte_a = float("inf")
    if len(alts) >= 4:
        lg = np.log(np.maximum(1e-4, np.array(alts)))
        custo, k_ = min((float(lg[:k].var() * k + lg[k:].var() * (len(lg) - k)), k) for k in range(1, len(lg)))
        if np.exp(lg[k_:].mean() - lg[:k_].mean()) >= 1.4:
            corte_a = (alts[k_ - 1] + alts[k_]) / 2
    jeitos = {}
    for t, notas in medidos:
        jeitos.setdefault((round(t["centro"]["y"] / 0.15), t["altura_linha"] >= corte_a, _classe_cor(t.get("cor"))), []).append((t, notas))
    for membros in jeitos.values():
        if len(membros) < 4:
            continue
        cont = {}
        for t, _ in membros:
            cont[estilo(t["fonte_nome"])] = cont.get(estilo(t["fonte_nome"]), 0) + 1
        est, n_est = max(cont.items(), key=lambda x: x[1])
        if n_est < 0.6 * len(membros):
            continue
        ref_t = max((t for t, _ in membros if estilo(t["fonte_nome"]) == est), key=lambda t: t["fonte_nota"])
        fm = cand_do_texto(cands, ref_t)
        # maioria forte (2 de 3 em 6 ou mais legendas do mesmo jeito): a legenda que destoa fica no estilo da maioria
        # mesmo com nota mais baixa (r03: 12 de 18 legendas itálicas; as outras saíam retas ou manuscritas)
        forte = len(membros) >= 6 and n_est >= 0.65 * len(membros)
        for t, notas in membros:
            if estilo(t["fonte_nome"]) != est and (forte or notas[fm] >= t["fonte_nota"] - 0.25):
                aplica(t, fm, notas[fm], notas)
                t["fonte_obs"] = "estilo da maioria dos textos do mesmo jeito (a letra recortada desta palavra saiu incompleta)"
    # bloco do cartão (palavras empilhadas): uma fonte só para o bloco inteiro, a que mais soma pontos nele
    bloco = [(t, notas) for t, notas in medidos if t.get("no_cartao")]
    if len(bloco) >= 2:
        soma = {}
        for _, notas in bloco:
            for f, n in notas.items():
                soma[f] = soma.get(f, 0.0) + n
        fb = max(soma, key=soma.get)
        for t, notas in bloco:
            aplica(t, fb, notas[fb], notas)
        # palavra do cartão que não deu recorte (letra pequena demais) fica com a fonte do bloco também
        medidos_ids = {id(t) for t, _ in bloco}
        esps = [t.get("espaco", 0.0) for t, _ in bloco]
        esp_b = max(set(esps), key=esps.count)   # o bloco inteiro com o mesmo espaço entre letras
        for t, _ in bloco:
            if esp_b:
                t["espaco"] = esp_b
            else:
                t.pop("espaco", None)
        for t in rj.get("textos") or []:
            if t.get("no_cartao") and t.get("usar") and id(t) not in medidos_ids:
                aplica(t, fb, 0.0, {fb: 0.0})
                if esp_b:
                    t["espaco"] = esp_b
    # recorte ruim (nota abaixo de 0,45: palavra vizinha junto, fundo claro atrás da letra): fica com o estilo que mais
    # aparece na mesma faixa da tela, na melhor fonte desse estilo
    faixas = {}
    for t, notas in medidos:
        faixas.setdefault((round(t["centro"]["y"] / 0.08), _classe_cor(t.get("cor"))), []).append((t, notas))
    for membros in faixas.values():
        bons = [(t, notas) for t, notas in membros if t["fonte_nota"] >= 0.45]
        if not bons:
            continue
        contagem = {}
        for t, _ in bons:
            contagem[estilo(t["fonte_nome"])] = contagem.get(estilo(t["fonte_nome"]), 0) + 1
        est = max(contagem, key=contagem.get)
        melhor = max((t for t, _ in bons if estilo(t["fonte_nome"]) == est), key=lambda t: t["fonte_nota"])
        fm = cand_do_texto(cands, melhor)
        for t, notas in membros:
            if t["fonte_nota"] < 0.45 and not t.get("no_cartao"):
                aplica(t, fm, notas[fm], notas)
                t["fonte_obs"] = "recorte da letra ruim: ficou com o estilo que mais aparece nesse lugar da tela"
    # a mesma palavra repetida no vídeo, na mesma cor e no mesmo tamanho, é o mesmo jeito de texto: fica a fonte da
    # aparição em que a letra saiu mais limpa (r01: o "that" fino da 1ª vez valia para a 2ª, que saiu borrada)
    iguais = {}
    for t, notas in medidos:
        iguais.setdefault(("".join(ch for ch in t["texto"].lower() if ch.isalnum()), _classe_cor(t.get("cor"))), []).append((t, notas))
    for membros in iguais.values():
        if len(membros) < 2:
            continue
        ref_t = max((t for t, _ in membros), key=lambda t: t["fonte_nota"])
        fm = cand_do_texto(cands, ref_t)
        for t, notas in membros:
            r_ = t["altura_linha"] / max(1e-4, ref_t["altura_linha"])
            if t is not ref_t and 1 / 1.35 <= r_ <= 1.35 and not t.get("no_cartao"):
                aplica(t, fm, notas[fm], notas)
                t["fonte_obs"] = "mesma palavra, cor e tamanho de outra aparição: ficou com a fonte da letra mais limpa"
    for t, _ in medidos:
        t.pop("_espacos", None)
    for t, _ in medidos:
        log(f"  texto {t['n']} '{t['texto'][:30]}': {t['fonte_nome']} (nota {t['fonte_nota']:.2f}); livre parecida: {t['fonte_livre']}")
    Path(receita).write_text(json.dumps(rj, ensure_ascii=False, indent=1), encoding="utf-8")
    return rj


def main():
    ap = argparse.ArgumentParser(description="Acha a fonte instalada mais parecida com cada texto da referência.")
    ap.add_argument("video")
    ap.add_argument("receita")
    ap.add_argument("--todos", action="store_true")
    a = ap.parse_args()
    if not Path(a.video).exists() or not Path(a.receita).exists():
        sys.exit("fontes.py: passe o vídeo de referência e a receita.json")
    acha(a.video, a.receita, a.todos)


if __name__ == "__main__":
    main()
