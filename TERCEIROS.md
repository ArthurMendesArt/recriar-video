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
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) (só o arquivo `selfie_segmentation.tflite`, 250 KB, tirado do pacote `mediapipe==0.10.21` do PyPI e conferido pelo SHA-256) | recorte da pessoa para o texto passar atrás dela (roda no OpenCV) | Apache-2.0 |

Fontes para comparar a letra: as que já estão instaladas no seu computador e um conjunto pequeno de fontes livres que
o instalador baixa do repositório [google/fonts](https://github.com/google/fonts) (commit fixo `ba5b6e5`, cada arquivo
conferido pelo SHA-256) para `~/.recriar-video/fontes`. Nada é instalado no sistema. Todas são SIL Open Font License 1.1:

| Fonte | Estilo | Direitos |
|---|---|---|
| Great Vibes | manuscrita fina | Copyright 2015 The Great Vibes Pro Project Authors |
| Pinyon Script | manuscrita fina | Copyright 2024 The Pinyon Project Authors |
| Varela Round | redonda geométrica | Copyright 2023 The Varela Round Project Authors, nomes reservados "Varela" e "Varela Round" |
| Quicksand (variável) | redonda geométrica | Copyright 2011 The Quicksand Project Authors, nome reservado "Quicksand" |
| Nunito (variável) | redonda | Copyright 2014 The Nunito Project Authors |
| Fredoka (variável) | redonda | Copyright 2016 The Fredoka Project Authors |
| Cormorant Garamond Italic (variável) | serifa itálica leve | Copyright 2015 the Cormorant Project Authors |
| Playfair Display Italic (variável) | serifa itálica | Copyright 2017 The Playfair Display Project Authors, nome reservado "Playfair Display" |
| Poppins Italic, Medium Italic, SemiBold Italic | itálico de legenda | Copyright 2020 The Poppins Project Authors |

Programa do sistema, instalado por você: [FFmpeg](https://ffmpeg.org) (LGPL ou GPL, conforme a sua instalação).

Modelos que o rea-video baixa na primeira análise, das páginas de origem de cada um (as licenças estão lá):
separação de áudio UVR-MDX-NET e BandIt v2, detector de rosto YuNet e leitor de texto PP-OCR.
