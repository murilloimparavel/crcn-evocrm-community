# P0 da Sofia | Resultado local de 28/12/2026

Aprovada nos cenários locais. Substitui a avaliação parcial da primeira rodada. Código nas cópias isoladas de CRM 33e4d8e, runtime 7acf4dc, Processor aefdb4c e agregador 4cd061f. Nenhum serviço real foi atualizado. Nenhum registro real foi corrigido, reaberto ou reenviado.

## Critérios e evidências

| Jornada | Resultado observado |
|---|---|
| Alteração de data e apartamento adicional durante a geração | O primeiro resultado perdeu validade. A segunda chamada simulada recebeu os dois pedidos. O CRM gravou só uma resposta atualizada. |
| Atendimento humano assumido durante geração | O postback obsoleto recebeu 409 ERR_STALE_TURN. Não houve saída antiga nem quarentena por esse conflito. A devolução explícita permitiu o pedido seguinte. |
| Abertura pelo sistema sem pessoa ou equipe | A automação não abre uma pendência com marcador exclusivo de IA sem destino. Uma nova entrada pública de contato recuperou a elegibilidade quando a última mudança de pendente para aberta foi do sistema e não houve intervenção humana posterior. A abertura manual permaneceu protegida. |
| Transferência ADK | A ferramenta Python real fez as duas chamadas HTTP ao CRM local. O CRM validou a atribuição e a abertura. Testes separados cobriram equipe, troca de destino, falha de abertura e conversa resolvida. |
| Duplicidade e encerramento | O CRM reconhece o identificador de entrega em atributos JSON serializados. Uma repetição sintética do mesmo identificador não cria outra saída. Resposta forçada sem identificadores verificáveis não ignora o atendimento humano. |
| Quarentenas | A suíte Go inclui os 48 formatos sintéticos e 92 entradas da amostra anterior. A simulação não desbloqueia dados reais. |
| Monitor | Resolvidas e adiadas ficam em history. Só active determina contagem e código de alerta. Abertas sem pessoa nem equipe e conflitos de etiquetas em entradas pendentes antecipam o sinal. Uma pendência normal da IA sem responsável humano não alerta só por isso. |

## Revisão das seis regras

A revisão usou as condições levantadas na rodada anterior. Nenhuma configuração ativa foi editada. As duas regras de eco do WhatsApp se sobrepõem. Manter a proteção humana e testar a consolidação separadamente. O filtro de IA baseado em responsável presente e estado pendente ainda não comprova condução pela IA. O código prioriza a etiqueta humana quando há conflito. O caminho de abertura por etiqueta humana continua permitido. O reset na resolução e a etapa de pagamento não foram substituídos. A situação original da conversa de pós-venda é compatível com mudança via serviço, mas o autor exato do evento histórico permanece sem comprovação.

## Como repetir isoladamente

- Usar banco PostgreSQL de testes com schema do CRM, Redis descartável e ambiente Rails test. Nenhum worker externo. Não reutilizar chaves, URLs ou dados reais.
- No runtime, executar go test -count=1 -timeout 90s ./... com REDIS_TEST_URL e REDIS_URL em Redis exclusivo. Os testes usam bancos 14 e 15. Compilar ./cmd/server e iniciar em LISTEN_ADDR de loopback com banco Redis separado, BOT_RUNTIME_SECRET temporário e AI_CALL_MAX_RETRIES=0.
- No CRM, apontar BOT_RUNTIME_URL para esse servidor em 127.0.0.1, usar o mesmo segredo temporário e definir SOFIA_LOOPBACK=1, SOFIA_QA_PROCESSOR com o caminho do módulo e SOFIA_QA_PYTHON com o Python do ambiente de testes ADK. Executar bundle exec rspec spec/requests/webhooks/sofia_loopback_spec.rb. O teste usa HTTP local, executa os jobs do diário de entrada e entrega diretamente e encaminha postbacks ao roteador Rails. O gerador de texto é simulado. O teste da ferramenta de transferência usa o cliente Python real com credencial sintética.
- Na suíte Rails separada, definir SOFIA_MONITOR_SQL com o caminho de scripts/sofia_unanswered.sql. Exercitar jornadas, automações, modelos, atribuição, solicitações dos webhooks, serviços e jobs de bot. Executar também tests/unit/test_transfer_handoff_contract.py no Processor e a suíte test_sofia*.py do agregador com SOFIA_TEST_SOCKET local e PGPORT configurados.

Resultado final de 382 exemplos Rails, 4 jornadas HTTP, 241 testes e subtestes Go, 8 testes do Processor e 12 do monitor. Sem falhas. Dois testes Go de conhecimento que exigem serviços reais foram omitidos. Sem validação do Gemini real, do agendamento do Sidekiq ou da entrega no WhatsApp.

## Limites operacionais

O alerta é temporal e não julga a resolução do conteúdo. O monitor não foi agendado. Se a origem da abertura for ambígua ou houver marcador humano, a IA não recupera automaticamente a conversa. Atribuir e abrir ainda são duas chamadas. Em caso de falha intermediária, a atribuição pode persistir sem abertura confirmada. Não repetir automaticamente nem prometer transferência. Uma confirmação de destino não comprova que o atendente respondeu.

Para uma futura promoção, revisar os diffs dos três módulos e do agregador e só então fixar as respectivas revisões. Conferir a compatibilidade de clientes antigos que ainda enviam force sem origem. Validar alarmes e o retorno ao conjunto anterior em homologação. Não executar a revisão administrativa das quarentenas como parte do deploy.
