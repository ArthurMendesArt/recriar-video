#!/usr/bin/env python3
"""receita.py: junta a decomposição do rea-video (breakdown.json) e a medição de efeitos (efeitos.json) numa receita
plano a plano: receita.json (para a montagem automática) e receita.md (para gente ler e seguir no editor).

Uso (com o Python do ambiente da skill):
  receita.py cortes <pasta_rea>
      imprime os cortes do rea-video em segundos, separados por vírgula ("nenhum" se o vídeo tem 1 plano só)
  receita.py md <receita.json>
      depois de corrigir receita.json à mão: confere e reescreve receita.md e textos.srt
  receita.py gerar --rea <pasta_rea> --efeitos <pasta_efeitos> --ref <video> -o <pasta_saida>
      -> receita.json, receita.md, textos.srt, meus-textos.json (modelo para a pessoa trocar os textos),
         quadros/plano-NN.jpg (quadro do meio de cada plano) e planos.jpg (todos os planos numa folha)
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from efeitos import borrao_no_corte, fonte  # noqa: E402

TRANSICAO = {"start": "início", "cut": "corte seco", "jump": "jump cut (mesmo enquadramento)", "flash": "flash",
             "fade": "fade (passa pelo preto ou branco)", "dissolve": "fusão (dissolve)", "wipe": "cortina (wipe)",
             "slide": "empurrar (slide)", "whip": "chicote (whip pan)", "zoom": "zoom de transição", "spin": "giro",
             "blur": "desfoque de transição", "glitch": "glitch", "shake": "tremida de transição",
             "effect": "efeito de transição", "mg_transition": "troca de layout", "morph": "morph", "match": "match cut"}
TIPO_TEXTO = {"subtitle": "legenda", "huazi": "texto de destaque", "title": "título", "label": "rótulo", "counter": "contador"}
ENTRADA = {"cut": "aparece direto", "pop": "pop (cresce)", "fade": "fade", "slide": "desliza", "reveal": "palavra por palavra"}
SAIDA = {"cut_out": "some direto", "pop_out": "encolhe", "fade_out": "fade", "slide_out": "desliza para fora"}
MOVIMENTO = {"zoom_in", "zoom_out", "pan", "rotacao", "tremida", "rampa_velocidade", "mov_nao_medido", "imagem_parada"}
# efeitos de edição que a montagem automática faz (o resto vira instrução para o editor)
AUTOMATICOS = {"pb", "pb_para_cor", "cor_para_pb", "rampa_saturacao", "flash", "fade_in", "fade_out", "tela_preta",
               "rgb_split", "glitch", "vinheta", "barras", "barras_animadas", "desfoque", "zoom_edicao", "punch_in",
               "tremida_edicao", "congelado", "grao", "espelhado", "velocidade", "tela_dividida", "escala", "negativo",
               "tingido", "cartao", "borrao_velocidade", "silhueta", "fundo_liso"}
# transições que a montagem automática faz; as outras saem como corte seco e viram instrução
TRANSICOES_AUTO = {"start", "cut", "jump", "flash", "fade", "dissolve", "wipe", "slide", "whip", "zoom", "spin", "blur",
                   "glitch", "shake"}
DIRECAO = {"left": "para a esquerda", "right": "para a direita", "up": "para cima", "down": "para baixo",
           "center_out": "do centro para fora", "edges_in": "das bordas para o centro"}
CAMPOS_EFEITO = ("tipo", "q", "t", "dur", "valor", "de", "para", "curva", "centro", "cor", "orientacao", "posicao", "forma",
                 "modo", "caixa", "sombra", "luz", "video_todo", "largura_q", "sem_cor", "saturacao", "luz_miolo",
                 "luz_canto", "amplitude", "caixas", "sat_quadro", "txt")


def ffprobe_fps(video):
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                        "-of", "default=nw=1:nk=1", str(video)], capture_output=True, text=True).stdout.strip().splitlines()
    return (o[0].rstrip(",") if o else "30/1")


def carrega_breakdown(pasta_rea):
    p = Path(pasta_rea) / "breakdown.json"
    if not p.exists():
        raise SystemExit(f"receita.py: não achei {p}. A decomposição terminou?")
    return json.loads(p.read_text(encoding="utf-8"))


def cmd_cortes(pasta_rea):
    b = carrega_breakdown(pasta_rea)
    cortes = [round(float(s["start"]), 4) for s in b["shots"][1:]]
    print(",".join(str(c) for c in cortes) if cortes else "nenhum")


def posicao(cx, cy):
    v = "topo" if cy < 0.33 else ("meio" if cy < 0.66 else "base")
    h = "esquerda" if cx < 0.38 else ("direita" if cx > 0.62 else "centro")
    return f"{v}, {h}"


def hhmmss(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def transicao_de(s, i):
    """transição de entrada do plano, com o trecho em que a imagem passa de um plano para o outro."""
    tipo = s.get("transition_in") or ("start" if i == 1 else "cut")
    tr = s.get("transition") or {}
    ini = float(tr.get("start", s["start"]))
    fim = float(tr.get("end", s["start"]))
    out = {"tipo": tipo, "inicio": round(ini, 3), "fim": round(fim, 3), "duracao": round(max(0.0, fim - ini), 3),
           "auto": tipo in TRANSICOES_AUTO}
    for k_en, k_pt in (("direction", "direcao"), ("via", "via"), ("mode", "modo")):
        if tr.get(k_en):
            out[k_pt] = tr[k_en]
    return out


def textos_da_decomposicao(b, planos):
    pk = b.get("packaging") or {}
    # texto que o leitor marcou como "do cenário" também entra (marcado): título com efeito (negativo, zoom) costuma
    # cair ali. Quem decide se vai para o rascunho é marca_uso
    cues = list(pk.get("text_cues") or [])
    cues.sort(key=lambda c: (c["t0"], (c.get("bbox_median") or c.get("bbox") or [0, 0])[1]))
    out = []
    for c in cues:
        bb = c.get("bbox_median") or c.get("bbox") or [0.3, 0.45, 0.4, 0.1]
        x, y, w, h = [float(v) for v in bb]
        st = c.get("style") or {}
        linhas = [ln for ln in (c.get("lines") or [c.get("text", "")]) if ln.strip()]
        t0, t1 = float(c["t0"]), float(c["t1"])
        plano = next((p["n"] for p in planos if p["inicio"] - 1e-3 <= t0 < p["fim"]), planos[-1]["n"])
        out.append({
            "n": len(out) + 1,
            "inicio": round(t0, 3), "fim": round(t1, 3), "duracao": round(t1 - t0, 3),
            "texto": "\n".join(linhas), "linhas": linhas,
            "tipo": TIPO_TEXTO.get(c.get("kind"), c.get("kind") or "texto"),
            "plano": plano,
            "caixa": {"x": round(x, 4), "y": round(y, 4), "largura": round(w, 4), "altura": round(h, 4)},
            "centro": {"x": round(x + w / 2, 4), "y": round(y + h / 2, 4)},
            "posicao": posicao(x + w / 2, y + h / 2),
            "altura_linha": round(float(c.get("line_h") or h / max(1, len(linhas))), 4),
            "cor": st.get("fill") or "#ffffff", "cor_nome": st.get("fill_name"),
            "contorno": st.get("stroke"), "contorno_proporcao": st.get("stroke_ratio"),
            "fundo": (st.get("box_color") if st.get("box") else None) or st.get("bg") or st.get("box_fill"),
            "cor_destaque": st.get("highlight") if st.get("multicolor") else None,
            "destaques": [],
            "sombra": None,
            "peso": st.get("weight"),
            "inclinacao": c.get("angle") or 0,
            "entrada": (c.get("anim_in") or {}).get("kind") or "cut",
            "saida": (c.get("anim_out") or {}).get("kind") or "cut_out",
            "confianca": round(float(c.get("conf") or 0), 3),
            "estilo_medido": c.get("style_zh") or "",
            "do_cenario": bool(c.get("kind") == "scene" or c.get("part_of_picture")),
        })
    marca_uso(out, [p["inicio"] for p in planos[1:]])
    return out


def _norm(s):
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _classe_luz(hexa):
    try:
        h = str(hexa).lstrip("#")
        r, g, b = (int(h[k:k + 2], 16) for k in (0, 2, 4))
    except (ValueError, TypeError):
        return "outra"
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return "clara" if y > 185 else ("escura" if y < 70 else "outra")


def _limpo(texto):
    """palavra de verdade: quase só letras (número solto, placa e leitura picada ficam fora)."""
    al = [ch for ch in texto if ch.isalnum()]
    return len(al) >= 2 and sum(ch.isalpha() for ch in al) >= 0.7 * len(al)


def marca_uso(textos, cortes=()):
    """palpite de quais textos são edição (vão para o rascunho) e quais são do cenário ou leitura picada.
    O estilo de legenda que mais aparece (lugar na tela e cor) define a "família" da edição; texto da mesma família
    entra mesmo que o leitor o tenha chamado de rótulo. Texto encostado na borda, curto demais ou mal lido fica fora.
    Pedaço de legenda que está dentro de outra no mesmo tempo também fica fora. Quem decide é quem revisa."""
    def borda(t):
        c = t["caixa"]
        return c["x"] < 0.005 or c["y"] < 0.005 or c["x"] + c["largura"] > 0.995 or c["y"] + c["altura"] > 0.995

    # legenda palavra por palavra troca a cada 0,1 a 0,2 s: palavra curta no mesmo lugar que a vizinha conta como legenda
    textos.sort(key=lambda t: t["inicio"])
    for k, t in enumerate(textos):
        viz = [o for o in textos[max(0, k - 2):k + 3] if o is not t and abs(o["inicio"] - t["fim"]) <= 0.35
               and abs(o["centro"]["x"] - t["centro"]["x"]) < 0.06 and abs(o["centro"]["y"] - t["centro"]["y"]) < 0.06]
        t["_seq"] = bool(viz) and t["confianca"] >= 0.85 and t["duracao"] >= 0.09
    for k, t in enumerate(textos):
        # o leitor olha 5 vezes por segundo: estica a palavra até a próxima da sequência (buraco de até 0,25 s)
        if t["_seq"] and k + 1 < len(textos):
            prox = textos[k + 1]
            if prox["_seq"] and 0 < prox["inicio"] - t["fim"] <= 0.25:
                t["fim"] = prox["inicio"]
                t["duracao"] = round(t["fim"] - t["inicio"], 3)
    # tela cheia de texto ao mesmo tempo (painel do aeroporto, cartaz, tela de celular) é cenário
    for t in textos:
        # no meio do tempo do texto, quantas outras palavras de verdade estão na tela
        meio = (t["inicio"] + t["fim"]) / 2
        t["_multidao"] = sum(1 for o in textos if o is not t and o["confianca"] >= 0.6 and _limpo(o["texto"])
                             and o["inicio"] <= meio < o["fim"]) >= 3
        # texto que atravessa um corte (fica na tela enquanto a imagem troca) é da edição, não do cenário
        t["_atravessa"] = any(t["inicio"] + 0.2 <= c <= t["fim"] - 0.2 for c in cortes)
    bons = [t for t in textos if t["confianca"] >= 0.9 and (t["duracao"] >= 0.25 or t["_seq"]) and not borda(t)
            and not t["_multidao"] and (not t["do_cenario"] or t["_atravessa"])]
    base = [t for t in bons if t["tipo"] in ("legenda", "título")] or bons
    familia = None
    if base:
        # família = o lugar e a luz onde mais tempo de texto aparece (vizinhança de 5% da altura, sem caixas fixas:
        # 0,47 e 0,50 são o mesmo lugar)
        def viz(t):
            return [o for o in base if abs(o["centro"]["y"] - t["centro"]["y"]) <= 0.05]
        semente = max(base, key=lambda t: sum(o["duracao"] for o in viz(t)))
        membros = viz(semente)
    # família de verdade se repete: 1 texto curto sozinho (uma placa) não define o jeito da legenda
    if base and (len(membros) >= 2 or sum(t["duracao"] for t in membros) >= 1.5):
        familia = {"cx": sum(t["centro"]["x"] for t in membros) / len(membros),
                   "cy": sum(t["centro"]["y"] for t in membros) / len(membros), "luz": _classe_luz(semente["cor"]),
                   "cor": max(membros, key=lambda t: t["duracao"] * t["confianca"])["cor"],
                   "altura": sorted(t["altura_linha"] for t in membros)[len(membros) // 2]}
    for t in textos:
        seq = t.pop("_seq", False)
        ok = t["confianca"] >= 0.8 and (t["duracao"] >= 0.25 or seq) and not borda(t) and not t["_multidao"]
        # a cor medida não serve de régua: em letra fina ou vídeo granulado o leitor mede o fundo (texto branco sai
        # "escuro"). Lugar e tamanho da letra decidem
        perto = familia is not None and abs(t["centro"]["y"] - familia["cy"]) <= 0.1 \
            and abs(t["centro"]["x"] - familia["cx"]) <= 0.2 \
            and 0.5 * familia["altura"] <= t["altura_linha"] <= 2.2 * familia["altura"]
        # palavra grande no meio da tela, lida com segurança, sem multidão de texto em volta: título ou legenda de
        # uma palavra por vez (o leitor às vezes só a vê em 1 leitura)
        # do mesmo jeito da família (mesma luz e tamanho de letra parecido): placa e letreiro da rua não passam
        jeito = familia is None or 0.5 * familia["altura"] <= t["altura_linha"] <= 2.2 * familia["altura"]
        # letreiro grande (placa, fachada) também fica no meio da tela: palavra muito alta só entra com a família
        central = abs(t["centro"]["x"] - 0.5) <= 0.1 and 0.2 <= t["centro"]["y"] <= 0.8 and _limpo(t["texto"]) \
            and not t["_multidao"] and not borda(t) and t["duracao"] >= 0.09 and jeito \
            and t["confianca"] >= (0.95 if t["do_cenario"] else 0.9) \
            and (not t["do_cenario"] or t["duracao"] >= 0.25) and (t["altura_linha"] <= 0.12 or perto)
        # título com efeito que o leitor chamou de cenário, mas que fica na tela enquanto a imagem troca: é edição
        titulo_corte = t["do_cenario"] and t["_atravessa"] and abs(t["centro"]["x"] - 0.5) <= 0.15 \
            and t["confianca"] >= 0.95 and _limpo(t["texto"]) and not t["_multidao"] and not borda(t)
        atravessa = t["_atravessa"] and t["confianca"] >= 0.9 and not t["_multidao"] and not borda(t) \
            and not t["do_cenario"] and _limpo(t["texto"])
        if titulo_corte:
            t["usar"] = True
        elif t["do_cenario"] and not central:
            t["usar"] = False
        elif perto or central or atravessa:
            t["usar"] = ok or central
        elif t["tipo"] in ("legenda", "título"):
            t["usar"] = ok and t["confianca"] >= 0.9
            # legenda no mesmo lugar da família com cor de outra classe: a cor foi medida no fundo (letra fina,
            # vídeo granulado). Usa a cor da família e avisa
            if t["usar"] and familia is not None and abs(t["centro"]["y"] - familia["cy"]) <= 0.1 \
                    and _classe_luz(t["cor"]) != familia["luz"]:
                t["cor_medida"], t["cor"] = t["cor"], familia["cor"]
        else:
            t["usar"] = False
    for t in textos:
        for k in ("_seq", "_multidao", "_atravessa"):
            t.pop(k, None)
    for t in textos:
        if not t["usar"]:
            continue
        a = _norm(t["texto"])
        for o in textos:
            if o is t or not o["usar"]:
                continue
            junto = min(t["fim"], o["fim"]) - max(t["inicio"], o["inicio"]) >= 0.5 * t["duracao"]
            b = _norm(o["texto"])
            # o mesmo texto lido duas vezes no mesmo tempo (leituras do leitor): fica a mais longa
            if junto and a == b and (t["duracao"] < o["duracao"] or (t["duracao"] == o["duracao"] and t["n"] > o["n"])):
                t["usar"] = False
                break
            if junto and len(a) < len(b) and a and a in b:
                t["usar"] = False
                break


def _rgb(hexa):
    try:
        h = str(hexa).lstrip("#")
        return tuple(int(h[k:k + 2], 16) for k in (0, 2, 4))
    except (ValueError, TypeError):
        return None


def destaques_por_palavra(ref, textos):
    """texto com palavra em outra cor: descobre QUAL palavra, olhando o quadro do meio do texto. Mede a cor dos
    pixels de cada palavra (a largura de cada palavra é estimada pelo tamanho das letras)."""
    import numpy as np
    from efeitos import fonte as _fonte
    f100 = _fonte(100)
    for t in textos:
        hl, fl = _rgb(t.get("cor_destaque")), _rgb(t.get("cor"))
        if not hl or not fl or not t.get("usar"):
            continue
        meio = (t["inicio"] + t["fim"]) / 2
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{meio:.3f}", "-i", str(ref), "-frames:v", "1", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-"], capture_output=True)
        w_h = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                              "-of", "csv=p=0", str(ref)], capture_output=True, text=True).stdout.strip().split(",")
        try:
            W, H = int(w_h[0]), int(w_h[1])
            img = np.frombuffer(r.stdout, np.uint8).reshape(H, W, 3).astype(np.float32)
        except (ValueError, IndexError):
            continue
        c = t["caixa"]
        x0, y0 = int(c["x"] * W), int(c["y"] * H)
        x1, y1 = int((c["x"] + c["largura"]) * W), int((c["y"] + c["altura"]) * H)
        crop = img[max(0, y0):y1, max(0, x0):x1]
        if crop.size == 0:
            continue
        dh = np.linalg.norm(crop - np.array(hl, np.float32), axis=2)
        df = np.linalg.norm(crop - np.array(fl, np.float32), axis=2)
        mh, mf = (dh < 70) & (dh < df), (df < 70) & (df < dh)
        linhas = t.get("linhas") or [t["texto"]]
        banda = crop.shape[0] / max(1, len(linhas))
        achou = []
        for li, ln in enumerate(linhas):
            pal = ln.split()
            if not pal:
                continue
            b0, b1 = int(li * banda), int((li + 1) * banda)
            cols = np.where((mh[b0:b1] | mf[b0:b1]).any(axis=0))[0]
            if cols.size < 4:
                continue
            ca, cb = int(cols[0]), int(cols[-1]) + 1
            larg = [f100.getlength(w) for w in pal]
            esp = f100.getlength(" ")
            total = sum(larg) + esp * (len(pal) - 1)
            x = 0.0
            for w, lw in zip(pal, larg):
                xa = ca + (cb - ca) * x / total
                xb = ca + (cb - ca) * (x + lw) / total
                x += lw + esp
                hsum = int(mh[b0:b1, int(xa):int(xb) + 1].sum())
                fsum = int(mf[b0:b1, int(xa):int(xb) + 1].sum())
                if hsum > max(8, 0.6 * fsum):
                    achou.append({"palavra": w, "linha": li + 1, "cor": t["cor_destaque"]})
        t["destaques"] = achou


def dividir_planos(planos, extras, fps):
    """cortes que o medidor de efeitos achou a mais (tela preta, azul ou branca de 1 quadro ou mais no meio de um plano):
    cada um abre um plano novo, com corte seco."""
    out = []
    for p in planos:
        cs = [c for c in extras if p["inicio"] + 0.5 / fps < c < p["fim"] - 0.5 / fps]
        bordas = [p["inicio"]] + cs + [p["fim"]]
        for k in range(len(bordas) - 1):
            q = dict(p)
            q["inicio"], q["fim"] = round(bordas[k], 3), round(bordas[k + 1], 3)
            q["duracao"] = round(q["fim"] - q["inicio"], 3)
            q["quadro_inicio"], q["quadro_fim"] = int(round(q["inicio"] * fps)), int(round(q["fim"] * fps))
            q["quadros"] = q["quadro_fim"] - q["quadro_inicio"]
            q["batidas"] = [t for t in p.get("batidas") or [] if q["inicio"] <= t < q["fim"]]
            q["efeitos"], q["movimento"] = [], []
            if k > 0:
                q["transicao_entrada"] = "cut"
                q["transicao"] = {"tipo": "cut", "inicio": q["inicio"], "fim": q["inicio"], "duracao": 0.0, "auto": True}
            out.append(q)
    for n, p in enumerate(out, 1):
        p["n"] = n
    return out


def efeitos_por_plano(ef, n_planos):
    """efeitos.json medido com os mesmos cortes da receita: plano i do efeitos = plano i da receita."""
    lista = ef["planos"]
    if len(lista) != n_planos:
        return None
    return [p["eventos"] for p in lista]


def quadros(ref, planos, pasta, largura=540):
    pasta.mkdir(parents=True, exist_ok=True)
    imgs = []
    for p in planos:
        meio = (p["inicio"] + p["fim"]) / 2
        dest = pasta / f"plano-{p['n']:02d}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{meio:.3f}", "-i", str(ref), "-frames:v", "1",
                        "-vf", f"scale={largura}:-2:out_range=pc,format=yuvj420p", "-q:v", "3", str(dest)], check=False)
        p["quadro"] = f"quadros/{dest.name}"
        imgs.append(dest)
    return imgs


def folha_planos(imgs, planos, destino, cols=None):
    abertos = [Image.open(i) for i in imgs if i.exists()]
    if not abertos:
        return
    w0, h0 = abertos[0].size
    cel_w = 300
    cel_h = round(h0 * cel_w / w0)
    cols = cols or (6 if w0 < h0 else 4)
    rows = math.ceil(len(abertos) / cols)
    fnt = fonte(18)
    folha = Image.new("RGB", (cols * (cel_w + 6), rows * (cel_h + 30)), (10, 10, 10))
    d = ImageDraw.Draw(folha)
    for k, (im, p) in enumerate(zip(abertos, planos)):
        x, y = (k % cols) * (cel_w + 6), (k // cols) * (cel_h + 30)
        folha.paste(im.resize((cel_w, cel_h)), (x + 3, y + 28))
        d.text((x + 6, y + 4), f"plano {p['n']}  {p['inicio']:.2f} a {p['fim']:.2f} s", font=fnt, fill=(255, 220, 60))
    folha.save(destino, quality=85)


def cmd_gerar(a):
    b = carrega_breakdown(a.rea)
    ef_path = Path(a.efeitos) / "efeitos.json"
    ef = json.loads(ef_path.read_text(encoding="utf-8")) if ef_path.exists() else None
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)
    src = b["source"]
    fps_r = ffprobe_fps(a.ref)
    n_, d_ = (fps_r.split("/") + ["1"])[:2]
    fps = float(n_) / float(d_ or 1)

    planos = []
    for i, s in enumerate(b["shots"], 1):
        q0, q1 = int(s.get("start_frame", round(s["start"] * fps))), int(s.get("end_frame", round(s["end"] * fps)))
        planos.append({"n": i, "inicio": round(float(s["start"]), 3), "fim": round(float(s["end"]), 3),
                       "duracao": round(float(s["end"]) - float(s["start"]), 3),
                       "quadro_inicio": q0, "quadro_fim": q1, "quadros": q1 - q0,
                       "transicao_entrada": s.get("transition_in") or ("start" if i == 1 else "cut"),
                       "transicao": transicao_de(s, i),
                       "batidas": s.get("beats") or [], "efeitos": [], "movimento": [], "descricao": ""})
    if ef and ef.get("cortes_extras_s"):
        planos = dividir_planos(planos, ef["cortes_extras_s"], fps)
    evs = efeitos_por_plano(ef, len(planos)) if ef else None
    avisos = []
    if ef is None:
        avisos.append("efeitos.json não encontrado: a receita saiu sem os efeitos de vídeo.")
    elif evs is None:
        avisos.append("os planos do efeitos.json não batem com os do rea-video: rode o efeitos.py com --cortes da receita.")
    else:
        # flash de transição: quantos quadros o estouro de luz dura de verdade (o trecho da transição costuma ser maior)
        lum = [q["luma"] for q in ef.get("por_quadro") or []]
        M = {"por_quadro": ef.get("por_quadro") or [], "fps": fps, "planos": ef["planos"], "quadros": len(lum)}
        nit = [q["nitidez"] for q in M["por_quadro"]]
        for p in planos:
            # fade de verdade passa pela cor aos poucos; luz que pula de um quadro para o outro no corte é corte seco
            if p["transicao"]["tipo"] == "fade" and lum:
                q = int(round(p["inicio"] * fps))
                if 0 < q < len(lum) and abs(lum[q] - lum[q - 1]) > 40 and \
                        (q < 2 or abs(lum[q - 1] - lum[q - 2]) < 8) and (q + 1 >= len(lum) or abs(lum[q + 1] - lum[q]) < 8):
                    p["transicao"].update({"tipo": "cut", "obs": "o leitor viu fade; a luz pula de uma vez no corte"})
                    p["transicao_entrada"] = "cut"
            # desfoque de transição de verdade: a nitidez cai no corte e a luz não estoura. Com estouro de luz é flash ou
            # negativo (o efeito já entra pela medida de efeitos); sem queda de nitidez é corte
            if p["transicao"]["tipo"] == "blur" and nit:
                q = int(round(p["inicio"] * fps))
                w = [k for k in range(max(0, q - 3), min(len(nit), q + 3))]
                longe = [k for k in range(max(0, q - 15), min(len(nit), q + 16)) if abs(k - q) > 4]
                tip = sorted(nit[k] for k in longe)[len(longe) // 2] if longe else 1.0
                base = min(sorted(lum[k] for k in longe)[len(longe) // 2] if longe else 0, 255)
                subida = max(lum[k] for k in w) - base if w else 0
                if not w or min(nit[k] for k in w) > 0.5 * tip or subida > 30:
                    p["transicao"].update({"tipo": "cut", "obs": "o leitor viu desfoque; a medida não confirma (sem queda de nitidez, ou é estouro de luz)"})
                    p["transicao_entrada"] = "cut"
        for p in planos:
            # o leitor às vezes chama de "zoom" um chicote: borrão forte num eixo só em volta do corte é chicote
            if p["transicao"]["tipo"] == "zoom" and M["por_quadro"] and "gx" in M["por_quadro"][0]:
                larg, eixo = borrao_no_corte(M, p["inicio"])
                # ou a imagem desliza forte para um lado antes do corte (lado medido no perfil das colunas)
                lado = next((x.get("lado_entrada") for x in ef["planos"] if abs(x["inicio_s"] - p["inicio"]) <= 1.5 / fps), None)
                if lado and larg >= 2:
                    eixo = "horizontal"
                if larg >= 2 and eixo in ("horizontal", "vertical"):
                    p["transicao"].update({"tipo": "whip", "direcao": "right" if eixo == "horizontal" else "down",
                                           "obs": "o leitor viu zoom; o borrão num eixo só diz chicote"})
                    p["transicao_entrada"] = "whip"
        for p in planos:
            if p["transicao"]["tipo"] == "flash" and lum:
                q = int(round(p["inicio"] * fps))
                k0 = max(0, q - 4)
                pico = max(range(k0, min(len(lum), q + 6)), key=lambda k: lum[k])
                base = min(lum[max(0, pico - 6):pico] or [lum[pico]])
                meio = base + (lum[pico] - base) / 2
                a_, b_ = pico, pico
                while a_ > 0 and lum[a_ - 1] > meio:
                    a_ -= 1
                while b_ + 1 < len(lum) and lum[b_ + 1] > meio:
                    b_ += 1
                p["transicao"]["largura_q"] = b_ - a_ + 1
            if p["transicao"]["tipo"] == "whip":
                # largura do borrão: o trecho que o detector mediu (no mínimo 2 quadros); confira olhando a tira
                p["transicao"]["largura_q"] = max(2, int(round(p["transicao"]["duracao"] * fps)))
                # de que lado do corte o borrão fica (antes, depois ou dividido), medido nos quadros
                if M["por_quadro"] and "gx" in M["por_quadro"][0]:
                    larg_b, _, n_a, n_d = borrao_no_corte(M, p["inicio"], lados=True)
                    if 2 <= larg_b <= 8:
                        p["transicao"]["quadros_antes"] = int(round(p["transicao"]["largura_q"] * n_a / larg_b))
                # lado medido nos quadros (o perfil da imagem desliza para esse lado); manda sobre o palpite do leitor
                lado = next((x.get("lado_entrada") for x in ef["planos"] if abs(x["inicio_s"] - p["inicio"]) <= 1.5 / fps), None)
                if lado and p["transicao"].get("direcao") in (None, "left", "right"):
                    p["transicao"]["direcao"], p["transicao"]["lado_medido"] = lado, True
        for p, E in zip(planos, evs):
            for e in E:
                item = {k: v for k, v in e.items() if k in CAMPOS_EFEITO}
                if "t" in item:
                    item["t_no_plano"] = round(item["t"] - p["inicio"], 3)
                (p["movimento"] if e["tipo"] in MOVIMENTO else p["efeitos"]).append(item)

    # cortes em dúvida: onde o rea-video e o medidor de efeitos discordam
    duvidas = []
    if ef and ef.get("cortes_detectados_s") is not None:
        rea_c = [p["inicio"] for p in planos[1:]]
        ef_c = ef["cortes_detectados_s"]
        tol = 2.5 / fps
        for t in rea_c:
            if not any(abs(t - u) <= tol for u in ef_c):
                duvidas.append({"t": t, "quem": "só o rea-video viu este corte"})
        for u in ef_c:
            if not any(abs(t - u) <= tol for t in rea_c):
                duvidas.append({"t": round(u, 3), "quem": "só o medidor de efeitos viu este corte"})
        duvidas.sort(key=lambda d: d["t"])

    textos = textos_da_decomposicao(b, planos)
    # cartão de abertura: o texto escrito no cartão (fora da caixa da imagem) é da edição
    for p in planos:
        ca = next((e for e in p["efeitos"] if e["tipo"] == "cartao"), None)
        if not ca:
            continue
        cx = ca["caixa"]
        for t in textos:
            # dentro da caixa da imagem (com folga de 15%: a imagem do cartão pode andar um pouco) é texto da imagem
            mx_, my_ = 0.15 * cx["largura"], 0.15 * cx["altura"]
            dentro = cx["x"] + mx_ <= t["centro"]["x"] <= cx["x"] + cx["largura"] - mx_ \
                and cx["y"] + my_ <= t["centro"]["y"] <= cx["y"] + cx["altura"] - my_
            if p["inicio"] - 0.05 <= t["inicio"] < p["fim"] and not dentro and t["confianca"] >= 0.9 and _limpo(t["texto"]):
                t["usar"], t["no_cartao"] = True, True
                t["alinhamento"], t["tamanho"] = "esquerda", "altura"   # palavras do cartão: coluna, mesmo tamanho
    # pilha de palavras do cartão lida como 1 texto de várias linhas: 1 texto por linha (cada palavra entra na sua
    # altura); e o bloco inteiro com a mesma altura de letra
    novos = []
    prox_n = max([t["n"] for t in textos] or [0]) + 1
    for t in textos:
        if t.get("no_cartao") and len(t.get("linhas") or []) >= 2:
            n_l = len(t["linhas"])
            for k, ln in enumerate(t["linhas"]):
                q = dict(t)
                c = dict(t["caixa"])
                c["altura"] = round(t["caixa"]["altura"] / n_l, 4)
                c["y"] = round(t["caixa"]["y"] + k * c["altura"], 4)
                q.update({"n": prox_n, "texto": ln, "linhas": [ln], "caixa": c, "altura_linha": c["altura"],
                          "centro": {"x": t["centro"]["x"], "y": round(c["y"] + c["altura"] / 2, 4)}})
                prox_n += 1
                novos.append(q)
            t["usar"], t["dividido_em_linhas"] = False, True
    textos += novos
    alt_c = sorted(t["altura_linha"] for t in textos if t.get("no_cartao") and t.get("usar"))
    for t in textos:
        if t.get("no_cartao") and t.get("usar") and alt_c:
            t["altura_linha"] = alt_c[len(alt_c) // 2]
    destaques_por_palavra(a.ref, textos)
    for p in planos:
        p["textos"] = [t["n"] for t in textos if t["plano"] == p["n"]]

    au = b.get("audio") or {}
    mu = au.get("music") or {}
    st = b.get("stems") or {}
    rea_dir = Path(a.rea).resolve()
    faixas = {}
    if st.get("ok"):
        for chave, nome in (("original", "original"), ("voz", "vocals"), ("musica", "music"), ("efeitos_sonoros", "effects")):
            arq = st.get(nome)
            if arq and (rea_dir / "stems" / arq).exists():
                faixas[chave] = str(rea_dir / "stems" / arq)
    sfx = [{"t": e.get("t"), "tipo": e.get("type"), "confianca": e.get("confidence")} for e in (au.get("sfx") or {}).get("events") or []]
    audio = {
        "tem_audio": bool(au.get("has_audio")),
        "musica": {"presente": bool(mu.get("present")), "bpm": mu.get("tempo_bpm") or au.get("tempo_bpm"),
                   "bpm_alternativos": mu.get("tempo_alternatives") or [], "batidas": mu.get("beats") or [],
                   "inicio": mu.get("start"), "fim": mu.get("end"),
                   "tom": (mu.get("key") or {}).get("tonic"), "modo": (mu.get("key") or {}).get("mode")},
        "voz": {"presente": bool((au.get("voice") or {}).get("present")), "trechos": (au.get("voice") or {}).get("segments") or []},
        "cortes_na_batida": au.get("cuts_on_beat_ratio"), "acaso_cortes_na_batida": au.get("cuts_on_beat_chance"),
        "edicao_no_ritmo": bool(au.get("beat_synced_edit")),
        "efeitos_sonoros": sfx,
        "faixas": faixas,
    }

    imgs = quadros(a.ref, planos, saida / "quadros")
    folha_planos(imgs, planos, saida / "planos.jpg")

    dur = float(src.get("duration") or planos[-1]["fim"])
    receita = {
        "versao": 1,
        "ref": {"arquivo": Path(a.ref).name, "caminho": str(Path(a.ref).resolve()), "largura": src.get("width"),
                "altura": src.get("height"), "fps": round(fps, 3), "fps_racional": fps_r, "duracao": round(dur, 3),
                "proporcao": src.get("aspect_ratio"), "quadros": planos[-1]["quadro_fim"]},
        "resumo": {"planos": len(planos), "duracao_media_plano": round(dur / max(1, len(planos)), 2),
                   "textos": len(textos), "transicoes": {k: sum(1 for p in planos if p["transicao_entrada"] == k)
                                                         for k in {p["transicao_entrada"] for p in planos}}},
        "planos": planos, "textos": textos, "audio": audio,
        "a_conferir": {"cortes": duvidas, "avisos": avisos,
                       "textos_incertos": [t["n"] for t in textos if t["confianca"] < 0.85]},
        "fontes": {"rea_video": str(rea_dir), "efeitos": str(Path(a.efeitos).resolve())},
    }
    (saida / "receita.json").write_text(json.dumps(receita, ensure_ascii=False, indent=1), encoding="utf-8")
    (saida / "receita.md").write_text(markdown(receita), encoding="utf-8")
    srt = []
    for t in [x for x in textos if x.get("usar")]:
        srt.append(f"{t['n']}\n{hhmmss(t['inicio'])} --> {hhmmss(t['fim'])}\n{t['texto']}\n")
    (saida / "textos.srt").write_text("\n".join(srt), encoding="utf-8")
    meus = saida / "meus-textos.json"
    if not meus.exists():
        meus.write_text(json.dumps([{"n": t["n"], "original": t["texto"], "texto": t["texto"]} for t in textos if t.get("usar")],
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"receita pronta: {saida / 'receita.md'}")
    print(f"{len(planos)} planos, {len(textos)} textos, {dur:.2f} s; folha dos planos: {saida / 'planos.jpg'}")
    if duvidas:
        print(f"{len(duvidas)} corte(s) em dúvida: conferir (ver receita.md, seção A conferir)")


def cmd_md(caminho):
    """depois de editar receita.json à mão: confere o básico e reescreve receita.md, textos.srt e a lista de textos por plano."""
    p = Path(caminho)
    r = json.loads(p.read_text(encoding="utf-8"))
    erros = []
    for i, pl in enumerate(r["planos"]):
        if pl["quadros"] != pl["quadro_fim"] - pl["quadro_inicio"]:
            erros.append(f"plano {pl['n']}: quadros ({pl['quadros']}) diferente de quadro_fim - quadro_inicio")
        if i and pl["quadro_inicio"] != r["planos"][i - 1]["quadro_fim"]:
            erros.append(f"plano {pl['n']}: começa no quadro {pl['quadro_inicio']}, mas o anterior termina no {r['planos'][i - 1]['quadro_fim']}")
    nums = [t["n"] for t in r["textos"]]
    if len(nums) != len(set(nums)):
        erros.append("há textos com o mesmo número n")
    if erros:
        raise SystemExit("receita.json com problema:\n  " + "\n  ".join(erros))
    for t in r["textos"]:
        t["linhas"] = [ln for ln in str(t["texto"]).split("\n") if ln.strip()] or [""]
        t["plano"] = next((pl["n"] for pl in r["planos"] if pl["inicio"] - 1e-3 <= t["inicio"] < pl["fim"]), r["planos"][-1]["n"])
        t["duracao"] = round(t["fim"] - t["inicio"], 3)
        t.setdefault("confianca", 1.0)
        t.setdefault("usar", True)
    r["textos"].sort(key=lambda t: (t["inicio"], t["n"]))
    for pl in r["planos"]:
        pl["duracao"] = round(pl["fim"] - pl["inicio"], 3)
        tr = pl.get("transicao") or {"tipo": pl.get("transicao_entrada") or "cut", "inicio": pl["inicio"], "fim": pl["inicio"]}
        if pl.get("transicao_entrada") and pl["transicao_entrada"] != tr.get("tipo") and not pl.get("transicao"):
            tr["tipo"] = pl["transicao_entrada"]
        tr["duracao"] = round(max(0.0, float(tr.get("fim", pl["inicio"])) - float(tr.get("inicio", pl["inicio"]))), 3)
        tr["auto"] = tr["tipo"] in TRANSICOES_AUTO
        pl["transicao"] = tr
        pl["transicao_entrada"] = tr["tipo"]
        for e in pl.get("efeitos", []):
            if "t" in e:   # "t" (no vídeo todo) manda: depois de dividir ou mover um plano, o tempo dentro dele muda
                e["t_no_plano"] = round(float(e["t"]) - pl["inicio"], 3)
        pl["textos"] = [t["n"] for t in r["textos"] if t["plano"] == pl["n"]]
    r["resumo"]["transicoes"] = {k: sum(1 for pl in r["planos"] if pl["transicao_entrada"] == k)
                                 for k in {pl["transicao_entrada"] for pl in r["planos"]}}
    r["resumo"]["planos"] = len(r["planos"])
    r["resumo"]["textos"] = len(r["textos"])
    r["resumo"]["duracao_media_plano"] = round(r["ref"]["duracao"] / max(1, len(r["planos"])), 2)
    p.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    (p.parent / "receita.md").write_text(markdown(r), encoding="utf-8")
    (p.parent / "textos.srt").write_text("\n".join(f"{t['n']}\n{hhmmss(t['inicio'])} --> {hhmmss(t['fim'])}\n{t['texto']}\n"
                                                  for t in r["textos"] if t.get("usar", True)), encoding="utf-8")
    print(f"receita atualizada: {p.parent / 'receita.md'}")


def nome_transicao(p):
    tr = p.get("transicao") or {"tipo": p["transicao_entrada"]}
    nome = TRANSICAO.get(tr["tipo"], tr["tipo"])
    extra = [DIRECAO.get(tr.get("direcao"), tr.get("direcao"))] if tr.get("direcao") else []
    if tr.get("via"):
        extra.append("pelo branco" if tr["via"] == "white" else "pelo preto")
    if float(tr.get("duracao") or 0) > 0:
        extra.append(f"{float(tr['duracao']):.2f} s")
    return nome + (f" ({', '.join(extra)})" if extra else "")


def markdown(r):
    ref, rs, au = r["ref"], r["resumo"], r["audio"]
    L = [f"# Receita: {ref['arquivo']}", "",
         f"- Duração: {ref['duracao']:.2f} s, {ref['largura']}x{ref['altura']} ({ref['proporcao']}), {ref['fps']} quadros por segundo",
         f"- Planos: {rs['planos']} (média de {rs['duracao_media_plano']} s por plano)",
         f"- Textos na tela: {rs['textos']}",
         "- Transições: " + ", ".join(f"{TRANSICAO.get(k, k)} x{v}" for k, v in sorted(rs["transicoes"].items()) if k != "start"),
         ]
    mu = au["musica"]
    if au["tem_audio"]:
        som = []
        if mu["presente"] and mu["bpm"]:
            som.append(f"música a ~{mu['bpm']:.0f} BPM")
        elif mu["presente"]:
            som.append("tem música")
        if au["voz"]["presente"]:
            som.append("tem voz")
        if au["cortes_na_batida"] is not None:
            som.append(f"{au['cortes_na_batida'] * 100:.0f}% dos cortes caem na batida" + (" (edição no ritmo da música)" if au["edicao_no_ritmo"] else ""))
        L.append("- Som: " + (", ".join(som) if som else "sem música nem voz detectadas"))
    else:
        L.append("- Som: o vídeo não tem áudio")
    L += ["", "## Planos", "", "| Nº | início | fim | duração | entra com | efeitos de edição | texto na tela | o que aparece |",
          "|---|---|---|---|---|---|---|---|"]
    tx = {t["n"]: t for t in r["textos"]}
    for p in r["planos"]:
        ef = "; ".join(e["txt"] + ("" if e["tipo"] in AUTOMATICOS else " [no editor]") for e in p["efeitos"]) or "nenhum"
        mv = "; ".join(e["txt"] for e in p["movimento"])
        if mv:
            ef += f" (câmera, é do take: {mv})"
        txt = " / ".join(tx[n]["texto"].replace("\n", " ") for n in p["textos"] if n in tx and tx[n].get("usar")) or ""
        L.append(f"| {p['n']} | {p['inicio']:.2f} | {p['fim']:.2f} | {p['duracao']:.2f} s | {nome_transicao(p)} "
                 f"| {ef} | {txt} | {p['descricao']} |")
    trs = [p for p in r["planos"] if (p.get("transicao") or {}).get("tipo", p["transicao_entrada"]) not in ("start", "cut", "jump")]
    if trs:
        L += ["", "## Transições", "", "| entra no plano | tipo | direção | de | até | duração | montagem automática |", "|---|---|---|---|---|---|---|"]
        for p in trs:
            tr = p.get("transicao") or {"tipo": p["transicao_entrada"], "inicio": p["inicio"], "fim": p["inicio"], "duracao": 0}
            d = DIRECAO.get(tr.get("direcao"), tr.get("direcao") or "")
            if tr.get("via"):
                d = (d + " " if d else "") + ("pelo branco" if tr["via"] == "white" else "pelo preto")
            L.append(f"| {p['n']} | {TRANSICAO.get(tr['tipo'], tr['tipo'])} | {d} | {float(tr['inicio']):.2f} | {float(tr['fim']):.2f} "
                     f"| {float(tr.get('duracao') or 0):.2f} s | {'sim' if tr['tipo'] in TRANSICOES_AUTO else 'não: fazer no editor'} |")
    if r["textos"]:
        L += ["", "## Textos na tela", "", "Coluna \"rascunho\": sim = entra na montagem automática (palpite; texto de placa ou tela do cenário fica como não).", "",
              "| Nº | de | até | texto | tipo | posição | tamanho | cor | fonte parecida | entra / sai | rascunho |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for t in r["textos"]:
            cor = t["cor_nome"] or t["cor"]
            if t["contorno"]:
                cor += f" com contorno {t['contorno']}"
            if t.get("fundo"):
                cor += f", caixa {t['fundo']} atrás"
            if t.get("destaques"):
                cor += ", destaque: " + ", ".join(f"\"{d['palavra']}\" em {d['cor']}" for d in t["destaques"])
            elif t.get("cor_destaque"):
                cor += f", alguma palavra em {t['cor_destaque']} (conferir qual)"
            if t.get("sombra"):
                cor += ", com sombra"
            incerto = " (leitura incerta)" if t["confianca"] < 0.85 else ""
            if t.get("atras"):
                incerto += " (passa ATRÁS da pessoa)"
            fonte_ = (f"{t['fonte_nome']} (livre: {t.get('fonte_livre')})" if t.get("fonte_nome") else "-")
            L.append(f"| {t['n']} | {t['inicio']:.2f} | {t['fim']:.2f} | {t['texto'].replace(chr(10), ' / ')}{incerto} | {t['tipo']} | {t['posicao']} "
                     f"| {t['altura_linha'] * 100:.1f}% da altura | {cor} | {fonte_} | {ENTRADA.get(t['entrada'], t['entrada'])} / {SAIDA.get(t['saida'], t['saida'])} "
                     f"| {'sim' if t.get('usar') else 'não'} |")
    L += ["", "## Som", ""]
    if mu["presente"]:
        L.append(f"- Música de {mu['inicio']} a {mu['fim']} s" + (f", ~{mu['bpm']:.0f} BPM" if mu["bpm"] else "")
                 + (f", tom {mu['tom']} {'maior' if mu['modo'] == 'major' else 'menor'}" if mu["tom"] else ""))
        if mu["batidas"]:
            L.append("- Batidas (s): " + ", ".join(f"{b:.2f}" for b in mu["batidas"][:40]) + (" ..." if len(mu["batidas"]) > 40 else ""))
    if au["voz"]["presente"]:
        L.append("- Voz nos trechos (s): " + ", ".join(f"{a:.1f} a {b:.1f}" for a, b in au["voz"]["trechos"][:20]))
    if au["efeitos_sonoros"]:
        L.append("- Efeitos sonoros prováveis (s): " + ", ".join(f"{e['t']:.2f} ({e['tipo']})" for e in au["efeitos_sonoros"]))
    if au["faixas"]:
        L.append("- Faixas separadas: " + ", ".join(f"{k} = {Path(v).name}" for k, v in au["faixas"].items()) + " (na pasta rea/stems)")
    ac = r["a_conferir"]
    L += ["", "## A conferir", ""]
    for d in ac["cortes"]:
        L.append(f"- Corte em {d['t']:.2f} s: {d['quem']}. Olhar os quadros em volta antes de confiar.")
    if ac["textos_incertos"]:
        L.append(f"- Textos com leitura incerta (corrigir olhando o quadro): {', '.join(str(n) for n in ac['textos_incertos'])}")
    for p in r["planos"]:
        if p["transicao_entrada"] not in TRANSICOES_AUTO:
            L.append(f"- Plano {p['n']} entra com {TRANSICAO.get(p['transicao_entrada'], p['transicao_entrada'])}: a montagem automática faz corte seco; faça essa transição no editor.")
        elif p["transicao_entrada"] not in ("start", "cut", "jump"):
            L.append(f"- Plano {p['n']} entra com {nome_transicao(p)}: confirme olhando a tira de quadros em volta de {p['inicio']:.2f} s.")
        for e in p["efeitos"]:
            if e["tipo"] not in AUTOMATICOS:
                L.append(f"- Plano {p['n']}: {e['txt']}. A montagem automática não faz este; faça no editor.")
    for a in ac["avisos"]:
        L.append(f"- {a}")
    if len(L) and L[-1] == "":
        L.append("- nada")
    L += ["", "Arquivos desta receita: `receita.json` (máquina), `textos.srt` (textos para importar no editor), "
          "`planos.jpg` e `quadros/` (um quadro por plano), `meus-textos.json` (troque os textos aqui).", ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Gera a receita plano a plano de um vídeo de referência.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cortes")
    c.add_argument("rea")
    g = sub.add_parser("gerar")
    g.add_argument("--rea", required=True)
    g.add_argument("--efeitos", required=True)
    g.add_argument("--ref", required=True)
    g.add_argument("-o", "--saida", required=True)
    m = sub.add_parser("md")
    m.add_argument("receita")
    a = ap.parse_args()
    if a.cmd == "cortes":
        cmd_cortes(a.rea)
    elif a.cmd == "md":
        cmd_md(a.receita)
    else:
        cmd_gerar(a)


if __name__ == "__main__":
    main()
