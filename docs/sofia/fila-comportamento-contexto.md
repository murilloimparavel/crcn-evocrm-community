# Sofia | Homologação da fila e avaliação de contexto

## Evidência de 28/12/2026

Foram 20 entradas iniciais e dez continuações. O OpenRouter informou US$ 0,02198 para 27 chamadas ao DeepSeek V4.1 Flash e três ao Gemini 3.5 Flash Lite. As chamadas usaram os textos locais e dados sintéticos, contratos reduzidos e ferramentas simuladas. Um subprocesso temporário do Processor na VPS usou a integração existente com transação de leitura. Nenhuma sessão de cliente, gravação no CRM de produção ou envio externo de mensagens. As chamadas ao provedor geram consumo. A experiência não replica integralmente o runner de produção.

Oito situações de pós-venda solicitaram a fila uma vez, sem indicar pessoa ou equipe. Sete sucessos simulados resultaram em texto de entrada na fila. Uma recusa gerou aviso de falha. Duas delegações do Booking voltaram ao pós-venda que pediu fila. Houve três roteamentos corretos na orquestradora. Cinco controles de ausência de vínculo, intervenção anterior ou pagamento concluído evitaram transferência e checkout. A pré-reserva elegível preservou o fluxo do Booking e a URL sintética. Não há estimativa de confiabilidade estatística.

Em duas decisões reais, confirmação curta e retorno com histórico longo, os argumentos foram passados ao ToolBuilder e à ferramenta ADK contra Rails, PostgreSQL, Redis e runtime locais. A suíte HTTP passou seis exemplos em cada execução, incluindo repetição, ausência de atendente e equipe, nova entrada e devolução explícita. A resposta textual do modelo veio de retorno simulado. A comunicação com WhatsApp não foi testada.

Ressalvas comerciais. Uma saída indicou que a conversa já estava com a equipe, embora apenas em fila. Outra sugeriu orientação futura sem vínculo no CRM. Recomenda-se renderizar a confirmação a partir do estado verificado. Exemplo de confirmação de fila: “Sua conversa entrou na fila de atendimento humano para conferência do pagamento.” Nunca afirmar atendimento iniciado antes de uma tomada real.

## Janela e qualidade

Tokens de entrada por chamada inicial, incluindo ferramentas e histórico de teste: Gemini 2.450 a 2.452, Booking 5.447 a 5.503, pós-venda curto 9.373 a 9.436. Nos pares com 160 mensagens sintéticas adicionais foram 13.956 e 13.996. Pico incluindo continuações de 14.157. Nenhum término por limite. O catálogo https://openrouter.ai/api/v1/models indicou 1.048.576 para ambos. O teste não mediu o limite efetivo da aplicação nem provou retenção em conversas reais. O histórico adicional era repetitivo e a pergunta relevante permaneceu no fim.

## Plano proposto, sem implementação

1. Medir por agente e turno os tokens efetivos de instrução, ferramentas, memória, histórico e retorno, latência, custo, encerramento por limite, duplicações e encaminhamentos corretos. Registrar identificadores de versão sem texto de cliente. Conferir a composição no Processor em src/services/adk/agents/llm_agent_builder.py e src/services/adk/runners/standard_runner.py. A recuperação tem limites próprios e não substitui um orçamento geral.
2. Separar no banco uma política comum obrigatória, módulos de especialidade e modelos de resposta com versão, prioridade e dependências. No painel, oferecer edição por assunto, comparação, prévia do texto compilado, tokens estimados, testes e reversão. Começar compilando o mesmo texto e exigir equivalência antes de selecionar blocos. Manter a leitura do campo instruction para compatibilidade.
3. Manter vínculo, reserva atual, reconhecimento, estado financeiro, elegibilidade e fila em estado estruturado com origem e validade. Revalidar ações no backend. Preservar histórico original e resumir eventos antigos sem substituir fatos transacionais. Comparar a seleção modular com a versão integral em sessões isoladas. Variar posição da informação, pedidos simultâneos, mudança de reserva, falhas e dados contraditórios. Bloquear promoção por atribuição automática, confirmação indevida ou link não autorizado.
4. Avaliar grafo apenas se a recuperação de relações entre imóveis, canais, políticas e exceções falhar nos testes. Comparar contra consultas relacionais e seleção por metadados. Exigir ganho medido que compense manutenção, custo e latência.

Referências: https://adk.dev/context/compaction/ e https://arxiv.org/abs/2307.03172. Confirmar recursos compatíveis com a versão instalada antes de habilitá-los.
