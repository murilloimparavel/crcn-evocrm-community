# Homologação da Entrega 1

O agregador fixa apenas o gitlink do CRM na candidata a1348b43. A aprovação de homologação não autoriza promover serviços em produção. O inventário de infraestrutura e as evidências de backup ficam fora do repositório.

## Fluxo candidato

1. O módulo CRM mantém CI e publicação de imagens GHCR. O comando independente de promoção foi retirado. O agregador deixa de expor repull e a invocação SSH sem comando.
2. Antes de integrar outra revisão, conferir a preservação de conhecimento, atribuição comercial e reconexão do Instagram. Revisar cada gitlink individualmente.
3. O workflow auto-release valida os controles, o código do CRM e as revisões fixadas. O verificador estático rejeita ausência do grafo, bloqueio da publicação por legacy_default, ausência da rota de claim e perda da validade do Instagram. O ambiente isolado deve comprovar o comportamento, além da presença do código.
4. Antes de ativar o monitor e o executor novos, instalar em conjunto selective-status.py, selective-production.py, o dispatcher e a entrada SSH revisados. Manter arquivos do executor sob controle de root. O recibo antigo não contém imagens. Somente na primeira transição, após aprovação independente dos cinco digests de rollback, configurar approved_initial_images no config.json privado do executor, com as chaves evocrm_crm, evocrm_crm_sidekiq, evocrm_frontend, evocrm_processor e evocrm_bot_runtime. Usar as referências completas por digest. Não copiar automaticamente a produção para a lista aprovada. CRM e worker devem ser idênticos. Remover o valor inicial após o primeiro recibo com imagens.
5. O monitor optativo EVOCRM_MONITOR_ENABLED e o executor comparam as cinco referências efetivas com as aprovadas. O executor verifica também o Compose sob bloqueio, antes de drenar filas. Divergência, ausência de healthcheck ou recibo inconclusivo exigem reconciliação. Após a troca valida novamente a versão ativa e o teste funcional antes de registrar o mapa saudável.
6. Somente selective-production.yml deve promover com confirmação explícita, ambiente protegido, SHA atual da main, manifesto ligado aos gitlinks, QA e rollback aprovados e backup restaurável da revisão.

## Homologação e rollback pendentes

Exigir ensaio com a imagem construída, banco isolado, dados sintéticos e canais externos bloqueados. Cobrir abertura de conversa, atribuição e concorrência, anexos, áudio, reentrada, renovação Instagram, WhatsApp, RBAC, disponibilidade, checkout, Booking, regras de funil, campos fixos, follow-ups, importação, publicação multibase, bloqueio de rascunhos e recuperação autorizada. Conferir que web e worker carregam as mesmas classes e que o processamento do grafo só inicia sob configuração explícita. Verificar a ordem e a autoria dos eventos sem reprocessar mensagens antigas.

Em falha, interromper a promoção e usar somente os digests anteriores verificados pelo executor. Validar o retorno das filas e as rotas críticas. Se o estado for ambíguo, reconciliar containers, Compose, banco e recibos antes de repetir. Não restaurar banco automaticamente nem descartar mensagens recebidas após o backup. A imagem atual de rollback tem limitações conhecidas em multibase e claim. A simples restauração dessa imagem não recupera essas capacidades.

## Validação local

Com PyYAML instalado, executar a partir do agregador:

```sh
python3 -B -m unittest discover -s tests/deploy
python3 -B scripts/deploy/verify_crm_capabilities.py evo-ai-crm-community/app
```

O CI utiliza o módulo na revisão fixada pelo agregador.
