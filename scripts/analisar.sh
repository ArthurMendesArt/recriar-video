#!/usr/bin/env bash
# Analisa um vídeo de referência de ponta a ponta e escreve a receita.
#
#   bash analisar.sh <video> [pasta_saida] [--ocr-lang en|zh|ja|ko]
#   (en = letras latinas, serve para português sem acento; zh = chinês e inglês, já vem instalado)
#
# Passos: 1) rea-video decompõe (cortes, textos, música, efeitos sonoros, faixas separadas)
#         2) efeitos.py mede os efeitos de vídeo plano a plano, nos mesmos cortes
#         3) receita.py junta tudo em receita.json + receita.md + folha de planos
#         4) fontes.py acha a fonte instalada mais parecida com cada texto; recorte.py marca texto atrás da pessoa
# Sem pasta_saida, cria ./recriar-video/<nome-do-video> na pasta atual (com -2, -3... se já existir).
set -uo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
BASE="${RECRIAR_VIDEO_HOME:-$HOME/.recriar-video}"
PY="$BASE/venv/bin/python"

video=""; saida=""; ocr="en"
while [ $# -gt 0 ]; do
  case "$1" in
    --ocr-lang) ocr="${2:-en}"; shift 2 ;;
    -h|--help) sed -n 2,10p "$0"; exit 0 ;;
    *) if [ -z "$video" ]; then video="$1"; elif [ -z "$saida" ]; then saida="$1"; fi; shift ;;
  esac
done

if [ -z "$video" ] || [ ! -f "$video" ]; then
  echo "analisar.sh: passe o caminho de um arquivo de vídeo que existe. Recebi: '${video}'" >&2
  exit 2
fi
if ! bash "$AQUI/instalar.sh" --checar >/dev/null 2>&1; then
  echo "analisar.sh: falta instalar. Rode antes: bash \"$AQUI/instalar.sh\"" >&2
  exit 2
fi
if ! ffprobe -v error -select_streams v:0 -show_entries stream=codec_type -of csv=p=0 "$video" 2>/dev/null | grep -q video; then
  echo "analisar.sh: '$video' não parece um vídeo que o ffmpeg consegue ler." >&2
  exit 2
fi

video="$(cd "$(dirname "$video")" && pwd)/$(basename "$video")"
nome="$(basename "$video")"; nome="${nome%.*}"
nome="$(printf '%s' "$nome" | tr -c 'A-Za-z0-9._-' '-' | sed 's/--*/-/g; s/^-//; s/-$//')"
[ -z "$nome" ] && nome="video"
if [ -z "$saida" ]; then
  saida="$PWD/recriar-video/$nome"
fi
case "$saida" in /*) ;; *) saida="$PWD/$saida" ;; esac
if [ -e "$saida" ]; then
  i=2; while [ -e "$saida-$i" ]; do i=$((i + 1)); done
  saida="$saida-$i"
fi
mkdir -p "$saida"
inicio=$(date +%s)

if [ "$ocr" != "zh" ]; then
  # o leitor de texto latino é baixado na primeira vez (~8 MB); sem internet, cai para o que já vem instalado
  if ! REA_VIDEO_MODELS="$BASE/modelos" "$PY" -c "import sys; from rea_video.overlay import rec_model; rec_model(sys.argv[1])" "$ocr" >/dev/null 2>&1; then
    echo "  (não consegui baixar o leitor de texto '$ocr'; usando o que já vem instalado)"
    ocr="zh"
  fi
fi
echo "[1/4] Decompondo o vídeo (cortes, textos, som). Na primeira vez baixa os modelos de áudio..."
if ! bash "$AQUI/rea.sh" decompose "$video" -o "$saida/rea" --lang en --no-asr --ocr-lang "$ocr" >"$saida/rea.log" 2>&1; then
  echo "analisar.sh: a decomposição falhou. Últimas linhas de $saida/rea.log:" >&2
  tail -n 20 "$saida/rea.log" >&2
  exit 3
fi
cortes="$("$PY" "$AQUI/receita.py" cortes "$saida/rea")" || exit 3

echo "[2/4] Medindo os efeitos de vídeo quadro a quadro..."
if ! "$PY" "$AQUI/efeitos.py" mede "$video" "$saida/efeitos" --cortes "$cortes" >"$saida/efeitos.log" 2>&1; then
  echo "analisar.sh: a medição de efeitos falhou. Últimas linhas de $saida/efeitos.log:" >&2
  tail -n 20 "$saida/efeitos.log" >&2
  exit 4
fi

echo "[3/4] Escrevendo a receita..."
if ! "$PY" "$AQUI/receita.py" gerar --rea "$saida/rea" --efeitos "$saida/efeitos" --ref "$video" -o "$saida"; then
  echo "analisar.sh: não consegui escrever a receita." >&2
  exit 5
fi
echo "[4/4] Conferindo a letra dos textos (fonte parecida) e se algum passa atrás da pessoa..."
"$PY" "$AQUI/fontes.py" "$video" "$saida/receita.json" >"$saida/fontes.log" 2>&1 || echo "  (não consegui comparar as fontes; detalhe em $saida/fontes.log)"
if [ -f "$BASE/modelos/selfie_segmentation.tflite" ]; then
  "$PY" "$AQUI/recorte.py" texto "$video" "$saida/receita.json" >"$saida/recorte.log" 2>&1 || echo "  (não consegui conferir o texto atrás da pessoa; detalhe em $saida/recorte.log)"
fi
"$PY" "$AQUI/receita.py" md "$saida/receita.json" >/dev/null 2>&1 || true
echo "Análise feita em $(( $(date +%s) - inicio )) s."
echo "PASTA=$saida"
