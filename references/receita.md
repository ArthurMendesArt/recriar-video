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
| `fontes.log`, `recorte.log` | a fonte instalada mais parecida com cada texto e os textos que passam atrás da pessoa |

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
| `transicao` | como o plano entra (abaixo) |
| `transicao_entrada` | o mesmo `tipo` da `transicao`, em texto (fica igual sozinho quando você roda `receita.py md`) |
| `efeitos` | efeitos de edição do plano (tabela abaixo), cada um com `tipo`, `txt` e os parâmetros dele; com instante, `t` (no vídeo todo) e `t_no_plano` |
| `nao_e_edicao` | lista do que a comparação mede na referência mas é do take, não de edição (luz da cena, céu cinza): `[{"tipo": "tingido", "t": 6.83, "motivo": "..."}]`; só depois de olhar os quadros |
| `velocidade` | opcional, você escreve: trechos com velocidade, ex. `[{"ate": 0.4, "fator": 1}, {"ate": 1.2, "fator": 0.4}]` (`ate` em segundos dentro do plano; `fator` 1 normal, 0.5 câmera lenta, 2 rápido, 0 congelado, -1 de trás para a frente) |
| `movimento` | movimento da câmera da referência (zoom, deslocamento, rotação, tremida): é do take, não de edição; só vira zoom digital com `--movimento` |
| `batidas` | batidas da música que caem dentro do plano |
| `textos` | números dos textos que começam neste plano |
| `descricao` | o que aparece no plano, em poucas palavras (quem revisa preenche) |

### Transição (`transicao`)

| Campo | O que é |
|---|---|
| `tipo` | `start` (primeiro plano), `cut` (corte seco), `jump` (corte no mesmo enquadramento), `flash`, `fade`, `dissolve` (fusão), `wipe` (cortina), `slide` (deslizar/empurrar), `whip` (chicote), `zoom`, `spin` (giro), `blur` (desfoque), `glitch`, `shake` (tremida); `effect`, `morph`, `match`, `mg_transition` não saem automáticos |
| `inicio`, `fim` | trecho (em segundos, no vídeo todo) em que a imagem passa de um plano para o outro; o corte fica dentro dele |
| `direcao` | `left`, `right`, `up`, `down` (cortina, deslizar, chicote); `center_out` ou `edges_in` (cortina em círculo). No chicote, `right` = a imagem corre para a direita |
| `lado_medido` | chicote: `true` quando o lado veio da medida nos quadros (o perfil da imagem deslizando antes do corte), não do palpite do detector |
| `via` | `black` ou `white` (fade pelo preto ou pelo branco) |
| `largura_q` | flash: quantos quadros o clarão dura (medido na análise); chicote: quantos quadros o borrão dura (a análise põe o trecho do detector; confira na tira e corrija, costuma ser 2 a 4) |
| `modo` | deslizar: `push` (empurra os dois), `cover` (o novo cobre), `reveal` (o velho sai e revela) |

O que a montagem faz com cada transição (a duração vem de `inicio` e `fim`; se a receita não diz, usa um padrão e avisa):

| tipo | montagem automática |
|---|---|
| `dissolve` | fusão dos dois planos |
| `fade` | passa pelo preto ou pelo branco (`via`) |
| `flash` | trecho de 3+ quadros: passa pelo branco; mais curto: clarão no começo do plano |
| `wipe` | cortina reta na `direcao`, ou círculo abrindo/fechando |
| `slide` | empurrar, cobrir ou revelar na `direcao` (cobrir/revelar pedem ffmpeg 7; no antigo vira empurrar) |
| `whip` | nos `largura_q` quadros em volta do corte a imagem corre para o lado da `direcao` com borrão de movimento forte (sem cópia dobrada); a comparação mede o borrão no eixo certo, a duração em até 2 quadros e o lado (esquerda ou direita) quando dá para medir nos dois vídeos |
| `zoom` | o plano que sai amplia e borra, o que entra chega ampliado e assenta |
| `spin` | gira um quarto de volta saindo e entrando, com borrão |
| `blur` | desfoca saindo e foca entrando |
| `glitch` | fusão rápida com canais de cor separados, ruído e tremida lateral |
| `shake` | tremida forte em volta do corte |
| `effect`, `morph`, `match`, `mg_transition` | não: sai corte seco, fazer no editor |

### Efeitos de edição (`efeitos`)

