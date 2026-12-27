> Registro histórico. O procedimento vigente para esta revisão está em [Governança e reconciliação](ENTREGA-1.md). O fluxo isolado de atualização do CRM foi retirado.

# Checklist: deploy seletivo e monitoramento EvoCRM

Histórico do plano amplo iniciado em 11/12/2026. Em 12/12/2026, o escopo inicial foi simplificado: automatizar build e ensaio efêmero de CRM + frontend somente no staging. Este checklist mais amplo ainda contém etapas futuras e evidências históricas; caixas antigas não significam que o novo workflow já passou no GitHub.

## Fluxo inicial simplificado (12/12/2026)

- [x] Configurar no branch o gatilho após CI verde de push em `main`; dispatch manual limitado a `main`.
- [x] Configurar no branch build somente de CRM e frontend pelos gitlinks imutáveis, sem exigir alinhamento em lote com `main` dos módulos.
- [x] Configurar no branch tags únicas e digests; não mover `teste` ou `latest`.
- [x] Configurar no branch ciclo de QA e rollback apenas no staging, conferindo recibo do manifesto e estado final `idle/healthy`.
- [x] Remover do workflow inicial jobs e credenciais de produção.
- [ ] Esses ajustes ainda precisam passar PR/CI e ser integrados antes de ativarem o gatilho.
- [ ] Revisar gitlinks de CRM e frontend para confirmar que contêm a funcionalidade de contato duplicado. Os SHAs atuais precedem as alterações merged nos repositórios dos módulos; o primeiro ensaio do fluxo não valida essa funcionalidade.
- [ ] Passar CI do PR que contém a simplificação.
- [ ] Fazer merge do workflow aprovado e observar a execução automática disparada pelo CI da `main`.
- [ ] Confirmar recibo real no VPS, CRM/frontend testados, rollback e limpeza do staging.
- [ ] Se for necessário navegar pelo frontend no browser, provisionar uma URL de staging persistente separada. O ensaio atual encerra containers e não fornece essa URL.

Produção fica fora do fluxo inicial. A criação de um caminho de produção será uma etapa posterior, com implementação, revisão e autorização próprias.

## 1. Estado e decisões

- [x] Identificados os serviços alvo e repositórios autorizados `murilloimparavel`.
- [x] Identificados os fluxos existentes: release coordenada por `auto-release.yml` e repull manual de CRM/Sidekiq por `crm-repull.yml`.
- [x] Revalidação histórica de 11/12: `enabled=false`, `baseline_approved=false` e flags de repull ausentes na VPS. Revalidar antes de qualquer operação, pois o estado pode mudar. Não ativar até concluir os gates abaixo.
- [x] Preservar alterações pré-existentes e trabalhar no checkout isolado `contatos-deploy`.
- [x] Definir o gatilho automático: CI bem-sucedido de push em `main` constrói imagens e ensaia staging; `workflow_dispatch` manual é restrito a `main` e nunca promove produção. Os SHAs são correlacionados ao evento e cada tentativa tem tag de imagem única. Contratos locais cobrem o gate; a workflow ainda não foi publicada/executada.
- [ ] Definir política de tags por release. Preservar `teste` quando exigido, registrar valor anterior/posterior e resolver corrida com outras publicações.
- [ ] Documentar limites, responsáveis, recuperação de incidentes, retenção e janela de indisponibilidade.

## 2. Origem e CI

- [x] Manifesto local exige SHA e digest completos para CRM e frontend e rejeita campos extras. Testes locais passaram.
- [x] Função local monta mapa de staging substituindo somente CRM, Sidekiq e frontend; cinco testes passaram nesta auditoria.
- [x] Gate local de evidências rejeita backup sem restore/offsite frescos e staging/rollback ligados ao hash do manifesto; testes de correspondência e rejeição passaram.
- [ ] Vincular manifesto a imagens dos repositórios corretos, comprovar SHA/digest e proveniência, validar assinatura ou atestação disponível e rejeitar candidato obsoleto.
- [ ] Integrar build, testes e análise de segurança dos dois módulos; bloquear promoção se um check exigido falhar ou estiver ausente.
- [ ] Implementar gatilho de push confiável e acionamento pela skill com o mesmo contrato e os mesmos gates; serializar releases sem cancelar execução em curso.
- [ ] Revisar permissões mínimas do GitHub Actions, proteção de branch, environment e acesso da conta gratuita.

