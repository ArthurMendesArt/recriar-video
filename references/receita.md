# Como ler e corrigir a receita

A análise grava, na pasta do vídeo (`./recriar-video/<nome>/`):

| Arquivo | Para que serve |
|---|---|
| `receita.md` | a receita para gente ler: planos, textos, som e o que conferir |
| `receita.json` | a mesma receita para a montagem automática (é este que você corrige) |
| `planos.jpg` | um quadro do meio de cada plano, numerado |
| `quadros/plano-NN.jpg` | o mesmo quadro de cada plano, maior |
| `textos.srt` | os textos com tempo, para importar como legenda em qualquer editor |
| `meus-textos.json` | modelo para a pessoa trocar os textos sem mexer na receita |
| `rea/` | decomposição completa do rea-video (`VIDEO.md` é a porta de entrada; `report.html` é o relatório para gente) |
| `rea/stems/` | o som separado: `original.wav`, `vocals.wav` (voz), `music.wav` (música), `effects.wav` (efeitos sonoros) |
| `efeitos/` | medição quadro a quadro: `efeitos.txt`, `curvas.png` e folhas `quadros-NN.jpg` com todos os quadros |

Depois de corrigir o `receita.json` à mão, rode `receita.py md <receita.json>`: ele confere os números e reescreve
o `receita.md` e o `textos.srt`.

## receita.json

```json
{
  "ref":    {"arquivo", "caminho", "largura", "altura", "fps", "fps_racional", "duracao", "proporcao", "quadros"},
  "resumo": {"planos", "duracao_media_plano", "textos", "transicoes"},
  "planos": [ ... ],
  "textos": [ ... ],
  "audio":  { ... },
  "a_conferir": {"cortes", "avisos", "textos_incertos"}
}
```

### Plano

| Campo | O que é |
|---|---|
| `n` | número do plano (1, 2, 3...) |
| `inicio`, `fim`, `duracao` | em segundos |
| `quadro_inicio`, `quadro_fim`, `quadros` | o mesmo em quadros; a montagem usa `quadros` (tem que ser `quadro_fim - quadro_inicio`, e cada plano começa onde o anterior termina) |
| `transicao_entrada` | como o plano entra: `start` (primeiro), `cut` (corte seco), `jump` (mesmo enquadramento), `flash`, `fade`, `dissolve`, `wipe`, `slide`, `whip`, `zoom`, `spin`, `blur`, `glitch`, `shake`, `match`... |
| `efeitos` | efeitos de edição medidos no plano (lista abaixo), cada um com `tipo`, `txt` e, quando tem instante, `t` (no vídeo) e `t_no_plano` |
| `movimento` | movimento da câmera da referência (zoom, deslocamento, rotação, tremida): é do take, não de edição; só vira zoom digital na montagem com `--movimento` |
| `batidas` | batidas da música que caem dentro do plano |
| `textos` | números dos textos que começam neste plano |
| `descricao` | o que aparece no plano, em poucas palavras (quem revisa preenche) |
| `quadro` | caminho do quadro do meio |

Efeitos medidos e o que a montagem automática faz com cada um:

| tipo | o que é | montagem automática |
|---|---|---|
| `pb` | plano inteiro em preto e branco | sim |
| `pb_para_cor`, `cor_para_pb` | troca de P&B para cor (ou o contrário) no mesmo take | sim |
| `flash` | clarão rápido | sim |
| `fade_in`, `fade_out` | entra do preto, sai para o preto | sim |
| `tela_preta` | plano todo preto | sim (não gasta clipe) |
| `desfoque` | quadros borrados (transição de desfoque ou motion blur) | sim, nos mesmos quadros |
| `rgb_split` | aberração de cor (canais separados) | sim |
| `vinheta` | cantos escuros | sim |
| `barras` | faixas pretas em cima e embaixo | sim |
| `rampa_saturacao` | a cor cresce ou some dentro do plano | não: fazer no editor |
| transições `dissolve`, `wipe`, `slide`, `whip`, `zoom`, `spin`, `glitch` | | não: fazer no editor (a montagem faz corte seco) |

### Texto

| Campo | O que é |
|---|---|
| `n` | número do texto |
| `inicio`, `fim` | em segundos |
| `texto`, `linhas` | o texto lido (linhas separadas por `\n` em `texto`) |
| `tipo` | `legenda`, `título`, `texto de destaque`, `rótulo` (placa, tela, embalagem do cenário), `contador` |
| `usar` | `true` entra no rascunho; `false` fica fora (palpite da análise; quem revisa decide) |
| `caixa` | `x`, `y`, `largura`, `altura` da caixa do texto, de 0 a 1 (0,0 é o canto de cima à esquerda) |
| `centro` | centro da caixa, de 0 a 1; a montagem centraliza o texto aqui |
| `altura_linha` | altura de uma linha em fração da altura do vídeo |
| `cor`, `contorno` | cores medidas (hexadecimal); contorno muito parecido com a cor do texto é ignorado |
| `peso` | grossura do traço medida; abaixo de 0,07 a montagem usa fonte normal, acima usa negrito |
| `entrada`, `saida` | animação: `cut`, `pop`, `fade`, `slide`, `reveal` (palavra por palavra) / `cut_out`, `pop_out`, `fade_out`, `slide_out` |
| `confianca` | quanto o leitor de texto confia na leitura (abaixo de 0,85 aparece como "leitura incerta") |

Para trocar só o que está escrito, sem mexer na receita, use o `meus-textos.json`:

```json
[{"n": 1, "texto": "Meu texto aqui"}, {"n": 2, "texto": ""}]
```

`"texto": ""` tira aquele texto do rascunho. Também aceita `"inicio"`, `"fim"` e `"cor"` para mudar só nele.
Um texto com `usar: false` na receita entra se aparecer no `meus-textos.json`.

### Áudio

`musica` (`presente`, `bpm`, `batidas`, `inicio`, `fim`, `tom`), `voz` (`presente`, `trechos`), `cortes_na_batida`
(fração dos cortes que caem numa batida), `edicao_no_ritmo`, `efeitos_sonoros` (instante e tipo prováveis) e
`faixas` (caminhos das faixas separadas). Os efeitos sonoros são candidatos: sem um modelo que escute, os mais leves escapam.

## mapa.json (opcional, para a montagem)

Escolhe o clipe e o ponto de partida de cada plano. Planos fora do mapa seguem a ordem dos clipes.

```json
{"1": {"clipe": "abertura.mp4", "inicio": 2.5}, "4": {"clipe": "/caminho/completo/praia.mov"}}
```