| tipo | o que é | parâmetros | montagem automática |
|---|---|---|---|
| `pb` | preto e branco: o plano inteiro, ou só um trecho | `t`, `dur` (sem eles: o plano todo) | sim |
| `pb_para_cor`, `cor_para_pb` | a cor aparece (ou some) no meio do take | `t`, `valor` (quadros da troca), `dur` | sim |
| `rampa_saturacao` | a cor cresce ou some aos poucos (cor animada) | `t`, `dur`, `de`, `para` (0 = sem cor, 1 = cor cheia do clipe); `pontos` = a curva quadro a quadro medida na referência (a montagem refaz a mesma forma) | sim |
| `flash` | clarão rápido (ou a imagem parada que clareia de uma vez) | `t`, `largura_q` (quadros de clarão; padrão 1), `forma`: sem ela branco liso; `radial` = zoom radial (riscos saindo do centro, imagem clara sem cor); `oval` = miolo estourado e borda cinza, com `luz_miolo` e `luz_canto` medidas (0 a 255) | sim (a comparação confere a forma) |
| `fade_in`, `fade_out` | entra do preto (ou branco), sai para o preto (ou branco) | `valor` (quadros), `cor`: `branco` | sim |
| `tela_preta` | plano todo de uma cor (preto por padrão), com ou sem texto por cima | `cor` (ex. `#0000ff` para a tela azul de fita) | sim (não gasta clipe). A análise separa sozinha a piscada preta de 1 quadro e a tela de cor que estavam grudadas no plano vizinho |
| `negativo` | quadros com as cores invertidas (piscando ou no corte) | `t`, `dur`, `luz` (luz média do quadro invertido na referência: a montagem acerta a força pelo clipe, para o negativo de um clipe claro não sair fraco), `sem_cor` (negativo cinza) ou `saturacao` (0 a 1: quanto de cor o negativo guarda comparado com os quadros vizinhos) | sim; o texto claro some quase todo nos quadros em negativo, como na referência (`"ignora_negativo": true` no texto desliga) |
| `tingido` | imagem toda de uma cor (filtro vermelho, amarelo, visão noturna verde, que a análise acha mesmo quando cobre o plano todo) ou de duas cores (sombra de uma cor, luz de outra) | `t`, `dur`, `cor`, `forca` (1 forte, 0,5 leve); `sombra` e `luz` (hexadecimal) = filtro de duas cores (mapa de gradiente), medidas na análise | sim (a comparação confere a cor e, com `sombra` e `luz`, as duas cores) |
| `desfoque` | quadros borrados | `t`, `valor` (quadros) | sim |
| `rgb_split` | canais de cor separados o plano todo | | sim |
| `glitch` | rajada curta de canais separados e ruído | `t`, `dur`; `modo: "fita"` = fita VHS rasgando (faixas da imagem pulando de lado, linhas de ruído, cor sangrando), que a análise acha sozinha, com `amplitude` (quanto as faixas pulam, fração da largura, medida nas linhas de quebra) e `sem_cor` (fita em preto e branco) | sim |
| `borrao_velocidade` | rastro: a imagem vira um borrão forte de velocidade por alguns quadros (você escreve; a análise não separa do borrão da câmera) | `t`, `dur`, `valor` (ângulo: 0 horizontal, 90 vertical) | sim |
| `silhueta` | a pessoa vira uma cor chapada (você escreve; a análise não reconhece) | `cor` (padrão branco) | sim, com o recorte da pessoa |
| `fundo_liso` | o fundo vira uma cor lisa e a pessoa fica (você escreve) | `cor` (padrão preto) | sim, com o recorte da pessoa |
| `cartao` | cartão: fundo liso (branco) com o vídeo numa caixa pequena e texto ao lado | `cor` (do fundo), `caixa` {x, y, largura, altura} da imagem, de 0 a 1; `caixas` = pontos `{t, x, y}` quando o cartão anda; `folga` = espaço entre a foto e a coluna de palavras (fração da largura, padrão 0,006) | sim: o clipe entra na caixa; os textos do cartão vêm marcados `no_cartao`, em coluna à esquerda, com o mesmo tamanho, e andam junto com a caixa, à direita dela |
| `vinheta` | cantos escuros | `valor`; a análise só marca quando os cantos escuros aparecem em quase todo o vídeo (`video_todo`): cena escura num plano só fica de fora | sim |
| `barras` | faixas pretas em cima e embaixo | `valor` (fração da altura) | sim |
| `barras_animadas` | faixas pretas que entram ou saem | `t`, `dur`, `de`, `para` | sim |
| `zoom_edicao` | zoom feito na edição (escala muda sem a perspectiva mudar) | `t`, `dur`, `de`, `para` (escala), `curva` (`linear`, `suave`, `desacelera`, `acelera`), `centro` {x, y} | sim |
| `punch_in` | o mesmo take ampliado de repente no corte | `valor` (escala), `centro` | sim: continua o clipe do plano anterior, ampliado |
| `escala` | o plano todo ampliado (zoom fixo) | `valor`, `centro` | sim |
| `tremida_edicao` | tremida adicionada (vai e vem forte de poucos quadros) | `t`, `dur`, `valor` (fração da largura) | sim |
| `congelado` | quadro congelado no meio do plano | `t`, `dur` | sim |
| `grao` | grão de filme | `valor`; a análise mede no vídeo todo (`video_todo`) | sim |
| `espelhado` | imagem espelhada (você escreve) | | sim |
| `tela_dividida` | tela em 2 partes com clipes diferentes | `orientacao` (`vertical` = lado a lado, `horizontal` = em cima e embaixo), `posicao` | sim, com o próximo clipe |
| `rampa_velocidade` (em `movimento`) | o movimento acelera ou desacelera: pode ser speed ramp | | só como aviso; se confirmar nos quadros, escreva `velocidade` no plano |

