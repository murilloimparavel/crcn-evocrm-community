---
name: evocrm-publicar
description: Publicar alterações do EvoCRM com validação de origem, imagens e ambiente de destino. Use para preparar ou executar publicação de um módulo, release coordenada, deploy ou repull no Coolify.
---

# Publicar EvoCRM CRCN

Use esta skill para levar uma alteração autorizada até o ambiente solicitado, confirmar qual artefato foi publicado e verificar o serviço. Diferencie publicação de imagem, atualização de container e release coordenada da stack.

## Limites do projeto

- Leia o `AGENTS.md` e os documentos operacionais atuais antes de qualquer operação remota. Este agregador mantém Compose, workflows, documentação e integração; código de aplicação pertence ao repositório do módulo.
- Antes de Git remoto em um módulo, confira `git remote -v`. Só use os repositórios `murilloimparavel` listados no `README.md`. Não use `upstream`, não opere em `evolution-foundation/*` e não avance gitlinks em lote.
- Não publique, crie releases, faça deploy, altere Coolify ou force repull sem pedido explícito para a ação e o destino. Uma autorização anterior vale somente para o escopo que ela descreveu.
- Não altere `.env`, secrets, volumes ou dados de produção como parte de uma publicação rotineira. Nunca revele tokens, valores de ambiente, logs com dados pessoais ou arquivos privados.

## Descobrir o fluxo aplicável

1. Identifique componente, repositório de origem, branch/commit, ambiente e ação pedida. Confira `git status`, diff, branch e remote sem descartar mudanças locais. Se o checkout estiver sujo ou tiver configuração Git anormal, preserve o estado e use um worktree limpo quando necessário.
2. Leia o workflow que constrói a imagem e o workflow de deploy correspondente. Push, publicação de imagem, mudança de gitlink, release e ativação do container são etapas diferentes. Não presuma deploy automático.
3. Para detalhes da instância `vps-caldas`, use `.codex/skills/coolify-caldas/SKILL.md`. Confirme o UUID e o serviço específico antes de qualquer escrita. Não confunda a aplicação isolada `sofia-central-frontend` com a stack EvoCRM do agregador.

### Acessar VPS e Coolify

- `vps-caldas` é um alias SSH definido no ambiente autenticado do host. Use `ssh vps-caldas` para abrir uma sessão ou execute um comando remoto entre aspas. Não copie chave privada nem substitua esse alias por IP/usuário presumidos.
- Para confirmar acesso sem abrir shell: `ssh -o BatchMode=yes -o ConnectTimeout=10 vps-caldas 'hostname'`. Se falhar, pare e reporte o problema de conectividade/autenticação; não procure nem imprima chaves.
- Use SSH para consultar Docker e arquivos operacionais autorizados. Prefira saída limitada com `docker ps`, `docker service ls`, `docker inspect --format` ou `docker service inspect --format`. Não despeje `docker inspect` completo, `docker compose config` renderizado, arquivos `.env` ou logs amplos, pois podem conter segredos ou dados de clientes.
- A skill `coolify-caldas` é o runbook operacional local em `.codex/skills/coolify-caldas/SKILL.md`. Ela documenta a API REST do painel `https://cy.caldasindica.com` e como usar SSH. Não é um binário nem deve ser interpretada como autorização para escrever.
- Para ler a API Coolify, carregue `COOLIFY_API_KEY` e `COOLIFY_BASE_URL` do `.env` privado em um cliente que os consuma sem imprimir valores. Use `Authorization: Bearer` e filtre a resposta para os campos necessários. Nunca coloque o token em argumentos, no histórico do shell ou na resposta.
- Para Compose gerenciado pelo Coolify, confirme primeiro o service UUID e leia a configuração por API/UI. O Compose efetivo pode estar em `/data/coolify/services/<service-uuid>/docker-compose.yml`; trate-o como gerado pelo Coolify. Não edite esse arquivo diretamente por SSH, pois a alteração pode divergir do estado salvo no painel ou ser sobrescrita.

### Qual Compose está em uso

- `docker-compose.yml` é o ambiente local de desenvolvimento: constrói serviços a partir dos submódulos e usa `.env` local. Validar sua sintaxe com `docker compose config --quiet` não publica nem altera produção.
- O recurso EvoCRM observado em produção é um Service Compose do Coolify, não uma Application vinculada automaticamente ao Git. O Compose efetivo guardado pelo Coolify pode divergir de ambos os arquivos locais. Inspecione Coolify e containers reais antes de concluir qual stack ou imagem está ativa.
- `docker compose` atua no projeto/contexto Docker selecionado; não use comandos locais esperando que alterem o Coolify. `docker stack deploy` altera uma stack Swarm e não é equivalente ao redeploy de um único serviço Coolify.
- Antes de qualquer escrita, confirme o modo real do recurso, imagens, volumes, redes, variáveis por nome (sem seus valores), dependências e rollback. Preserve nomes/mapeamentos de volumes e credenciais existentes.

