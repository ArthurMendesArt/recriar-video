# Solução de problemas

## Instalação

| Sintoma | O que fazer |
|---|---|
| `[erro] Falta o ffmpeg` (sai com 3) | Mac com Homebrew: `brew install ffmpeg` (pode rodar com o ok da pessoa). Mac sem Homebrew: instalar o Homebrew em https://brew.sh (a pessoa cola o comando de lá no Terminal) e depois `brew install ffmpeg`. Linux: a pessoa digita `sudo apt install ffmpeg`. Depois, rodar o instalador de novo. |
| `[erro] Não achei o Python 3.10 a 3.14` (sai com 4) | Mac: `brew install python@3.12` ou o instalador de https://www.python.org/downloads/. Linux: `sudo apt install python3.12 python3.12-venv`. O Python que vem no macOS (3.9) é velho demais. |
| `Não consegui criar o ambiente isolado` (sai com 5) | Linux: falta o pacote venv (`sudo apt install python3-venv` ou `python3.12-venv`). |
| `A instalação dos pacotes falhou` (sai com 6) | Ver as últimas linhas impressas e `~/.recriar-video/instalacao.log`. Sem internet ou rede de empresa bloqueando o PyPI e o GitHub: tentar em outra rede. Python novo demais sem pacote pronto: instalar o 3.12 e rodar `PYTHON_BIN=python3.12 bash instalar.sh`. |
| Quer reinstalar do zero | Apagar a pasta `~/.recriar-video` (com o ok da pessoa) e rodar o instalador de novo. |
| Windows | Funciona dentro do WSL (Ubuntu). No Windows puro, não. |

## Análise

| Sintoma | O que fazer |
|---|---|
| `a decomposição falhou` | Ler as últimas linhas de `<PASTA>/rea.log`. Vídeo corrompido ou em formato estranho: converter antes com `ffmpeg -i entrada.ext -c:v libx264 -crf 16 -c:a aac saida.mp4`. |
| Primeira análise demora | Ela baixa uns 210 MB de modelos de áudio (só na primeira vez) e um leitor de texto latino de ~8 MB. |
| `não consegui baixar o leitor de texto` | Sem internet na hora: a análise usa o leitor que já vem instalado (bom para chinês e inglês, mais fraco em português). Rodar de novo com internet para ter o melhor. |
| Texto lido errado, colado ou sem acento | Normal: corrigir no `receita.json` olhando os quadros (SKILL.md, passo 3). O leitor latino não tem acento. |
| Legenda curta não aparece na receita | O leitor de texto olha 5 quadros por segundo. Gerar uma tira com `rea.sh tiles` no trecho e adicionar o texto à mão. Para ler mais vezes por segundo: `RECRIAR_VIDEO_OCR_FPS=8 bash analisar.sh ...` (mais lento). |
| Corte faltando ou sobrando | Ver a seção "A conferir" e a tira de quadros; corrigir os planos no `receita.json` e rodar `receita.py md`. |
| Vídeo com mais de 1 minuto | Funciona, só demora mais. Acima de 2 minutos, considere cortar só o trecho que interessa. |

## Montagem

| Sintoma | O que fazer |
|---|---|
| `o último quadro fica parado` | O clipe é mais curto que o plano. Trocar por um clipe maior (`mapa.json`) ou aceitar o quadro parado. |
| Texto grande ou pequeno demais | Ajustar `altura_linha` (e `caixa.largura`) do texto no `receita.json`. Para o tamanho seguir só a altura, deixe `caixa.largura` em 0. |
| Fonte diferente da referência | `--fonte /caminho/da/fonte.ttf` (Mac: `/System/Library/Fonts/Supplemental/`; Linux: `/usr/share/fonts/`). Com serifa: Times New Roman, Georgia. Sem serifa: Arial, Helvetica, DejaVu Sans. Para negrito, escolha o arquivo "Bold". |
| Cor do clipe lavada (vídeo HDR de iPhone) | Converter o clipe para SDR antes, ou gravar com HDR desligado. |
| Corte da receita não aparece na comparação | Dois planos vizinhos com clipes muito parecidos. Trocar um deles no `mapa.json`. |
| `SOBRA corte` na comparação | O clipe tem um corte dentro. Escolher outro trecho (`"inicio"` no `mapa.json`) ou outro clipe. |
| Transições saíram como corte seco | ffmpeg antigo, sem o filtro `xfade` (o instalador avisa). Atualizar o ffmpeg (`brew upgrade ffmpeg`; no Linux, versão 4.3 ou mais nova). |
| Comparação diz FALTOU numa transição, mas na folha ela aparece | O detector lê pela mudança de imagem: com dois clipes vizinhos muito parecidos (mesma sala, mesma pessoa) ou transição bem curta, ele vê corte seco. Vale o que a folha `efeitos-lado-a-lado` mostra; para a medida bater, troque um dos clipes (`mapa.json`). |
| Quadro congelado não aparece na comparação | O plano caiu numa foto (foto não tem movimento para congelar) ou dentro de uma transição (o borrão esconde). Olhar a folha. |
| Efeito saiu onde não devia (cena ficou P&B, tingida, com barras) | A análise confundiu o conteúdo da referência com efeito. Apagar o item do `efeitos` do plano e montar de novo. |
| Sem som no rascunho | Passe `--musica <arquivo>` ou `--musica ref` (a música da referência, só como guia). |

## Arquivos temporários

A montagem usa uma pasta temporária do sistema e apaga no fim. Para guardar (depuração): `RECRIAR_VIDEO_DEBUG=1`.