## 3. Executor restrito na VPS

- [x] Executor existente de CRM/Sidekiq possui lock, verificação de digest, hooks e estado de reconciliação; 11 testes locais passaram nesta auditoria.
- [x] Probe somente leitura identifica os image IDs ativos de CRM, Sidekiq e frontend, detecta divergência CRM/worker, foi instalado no dispatcher restrito e passou em teste real na VPS.
- [x] Implementar localmente executor conjunto e conectar o manifesto; imagens, serviços e entrada são allowlisted, limitada e imutável. Teste negativo via SSH rejeitou manifesto extra antes de iniciar o ciclo.
- [x] Instalar em staging os dispatchers e módulos necessários como root:root, modo 0700, mantendo cópia anterior root-only. Executor full-release usa config/lock/resultados dentro de staging e não lê a config de produção no modo `--rehearse`.
- [x] A auditoria de conversa, arquivos de configuração versionados e 1.876 blobs locais não encontrou credencial operacional literal. O GitHub Secret Scanning está desabilitado; isso limita a evidência da plataforma, mas a verificação manual do histórico local não encontrou chaves/tokens. O único valor com formato `ApiKey` encontrado era uma fixture explícita de teste. Não havia chave anterior nas contas staging porque elas não existiam.
- [x] Criadas chaves novas, distintas e somente para `evocrm-stage-deploy` e `evocrm-stage-monitor`, cadastradas como secrets no Environment GitHub `staging`; host/porta `vps.caldasindica.com:2244` e host key estão fixados. Os valores privados não foram registrados no chat ou repositório; as cópias locais temporárias serão removidas após a validação.
- [x] Contas de sistema separadas sem senha e sem grupo Docker; `authorized_keys` limita cada chave a um forced command com `restrict`. Regras sudoers permitem apenas `selective-stage`/`rehearse` ou leitura `staging-status`; `visudo -c` passou. Comando fora da allowlist foi recusado.
- [x] Fingerprint ED25519 do host conferido com a chave obtida por `ssh-keyscan`; `StrictHostKeyChecking=yes` passou nos testes de conexão.
- [ ] Detectar drift de Compose, versão ativa, tags, serviços e execução concorrente antes e durante a operação.
- [ ] Preservar referências anteriores e registrar SHA, digests, IDs, fases, horários e resultados sem segredos.
- [x] Implementar hooks seletivos de drain e retomada limitados ao CRM Sidekiq; testes locais comprovam que auth Sidekiq fica fora do alvo. Smoke/readiness existe no executor, mas ainda não foi instalado nem ensaiado como parte do executor seletivo.
- [x] Criar localmente um status de staging somente leitura baseado nos labels reais do Compose, que reconhece estado ocioso/ciclo sob lock e verifica stack ativa, health e heartbeat do worker; testes unitários cobrem ocioso, ciclo, stack parcial, labels inválidos e divergência CRM/worker.
- [x] Instalar o dispatcher/status de staging e validar ownership/modos root-only; o caminho monitor foi exercitado por SSH e reportou `idle`, `healthy=true`.
- [ ] Comprovar `quiet=true`, `busy=0`, heartbeat e recuperação em falhas parciais no staging com a mesma implementação que será instalada.
- [ ] Impedir recriação de PostgreSQL, Redis, outros serviços e volumes; verificar IDs antes/depois. Conferir entrypoints e migrations pendentes antes de iniciar.

## 4. Backup e recuperação