## Publicar um módulo

- Trabalhe no repositório do módulo e confirme que o remote é o autorizado no `README.md` do agregador.
- Revise branch, diff e CI para o commit exato. Use o workflow documentado do módulo para publicar GHCR; confirme conclusão e tag/digest publicados.
- Atualizar a imagem no registry não atualiza o container. Faça o deploy/repull somente se isso foi solicitado para o ambiente identificado. Após a operação, inspecione a imagem e o estado do container e rode o health check/smoke test adequado.
- Se o módulo integrar uma release coordenada, atualize somente o gitlink explicitamente aprovado e revise `git diff --submodule=log` e a compatibilidade do Compose.

## Analisar workflows e imagens com `gh`

Execute `gh` no ambiente autenticado do host conforme o `AGENTS.md`. Confirme `gh auth status` sem mostrar token. Para o agregador, use `murilloimparavel/crcn-evocrm-community`; para um módulo, use somente o repositório `murilloimparavel` correspondente listado no README.

Inspecione execuções recentes do workflow e o SHA associado:

```bash
gh run list --repo murilloimparavel/crcn-evocrm-community --workflow auto-release.yml --limit 10
gh run view <run-id> --repo murilloimparavel/crcn-evocrm-community \
  --json name,workflowName,status,conclusion,headSha,url
```

Um run verde comprova apenas o que aquele workflow executou. Na main após o PR #14, `auto-release.yml` parte de CI concluído com sucesso em push na main, confere os gitlinks, constrói imagens por digest e executa QA em staging antes da promoção. Publicar imagens não implica deploy. Consulte o estado real da flag, do executor e de cada job antes de concluir que houve promoção.

Consulte tags e versões do pacote GHCR pelo GitHub API usando `gh` (a conta precisa de acesso `read:packages`):

```bash
gh api --paginate \
  users/murilloimparavel/packages/container/sofia-central-frontend/versions \
  --jq '.[] | {created_at, tags: .metadata.container.tags}'
```

Troque o nome do pacote pelo componente em análise. Isso confirma versões/tags conhecidas pelo registry, não que o container as esteja executando. Correlacione o `sha-...` com o SHA da release e o run que construiu a imagem. Não conclua que `latest` é a versão atual sem consultar a referência/digest no registry e no runtime.

GH CLI ajuda a consultar Actions e metadados do pacote; não inspeciona camadas nem prova sozinho o digest OCI executado. Para consultar digest e plataformas no registry, use `docker buildx imagetools inspect ghcr.io/murilloimparavel/<pacote>:<tag>` com autenticação Docker já configurada. Se for necessário confirmar o label OCI de revisão, faça pull do artefato pretendido e consulte somente `org.opencontainers.image.revision` com `docker image inspect --format`; não imprima todos os labels, ambiente ou configuração.

## Publicar a stack coordenada

### Executor seletivo e staging (agregador EvoCRM)

Use `docs/CHECKLIST-DEPLOY-SELETIVO.md` como fonte de gates e evidências para o fluxo CRM + Sidekiq + frontend. Só marque um item com evidência da execução identificada por commit/digest. Testes locais e um ensaio manual anterior não comprovam o executor/workflow atual.

- `auto-release.yml` tem dois caminhos: `workflow_dispatch` em `main` executa build/QA somente no staging; o caminho automático de CI bem-sucedido em push de `main` pode chegar aos jobs de produção, sujeitos às flags e environments. Preserve `teste` e use referências por digest.
- Staging usa `evocrm-stage-deploy` para `selective-stage`/`rehearse` e `evocrm-stage-monitor` para apenas `staging-status`. Os forced commands devem ser fixos, sem shell/TTY/forwarding, com host key fixada e sudoers limitados aos dispatchers root-owned. Confira as contas e fingerprints no host, não presuma instalação pelo código local.
- Configure chaves distintas em GitHub Environment `staging`: `STAGING_DEPLOY_EXECUTOR_KEY`, `STAGING_DEPLOY_EXECUTOR_KNOWN_HOSTS`, host/porta como vars. Nunca reutilize chave de produção, registre valores no repositório ou peça segredo no chat. Rotação autorizada para staging não autoriza IAM/S3 nem produção.
- O monitor de staging deve tratar `idle` e `cycle-in-progress` como estados normais, validar a stack ativa/heartbeat por labels fixas e emitir issues deduplicadas sem logs/dados de clientes. Teste `issues: write` e deduplicação em repositório apropriado antes de habilitar.
- O full-release carrega SHAs de origem por módulo; compare labels OCI com o gitlink correspondente, não compare todo módulo ao SHA do agregador. Exija atestado/proveniência que o build realmente fornece e manifesto imutável.
- Antes de alegar prontidão, execute no staging o workflow com artefatos reais, funcionalidade de contato duplicado, worker, backup/restore isolado, falhas injetadas e rollback. Se credenciais, host key, GHCR, issue permissions ou executor instalado faltarem, deixe o gate fechado e atualize o checklist.
- Backup no mesmo VPS com `offsite_verified=false` não satisfaz o gate de promoção que exige cópia externa. Para staging, declare claramente a limitação e não altere produção para contorná-la.

