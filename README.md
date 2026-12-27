# recriar-video

**Feita por Arthur Mendes. Me segue no Instagram: [@arthurmendes](https://www.instagram.com/arthurmendes)**

Skill para o Claude Code que recria a edição de qualquer vídeo curto (Reels, TikTok, Shorts) com os seus clipes.

Você manda um vídeo de referência e ela:

1. **Analisa** o vídeo quadro a quadro: os cortes, quanto dura cada plano, as transições, os efeitos de edição, cada
   texto na tela (o que diz, quando entra e sai, onde fica, cor, tamanho, animação) e a música (batidas por minuto e se
   os cortes caem na batida).
2. **Confere olhando os quadros.** O Claude enxerga imagem: antes de te mostrar, ele olha os quadros em volta de cada
   efeito e corrige o que a medida errou (uma cena escura não é "barra preta", uma luz acendendo não é "flash").
3. **Escreve a receita** plano a plano, para você ler e seguir.
4. **Monta um rascunho** com os seus clipes: mesmos tempos, mesmas transições, mesmos efeitos e os textos no mesmo
   lugar (os da referência ou os seus), com a sua música. Antes de montar ela confere os seus clipes: se algum já tem
   texto gravado na imagem (legenda, placa de hora, nome de app) ou um corte dentro, ela pula esse trecho e avisa.
5. **Compara** o rascunho com a referência efeito por efeito, com uma folha de quadros lado a lado, e ajusta.

Se você prefere terminar no CapCut, no Premiere ou no DaVinci, ela te dá o passo a passo do seu editor com os números
da receita, e um arquivo de legendas pronto para importar.

## O que sai pronto no rascunho e o que vira instrução

Testada em 10 reels reais cheios de efeito. Sai **automático** no rascunho:

- **Transições:** fusão, fade pelo preto ou branco, flash, cortina (reta ou em círculo), deslizar (empurrar, cobrir,
  revelar), chicote com borrão, zoom, giro, desfoque, glitch e tremida, com a duração e a direção da referência.
- **Efeitos:** preto e branco, cor que aparece ou some aos poucos, negativo piscando (com a força acertada pela luz do
  seu clipe), filtro de uma cor (vermelho, amarelo, visão noturna) e de duas cores (sombra de uma cor, luz de outra),
  flash branco, flash em zoom radial e clarão oval, glitch de fita VHS (faixas pulando de lado, linhas de ruído),
  cartão de abertura (fundo branco com o seu vídeo numa caixa e as palavras ao lado), borrão de velocidade, entrada e
  saída do preto ou do branco, zoom de edição (com curva), punch-in, tremida de edição, quadro congelado, câmera lenta
  e rápida por trechos, de trás para a frente, barras pretas (paradas ou entrando), vinheta, grão, desfoque, canais de
  cor separados, espelhado, tela dividida, tela de uma cor (com ou sem texto).
- **Textos:** no lugar, tamanho e cor da referência, com entrada e saída (aparece, fade, cresce, desliza, palavra por
  palavra, letra por letra, pisca), palavra destacada em outra cor, caixa atrás, contorno e sombra. A letra: a análise
  compara cada texto com as fontes do seu computador e com 11 fontes livres que o instalador baixa para a pasta da
  skill (manuscrita fina, redonda, serifa itálica, itálico de legenda) e usa a mais parecida.
  Texto atrás da pessoa: a análise percebe e a montagem recorta a pessoa do seu clipe para passar por cima do texto.

Vira **instrução** para o editor (a receita marca e o passo a passo ensina): silhueta colorida e fundo trocado, dois
vídeos sobrepostos com máscara, rastrear um objeto, morph entre rostos, efeito 3D e qualquer coisa gerada por IA.
O que foi tentado e ficou de fora: rastrear um objeto funciona na referência (o OpenCV segue o objeto), mas no seu
clipe não há como saber qual objeto seguir sem você apontar; silhueta colorida e fundo de cor lisa saem com o mesmo
recorte do texto atrás da pessoa, mas só quando quem revisa escreve na receita (a análise não reconhece sozinha);
morph e 3D não foram tentados, porque sem IA que gera imagem não há ferramenta local que faça isso bem.

Seja realista com três coisas:

- **A análise sozinha não acerta tudo.** Nos 10 reels de teste ela achou sozinha 182 de 192 (94,8%) dos efeitos e
  transições que a montagem sabe fazer, com 21 marcações erradas no total, e 84 de 112 (75%) das legendas. O que escapa:
  chicote que o detector leu como corte seco, quadro congelado num plano que já é quase parado, negativo de quadro quase
  branco, preto e branco com chiado de cor e legenda rápida em fonte grossa ou manuscrita que o leitor não pega. Por isso
  a conferência pelos quadros continua obrigatória.
- **A fonte é a mais parecida, não a original:** a análise compara a letra da referência com as fontes do seu
  computador e com as 11 livres da skill, no peso e no espaço entre letras, e escolhe a que mais coincide. Nos testes
  acertou a manuscrita fina, a serifa itálica no peso certo e o itálico das legendas. Letra pequena (uns 30 pixels) não
  separa uma fonte redonda de uma sem serifa comum: as duas dão quase a mesma nota, e aí pode vir a comum.
- **Seus clipes mudam o resultado:** o rascunho segue a edição da referência, mas a cor e o movimento são os dos seus
  clipes. Movimento da câmera da referência não é copiado (vem do seu take); zoom e tremida feitos na edição, sim. Um
  clipe com pouca textura (pele, parede lisa) deixa o chicote menos visível, e o texto atrás da pessoa só aparece
  atrás quando há uma pessoa no seu clipe naquele lugar.

## Exemplo

> **Você:** recria esse vídeo: ~/Downloads/reels.mp4
>
> **Claude:** O vídeo tem 11 s e 13 planos. Em cada corte tem 1 ou 2 quadros em negativo, a legenda fica no meio da
> tela e o fim passa por um flash branco. Tudo isso sai automático. Onde estão os seus clipes? E o texto: quer o
> mesmo, traduzido ou o seu?
>
> **Você:** os clipes estão em ~/Movies/treino, e traduz o texto
>
> **Claude:** Pronto: `recriar-video/reels/montagem/rascunho.mp4`. Os 9 negativos caíram no mesmo quadro da
> referência e a legenda está no mesmo lugar. Olha a folha `efeitos-lado-a-lado.jpg` para ver um do lado do outro.

## Instalar (1 passo)

Precisa do [Claude Code](https://claude.com/claude-code) num Mac ou Linux (no Windows, use o WSL).

**Jeito mais fácil:** abra o Claude Code e diga:

```text
instala a skill https://github.com/ArthurMendesArt/recriar-video
```

**Ou pelo terminal**, como skill:

```bash
git clone https://github.com/ArthurMendesArt/recriar-video ~/.claude/skills/recriar-video
```

**Ou como plugin** do Claude Code:

```bash
claude plugin marketplace add ArthurMendesArt/recriar-video
claude plugin install recriar-video@recriar-video
```

No primeiro uso, a própria skill instala o que falta (leva de 1 a 3 minutos) numa pasta separada, `~/.recriar-video`,
sem mexer no resto do seu computador. Na primeira análise ela baixa uns 210 MB de modelos de áudio, uma vez só.

## Usar

No Claude Code, é só pedir:

- "recria esse vídeo: /caminho/do/video.mp4"
- "faz igual a esse reels"
- "engenharia reversa desse vídeo"

O vídeo de referência precisa estar no computador (baixe ou salve antes). Ela cria uma pasta `recriar-video/` onde você
estiver, com a receita, o rascunho e a comparação lado a lado.

## Requisitos

- macOS ou Linux (Windows pelo WSL)
- [ffmpeg](https://ffmpeg.org) (`brew install ffmpeg` no Mac, `sudo apt install ffmpeg` no Ubuntu)
- Python 3.10 a 3.14 (o 3.12 é o mais testado)
- uns 600 MB livres (pacotes e modelos; o modelo de recorte da pessoa é baixado do PyPI, ~35 MB, e fica só 250 KB)

Se faltar o ffmpeg ou o Python, a skill avisa e mostra o comando.

## Privacidade

Tudo roda no seu computador. Nenhum vídeo, clipe ou música é enviado para a internet. A internet só é usada na
instalação (pacotes do PyPI e do GitHub) e para baixar os modelos na primeira análise.

## O que ela não faz

- Não baixa vídeo de rede social: você salva o vídeo e passa o arquivo.
- Não faz os efeitos da lista de "instrução" acima: a receita diz onde estão e o passo a passo ensina no seu editor.
- O recorte da pessoa é de um modelo leve: em cabelo solto, mão mexendo rápido ou duas pessoas juntas a borda pode
  tremer.
- O leitor de texto não pega acento e erra letra em fonte decorada; o Claude confere olhando os quadros.

## Licença

MIT. As ferramentas que a skill instala têm as licenças delas: veja [TERCEIROS.md](TERCEIROS.md).

---

Gostou? Me segue no Instagram: [@arthurmendes](https://www.instagram.com/arthurmendes)

Quer aprender a editar os seus vídeos com o Claude do começo ao fim? Tenho um curso: [arthurmendes.co/curso](https://arthurmendes.co/curso)
