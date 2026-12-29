# Pressão no processamento da Sofia

O timer sofia-pressure.timer executa a leitura local a cada dois minutos, com janela de três minutos e até 15 mil linhas por serviço. As janelas se sobrepõem. Não some os resultados. O monitor publica somente contagens no journal da VPS. Não envia notificações externas, modifica o banco, reinicia serviços ou reprocessa mensagens.

Consultar com `journalctl -u sofia-pressure.service -o cat --since "10 minutes ago"`. A saída 1 indica alerta, 2 indica falha do próprio monitor. Investigar imediatamente um timeout de pool, erro no limitador, recusa 401 de A2A ou quarentena. Também há alerta para três 429 de histórico ou dois 503 de A2A. São limiares operacionais iniciais. O sinal INVALID_TOKEN intermediário pode ser seguido por autenticação válida. Conferir o status final e a gravação no CRM.

Verificar a idade das transações em pg_stat_activity e a concentração dos agendamentos de histórico. Distinguir entregas confirmadas, tentativas de histórico e turnos em quarentena. Não reexecutar turnos de desfecho incerto. Conferir novas mensagens públicas do bot e o status de entrega, além da saúde dos containers.

Instalação na VPS via scripts/monitoring, com sofia_pressure.py em /opt/evocrm-sofia-monitor e os dois arquivos sofia-pressure.* em /etc/systemd/system. Após validar os hashes e executar o script, usar systemctl daemon-reload e systemctl enable --now sofia-pressure.timer. Para desativar somente este monitor, usar systemctl disable --now sofia-pressure.timer. O monitor de conversas sem resposta é independente.

O arquivo sofia_delivery.sql acompanha o script no mesmo diretório. A leitura agrega os últimos 30 minutos a partir da troca do worker. Considera o último contato aceito pelo runtime em cada conversa e a primeira resposta pública da Sofia posterior a ele, excluindo follow-ups. Contabiliza envio, entrega, leitura, saída do bot e espera. Não prova causalidade por mensagem. Falha de envio ou espera acima de cinco minutos gera alerta. Um total zero indica falta de amostra.
