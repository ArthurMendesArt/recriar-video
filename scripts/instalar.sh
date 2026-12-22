#!/usr/bin/env bash
# Instala tudo que a skill recriar-video precisa, num ambiente isolado em ~/.recriar-video.
# Pode rodar quantas vezes quiser: o que já está instalado fica como está.
#
#   bash instalar.sh            instala (ou confere) tudo
#   bash instalar.sh --checar   só confere; sai com 0 se está tudo pronto, 1 se falta algo
#
# Nunca usa sudo. Funciona em macOS e Linux (no Windows, use o WSL).
set -uo pipefail

REA_COMMIT="951275620a906f2aa16bd071af1c50aecc89be0d"
REA_URL="https://github.com/JuneYaooo/rea-video/archive/${REA_COMMIT}.tar.gz"
BASE="${RECRIAR_VIDEO_HOME:-$HOME/.recriar-video}"
VENV="$BASE/venv"
PY_VENV="$VENV/bin/python"

ok()   { printf '  [ok] %s\n' "$1"; }
aviso(){ printf '  [atenção] %s\n' "$1" >&2; }
erro() { printf '\n[erro] %s\n' "$1" >&2; }

so="desconhecido"
case "$(uname -s)" in
  Darwin) so="macos" ;;
  Linux)  so="linux" ;;
esac

dica_ffmpeg() {
  if [ "$so" = "macos" ]; then
    if command -v brew >/dev/null 2>&1; then
      echo "  Para instalar no Mac, rode no Terminal:  brew install ffmpeg" >&2
    else
      echo "  Para instalar no Mac: primeiro instale o Homebrew (https://brew.sh), depois rode:  brew install ffmpeg" >&2
    fi
  else
    echo "  Para instalar no Linux (Ubuntu/Debian), rode:  sudo apt install ffmpeg" >&2
  fi
}

dica_python() {
  if [ "$so" = "macos" ]; then
    echo "  Para instalar no Mac:  brew install python@3.12   (ou baixe em https://www.python.org/downloads/)" >&2
  else
    echo "  Para instalar no Linux (Ubuntu/Debian):  sudo apt install python3.12 python3.12-venv" >&2
  fi
}

# ---------- conferência rápida ----------
pronto() {
  command -v ffmpeg >/dev/null 2>&1 || return 1
  command -v ffprobe >/dev/null 2>&1 || return 1
  [ -x "$PY_VENV" ] || return 1
  [ -x "$VENV/bin/rea-video" ] || return 1
  "$PY_VENV" -c "import cv2, numpy, PIL, rea_video" >/dev/null 2>&1 || return 1
  [ -f "$BASE/.instalado" ] || return 1
  return 0
}

if [ "${1:-}" = "--checar" ]; then
  if pronto; then echo "recriar-video: tudo instalado ($BASE)"; exit 0; fi
  echo "recriar-video: falta instalar. Rode: bash \"$(cd "$(dirname "$0")" && pwd)/instalar.sh\""
  exit 1
fi

echo "Instalando o recriar-video (pasta: $BASE)"
echo

# ---------- 1. ffmpeg ----------
if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
  ok "ffmpeg encontrado"
  # transições com sobreposição usam o filtro xfade (ffmpeg 4.3 ou mais novo); cortina "cobrir/revelar" pede o 7
  filtros_ff="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"   # em variável: grep -q fecha o cano cedo e o pipefail acusaria erro
  if ! printf '%s' "$filtros_ff" | grep " xfade " >/dev/null; then
    aviso "Seu ffmpeg é antigo (sem o filtro xfade): as transições vão sair como corte seco. Atualize o ffmpeg para ter as transições."
  fi
else
  erro "Falta o ffmpeg (programa gratuito que lê e grava vídeo)."
  dica_ffmpeg
  echo "  Depois rode este instalador de novo." >&2
  exit 3
fi