Qualquer efeito aceita `"conferido": true` quando quem revisou viu o efeito na tira de quadros, mas a comparação não
consegue confirmar que ele existe na referência (ela avisa "a referência não mostra isso"). Use só depois de olhar.

Não saem automáticos (a receita lista e o passo a passo ensina no editor): fundo trocado por outra imagem ou vídeo,
dois vídeos sobrepostos com máscara, objeto rastreado, morph entre rostos, efeito 3D e qualquer coisa gerada por IA.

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
| `cor`, `contorno` | cores medidas (hexadecimal); contorno muito parecido com a cor do texto é ignorado (`contorno_forcar: true` desenha mesmo assim) |
| `cor_destaque`, `destaques` | cor da palavra destacada e QUAIS palavras: `[{"palavra": "dinheiro", "cor": "#ffd400"}]` |
| `fundo` | cor da caixa atrás do texto (hexadecimal) ou `null` |
| `sombra` | `true` (ou uma cor) desenha sombra atrás das letras |
| `peso` | grossura do traço medida; abaixo de 0,07 a montagem usa fonte normal, acima usa negrito |
| `fonte` | arquivo de fonte deste texto. A análise compara a letra recortada da referência com todas as fontes instaladas e põe a mais parecida (`fonte_nome`, `fonte_nota` de 0 a 1, `fonte_indice` para estilo dentro de .ttc, `fonte_variacao` para o peso dentro de uma fonte variável, `espaco` para o espaço entre letras medido (fração do tamanho, negativo = letras juntas), `fontes_parecidas`). Entram na comparação as fontes do computador e as livres que o instalador baixa para `~/.recriar-video/fontes`; a mesma palavra repetida na mesma cor e tamanho fica com uma fonte só; `fonte_livre` sugere uma fonte gratuita do mesmo estilo (Google Fonts) para quem quiser instalar. Erra quando o recorte da letra sai sujo: confira o estilo na tira |
| `alinhamento` | `esquerda`: a palavra começa no `x` da caixa (coluna); sem ele, centralizada no `centro` |
| `tamanho` | `altura`: tamanho pela altura da linha, igual para o bloco todo (cartão, lista); sem ele, pela largura lida |
| `atras` | `true`: o texto passa atrás da pessoa (a montagem recorta a pessoa do clipe e põe por cima do texto). A análise marca sozinha, e junta as metades de um título que a pessoa corta no meio (as letras escondidas não foram lidas: confira o `texto`) |
| `entrada` | `cut`, `fade`, `pop` (cresce), `slide` (desliza), `reveal` ou `palavra` (palavra por palavra), `maquina` (letra por letra), `piscar` |
| `entrada_direcao` | de onde o `slide` vem: `de_baixo` (padrão), `de_cima`, `da_esquerda`, `da_direita` |
| `saida` | `cut_out`, `fade_out`, `pop_out`, `slide_out`, `piscar_out`; `saida_direcao`: `para_cima` (padrão), `para_baixo`, `para_esquerda`, `para_direita` |
| `entrada_dur`, `saida_dur` | duração da animação em segundos (padrão 0,18 e 0,25; palavra por palavra e máquina: o tempo todo da revelação) |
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
