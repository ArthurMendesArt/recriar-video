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
   lugar (os da referência ou os seus), com a sua música.
5. **Compara** o rascunho com a referência efeito por efeito, com uma folha de quadros lado a lado, e ajusta.

Se você prefere terminar no CapCut, no Premiere ou no DaVinci, ela te dá o passo a passo do seu editor com os números
da receita, e um arquivo de legendas pronto para importar.

## O que sai pronto no rascunho e o que vira instrução

Testada em 10 reels reais cheios de efeito. Sai **automático** no rascunho:

- **Transições:** fusão, fade pelo preto ou branco, flash, cortina (reta ou em círculo), deslizar (empurrar, cobrir,
  revelar), chicote com borrão, zoom, giro, desfoque, glitch e tremida, com a duração e a direção da referência.
- **Efeitos:** preto e branco, cor que aparece ou some aos poucos, negativo piscando, filtro de uma cor (vermelho,
  amarelo, visão noturna), flash, entrada e saída do preto ou do branco, zoom de edição (com curva), punch-in, tremida
  de edição, quadro congelado, câmera lenta e rápida por trechos, de trás para a frente, barras pretas (paradas ou
  entrando), vinheta, grão, desfoque, canais de cor separados, espelhado, tela dividida, tela de uma cor.
- **Textos:** no lugar, tamanho e cor da referência, com entrada e saída (aparece, fade, cresce, desliza, palavra por
  palavra, letra por letra, pisca), palavra destacada em outra cor, caixa atrás, contorno e sombra.

Vira **instrução** para o editor (a receita marca e o passo a passo ensina): texto ou objeto atrás da pessoa, recorte
da pessoa (silhueta colorida, fundo trocado), dois vídeos sobrepostos com máscara, rastrear um objeto, efeito 3D,
qualquer coisa gerada por IA, e o glitch pesado de fita (a imagem rasgando em faixas sai mais leve).

Seja realista com três coisas:

- **A análise sozinha não acerta tudo.** Nos testes, o Claude precisou corrigir à mão vários itens por vídeo: cortes
  muito rápidos juntados, efeitos que eram do próprio take (luz, câmera tremendo, lente) e legendas que o leitor não
  pegou (fonte grossa ou condensada trocando a cada 0,2 s). É por isso que a conferência pelos quadros é obrigatória.
- **A fonte não é detectada:** cor, tamanho e lugar sim; o tipo de letra o Claude escolhe entre as fontes do seu
  computador.
- **Seus clipes mudam o resultado:** o rascunho segue a edição da referência, mas a cor e o movimento são os dos seus
  clipes. Movimento da câmera da referência não é copiado (vem do seu take); zoom e tremida feitos na edição, sim.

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
- uns 600 MB livres (pacotes e modelos)

Se faltar o ffmpeg ou o Python, a skill avisa e mostra o comando.

## Privacidade

Tudo roda no seu computador. Nenhum vídeo, clipe ou música é enviado para a internet. A internet só é usada na
instalação (pacotes do PyPI e do GitHub) e para baixar os modelos na primeira análise.

## O que ela não faz

- Não baixa vídeo de rede social: você salva o vídeo e passa o arquivo.
- Não faz os efeitos da lista de "instrução" acima: a receita diz onde estão e o passo a passo ensina no seu editor.
- O leitor de texto não pega acento e erra letra em fonte decorada; o Claude confere olhando os quadros.

## Licença

MIT. As ferramentas que a skill instala têm as licenças delas: veja [TERCEIROS.md](TERCEIROS.md).

---

Gostou? Me segue no Instagram: [@arthurmendes](https://www.instagram.com/arthurmendes)