# ---------- 2. Python 3.10 a 3.14 ----------
# A ordem prefere 3.12: é a versão com mais pacotes prontos para as bibliotecas de análise.
py_bom() { "$1" -c 'import sys; sys.exit(not ((3, 10) <= sys.version_info[:2] <= (3, 14)))' >/dev/null 2>&1; }
PY="${PYTHON_BIN:-}"
if [ -n "$PY" ] && ! py_bom "$PY"; then
  aviso "PYTHON_BIN=$PY não é Python 3.10 a 3.14; vou procurar outro."
  PY=""
fi
if [ -z "$PY" ]; then
  for c in python3.12 python3.11 python3.10 python3.13 python3.14 python3 python; do
    if command -v "$c" >/dev/null 2>&1 && py_bom "$c"; then PY="$(command -v "$c")"; break; fi
  done
fi
if [ -z "$PY" ]; then
  erro "Não achei o Python 3.10 a 3.14 neste computador."
  dica_python
  echo "  Depois rode este instalador de novo." >&2
  exit 4
fi
ok "Python: $("$PY" --version 2>&1) ($PY)"

# ---------- 3. ambiente isolado ----------
mkdir -p "$BASE" "$BASE/modelos" "$BASE/memoria"
primeira=0
if [ ! -x "$PY_VENV" ]; then
  primeira=1
  echo "  criando o ambiente isolado (não mexe no Python do seu computador)..."
  if ! "$PY" -m venv "$VENV" >/dev/null 2>"$BASE/erro-venv.txt"; then
    erro "Não consegui criar o ambiente isolado. Detalhe em $BASE/erro-venv.txt"
    [ "$so" = "linux" ] && echo "  No Ubuntu/Debian costuma faltar o pacote venv:  sudo apt install python3-venv" >&2
    exit 5
  fi
  rm -f "$BASE/erro-venv.txt"
fi
ok "ambiente isolado em $VENV"

# ---------- 4. pacotes ----------
if pronto; then
  ok "pacotes já instalados"
else
  echo "  instalando os pacotes (leva de 1 a 3 minutos na primeira vez)..."
  LOG="$BASE/instalacao.log"
  {
    "$PY_VENV" -m pip install --upgrade pip &&
    "$PY_VENV" -m pip install "rea-video[ocr] @ ${REA_URL}" "numpy" "opencv-python-headless>=4.8,<5" "Pillow>=10.1"
  } >"$LOG" 2>&1
  if [ $? -ne 0 ]; then
    erro "A instalação dos pacotes falhou. As últimas linhas do registro ($LOG):"
    tail -n 15 "$LOG" >&2
    echo "  Dica: sem internet ou com rede bloqueada isso falha. Se o Python for muito novo, instale o 3.12 e rode de novo." >&2
    exit 6
  fi
  # O pacote de OCR traz um segundo opencv (com janela) que briga com o opencv-python-headless. Fica só o headless.
  if "$PY_VENV" -m pip show opencv-python >/dev/null 2>&1; then
    "$PY_VENV" -m pip uninstall -y opencv-python >>"$LOG" 2>&1
    "$PY_VENV" -m pip install --force-reinstall --no-deps "opencv-python-headless>=4.8,<5" >>"$LOG" 2>&1
  fi
  if ! "$PY_VENV" -c "import cv2, numpy, PIL, rea_video" >>"$LOG" 2>&1 || [ ! -x "$VENV/bin/rea-video" ]; then
    erro "Os pacotes instalaram, mas não abrem. Registro em $LOG"
    tail -n 15 "$LOG" >&2
    exit 6
  fi
  ok "pacotes instalados"
fi

date "+%Y-%m-%d %H:%M" > "$BASE/.instalado"

echo
echo "Pronto: o recriar-video está instalado."
echo "Na primeira análise ele baixa uns 210 MB de modelos de separação de áudio (só uma vez)."
echo "Tudo roda no seu computador: nenhum vídeo é enviado para a internet."
[ "$primeira" -eq 1 ] && echo "PRIMEIRA_INSTALACAO=1"
echo
echo "Valeu por instalar a skill recriar-video!"
echo "Se ela te ajudou, me segue no Instagram: @arthurmendes"
echo "https://www.instagram.com/arthurmendes"
exit 0
