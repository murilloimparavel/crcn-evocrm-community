---
name: evocrm-publicar
description: Preparar, acompanhar e validar publicações do EvoCRM via GitHub Actions e executor restrito na VPS. Use para releases de módulos, staging, deploy coordenado, rollback e diagnóstico de workflows.
---

# Publicar EvoCRM CRCN

Use esta skill para preparar e verificar publicações do EvoCRM. O fluxo inicial automatizado valida CRM e frontend em staging depois de CI verde na `main`. O executor faz um ciclo isolado de QA e rollback e encerra os serviços de ensaio. Esse fluxo não publica em produção nem deixa um site de staging permanentemente disponível.

## 1. Definir o escopo e preparar a mudança

- Identifique os módulos, serviço, ambiente, comportamento esperado e autorização. `staging` é o destino padrão para ensaios. Produção exige pedido explícito para produção.
- Leia `AGENTS.md`, esta skill, `docs/CHECKLIST-DEPLOY-SELETIVO.md`, `docs/PRODUCTION-DEPLOYMENT.md`, o workflow atual e os scripts correspondentes. Revalide os estados remotos; notas históricas não demonstram o estado atual.
- Confira `git status`, diff, branch e remote. Preserve mudanças existentes; use worktree limpo quando necessário. Não inclua `.env`, segredos, dados de clientes, dumps ou snapshots.
- Código de aplicação pertence ao repositório do módulo. No agregador, altere workflows, Compose, scripts operacionais, documentação e integração. Antes de qualquer Git remoto em módulo, confirme o remote autorizado em `README.md`; opere somente em `murilloimparavel`, sem `upstream` ou `evolution-foundation/*`.
- Revise cada gitlink individualmente. Nunca avance módulos em lote. Confirme o SHA do gitlink, checks do módulo e alterações incluídas desde a versão anterior.
- Para uma mudança maior, converta o escopo em work item/weight do agente de codificação: registre objetivo, arquivos/módulos, critérios de aceite, checks, riscos, gates e evidências. Aguarde a implementação e revisão terminarem; a weight organiza trabalho, mas não aprova deploy nem substitui CI, staging ou autorização.
- Se a mudança for somente frontend, valide localmente build, testes e navegação nos fluxos afetados. Não invente uma URL de staging: confirme no Coolify/VPS se existe endpoint público para o frontend de staging. Se não existir, documente que a navegação foi validada localmente e que no VPS foram verificadas imagem, health e integração disponível. Não use produção como ambiente de teste.

## 2. Escolher o fluxo

Consulte `.github/workflows/auto-release.yml` e confirme os gatilhos atuais antes de agir.

- **Fluxo inicial automático:** CI bem-sucedido de um push em `main` aciona `Main release candidate`. Ele valida os gitlinks fixados no agregador, constrói apenas CRM e frontend com tags de execução únicas e digests imutáveis, executa scan e ciclo isolado no staging, verifica QA/contrato/rollback e confirma que o ambiente foi limpo. O job não exige que os gitlinks sejam iguais às branches `main` dos módulos.
- Antes do ensaio, confirme que os gitlinks de CRM e frontend contêm a funcionalidade solicitada. Um pipeline verde com SHAs antigos valida a automação e o comportamento daqueles SHAs, não código mais novo que ainda não foi aprovado no agregador.
- **Ensaio manual:** `workflow_dispatch` é aceito apenas na `main` e roda o mesmo caminho staging-only.
- Esse workflow não possui job de promoção nem usa credenciais de produção. Um resultado verde significa que o ciclo de staging e rollback passou; não significa que CRM/frontend ficaram no ar para navegação contínua nem que houve deploy em produção.
- Para deploy permanente ou produção, não reutilize esse ensaio como se fosse promoção. Consulte documentação atualizada e exija fluxo próprio, autorização explícita e validação do estado real.
- Não avance gitlinks como correção automática de falha. Revise individualmente a origem e o conteúdo de cada novo SHA antes de alterar o agregador.
- Não mova tags como `teste` ou `latest` sem instrução explícita. Prefira digests imutáveis. Registre e confira tags protegidas antes e depois quando o pedido incluir preservá-las.

## 3. Disparar e acompanhar pelo GH CLI

Execute `gh` no host autenticado segundo o `AGENTS.md`; nunca imprima tokens. Confirme repositório, branch e SHA antes do disparo.

```bash
gh auth status
gh workflow list --repo murilloimparavel/crcn-evocrm-community
gh run list --repo murilloimparavel/crcn-evocrm-community --workflow auto-release.yml --limit 10
```

Para ensaio manual, confira que `main` contém o commit desejado e dispare somente o workflow/documentado input vigente:

```bash
gh workflow run auto-release.yml --repo murilloimparavel/crcn-evocrm-community --ref main
gh run list --repo murilloimparavel/crcn-evocrm-community --workflow auto-release.yml --limit 5
gh run watch <run-id> --repo murilloimparavel/crcn-evocrm-community --exit-status
gh run view <run-id> --repo murilloimparavel/crcn-evocrm-community \
  --json name,workflowName,status,conclusion,headSha,url,jobs
```

