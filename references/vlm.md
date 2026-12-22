# Modelo de visão externo (opcional)

Por padrão nada sai do computador: a análise usa só medidas da imagem e do som, e quem olha os quadros é o próprio
agente (Claude). Isso basta para recriar a edição.

O rea-video aceita um modelo de visão externo (Gemini, ou qualquer serviço compatível) que assiste a trechos do vídeo e
escuta o som. Ajuda a descrever cenas e a achar efeitos sonoros leves. O custo é que **trechos do vídeo são enviados
para esse serviço** e a chave de acesso dele é cobrada na conta da pessoa.

Só ligue se a pessoa pedir, depois de explicar isso. Como ligar:

1. A pessoa cria um arquivo `.env` fora do repositório, com a chave dela. Exemplos:
   - Gemini: `GEMINI_API_KEY=...`
   - outro serviço: `REA_VLM_BASE_URL=...`, `REA_VLM_API_KEY=...`, `REA_VLM_MODEL=...`
   Não abra, não leia e não mostre esse arquivo na conversa.
2. Rode a decomposição com a trava aberta, numa pasta nova:

```bash
RECRIAR_VIDEO_VLM=1 bash "${CLAUDE_SKILL_DIR}/scripts/rea.sh" --env-file "<caminho do .env>" decompose "<video>" \
  -o "<pasta nova absoluta>/rea" --vlm --lang en --ocr-lang en
```

3. Confira na saída de `rea.sh summary "<pasta>/rea/breakdown.json"` a linha `VLM:`. Se disser `failed` ou
   `not_configured`, o modelo não foi usado.
4. Continue o fluxo normal (efeitos.py com os cortes e receita.py gerar), como no `analisar.sh`.
