# Terceiros

Os arquivos deste repositório são MIT (ver `LICENSE`). Nenhum código de terceiros vem copiado aqui: o instalador
baixa as dependências abaixo para `~/.recriar-video`, cada uma com a sua licença.

| Dependência | Para que serve | Licença |
|---|---|---|
| [rea-video](https://github.com/JuneYaooo/rea-video) (versão fixa, commit `9512756`) | decomposição do vídeo: cortes, textos, som, faixas separadas | Apache-2.0 |
| [videomd](https://pypi.org/project/videomd/) | formato do pacote de decomposição | Apache-2.0 |
| [OpenCV](https://opencv.org) (opencv-python-headless) | leitura de quadros e medidas de imagem | Apache-2.0 |
| [NumPy](https://numpy.org) | contas | BSD-3-Clause |
| [Pillow](https://python-pillow.org) | desenho dos textos e das folhas de quadros | MIT-CMU |
| [ONNX Runtime](https://onnxruntime.ai) | roda os modelos de áudio e de texto | MIT |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) | leitura dos textos na tela | Apache-2.0 |
| [PyYAML](https://pyyaml.org) | configuração do rea-video | MIT |

Programa do sistema, instalado por você: [FFmpeg](https://ffmpeg.org) (LGPL ou GPL, conforme a sua instalação).

Modelos que o rea-video baixa na primeira análise, das páginas de origem de cada um (as licenças estão lá):
separação de áudio UVR-MDX-NET e BandIt v2, detector de rosto YuNet e leitor de texto PP-OCR.
