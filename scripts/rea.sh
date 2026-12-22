#!/usr/bin/env bash
# Roda o rea-video (o decompositor de vídeo) dentro do ambiente isolado da skill, com travas de privacidade.
#
#   bash rea.sh <subcomando> [argumentos do rea-video]
#   ex.: bash rea.sh tiles ref.mp4 --start 2 --end 4 --every 0.1 -o /caminho/absoluto/check.jpg
#
# Travas:
# - modelos e memória do rea-video ficam em ~/.recriar-video (nada espalhado pelo computador);
# - por padrão nenhuma chave de modelo externo chega ao rea-video e --vlm é recusado: o vídeo não sai da máquina.
#   Para usar um modelo externo de visão de propósito, veja references/vlm.md (RECRIAR_VIDEO_VLM=1);
# - decompose e survey só aceitam -o com caminho ABSOLUTO numa pasta NOVA (o rea-video apaga subpastas da saída).
set -uo pipefail
BASE="${RECRIAR_VIDEO_HOME:-$HOME/.recriar-video}"
REA="$BASE/venv/bin/rea-video"
if [ ! -x "$REA" ]; then
  echo "rea.sh: o recriar-video ainda não está instalado. Rode scripts/instalar.sh primeiro." >&2
  exit 2
fi
export REA_VIDEO_MODELS="$BASE/modelos" REA_VIDEO_HOME="$BASE/memoria"

if [ "${RECRIAR_VIDEO_VLM:-0}" != "1" ]; then
  unset GEMINI_API_KEY GOOGLE_API_KEY REA_VLM_BASE_URL REA_VLM_API_KEY REA_VLM_MODEL REA_VLM_READER \
        REA_VLM_VIDEO_READER REA_VLM_WHOLE_READER
  for a in "$@"; do
    case "$a" in
      --vlm|--env-file|--rewrite-prompts)
        echo "rea.sh: $a desligado por padrão (o vídeo não sai da máquina). Veja references/vlm.md." >&2
        exit 2 ;;
    esac
  done
fi

# subcomando = primeiro argumento que não é opção (as opções gerais --env-file e --lang vêm antes dele)
cmd=""; prev=""
for a in "$@"; do
  if [ -z "$cmd" ] && [ "${a#-}" = "$a" ] && [ "$prev" != "--env-file" ] && [ "$prev" != "--lang" ]; then cmd="$a"; fi
  prev="$a"
done
if [ "$cmd" = "decompose" ] || [ "$cmd" = "survey" ]; then
  out=""; prev=""
  for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done
  case "$out" in
    /*) ;;
    *) echo "rea.sh: use -o com caminho ABSOLUTO de uma pasta nova" >&2; exit 2 ;;
  esac
  if [ -e "$out" ] && [ ! -f "$out/.recriar-video" ]; then
    echo "rea.sh: $out já existe e não foi criada pela skill; escolha uma pasta nova" >&2
    exit 2
  fi
  mkdir -p "$out" && touch "$out/.recriar-video"
fi
if [ "$cmd" = "decompose" ]; then
  # O rea-video lê os textos da tela 2 vezes por segundo; legenda de reel troca mais rápido que isso e some da
  # leitura. Aqui a leitura sobe para 5 por segundo (RECRIAR_VIDEO_OCR_FPS muda), sem alterar o pacote instalado.
  exec "$BASE/venv/bin/python" -c 'import os, sys
import rea_video.packaging as p
p.OCR_FPS = float(os.environ.get("RECRIAR_VIDEO_OCR_FPS", "5"))
from rea_video.cli import main
sys.argv[0] = "rea-video"
sys.exit(main())' "$@"
fi
exec "$REA" "$@"