- [x] No deploy manual de 11/12, um backup PostgreSQL foi restaurado isoladamente e teve roundtrip MinIO verificado. Isso é evidência histórica, não backup atual para releases futuras.
- [x] Ensaio separado em staging: dump PostgreSQL recente foi restaurado em volume temporário `--network none`; restore passou para 133 tabelas base, checksum do arquivo conferiu e containers/volume temporários foram removidos. O backup compartilha o lock do ciclo e confirma a identidade do container de origem; arquivo/recibo ficaram `root:root` 0600 em diretório 0700. O banco de staging voltou parado. Evidência local do VPS, não cobre offsite nem backup vinculado a um candidato.
- [ ] Automatizar backup recente e restore isolado, validar integridade, tamanho, data, identidade do banco e vínculo ao candidato; falha deve bloquear promoção.
- [ ] Cobrir storage e volumes relevantes para cada release; validar restauração sem sobrescrever produção.
- [ ] Definir e comprovar cópia externa, criptografia, retenção, acesso e teste de restauração periódico. O backup histórico ficava na mesma VPS.
- [ ] Definir compatibilidade de schema para versão anterior; não restaurar banco automaticamente em rollback de aplicação.

## 5. Staging e rollback

- [x] Em 11/12, ensaio manual seletivo no staging validou troca dos três serviços, preservação dos datastores e retorno saudável à base. Isso não testa o executor futuro.
- [x] Integrar ao executor o ciclo de staging isolado, com rede, volumes e dados sintéticos próprios; vincular recibos ao manifesto e à execução, evitando recibos antigos. Após rotação autorizada somente em staging e correção do marcador de migrações/identificação de containers, o ciclo real passou integralmente.
- [x] Testes locais focados da interface de duplicidade e serviço frontend passaram (13 testes), incluindo aviso persistente, dispensa por X, navegação ao contato e preservação do formulário.
- [ ] Validar API Rails de duplicidade e frontend em staging com a mesma imagem candidata; os gitlinks atuais ainda não incluem os commits conhecidos da melhoria e precisam de revisão isolada antes desse teste.
- [ ] Ensaiar o mesmo código e hooks que serão instalados, com imagem candidata e anterior, saúde estável, contrato API, funcionalidade de criação de contato/duplicidade e worker.
- [ ] Forçar falhas confirmadas de frontend, CRM e smoke e comprovar rollback dos três serviços e retomada do worker.
- [ ] Ensaiar timeout, falha parcial, perda de conexão, interrupção, drift e concorrência; resultado ambíguo deve exigir reconciliação sem rollback cego.
- [x] Ensaio de sucesso terminou com staging parado e datastores preservados, conforme recibo real da VPS.
- [ ] Repetir a verificação de parada e preservação dos datastores após falha injetada no staging.

## 6. Monitoramento e issues

- [x] Existe workflow local para issue de falha de workflows; YAML foi carregado localmente. Ainda não foi integrado nem executado no GitHub.
- [x] Implementar localmente monitor separado de staging, opt-in, com usuário/chave read-only próprios, status que trata ciclo/idle como normal, três falhas consecutivas antes do alerta e issue deduplicada sem logs nem dados de clientes; contrato e testes unitários passam. O usuário/dispatcher ainda não foram instalados na VPS nem executados pelo GitHub Actions.
- [ ] Validar criação/deduplicação de issue por uma execução real do GitHub Actions; a workflow agora aceita dispatch manual read-only e a permissão `issues: write` está declarada, mas o código ainda não foi publicado/executado no Actions.
- [ ] Implementar monitoramento de disponibilidade, health e fluxos críticos após deploy e continuamente; definir limiares e duração para evitar alertas transitórios.
- [ ] Associar incidente à versão efetivamente em execução; agrupar recorrências, evitar duplicação e definir atualização e resolução da issue.
- [ ] Sanitizar mensagens e impedir exposição de dados de clientes, logs, credenciais e configurações privadas. Planejar alerta alternativo caso GitHub ou VPS esteja indisponível.
- [ ] Testar falha sintética em staging até a criação e deduplicação da issue em repositório apropriado.

## 7. Revisão, ensaio e ativação

