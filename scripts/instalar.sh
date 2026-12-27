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

# ---------- 5. recorte da pessoa (texto atrás da pessoa) ----------
# Modelo de segmentação de pessoa do MediaPipe (Apache-2.0, 250 KB), tirado do pacote oficial no PyPI (versão fixa; o
# pacote de Linux serve em qualquer sistema porque só o arquivo do modelo é aproveitado) e conferido pelo SHA-256. Roda no OpenCV que já está instalado. Sem ele, só o texto atrás da pessoa fica na frente.
MP_MODELO="$BASE/modelos/selfie_segmentation.tflite"
if "$PY_VENV" - "$MP_MODELO" >>"$BASE/instalacao.log" 2>&1 <<'PYMP'
import hashlib, subprocess, sys, tempfile, zipfile
from pathlib import Path
VERSAO, SHA = "0.10.21", "9ee168ec7c8f2a16c56fe8e1cfbc514974cbbb7e434051b455635f1bd1462f5c"
destino = Path(sys.argv[1])
if destino.exists() and hashlib.sha256(destino.read_bytes()).hexdigest() == SHA:
    sys.exit(0)
print("baixando o modelo de recorte da pessoa (pacote mediapipe do PyPI, ~35 MB de download; fica só 250 KB)")
with tempfile.TemporaryDirectory() as tmp:   # a pasta temporária some sozinha no fim
    subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "--python-version", "3.12",
                    "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux_2_17_x86_64", "--platform", "manylinux2014_x86_64",
                    f"mediapipe=={VERSAO}", "-d", tmp], check=True)
    whl = next(Path(tmp).glob("mediapipe-*.whl"))
    with zipfile.ZipFile(whl) as z:
        dados = z.read("mediapipe/modules/selfie_segmentation/selfie_segmentation.tflite")
if hashlib.sha256(dados).hexdigest() != SHA:
    sys.exit("o modelo baixado não confere com o SHA-256 esperado")
destino.write_bytes(dados)
PYMP
then
  ok "modelo de recorte da pessoa (texto atrás da pessoa)"
else
  aviso "Não consegui o modelo de recorte da pessoa (sem internet?). Texto atrás da pessoa vai sair na frente; o resto funciona."
fi

# ---------- 6. fontes livres (licença OFL) ----------
# Um conjunto pequeno de fontes do repositório google/fonts, num commit fixo e conferidas pelo SHA-256, para os estilos
# que costumam faltar no computador (manuscrita fina, redonda geométrica, serifa itálica leve, itálico de legenda).
# Ficam só na pasta da skill ($BASE/fontes): nada é instalado no sistema. O fontes.py compara contra elas também.
if "$PY_VENV" - "$BASE/fontes" >>"$BASE/instalacao.log" 2>&1 <<'PYFONTES'
import hashlib, sys, urllib.parse, urllib.request
from pathlib import Path
COMMIT = "ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9"
FONTES = {
    "greatvibes/GreatVibes-Regular.ttf": "8d509802186f1b51572531ecf313e8098f9a5bfdfaca93f0c9b34467f9982d15",
    "pinyonscript/PinyonScript-Regular.ttf": "4aab130a6ed27f8b8117738c84a5602edf9300cdcc0651a9a65bf96f451ac29a",
    "varelaround/VarelaRound-Regular.ttf": "e1e47eb66dbc2ddc106661338e712d9176c9e83c669a82fde155324823d03aa2",
    "quicksand/Quicksand[wght].ttf": "39c9b64223561f56aaff6062a6f04063c4fc86809ad6768722c06614d977e1cc",
    "nunito/Nunito[wght].ttf": "bb55a5ca5c2042335b3991af27c4d0705d0ef41cac6164ac737fd8f2a1e85207",
    "fredoka/Fredoka[wdth,wght].ttf": "2ba02e68b152868aef9ba28e24b3648c7d457fe6f25c761f2c2c53fb61a73fc8",
    "cormorantgaramond/CormorantGaramond-Italic[wght].ttf": "0f48ea6abb2084537854f7174c470991a463b13036309e3b50a81511611c530d",
    "playfairdisplay/PlayfairDisplay-Italic[wght].ttf": "a5e26dc5e2e77fb2803a0bf02fd4f81ee136ec8dea863ccdb0c59a263b21378b",
    "poppins/Poppins-Italic.ttf": "4fa76ae75b40f926420514044722cb97f32186cafd3b38263cc34dad7174d46d",
    "poppins/Poppins-MediumItalic.ttf": "765addf6c7c11ec3c54325cacd68cabd05df8e4b6455302d812a9b9bafd1c614",
    "poppins/Poppins-SemiBoldItalic.ttf": "16bb118aa232c9a13fa238027d24d7854dd1a1d9cbaf99b17fec4388d56b432c",
}
pasta = Path(sys.argv[1]); pasta.mkdir(parents=True, exist_ok=True)
falhou = 0
for caminho, sha in FONTES.items():
    destino = pasta / caminho.split("/")[-1]
    if destino.exists() and hashlib.sha256(destino.read_bytes()).hexdigest() == sha:
        continue
    url = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/ofl/{urllib.parse.quote(caminho)}"
    try:
        dados = urllib.request.urlopen(url, timeout=60).read()
    except OSError as e:
        print(f"não baixou {caminho}: {e}"); falhou += 1; continue
    if hashlib.sha256(dados).hexdigest() != sha:
        print(f"{caminho} não confere com o SHA-256 esperado: descartado"); falhou += 1; continue
    destino.write_bytes(dados)
sys.exit(1 if falhou else 0)
PYFONTES
then
  ok "fontes livres para comparar a letra (pasta da skill, nada no sistema)"
else
  aviso "Não consegui todas as fontes livres (sem internet?). A comparação usa só as fontes do computador; o resto funciona."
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
echo
echo "Quer aprender a editar com o Claude do começo ao fim? Tenho um curso:"
echo "https://arthurmendes.co/curso"
exit 0
