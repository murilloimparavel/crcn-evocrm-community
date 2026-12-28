# P0 | Continuidade da Sofia

> Registro da primeira rodada. Consulte o [resultado final local](P0-resultado-final.md) para o comportamento atualizado.


Implementação local sobre CRM 33e4d8e, runtime 7acf4dc e agregador 4cd061f. Sem promoção, alteração de regras cadastradas, recuperação real ou envio a canais. A publicação exige incluir os módulos revisados. Os gitlinks desta cópia ainda apontam para as bases.

## Atendimento

Quando há uma das duas etiquetas CRCN, a transferência para humano abre a conversa e mantém apenas o marcador humano. O retorno explícito requer bot ativo e conversa aberta, limpa a atribuição e retorna ao estado pendente. Não há retomada por tempo. As ações de adicionar e retirar etiquetas da conversa leem a versão atual sob bloqueio. Uma ação atrasada de adicionar a etiqueta de IA não substitui a humana. Outras etiquetas são preservadas.

O bloqueio de processamento também protege registros antigos com as duas etiquetas. Não há limpeza em massa. Uma regra que executa mudança direta de status ainda precisa ser revisada no cadastro. Para o cenário de nova reserva durante o pós-venda, conferir execução da regra, responsável, etiquetas e resposta de saída em ordem temporal. Não presumir transferência efetiva a partir do texto da IA.

## Monitor de saídas

O monitor é um comando de uma execução. Usar credencial libpq de leitura no ambiente de homologação e manter a saída restrita à operação. A frequência sugerida é a cada cinco minutos, sem agendamento instalado. Exemplo em base de teste isolada:

```sh
python3 scripts/sofia_unanswered.py --sla-minutes 10 --lookback-days 45
```

- Saída 0 sem alertas, 1 com casos para avaliação, 2 em falha de consulta ou parâmetros. O mesmo caso pode ocorrer em várias leituras. Agrupar por número de conversa no receptor.
- Agrupa entradas públicas ao vivo do contato em caixas com bot ativo. Conta desde a primeira entrada ainda sem saída pública posterior entregue ou lida. Ignora importações, notas e follow-ups identificados. Falha de envio ou quarentena antecipa a sinalização.
- Distingue saída sem confirmação, falha, histórico sincronizado, recebimento pelo runtime e ausência de registro. O número da conversa é interno. A saída não inclui nomes, telefones ou texto.
- Uma saída posterior pode tratar de outra solicitação. O indicador não comprova resolução nem vinculação semântica. Canais sem recibo podem permanecer sinalizados. Verificar manualmente situações em atendimento humano, resolvidas ou adiadas. Não enviar mensagens a partir do alerta.
- O monitor existente de eventos técnicos permanece independente. Para homologar, conferir plano e duração no volume representativo, ajustar janela, escolher receptor e política de repetição antes de ativar.

## Critérios de homologação

1. Uma mensagem antiga incerta continua preservada. A revisão de um caso não envia conteúdo nem agenda trabalho antigo. Só uma entrada inédita pode iniciar nova resposta após liberação.
2. Na disputa de etiquetas vence o humano. Após retorno explícito, apenas uma mensagem futura elegível deve chegar à IA.
3. Uma nota privada, uma mensagem importada, um follow-up e um evento recebido pela IA não encerram por si o alerta. Uma saída entregue encerra o alerta temporal correspondente.
4. Confirmar com amostras sintéticas a ordem de reabertura, envio e entrada agrupada. Não usar dados de clientes. Em caso de divergência, interromper promoção, preservar arquivos e recibos e não enfileirar eventos anteriores.

## Revisão de quarentena

O comando administrativo `cmd/sofia-review` do runtime opera sobre um único par de identificadores. A referência de contato é o inteiro interno do runtime. Não usar telefone ou UUID do cliente. Em ambiente isolado, disponibilizar a conexão de teste em REDIS_URL, com o banco explícito.

```sh
go run ./cmd/sofia-review -contact 101 -conversation 202
```

O padrão é prévia. Para registros da fila antiga, selecionar `-legacy`. A prévia não contém contexto ou texto e sua referência depende da chave e dos bytes exatos do registro. Antes de qualquer arquivamento, conferir no CRM a sequência das mensagens, o último envio, os recibos, o responsável e as tentativas pendentes. Se houver envio em andamento, fila com tentativas antigas, dúvida sobre entrega ou ausência de autorização, interromper. Repetir o diagnóstico após mudança do registro.

A opção `-archive-reviewed` exige a referência completa da prévia. Não integrar essa opção a rotina agendada. O arquivo fica no mesmo Redis e exige os mesmos controles de acesso e retenção do original. Não restaurar automaticamente um arquivo antigo sobre um atendimento novo. Não há emissão de mensagem, postback, edição de entrega do CRM nem exclusão de histórico pelo comando.

### Limites da revisão

A prévia usa EVAL_RO (Redis 7 ou posterior). A operação recusa registro malformado, identificadores inconsistentes, recibo ausente ou com expiração, bloqueio de execução ativo e destino de arquivo preexistente. Na versão 2 exige também inscrição na quarentena. Os recibos legados ainda barram o mesmo evento. O arquivo é preservado sem expiração automática e retirado da respectiva fila. Se um registro antigo usar outro formato ou tiver perdido precisão no identificador, ele continuará bloqueado para análise individual. A prévia verifica o Redis, não o atendimento atual no CRM. Não há desbloqueio em massa nem por tempo.

### Testes locais

- CRM com PostgreSQL descartável e Redis isolado. A suíte inclui serviços de automação, modelos de conversa, listener, devolução ao bot e rejeição de postback obsoleto.
- Monitor com tabelas temporárias e 16 conversas sintéticas. Executar `SOFIA_TEST_SOCKET=/caminho/do/socket PGPORT=porta python3 -m unittest discover -s tests -p 'test_sofia*.py'` com PostgreSQL local de testes.
- Runtime com REDIS_TEST_URL e REDIS_URL apontando exclusivamente para Redis descartável. Executar `go test -count=1 -timeout 60s ./...`. O helper usa banco 15.