- [ ] Revisar código, segurança e conformidade com escopo; executar testes automatizados, build e checks do commit exato.
- [ ] Executar ensaio real na VPS, somente no staging, com backup/restore, promoção, falhas, rollback, monitoramento e evidências vinculadas ao candidato.
- [ ] Conferir que código e hooks instalados correspondem ao commit testado e que o rollback operacional está documentado.
- [ ] Revisar todos os gates, versão anterior, backup, saúde, tags protegidas e plano de resposta; habilitar fluxo somente depois de todos os itens necessários passarem.
- [ ] Na primeira execução autorizada, acompanhar até estado terminal, verificar digests, saúde pública e interna, fluxo funcional e tags; registrar resultado e monitorar estabilidade.

## Evidências e limitações

- Em 11/12, os testes focados `ContactFormPage.duplicate.spec.tsx` e `contactsService.createContact.spec.ts` passaram localmente (13 testes): aviso acessível persistente, foco/scroll, X para dispensar, links para contatos distintos e preservação dos dados do formulário. Isso foi executado no frontend local com alterações não commitadas, não prova a imagem candidata nem a jornada real no staging. O teste de request Rails para contatos não iniciou neste Mac: falta Bundler 2.5.11 requerido pelo lockfile (Ruby disponível é 2.6) e não há Docker local; não foi conectado a banco real.
- Em 11/12, o executor seletivo instalado na VPS concluiu um ciclo real com os digests CRM/frontend do manifesto: migrações isoladas, estabilidade de saúde dos serviços, contrato CRM sem rotas removidas (609 antes e depois), retorno à baseline saudável e parada do staging. O recibo novo correspondeu ao hash do candidato e ao manifesto (`qa_passed`, `contract_qa_passed`, `rollback_rehearsed`, `stopped` verdadeiros). O probe do bot runtime foi explicitamente marcado como fora do escopo porque o runtime não é alterado por esta release; o ciclo não valida funcionalidade de criação de contato nem falhas injetadas.
- O ciclo acima foi uma execução anterior do ciclo isolado, não prova de que os dispatchers/workflow revisados neste checkout estejam instalados. O backup/restore de 11/12 é uma evidência separada e não está ligado a um candidato atual.
- Ensaio após rotação em 11/12, inicialmente reprovado e corrigido antes de aprovação: foram encontrados e corrigidos o marcador de migrações gravado no volume legado, a identificação de containers pelo nome antigo, a comparação de baseline usando a imagem candidata e o retorno usando Compose sem rede isolada. No ensaio terminal, baseline e candidata executaram separadamente com a mesma rede/volumes internos, as quatro migrações passaram, todos os serviços ficaram saudáveis nas duas versões, contrato CRM manteve 609 rotas (zero removidas), retorno à baseline ficou saudável e os containers foram parados. O recibo `cycle-result.json` teve `qa_passed`, `contract_qa_passed`, `rollback_rehearsed` e `stopped` verdadeiros; os hashes do candidato e manifesto coincidiram com os arquivos atuais. O probe do bot runtime permanece explicitamente fora de escopo desta release.
- O probe de runtime original, quando executado contra a imagem de baseline (revisão `ebbef0a`), falhou no burst sintético e confirmou a entrega de somente uma das três mensagens. A falha foi mantida registrada; não foi convertida em gate positivo para o deploy seletivo CRM/frontend.
- O backup disponível foi restaurado e validado localmente, porém continua `offsite_verified=false`. A VPS não tem AWS CLI nem credenciais no provider boto3. A política IAM aponta para um bucket S3 de recuperação, mas upload e restauração desse destino não foram executados.

