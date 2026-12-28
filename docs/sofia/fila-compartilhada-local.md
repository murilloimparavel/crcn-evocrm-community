# Sofia na Fila compartilhada

Revisão local de 28/12/2026. Substitui a recomendação anterior de atribuir uma equipe ou identificar o atendente por resposta. A Fila usa open com assignee_id nulo. A Sofia também deixa team_id nulo para evitar distribuição automática. Pending pertence à aba Robô.

## Contrato e recuperação

O construtor passa o nome do agente ao Processor. Para nomes terminados em _crcn, transfer_to_human usa o contexto de sessão e solicita queue_only pelo toggle_status. O CRM verifica o estado sob bloqueio, preserva responsáveis existentes, registra sofia_queue_since e mantém a etiqueta humana. Repetição não reinicia o relógio. Não há escolha de agente ou equipe. Quem assumir explicitamente retira a conversa da Fila. A devolução explícita ao robô continua disponível. Uma reabertura automática comprovada de conversa de IA sem marcador de fila mantém a recuperação anterior.

## Monitor

O prazo padrão de 10 minutos começa na entrada registrada. O sinal queue_overdue não distribui nem reenvia mensagens. Casos antigos sem marcador usam o horário de entrada de mensagem disponível como aproximação. Erros de envio, quarentena e conflitos de etiquetas continuam independentes da espera.

## Homologação isolada

325 exemplos Rails, 6 jornadas HTTP locais, 14 testes do Processor, 21 verificações de monitor e prompts e 17 testes das abas e filtros do frontend. Total de 383 sem falhas. Foram testados também distribuição automática habilitada, regras atrasadas, repetição, resposta terminal única, nova entrada, tomada manual e tentativa tardia após a tomada. Os testes de interface usaram a cópia 3d3d42a1 com os mesmos arquivos de abas e filtros de ba51011a.

A integração usou dados sintéticos, PostgreSQL e Redis locais, ferramenta ADK e runtime local com geração simulada. Os candidatos privados dos prompts foram regenerados. Não foi repetido o ensaio com modelos externos nem feita validação visual em uma instalação publicada. Nenhuma alteração de produção. Antes de promoção verificar nomes dos agentes, compatibilidade do CRM antes do Processor e versão do monitor. Não migrar nem reproduzir conversas históricas automaticamente.
