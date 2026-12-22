# recriar-video

**Feita por Arthur Mendes. Me segue no Instagram: [@arthurmendes](https://www.instagram.com/arthurmendes)**

Skill para o Claude Code que recria a edição de qualquer vídeo curto (Reels, TikTok, Shorts) com os seus clipes.

Você manda um vídeo de referência e ela:

1. **Analisa** o vídeo: onde estão os cortes, quanto dura cada plano, cada texto na tela (o que diz, quando entra e
   sai, onde fica, cor, tamanho, animação), os efeitos (preto e branco, flash, entrada do preto, desfoque, RGB split,
   vinheta, barras) e a música (batidas por minuto e se os cortes caem na batida).
2. **Escreve a receita** plano a plano, para você ler e seguir.
3. **Monta um rascunho** com os seus clipes, nos mesmos tempos, com os textos no mesmo lugar (os da referência ou os seus)
   e a sua música.
4. **Compara** o rascunho com a referência, plano a plano, e ajusta o que não bateu.

Se você prefere terminar no CapCut, no Premiere ou no DaVinci, ela te dá o passo a passo do seu editor com os números
da receita, e um arquivo de legendas pronto para importar.

## Exemplo

> **Você:** recria esse vídeo: ~/Downloads/reels.mp4
>
> **Claude:** O vídeo tem 17 s e 19 planos, quase 1 s cada. São 14 legendas brancas no meio da tela, frase a frase.
> Tem um flash no começo e barras pretas em 3 planos. A música tem 185 batidas por minuto.
> Onde estão os seus clipes? E os textos: quer os mesmos, traduzidos ou os seus?
>
> **Você:** os clipes estão em ~/Movies/viagem, e traduz os textos
>
> **Claude:** Pronto: `recriar-video/reels/montagem/rascunho.mp4`. Todos os cortes e efeitos bateram com a referência.
> Falta só a transição de fusão do plano 13, que não sai automática: no CapCut é assim...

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

## O que ela não faz (ainda)

- Não baixa vídeo de rede social: você salva o vídeo e passa o arquivo.
- Transições com sobreposição (fusão, cortina, empurrar, chicote) e animação de cor saem como corte seco no rascunho;
  a receita diz onde estão e o passo a passo ensina a fazer no editor.
- O leitor de texto não pega acento e às vezes erra uma letra; o Claude confere olhando os quadros antes de montar.

## Licença

MIT. As ferramentas que a skill instala têm as licenças delas: veja [TERCEIROS.md](TERCEIROS.md).

---

Gostou? Me segue no Instagram: [@arthurmendes](https://www.instagram.com/arthurmendes)
