# Sofia P0 | Homologação integrada de 28/12/2026

> Registro da primeira rodada. Consulte o [resultado final local](P0-resultado-final.md) para o comportamento atualizado.


**Resultado parcial.** Passaram os testes locais de isolamento de turnos e de prioridade humana. A continuidade comercial após reabertura sem responsável continua pendente. Nenhuma promoção, mudança de regra ou mensagem real. Dados operacionais consultados apenas em leitura, aproximadamente 10h34 a 10h38 de Brasília. As leituras de PostgreSQL e Redis ocorreram em momentos distintos.

## Jornadas e limites

- **Camas e endereço.** Com bot ativo, a entrada após resolução volta a pendente. O CRM preservou três entradas com marca de quarentena simulada fora da fila de execução. A consulta SQL do monitor dentro do teste identificou as três. A intervenção humana manteve o bloqueio da IA. No atendimento real houve saída posterior com leitura registrada. A consulta não confirma se o conteúdo resolveu as duas questões.
- **Nova reserva durante o pós-venda.** Uma segunda solicitação durante a geração da resposta e a transição para aberta bloquearam a resposta forçada antiga pelo endpoint local (409 ERR_STALE_TURN) e a comum por inelegibilidade (422). A tentativa de recolocar a etiqueta de IA não venceu a etiqueta humana. Após a devolução explícita, uma nova entrada voltou a ser elegível. O teste não prova que a Sofia recupera sozinha pedidos antigos. Na conversa observada havia duas etiquetas e nenhum atendente individual atribuído. A última entrada era posterior à última saída. Não houve correspondência das regras cadastradas entre 15h36 e 15h37min29 de 25/12. A atividade às 15h36min14 indica mudança de status pelo sistema. A causa original continua sem atribuição comprovada.
- Os testes usam bot ativo e canal de teste do CRM, sem modelo externo ou transporte WhatsApp. O CRM e o monitor foram exercitados juntos. O runtime foi testado separadamente com Redis isolado. As entradas de quarentena no teste Rails são fixtures. Não foi exercitada uma cadeia real de envio entre todos os serviços.

## Revisão das seis automações ativas

| Regra | Observação e recomendação |
|---|---|
| Parar IA quando mensagem vem de fora | Saída com marca de eco do WhatsApp adiciona a etiqueta humana e abre o atendimento. Preservar a proteção e verificar atribuição. |
| Atualizar status por intervenção humana | Mesmo eco, limitado a pendente, também abre. Nenhuma correspondência desde 25/12 até a leitura. Simular a consolidação antes de desativar qualquer regra. |
| IA em Atendimento | Exige responsável atribuído e estado pendente. O filtro local confirmou essa combinação e rejeitou ausência de responsável. Atribuição individual não comprova quem conduz o atendimento. Revisar o critério. |
| Mudar status com etiqueta humana | Pendente com etiqueta humana passa a aberta. Manter a proteção e detectar ausência de responsável. |
| Reset ao resolver | Retira as duas etiquetas na transição para resolvida. Não remove quarentenas. |
| Aguardando pagamento | Move o negócio para a etapa humana de pagamento. Não há ação direta de abertura nessa regra. |

## Revisão das 48 quarentenas

Os 48 registros v2 tinham identidade coerente nos campos verificados e 92 recibos internos persistentes. Na leitura não havia reserva de execução ativa, destino de arquivo existente, turno legado simultâneo, fila pronta nem entrega CRM pendente para o grupo. Não são recibos de entrega do WhatsApp. Não se executou o comando administrativo na VPS.

Simulação com dados inventados, reproduzindo quantidades por motivo, tamanho, fase e marca de aviso prévio. Foram 30 resultados de envio incertos, 16 conflitos, 2 resultados de processamento incertos. O maior grupo tinha 9 entradas. Em 48 casos a prévia preservou o conteúdo, o arquivo local manteve os bytes originais do teste, duplicatas não geraram trabalho e apenas a entrada futura chegou ao novo turno. Um turno pronto fora da quarentena foi recusado. As 48 simulações não autorizam arquivamento em lote. Os três casos de fila legada são um conjunto separado.

| Prioridade | Casos no grupo de 48 | Tratamento |
|---|---:|---|
| Pendente e última entrada do cliente | 3 | Revisão individual de histórico e comprovantes. Não reenviar. |
| Pendente e última saída registrada | 4 | Conferir se a saída resolveu a solicitação. |
| Aberta sob atendimento humano | 1 | Preservar a condução humana. |
| Resolvida | 40 | Avaliar bloqueio futuro separadamente, sem reabertura automática. |

A consulta do monitor, limitada ao grupo, sinalizou 3 pendentes em quarentena e 27 resolvidas. Entre as resolvidas havia 17 saídas sem confirmação, 5 sem registro de entrega, 4 apenas com aceite pelo runtime e 1 sincronização de histórico. Manter essas 27 em revisão histórica, sem considerá-las automaticamente solicitações abertas. O segundo print está fora das 48 e gerou sinal adicional de conflito e histórico sem resposta confirmada. Esta separação é analítica. O comando ainda inclui resolvidas na contagem e não está agendado.

## Verificação e condições para avançar

356 exemplos Rails passaram com SOFIA_MONITOR_SQL apontando para scripts/sofia_unanswered.sql. No runtime passaram 240 testes e subtestes Go, incluindo as 48 simulações. Dois testes de conhecimento com serviços reais ficaram de fora. Passaram os 11 testes Python do monitor. Bases locais descritas em P0-continuidade.md.

Antes da promoção, rastrear a origem da abertura sem responsável, definir encaminhamento verificável e tratamento das mensagens posteriores, validar a separação de alertas operacionais e históricos e repetir o fluxo com transporte simulado entre os serviços. O arquivamento técnico não recupera mensagens que o CRM já marcou como ignoradas. Não reativar essas entregas automaticamente.