Use `gh run watch` ou consulta periódica até `completed`; não declare sucesso enquanto estiver `queued` ou `in_progress`. Se falhar, inspecione os jobs e logs relevantes com `gh run view <run-id> --log-failed`, filtrando e resumindo sem copiar segredos, tokens, variáveis ou dados pessoais. Se a API de logs estiver indisponível, consulte os jobs individualmente. Não repita uma execução ambígua antes de verificar se o executor está ocupado ou se a operação anterior alterou o estado.

Verifique explicitamente:

1. O run usou o SHA esperado e o evento/branch autorizado.
2. CI, testes, build, scan e proveniência passaram; os jobs necessários não foram ignorados inesperadamente.
3. As imagens publicadas têm digests imutáveis e revisões de origem iguais aos gitlinks aprovados individualmente.
4. `qa-on-vps` concluiu o ciclo staging-only, QA de contrato, rollback ensaiado e limpeza, com recibo vinculado ao hash do manifesto.
5. O estado final read-only do staging é `idle` e saudável. Isso confirma a limpeza após o ciclo, não disponibilidade contínua.
6. O workflow de falha/issues terminou; uma issue é alerta para investigação, não prova de rollback ou recuperação.

## 4. Validar a VPS e o Coolify

- Para a VPS `vps-caldas`, siga `.codex/skills/coolify-caldas/SKILL.md`. Confirme alias, host, serviço/UUID e ambiente antes de consultar ou escrever. Não adivinhe URL, UUID, usuário ou serviço.
- Para status sem segredos, consulte o workflow de monitoramento ou, via SSH read-only, `sudo -n /usr/local/sbin/evocrm-staging-status-dispatch`. A resposta esperada após o ensaio é `idle/healthy`. A conta monitor possui chave e forced command próprios; não use essa chave para deploy.
- Valide status do ciclo, serviços esperados, health, heartbeat do Sidekiq, versão/digest em execução, recibo atual e limpeza do staging ao final. `idle` é o estado esperado depois do ensaio; `cycle-in-progress` requer aguardar e consultar novamente.
- Não despeje `.env`, `docker inspect` completo, `docker compose config` renderizado ou logs amplos. Limite a leitura a nomes de variáveis, labels, IDs/digests, status e linhas estritamente necessárias.
- O ciclo atual encerra os containers de ensaio. Para uma mudança de frontend, valide localmente build, testes e navegação nos fluxos afetados; o ciclo staging valida a imagem e o contrato técnico. Não afirme navegação browser em staging a menos que exista um ambiente separado, ativo e com URL confirmada. Nunca use produção como substituto.

## 5. Regras de segurança e gates

- Não faça deploy, release, repull, alteração no Coolify ou promoção sem autorização explícita para o ambiente. Autorização para staging não autoriza produção, IAM/S3 ou alteração de tags.
- Não contorne flags, Environments, executor, lock, pinning de host key ou validações. Se um gate falhar, preserve o estado e explique a causa com evidência.
- Confirme backup recente, checksum, restauração isolada e adequação ao candidato. Backup `same_vps=true` com `offsite_verified=false` não satisfaz gate que exija cópia externa. Não restaure banco automaticamente durante rollback de aplicação.
- Resultado parcial, timeout, perda de conexão ou divergência de estado exige reconciliação read-only. Pare novas tentativas até determinar o estado real. Rollback de imagem só pelo procedimento aprovado; não reverta esquema/dados sem procedimento específico.
- Para produção, o workflow deve exigir o Environment/gates atuais, backup verificável, staging aprovado para o mesmo manifesto/digest, baseline saudável, migration compatibility, health e smoke. Uma autorização anterior limitada a staging não vale para produção.
- A criação de issue deve ser deduplicada e conter apenas run, commit, fase e estado sanitizado. Nunca inclua logs brutos, dados de clientes ou segredos.

## 6. Relatar e atualizar evidências

Registre no checklist o SHA do agregador, revisões de cada módulo, run URL/ID, digests, resultado por fase, recibo/manifesto, status observado na VPS, validações locais de frontend, backup/rollback e tags preservadas. Marque apenas itens comprovados naquela execução; separe evidências históricas das atuais.

No resumo final, diferencie:

- **CI validado:** checks do SHA passaram.
- **imagem publicada:** registry contém o artefato imutável.
- **staging validado:** executor confirmou manifesto, QA e rollback no ambiente isolado.
- **produção promovida:** executor concluiu e versão/digest em execução foram verificados.
- **serviço funcional:** smoke/fluxo crítico e health passaram.

Não chame um estado de deploy concluído apenas porque houve push, run verde parcial, workflow enfileirado, HTTP 2xx, imagem publicada ou container `running`. Se a navegação do frontend não pôde ser testada por falta de URL de staging, diga isso explicitamente.
