# Publicação gradual da Sofia

O timer evocrm-drive-backup.timer continua diário. A publicação não inicia transferências ao Drive. Monitorar separadamente o último recibo externo e a cota compartilhada.

Para habilitar a política selective_backup_policy igual a daily-offsite-local-restore, instalar release-safety.py e backup-restore.sh junto com os executores no diretório bin protegido. Rodar release-safety.py como root antes da janela se não houver restauração local válida. Exigir comprovante privado, mesma instância PostgreSQL, idade de até 24 horas e SHA-256 íntegro. O comprovante é reutilizável entre as duas fases. A cópia local não protege contra perda do host ou dos arquivos de mídia. Mudanças de esquema e volumes ficam fora deste fluxo.

A promoção manual exige staging da main atual. Para o hotfix c08b6bd do EvoAuth, conferir a evidência do ensaio isolado e definir approved_auth no host com a referência imutável homologada. Selecionar auth primeiro. O executor exige a imagem anterior 398bdeba nos dois serviços, drena só o worker de autenticação e verifica saúde, banco, Redis, gateway e rejeição do perfil sem sessão. A fase integrated exige o par atualizado e promove os cinco serviços do manifesto. Uma nova versão de Auth exige nova homologação e atualização das referências aprovadas.

Em falha ambígua interromper e reconciliar o Coolify e os contêineres antes de repetir. Usar a configuração anterior salva em arquivo privado para rollback de aplicação. Nunca restaurar o banco automaticamente.