- Leia `docs/PRODUCTION-DEPLOYMENT.md`, `.github/workflows/auto-release.yml` e os scripts de `scripts/deploy/` na main atual. O PR #14 removeu `deploy-production.yml`; não use esse workflow nem suponha que ele ainda é o gate ativo.
- O workflow de release só considera CI bem-sucedido de push na main do próprio repositório. Ele verifica gitlinks, constrói e examina imagens por digest, executa QA e ensaio de rollback em staging e usa um executor SSH restrito para promoção. A promoção exige `PRODUCTION_DEPLOY_ENABLED=true`, Environment `production`, QA e gates do executor; confirme o estado atual, não presuma aprovação ou prontidão.
- O executor prevê backup verificado, drain, migrations controladas, deploy pelo Coolify, health checks, smoke test e rollback da aplicação. Não restaure o banco automaticamente. Confirme que os hooks estão instalados e ensaiados e que o resultado corresponde ao SHA candidato. O workflow `deploy-access-check.yml` comprova apenas acesso ao executor.
- O fluxo promove a stack por digests imutáveis e não faz repull isolado do CRM mantendo `latest`. Revise cada gitlink individualmente; não avance módulos em lote. Não habilite a flag para contornar falhas, nem use SSH ou API para contornar os gates da promoção coordenada.
- Na última verificação após o PR #14, a flag estava `false` e o candidato falhou por divergência entre gitlinks e main de módulos. Isso é evidência histórica: consulte novamente antes de agir.

## Repull de um módulo sem trocar a tag

- Para reconstruir o procedimento de contatos de 11/12/2026, leia `docs/DEPLOY-SELETIVO-LICOES-2026-12-11.md` quando disponível. O ensaio manual demonstrou uma opção operacional, não um executor automatizado aprovado. Confirme que o mecanismo atual está instalado e ensaiado antes de reutilizá-lo em produção.
- Preserve explicitamente quaisquer tags protegidas pelo pedido; inventarie-as antes e depois. Faça drain do Sidekiq conferindo `quiet` e `busy` sem misturar logs à saída usada na comparação. Em erro ou timeout, reconcilie o estado real e confirme que o worker voltou a consumir.

- Identifique o serviço, ambiente e escopo autorizados. Confira a configuração efetiva do Coolify e os containers, dependências, volumes, comandos de boot, migrations e imagem atual. Consulte `coolify-caldas` para acesso.
- Compare o digest atual da tag no registry com o artefato e commit solicitados. `latest` pode mudar entre o pedido e o pull; se não apontar para a versão pedida, pare e informe a divergência. Não mova a tag no registry sem autorização específica.
- O fluxo atual da main não fornece executor revisado para repull somente de CRM e Sidekiq preservando `latest`. Não use a promoção da stack como substituto. Consulte a documentação e o estado atual para verificar se esse executor foi implementado e ensaiado; caso contrário, relate a limitação e o trabalho necessário para habilitá-lo.
- Quando houver mecanismo aplicável e autorizado, confirme backup e rollback, aplique somente ao escopo solicitado, aguarde conclusão e verifique digest em execução, saúde e fluxo funcional. HTTP 2xx de aceite ou container `running` não comprova deploy saudável. Se houver falha ou resultado ambíguo, interrompa novas tentativas e siga o procedimento revisado de reconciliação e rollback.

## Relato de conclusão

Registre o componente e ambiente, repositório/branch/SHA, imagem/tag/digest, workflow e estado, resultado pós-deploy, health check e rollback disponível ou limitação. Diferencie claramente:

- **imagem publicada**: registry contém o artefato;
- **deploy solicitado**: mecanismo aceitou/iniciou a operação;
- **container atualizado**: runtime executa a referência/digest esperado;
- **serviço validado**: health check e fluxo crítico passaram.

Nunca declare sucesso com base apenas em push, workflow enfileirado, resposta 2xx ou tag configurada.
