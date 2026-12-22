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
from efeitos import fonte  # noqa: E402

TRANSICAO = {"start": "início", "cut": "corte seco", "jump": "jump cut (mesmo enquadramento)", "flash": "flash",
             "fade": "fade (passa pelo preto ou branco)", "dissolve": "fusão (dissolve)", "wipe": "cortina (wipe)",
             "slide": "empurrar (slide)", "whip": "chicote (whip pan)", "zoom": "zoom de transição", "spin": "giro",
             "blur": "desfoque de transição", "glitch": "glitch", "shake": "tremida de transição",
             "effect": "efeito de transição", "mg_transition": "troca de layout", "morph": "morph", "match": "match cut"}
TIPO_TEXTO = {"subtitle": "legenda", "huazi": "texto de destaque", "title": "título", "label": "rótulo", "counter": "contador"}
ENTRADA = {"cut": "aparece direto", "pop": "pop (cresce)", "fade": "fade", "slide": "desliza", "reveal": "palavra por palavra"}
SAIDA = {"cut_out": "some direto", "pop_out": "encolhe", "fade_out": "fade", "slide_out": "desliza para fora"}
MOVIMENTO = {"zoom_in", "zoom_out", "pan", "rotacao", "tremida", "rampa_velocidade", "mov_nao_medido", "congelado"}
AUTOMATICOS = {"pb", "pb_para_cor", "cor_para_pb", "flash", "fade_in", "fade_out", "tela_preta", "rgb_split", "vinheta",
               "barras", "desfoque"}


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


def textos_da_decomposicao(b, planos):
    pk = b.get("packaging") or {}
    cues = [c for c in pk.get("text_cues") or [] if c.get("kind") != "scene" and not c.get("part_of_picture")]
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
            "fundo": st.get("box") or st.get("bg") or st.get("box_fill"),
            "peso": st.get("weight"),
            "inclinacao": c.get("angle") or 0,
            "entrada": (c.get("anim_in") or {}).get("kind") or "cut",
            "saida": (c.get("anim_out") or {}).get("kind") or "cut_out",
            "confianca": round(float(c.get("conf") or 0), 3),
            "estilo_medido": c.get("style_zh") or "",
        })
    marca_uso(out)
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


