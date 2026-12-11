---
name: evocrm-publicar
description: Preparar, acompanhar e validar publicações do EvoCRM via GitHub Actions e executor restrito na VPS. Use para releases de módulos, staging, deploy coordenado, rollback e diagnóstico de workflows.
---

# Publicar EvoCRM CRCN

Use esta skill para conduzir uma publicação autorizada até um resultado verificável. O fluxo principal usa GitHub Actions para CI, build de imagens imutáveis e QA em staging; um executor SSH restrito na VPS executa apenas operações allowlisted. A skill deve preparar a mudança, acompanhar o run até um estado terminal e validar o ambiente real. Um push, imagem publicada ou resposta de aceite não prova que o serviço foi atualizado.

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

- **Preparar staging sem promover:** em `main`, use `workflow_dispatch` de `Main release candidate`. Esse caminho constrói artefatos e executa QA/rollback isolados no staging; não deve promover produção. É o caminho explícito para ensaio manual.
- **Fluxo automático:** um push em `main` após CI bem-sucedido pode iniciar a release coordenada. O workflow pode continuar até o job de produção se as condições e flags atuais permitirem. Antes de fazer merge/push, confira flags, Environments e autorização de produção. Não trate um push como staging-only sem verificar o YAML e as variáveis atuais.
- **Repull de um módulo ou release seletiva:** use somente o workflow e executor específicos que estejam implementados, revisados e ensaiados. Confirme o alvo exato, o digest e quais serviços serão recriados. Não substitua um fluxo seletivo por promoção da stack completa.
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
3. As imagens publicadas têm digests imutáveis e revisões de origem iguais aos gitlinks aprovados.
4. `qa-on-vps` concluiu staging, QA de contrato, rollback ensaiado e limpeza, com recibo vinculado ao hash do manifesto.
5. O job de promoção está ausente/bloqueado em um ensaio staging-only, ou concluiu sob autorização explícita de produção.
6. O workflow de falha/issues terminou; uma issue é alerta para investigação, não prova de rollback ou recuperação.

## 4. Validar a VPS e o Coolify

- Para a VPS `vps-caldas`, siga `.codex/skills/coolify-caldas/SKILL.md`. Confirme alias, host, serviço/UUID e ambiente antes de consultar ou escrever. Não adivinhe URL, UUID, usuário ou serviço.
- Para status sem segredos, consulte o workflow de monitoramento e o comando SSH somente leitura adequado (`staging-status` ou `selective-status`). As chaves de staging são separadas das de produção, com host key fixada e forced commands. Não use uma chave de monitor para deploy.
- Valide status do ciclo, serviços esperados, health, heartbeat do Sidekiq, versão/digest em execução, recibo atual e se o staging foi parado após o ensaio. `idle` pode ser saudável; um ciclo em progresso requer aguardar e consultar novamente.
- Não despeje `.env`, `docker inspect` completo, `docker compose config` renderizado ou logs amplos. Limite a leitura a nomes de variáveis, labels, IDs/digests, status e linhas estritamente necessárias.
- Para frontend, procure a URL de staging na configuração/labels do Coolify e confirme que ela aponta ao recurso isolado. Se não houver URL, não fabrique hostname nem teste a URL de produção como substituto. Valide localmente e no staging os endpoints/serviços disponíveis; registre a lacuna de navegação pública.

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