- `scripts/deploy/selective-request.py` e `tests/deploy/test_selective_request.py` são arquivos locais ainda não integrados.
- Histórico de 11/12: `scripts/deploy/selective-status.py` e `scripts/deploy/production-dispatch.py` foram descritos como instalados no dispatcher restrito; a chamada real reportou CRM/Sidekiq saudáveis e frontend ativo com o image ID esperado. Essa instalação não abrange os dispatchers e monitor de staging acrescentados nesta continuação; confirmar estado atual diretamente no host antes de reutilizar.
- `.github/workflows/deploy-failure-issue.yml` é local e não comprova criação de issue ou monitoramento de serviços.
- Em 11/12, `auto-release.yml` foi atualizado localmente para criar o manifesto seletivo a partir dos artefatos de imagem imutáveis CRM/frontend e executar staging/rollback antes do ensaio full-release. Testes de contrato do YAML passam; o workflow ainda não foi enviado/executado no GitHub. O host aceita agora os repositórios `crcn-release-*` por digest, mas a nova integração precisa de um artifact real do Actions para validação end-to-end.
- O job `qa-on-vps` agora usa exclusivamente `evocrm-stage-deploy` e secrets/vars do environment `staging`; o monitor usa usuário/chave separada `evocrm-stage-monitor` com comando read-only. A promoção continua ligada ao evento `workflow_run` e ao environment `production`; dispatch manual não pode promovê-la. As contas/forced commands/sudoers no VPS e os secrets/vars no GitHub ainda não foram configurados.
- O executor seletivo de produção exige `enabled`, `baseline_approved`, `selective_enabled`, backup offsite recente, recibo de staging por hash do manifesto, proveniência OCI, baseline saudável e status de migrations somente leitura. Seus hooks de drain/resume agora apontam exclusivamente para `evocrm_crm_sidekiq`; o executor e os hooks ainda não foram instalados nem exercitados na produção, que permanece desativada.
- Revalidação histórica de estado em 11/12: a VPS reportou `enabled=false` e `baseline_approved=false`; nenhum container do recurso de staging estava ativo, não havia imagem `crcn-release-crm/frontend` local e não havia recibo seletivo atual no host. Nenhum serviço de produção foi alterado nessa leitura.
- Ensaio de backup em staging em 11/12: o primeiro intento falhou fechado ao presumir banco `evocrm`; lemos apenas `POSTGRES_DB` do container e identificamos `evocrm_stage`, corrigimos o script staging-only, removemos o arquivo vazio e repetimos. A versão final compartilha `cycle.lock` para excluir corrida com promoção e valida o ID imutável do container de origem. Recibo validado no host: checksum do dump coincide, 133 tabelas base restauradas, `same_vps=true`, `offsite_verified=false`; nenhum writer ficou ativo, o Postgres de origem voltou parado e não restou container/volume temporário. Backup e recibo estão root-only.
- Na revisão local desta continuação, o manifesto full-release foi elevado para schema 2 com SHA de origem de cada módulo fixado pelo gitlink; o executor confere `source`, `revision` e `io.crcn.component.revision` da imagem contra o módulo correto. A versão anterior comparava os sete módulos com o SHA do agregador e impediria a promoção no staging. Após adicionar testes do dispatcher de staging e do modo `--rehearse`, `python3 -m unittest discover -s tests/deploy -q` passou com 152 testes.
- Em 11/12, a configuração de acesso SSH para staging foi instalada e validada: duas chaves distintas foram adicionadas ao GitHub Environment `staging`; o monitor leu `idle/healthy`; deploy recusou manifesto inválido; comandos não permitidos e tentativa de deploy pela chave do monitor foram recusados. `visudo -c` passou, as contas não pertencem ao grupo Docker e a host key fixada corresponde ao fingerprint ED25519 do host. Produção permaneceu desativada e o staging permaneceu sem containers ao final.
- A versão corrente do dispatcher full-release recebe config privada exclusiva do staging para `--rehearse`, usa lock e arquivos de resultado no diretório staging, sem abrir lock nem config de produção. Testes agora cobrem essa separação; o ensaio real com artefatos GitHub ainda não foi executado.
- `scripts/deploy/crm-repull-executor.py` opera somente CRM e Sidekiq. O executor coordenado existente tem contrato de stack completa e gates próprios.
- Os ensaios manuais e backup anteriores não comprovam o executor novo nem dispensam novo ensaio real antes da ativação.