def marca_uso(textos):
    """palpite de quais textos são edição (vão para o rascunho) e quais são do cenário ou leitura picada.
    O estilo de legenda que mais aparece (lugar na tela e cor) define a "família" da edição; texto da mesma família
    entra mesmo que o leitor o tenha chamado de rótulo. Texto encostado na borda, curto demais ou mal lido fica fora.
    Pedaço de legenda que está dentro de outra no mesmo tempo também fica fora. Quem decide é quem revisa."""
    def borda(t):
        c = t["caixa"]
        return c["x"] < 0.005 or c["y"] < 0.005 or c["x"] + c["largura"] > 0.995 or c["y"] + c["altura"] > 0.995

    bons = [t for t in textos if t["confianca"] >= 0.9 and t["duracao"] >= 0.25 and not borda(t)]
    base = [t for t in bons if t["tipo"] in ("legenda", "título")] or bons
    familia = None
    if base:
        peso = {}
        for t in base:
            k = (round(t["centro"]["y"] / 0.05), _classe_luz(t["cor"]))
            peso[k] = peso.get(k, 0) + t["duracao"]
        ky = max(peso, key=peso.get)
        membros = [t for t in base if (round(t["centro"]["y"] / 0.05), _classe_luz(t["cor"])) == ky]
        familia = {"cx": sum(t["centro"]["x"] for t in membros) / len(membros),
                   "cy": sum(t["centro"]["y"] for t in membros) / len(membros), "luz": ky[1]}
    for t in textos:
        ok = t["confianca"] >= 0.8 and t["duracao"] >= 0.25 and not borda(t)
        perto = familia is not None and abs(t["centro"]["y"] - familia["cy"]) <= 0.1 \
            and abs(t["centro"]["x"] - familia["cx"]) <= 0.2 and _classe_luz(t["cor"]) == familia["luz"]
        if perto:
            t["usar"] = ok
        elif t["tipo"] in ("legenda", "título"):
            t["usar"] = ok and t["confianca"] >= 0.9
        else:
            t["usar"] = False
    for t in textos:
        if not t["usar"]:
            continue
        a = _norm(t["texto"])
        for o in textos:
            if o is t or not o["usar"]:
                continue
            junto = min(t["fim"], o["fim"]) - max(t["inicio"], o["inicio"]) >= 0.5 * t["duracao"]
            b = _norm(o["texto"])
            if junto and len(a) < len(b) and a and a in b:
                t["usar"] = False
                break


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
                        "-vf", f"scale={largura}:-2", "-q:v", "3", str(dest)], check=False)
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
                       "batidas": s.get("beats") or [], "efeitos": [], "movimento": [], "descricao": ""})
    evs = efeitos_por_plano(ef, len(planos)) if ef else None
    avisos = []
    if ef is None:
        avisos.append("efeitos.json não encontrado: a receita saiu sem os efeitos de vídeo.")
    elif evs is None:
        avisos.append("os planos do efeitos.json não batem com os do rea-video: rode o efeitos.py com --cortes da receita.")
    else:
        for p, E in zip(planos, evs):
            for e in E:
                item = {k: v for k, v in e.items() if k in ("tipo", "q", "t", "valor", "txt")}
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
        pl["textos"] = [t["n"] for t in r["textos"] if t["plano"] == pl["n"]]
    r["resumo"]["planos"] = len(r["planos"])
    r["resumo"]["textos"] = len(r["textos"])
    r["resumo"]["duracao_media_plano"] = round(r["ref"]["duracao"] / max(1, len(r["planos"])), 2)
    p.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    (p.parent / "receita.md").write_text(markdown(r), encoding="utf-8")
    (p.parent / "textos.srt").write_text("\n".join(f"{t['n']}\n{hhmmss(t['inicio'])} --> {hhmmss(t['fim'])}\n{t['texto']}\n"
                                                  for t in r["textos"] if t.get("usar", True)), encoding="utf-8")
    print(f"receita atualizada: {p.parent / 'receita.md'}")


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
    L += ["", "## Planos", "", "| Nº | início | fim | duração | entra com | efeitos medidos | texto na tela | o que aparece |",
          "|---|---|---|---|---|---|---|---|"]
    tx = {t["n"]: t for t in r["textos"]}
    for p in r["planos"]:
        ef = "; ".join(e["txt"] for e in p["efeitos"]) or "nenhum"
        mv = "; ".join(e["txt"] for e in p["movimento"])
        if mv:
            ef += f" (câmera: {mv})"
        txt = " / ".join(tx[n]["texto"].replace("\n", " ") for n in p["textos"] if tx[n].get("usar")) or ""
        L.append(f"| {p['n']} | {p['inicio']:.2f} | {p['fim']:.2f} | {p['duracao']:.2f} s | {TRANSICAO.get(p['transicao_entrada'], p['transicao_entrada'])} "
                 f"| {ef} | {txt} | {p['descricao']} |")
    if r["textos"]:
        L += ["", "## Textos na tela", "", "Coluna \"rascunho\": sim = entra na montagem automática (palpite; texto de placa ou tela do cenário fica como não).", "",
              "| Nº | de | até | texto | tipo | posição | tamanho | cor | entra / sai | rascunho |", "|---|---|---|---|---|---|---|---|---|---|"]
        for t in r["textos"]:
            cor = t["cor_nome"] or t["cor"]
            if t["contorno"]:
                cor += f" com contorno {t['contorno']}"
            incerto = " (leitura incerta)" if t["confianca"] < 0.85 else ""
            L.append(f"| {t['n']} | {t['inicio']:.2f} | {t['fim']:.2f} | {t['texto'].replace(chr(10), ' / ')}{incerto} | {t['tipo']} | {t['posicao']} "
                     f"| {t['altura_linha'] * 100:.1f}% da altura | {cor} | {ENTRADA.get(t['entrada'], t['entrada'])} / {SAIDA.get(t['saida'], t['saida'])} "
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
        if p["transicao_entrada"] not in ("start", "cut", "jump", "flash", "fade"):
            L.append(f"- Plano {p['n']} entra com {TRANSICAO.get(p['transicao_entrada'], p['transicao_entrada'])}: a montagem automática faz corte seco; faça essa transição no editor.")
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
