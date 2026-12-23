#!/usr/bin/env python3
"""clipes.py: confere os clipes da pessoa antes de montar.

Para cada clipe, olha um quadro a cada meio segundo e diz:
- se já tem texto gravado na imagem (legenda, placa de hora, nome de app): o texto da edição nova ficaria por cima dele;
- quanto do quadro é pessoa (para texto atrás da pessoa, silhueta e planos que na referência têm gente);
- onde a imagem troca de uma vez (corte dentro do clipe), que o detector de cortes confundiria com um corte da edição.

A montagem usa isto para pular o trecho com texto gravado quando dá, e avisa quando não dá.
O resultado fica guardado em ~/.recriar-video/cache (o clipe da pessoa não é tocado).

Uso (com o Python do ambiente da skill):
  clipes.py <clipe ou pasta> [...]          imprime o resumo de cada clipe
  clipes.py <clipe ou pasta> [...] --json   imprime o resultado em JSON
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import cv2
import numpy as np

BASE = Path(os.environ.get("RECRIAR_VIDEO_HOME") or Path.home() / ".recriar-video")
CACHE = BASE / "cache" / "clipes"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".3gp"}
PASSO = 0.5
VERSAO = 4


def _ocr():
    try:
        import logging
        logging.getLogger("rea_video").setLevel(logging.ERROR)
        os.environ.setdefault("REA_VIDEO_MODELS", str(BASE / "modelos"))
        from rea_video import overlay
        overlay.ocr_lang = lambda: "en"   # letras latinas (a skill baixa esse leitor na instalação ou na 1ª análise)
        return overlay.get_ocr()
    except Exception:  # noqa: BLE001
        return None


def _chave(p):
    st = p.stat()
    return hashlib.sha1(f"{VERSAO}|{p.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:20]


def confere(clipe, ocr=None, rec=None):
    p = Path(clipe)
    CACHE.mkdir(parents=True, exist_ok=True)
    arq_c = CACHE / f"{_chave(p)}.json"
    if arq_c.exists():
        return json.loads(arq_c.read_text(encoding="utf-8"))
    cap = cv2.VideoCapture(str(p))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = n / fps if n else 0.0
    textos, pessoa, cortes = [], [], []
    ant, ant_mini = None, None
    k = 0
    proximo = 0.0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        t = k / fps
        k += 1
        mini = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (48, 85)).astype(np.float32)
        if ant_mini is not None:
            d = float(np.abs(mini - ant_mini).mean())
            # troca de uma vez (corte, jump cut de vlog): o quadro muda muito mais que o passo normal do clipe
            if d > 12 and (ant is None or d > 3 * ant):
                cortes.append(round(t, 2))
            ant = d if ant is None else 0.8 * ant + 0.2 * d
        ant_mini = mini
        if t + 1e-6 < proximo:
            continue
        proximo += PASSO
        h, w = f.shape[:2]
        if ocr is not None:
            esc = 720 / w if w < 720 else 1.0
            img = cv2.resize(f, None, fx=esc, fy=esc) if esc != 1.0 else f
            try:
                res, _ = ocr(img)
            except Exception:  # noqa: BLE001
                res = None
            for box, txt, conf in res or []:
                al = [ch for ch in str(txt) if ch.isalnum()]
                if float(conf) >= 0.85 and len(al) >= 2:
                    pts = np.array(box, dtype=np.float32) / esc
                    x0, y0 = pts.min(axis=0)
                    x1, y1 = pts.max(axis=0)
                    textos.append({"t": round(t, 2), "texto": str(txt), "caixa": [round(float(x0 / w), 3), round(float(y0 / h), 3),
                                                                                round(float((x1 - x0) / w), 3), round(float((y1 - y0) / h), 3)]})
        if rec is not None:
            pessoa.append(round(float((rec.pessoa(f) > 0.5).mean()), 3))
    cap.release()
    # junta as leituras de texto em trechos (o mesmo texto lido em quadros seguidos)
    trechos = []
    for x in sorted(textos, key=lambda x: x["t"]):
        if trechos and x["t"] - trechos[-1]["fim"] <= PASSO + 0.01:
            trechos[-1]["fim"] = x["t"]
            if x["texto"] not in trechos[-1]["textos"]:
                trechos[-1]["textos"].append(x["texto"])
        else:
            trechos.append({"inicio": x["t"], "fim": x["t"], "textos": [x["texto"]]})
    for tr in trechos:
        tr["inicio"] = round(max(0.0, tr["inicio"] - PASSO / 2), 2)
        tr["fim"] = round(min(dur, tr["fim"] + PASSO / 2), 2)
    # retrato do clipe (histograma de cor do quadro do meio): a montagem evita pôr 2 clipes quase iguais lado a lado,
    # que fariam o corte entre eles sumir
    cap = cv2.VideoCapture(str(p))
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, n // 2))
    ok, f = cap.read()
    cap.release()
    retrato = None
    if ok:
        hsv = cv2.cvtColor(cv2.resize(f, (90, 160)), cv2.COLOR_BGR2HSV)
        hst = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
        retrato = [round(float(x), 5) for x in hst / max(1e-6, hst.sum())]
    out = {"clipe": str(p), "duracao": round(dur, 2), "texto_gravado": trechos, "cortes": cortes, "retrato": retrato,
           "pessoa": round(float(np.median(pessoa)), 3) if pessoa else None,
           "pessoa_max": round(float(np.max(pessoa)), 3) if pessoa else None,
           "leu_texto": ocr is not None, "mediu_pessoa": rec is not None}
    arq_c.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def confere_varios(clipes):
    ocr = _ocr()
    rec = None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import recorte
        if recorte.disponivel():
            rec = recorte
    except Exception:  # noqa: BLE001
        rec = None
    return {str(c): confere(c, ocr, rec) for c in clipes}


def livre(info, ini, fim):
    """o trecho [ini, fim) do clipe não tem texto gravado nem corte dentro?"""
    for tr in info.get("texto_gravado") or []:
        if ini < tr["fim"] and fim > tr["inicio"]:
            return False
    return not any(ini + 0.05 < c < fim - 0.05 for c in info.get("cortes") or [])


def parecidos(a, b):
    """os dois clipes têm a mesma cara (mesma luz e cores no quadro do meio)?"""
    ra, rb = (a or {}).get("retrato"), (b or {}).get("retrato")
    if not ra or not rb:
        return False
    x, y = np.array(ra), np.array(rb)
    return float(np.minimum(x, y).sum()) > 0.8   # interseção de histogramas


def resumo(info):
    nome = Path(info["clipe"]).name
    partes = []
    for tr in info["texto_gravado"]:
        partes.append(f"texto gravado de {tr['inicio']:.1f} a {tr['fim']:.1f} s ({', '.join(tr['textos'][:3])})")
    if info["cortes"]:
        partes.append("troca brusca de imagem em " + ", ".join(f"{c:.1f}" for c in info["cortes"][:5]) + " s")
    if info["pessoa"] is not None:
        partes.append(f"pessoa em {info['pessoa'] * 100:.0f}% do quadro (mediana)")
    return f"{nome} ({info['duracao']:.1f} s): " + ("; ".join(partes) if partes else "limpo")


def main():
    ap = argparse.ArgumentParser(description="Confere texto gravado, pessoa e cortes nos clipes antes de montar.")
    ap.add_argument("entradas", nargs="+")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    clipes = []
    for e in a.entradas:
        p = Path(e).expanduser()
        if p.is_dir():
            clipes += sorted((x for x in p.iterdir() if x.suffix.lower() in VIDEO_EXT),
                             key=lambda x: [int(s) if s.isdigit() else s for s in re.split(r"(\d+)", x.name)])
        elif p.exists():
            clipes.append(p)
    if not clipes:
        sys.exit("clipes.py: não achei clipes de vídeo nessas entradas")
    res = confere_varios(clipes)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for info in res.values():
            print(resumo(info))


if __name__ == "__main__":
    main()
