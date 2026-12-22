# Passo a passo no editor, a partir da receita

Use quando a pessoa quer terminar à mão ou fazer o que a montagem automática não faz. Monte o passo a passo com os
números da receita dela (tempos, cores, tamanhos), não com exemplo genérico. Nomes de menu mudam entre versões:
se a pessoa não achar, peça um print da tela e guie pelo que aparece.

Ordem que serve para qualquer editor:

1. Projeto com a mesma proporção e quadros por segundo da referência (`ref.proporcao`, `ref.fps`).
2. Música primeiro, se houver: os cortes da referência costumam seguir a batida (`audio.musica.batidas`).
3. Um clipe por plano, cada um com a duração exata da receita (tabela "Planos").
4. Textos: importar o `textos.srt` e ajustar estilo e posição pela tabela "Textos na tela".
5. Efeitos e transições pela tabela, plano a plano.
6. Conferir lado a lado com a referência (dá para usar o `rascunho.mp4` como guia numa trilha de cima, sem som,
   e apagar no fim).

Dica: se a pessoa gostou do `rascunho.mp4`, ela pode importar o rascunho inteiro e só refazer por cima o que faltou.

## CapCut (computador; no celular os nomes são parecidos)

1. Novo projeto. Proporção: clique em "Proporção" (ou "Formato") no player e escolha a da receita (9:16, 16:9, 1:1).
2. Importe música e clipes. Arraste a música para a linha do tempo.
3. Marcas nas batidas: com a música selecionada, use "Batida" / "Marcação automática" ou marque à mão nos segundos
   de `audio.musica.batidas`.
4. Arraste cada clipe, em ordem, e corte com "Dividir" no segundo de `fim` de cada plano. Para cortar no quadro
   exato, aumente o zoom da linha do tempo.
5. Textos: menu "Texto" > "Legendas" > "Importar legendas" (ou "Importar arquivo de legenda") e escolha `textos.srt`.
   Ajuste fonte, cor (código hexadecimal da receita), tamanho e posição; aplique em todas as legendas de uma vez.
6. Animação do texto: selecione o texto > "Animação" > "Entrada": "pop" da receita = "Ampliar"/"Pop", "fade" =
   "Esmaecer", "slide" = "Deslizar para cima", "palavra por palavra" = "Máquina de escrever".
7. Efeitos por plano:
   - P&B: "Ajustar" > Saturação no mínimo, ou um filtro preto e branco.
   - P&B que vira cor: duas partes do clipe, a primeira em P&B, com transição "Mistura" curta entre elas.
   - Flash: transição "Flash" / "Branco" de 2 a 4 quadros, ou um quadro branco com opacidade animada.
   - Entra do preto / sai para o preto: animação de entrada/saída "Esmaecer" do clipe.
   - Desfoque: efeito de desfoque com quadros-chave nos quadros da receita.
   - RGB split: efeito "RGB" ou "Glitch" com intensidade baixa.
   - Vinheta: "Ajustar" > Vinheta.
   - Barras pretas: efeito "Barras de cinema" / "Letterbox".
8. Transições: dissolve = "Mistura"/"Dissolver"; wipe = "Limpar"/"Cortina"; slide = "Empurrar"; whip = "Chicote"/"Desfoque de movimento".
9. Exportar na resolução da referência ou maior.

## Adobe Premiere Pro

1. Arquivo > Novo > Sequência. Em "Configurações", tamanho do quadro e quadros por segundo da receita.
2. Importe música e clipes. Música na trilha A1.
3. Marcas nas batidas: com a agulha no segundo de cada batida, tecla `M`.
4. Clipes na trilha V1, em ordem. Corte com a ferramenta Navalha (`C`) nos segundos de `fim`. Para precisão, digite o
   tempo no contador do monitor do programa.
5. Textos: Arquivo > Importar > `textos.srt`; arraste para a sequência (vira trilha de legendas). Estilo no painel
   "Propriedades essenciais de gráficos" / "Texto": fonte, tamanho, cor e posição da receita.
6. Animação do texto: quadros-chave de Escala (pop) ou Opacidade (fade) nos primeiros quadros do texto.
7. Efeitos por plano:
   - P&B: Lumetri Color > Saturação 0.
   - P&B que vira cor: quadro-chave de Saturação de 0 a 100 no instante da receita.
   - Flash: transição "Esmaecer para branco" (Dip to White) de 2 a 4 quadros.
   - Entra/sai do preto: "Esmaecer para preto" (Dip to Black) no início ou no fim.
   - Desfoque: "Desfoque gaussiano" com quadros-chave.
   - RGB split: efeito de aberração cromática da sua versão, ou o clipe em três camadas com canais deslocados.
   - Vinheta: Lumetri Color > Vinheta.
   - Barras: efeito "Corte" (Crop) em cima e embaixo, ou um retângulo preto.
8. Transições: dissolve = "Dissolução cruzada"; wipe = "Limpar"; slide = "Empurrar".
9. Arquivo > Exportar > Mídia, H.264, na resolução da referência.

## DaVinci Resolve (a versão gratuita faz tudo isto)

1. Projeto novo. Engrenagem (Configurações do projeto) > resolução e quadros por segundo da receita
   (para vertical, use a resolução personalizada, ex. 1080 x 1920).
2. Página Edit (ou Cut). Importe música e clipes no Media Pool.
3. Marcas nas batidas: tecla `M` em cada batida.
4. Clipes em ordem na V1; corte com a lâmina (`B`) nos segundos de `fim`, ou use `Ctrl/Cmd + B` com a agulha no ponto.
5. Textos: Arquivo > Importar > Legendas (`textos.srt`) e arraste para a linha do tempo. Estilo no Inspector
   (aba da trilha de legenda): fonte, tamanho, cor e posição. Para animação, use um "Text+" no lugar da legenda.
6. Efeitos por plano:
   - P&B: página Color > Saturação 0.
   - P&B que vira cor: quadro-chave de Saturação na página Color.
   - Flash: transição "Dip to Color" em branco, 2 a 4 quadros.
   - Entra/sai do preto: "Dip to Color" em preto, ou as alças de fade do clipe.
   - Desfoque: efeito "Gaussian Blur" com quadros-chave.
   - Vinheta: efeito "Vignette".
   - Barras: Timeline > Output Blanking, ou um retângulo preto.
7. Transições: dissolve = "Cross Dissolve"; wipe = "Edge Wipe"; slide = "Push"/"Slide".
8. Página Deliver: H.264, resolução da referência.
