# Pattern Index

Lookup table for all pattern files in this directory. Check here before starting any task — if a pattern exists, follow it.

<!-- This file is populated during setup (Pass 2) and updated whenever patterns are added.
     Each row maps a pattern file (or section) to its trigger — when should the agent load it?

     Format — simple (one task per file):
     | [filename.md](filename.md) | One-line description of when to use this pattern |

     Format — anchored (multi-section file, one row per task):
     | [filename.md#task-first-task](filename.md#task-first-task) | When doing the first task |
     | [filename.md#task-second-task](filename.md#task-second-task) | When doing the second task |

     Example (from a Flask API project):
     | [add-api-client.md](add-api-client.md) | Adding a new external service integration |
     | [debug-pipeline.md](debug-pipeline.md) | Diagnosing failures in the request pipeline |
     | [crud-operations.md#task-add-endpoint](crud-operations.md#task-add-endpoint) | Adding a new API route with validation |
     | [crud-operations.md#task-add-model](crud-operations.md#task-add-model) | Adding a new database model |

     Keep this table sorted alphabetically. One row per task (not per file).
     If you create a new pattern, add it here. If you delete one, remove it. -->

| Pattern | Use when |
|---------|----------|
| [acl-rfc-series.md](acl-rfc-series.md) | Navigating or extending RFC-0008–0013 build specs (designs/plans under docs/superpowers) |
| [agent-reliability-series.md](agent-reliability-series.md) | Navigating or extending RFC-0019+ agent reliability / AOS hardening (do not reuse 0016–0018) |
| [central-state-plane-series.md](central-state-plane-series.md) | Designing or implementing RFC-0015–0018 central state plane / org catalog / harness / ontology |
| [agent-coordination-acl.md](agent-coordination-acl.md) | Implementing or extending RFC-0007 ACL branch/lease/worktree/claim primitives |
| [session-worktree-coordination.md](session-worktree-coordination.md) | Isolated merge integrate/promote, safe worktree gc, and opt-in branch prefixes |
| [agent-scheduler.md](agent-scheduler.md) | Implementing or extending RFC-0012 schedule scoring, policy, CLI/MCP, and events |
| [aos-composition.md](aos-composition.md) | Implementing or operating RFC-0013 AOS status/doctor/next composition façade |
| [appconfig-path-resolution.md](appconfig-path-resolution.md) | CLI AppConfig file lookup when local metagit.config.yaml is missing; never use workspace.path as config_path |
| [atlas-local.md](atlas-local.md) | Operating or extending the repository-local Atlas semantic layer |
| [campaign-everroom-context.md](campaign-everroom-context.md) | Optional Campaign ↔ EverRoom Room association, campaign context packet, and Gateway adapter |
| [task-graph-intent.md](task-graph-intent.md) | Implementing or extending RFC-0008 task DAG + intent (CLI/MCP/events) |
| [pythonpath-import-guard.md](pythonpath-import-guard.md) | Fixing or preserving the metagit `__init__` sys.path guard against hostile PYTHONPATH |
| [cli-tui-hub.md](cli-tui-hub.md) | Adding `metagit tui`, configuration wizard flows, or `--repo` direct-open on select |
| [component-agent-profile.md](component-agent-profile.md) | Merging `agent_profile` workspace → project → repo → component (RFC-0029) |
| [component-claims.md](component-claims.md) | Optional `--component` on `claim declare|check` (RFC-0030) |
| [component-detect.md](component-detect.md) | Detect filesystem candidates and init one draft into `repos[].components[]` (RFC-0031) |
| [component-compile.md](component-compile.md) | Optional `--component` / `--depth` on `context compile` (RFC-0029) |
| [component-model.md](component-model.md) | Declaring, cataloging, or validating `repos[].components[]` (RFC-0026) |
| [component-graph.md](component-graph.md) | GraphEndpoint.component, ComponentGraphService.neighborhood, and CLI/MCP/web/Cypher graph surfaces (RFC-0028) |
| [component-resolution.md](component-resolution.md) | Path→component longest-match resolve and identity lookup (RFC-0027 ComponentResolver) |
| [context-switch.md](context-switch.md) | Implementing `metagit context switch` / `metagit_context_switch` bootstrap (pack + prompt + objective) |
| [derived-projects-skills-surface.md](derived-projects-skills-surface.md) | Creating derived surgical projects and inventorying layered skills for agents |
| [imprint-agent-map.md](imprint-agent-map.md) | Implementing parent-project imprints, the committed agent map, or web sync failure detail |
| [add-cli-command.md](add-cli-command.md) | Adding or extending a Click CLI command while keeping core logic in `src/metagit/core/*` |
| [cli-session-upstream-impact.md](cli-session-upstream-impact.md) | CLI adapters for session update, workspace state snapshot, repo impact, and upstream scan |
| [add-prompt-catalog-kind.md](add-prompt-catalog-kind.md) | Adding a new built-in `metagit prompt` kind (catalog + template + tests) |
| [add-managed-repo-search.md](add-managed-repo-search.md) | Extending or debugging managed-only repo search (CLI, MCP `metagit_repo_search`, local JSON API) |
| [add-mcp-tool.md](add-mcp-tool.md) | Adding/changing MCP tools, schemas, dispatch behavior, and runtime tests |
| [mcp-cross-project-dependencies.md](mcp-cross-project-dependencies.md) | Cross-project dependency graph MCP tool and collectors |
| [mcp-layered-resources.md](mcp-layered-resources.md) | Adding/extending MCP layered resources (catalog, map, prompts, scoped URIs) |
| [mcp-project-context.md](mcp-project-context.md) | Project context switch, session store, or workspace snapshot MCP tools |
| [metagit-web-api.md](metagit-web-api.md) | Adding or changing Pydantic models and routes for `metagit web serve` |
| [merge-orchestrator.md](merge-orchestrator.md) | Implementing or extending RFC-0011 merge orchestrator validators, CLI, MCP, events, and docs |
| [merge-orchestrator-store.md](merge-orchestrator-store.md) | Implementing or extending RFC-0011 merge orchestrator models, paths, JSON store, and events |
| [repository-terrain-web.md](repository-terrain-web.md) | Repository Terrain 3D view, DTO layer, or `/v3/ops/terrain` |
| [modality-parity.md](modality-parity.md) | Shipping a feature across CLI, MCP, and web — shared services + parity registry |
| [modality-feature-registry.md](modality-feature-registry.md) | Registering features in modality-parity.yml and flowing docs/skills updates |
| [bootstrap-metagit-config.md](bootstrap-metagit-config.md) | Creating, validating, or repairing `.metagit.yml` for workspace and MCP flows |
| [changelog-release.md](changelog-release.md) | Updating `CHANGELOG.md`, docs publishing, and semantic-release note promotion |
| [config-studio-display-options.md](config-studio-display-options.md) | Changing Config Studio session display prefs, list-header remove UX, or related FieldEditor hints |
| [context-pack-repo-cards.md](context-pack-repo-cards.md) | Tier-1 context pack repo cards (`RepoCardService`, index + `inspect_repo_state`) |
| [context-reduction-large-workspace.md](context-reduction-large-workspace.md) | Paging large umbrella catalog/map/campaign JSON and Azure Boards campaign linking |
| [optimize-agent-access.md](optimize-agent-access.md) | Scaffold llms.txt, AGENTS.md, hidden README agent HTML via `metagit-agent-access` skill |
| [org-index-external-nodes.md](org-index-external-nodes.md) | GitHub org SQLite index, external graph nodes, search, and materialize |
| [debug-mcp-runtime.md](debug-mcp-runtime.md) | Diagnosing MCP runtime protocol, framing, gating, and tool/resource failures |
| [debug-workspace-discovery.md](debug-workspace-discovery.md) | Diagnosing empty/incorrect workspace index, search hits, or upstream hint ranking |
| [extend-agents-web-console.md](extend-agents-web-console.md) | Extending the `/agents` SPA route with additional sub-tabs or workflow panels backed by existing agent and ops APIs |
| [execution-framework.md](execution-framework.md) | Phase 0 boundaries before adding an execution aggregate, nightshift profile, or Hermes runtime |
| [fuzzyfinder-tui-empty-or-stuck.md](fuzzyfinder-tui-empty-or-stuck.md) | Empty FuzzyFinder lists (esp. `metagit nav`) or Ctrl+C/Esc not quitting |
| [project-cli-resolution.md](project-cli-resolution.md) | Fixing or extending `metagit project list/select` when app-config default ≠ manifest projects |
| [provider-ci-target-extension.md](provider-ci-target-extension.md) | Extending source sync providers and durable `ProjectPath.ci` topology for agents |
| [repo-promote-local-to-git.md](repo-promote-local-to-git.md) | Migrating a path-based workspace repo entry to a git-managed clone (`project repo promote`) |
| [rewrite-campaign-workspace.md](rewrite-campaign-workspace.md) | Reference-implementation rewrite coordinator (source + target repos, campaign, parity registry) |
| [skills-install-project-scope.md](skills-install-project-scope.md) | Fixing `skills`/`mcp` `--scope project` so installs use the git repo root from nested cwds |
| [split-manifest-includes.md](split-manifest-includes.md) | Loading, saving, splitting, flattening, or diffing a `.metagit.yml`, including glob includes and raw composition |
| [release-0381-defects.md](release-0381-defects.md) | 0.38.1 fixes for split scalar fidelity, worktree discovery, SSH pull-request lookup, and the minor CLI defects |
| [release-0382-defects.md](release-0382-defects.md) | 0.38.2 fixes for graph rewrite, validate, config set/patch/diff, multi-move, and merge regenerate |
| [semantic-graph-service.md](semantic-graph-service.md) | Implementing or extending RFC-0010 semantic graph models, JSON store, service queries, and events |
| [github-gh-auth.md](github-gh-auth.md) | Creating PRs or running `gh` when `GH_TOKEN`/`GITHUB_TOKEN` cause 401 errors |
| [graph-suggest-maintain.md](graph-suggest-maintain.md) | Maintaining `graph.relationships` — durable fields, validation, ignore-aware suggest scanning, stale review |
| [run-graphify-analysis.md](run-graphify-analysis.md) | Running `graphify` on the repo or a focused subtree and turning the result into usable graph/report outputs |
| [update-release-workflow.md](update-release-workflow.md) | Replacing or repairing GitHub release automation and tag-driven publish flow |
| [validate-doc-links.md](validate-doc-links.md) | Adding or fixing links in README.md and docs/**/*.md; run `task docs:links` |
