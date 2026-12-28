# Reabertura e transferência para a fila

A transição de resolvida para pendente por mensagem pública do contato com bot ativo guarda a mensagem de origem e a atribuição herdada. Na próxima transferência, o CRM trava a conversa e verifica o marcador, o vínculo, as etiquetas, o estado da IA e a ausência de mensagens humanas desde a reabertura. Mudança de atribuição ou saída de pendente invalida o marcador. A fila compartilhada usa open sem equipe nem atendente. Uma conversa anterior à implantação não recebe marcador retroativo.

O monitor inclui falhas explícitas de encaminhamento com IA e atribuição residual mesmo após outra resposta do bot. A sinalização por texto pode exigir conferência manual. Não altera o histórico.

Nos testes sintéticos, a sequência de pedido de atendente e espera após recusa deve acionar o pós-venda. Sem vínculo, informar a falha sem encaminhar ao telefone ou site. Com atendimento humano confirmado, não repetir a operação. A validação final cabe ao CRM. Os modelos podem variar. Reproduzir os candidatos com scripts/sofia/postvenda_prompt_patch.py, revisar o diff de instruction e aplicar por agente com leitura de confirmação. Reverter pelo plano anterior de cada agente e pela versão integrada anterior se necessário. Não reprocessar mensagens ou quarentenas.
