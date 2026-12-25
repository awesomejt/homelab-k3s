# Docker Compose → K3s migration plan (2026-12-24)

All nine planned applications (SearXNG, Agent Testbench, Agent Workbench,
LiteLLM, pgAdmin, Vikunja, n8n, Qdrant + qdrant-mcp, AnythingLLM and
Open WebUI) serve production traffic from K3s via Argo CD. Harbor, LLDAP and
a minimal file-only Traefik now run on the Synology NAS at `192.168.50.50`
(`nas-infra.yaml`), and `docker` (VM 102) is powered off and ready for backup
and reclamation.

## What runs on Compose today

| VM | Services | Notes |
| --- | --- | --- |
| `docker` (VM 102, `.50`, powered off) | none (retired) | Harbor, LLDAP and Traefik moved to Synology (`.50` macvlan); duplicate Prometheus, Grafana, Portainer and sample-compose-app retired. Powered off for rollback safety until backed up and reclaimed. |
| `worker-bee` (VM 107, `.56`) | sample-compose-app only | The AI agent VM (OpenCode, Pi); Docker carries nothing real. `open-coder` was retired 2026-12-24. |

External dependencies seen in the containers: `postgresql-prod` (LiteLLM, LLDAP,
Vikunja, both agent APIs), Ollama on `.51:11434` and oMLX on the Mac mini
`.94:8000` (Open WebUI), and LLDAP for login (Grafana, Open WebUI).

## Recommendation per service

### Stay on Compose

| Service | Why |
| --- | --- |
| **Harbor** | The clusters pull images from it, so it can't depend on them. Its own Compose installer and upgrade path are the supported route. |
| **LLDAP** | Shared login for Grafana and Open WebUI today, and the obvious directory for anything new. Like DNS and Vault, it should be up even when every cluster is down. |
| **Traefik (`docker`)** | Still fronts Harbor and whatever stays. It becomes smaller as services leave. |
| **Portainer** | Manages the Compose hosts through the Docker socket. Keep it for as long as Compose hosts exist. |

### Retire

| Service | Why |
| --- | --- |
| **Prometheus (Compose)** | It scrapes only itself. Each cluster already runs kube-prometheus-stack. |
| **Grafana (Compose)** | Its only Prometheus source is that idle instance. Export any dashboards worth keeping into the prod kube-prometheus-stack Grafana first. |
| **sample-compose-app** | Test nginx on the remaining Docker hosts. The instance on VM 106 was retired with the VM. |

### Move to K3s

Ordered from easiest to hardest. Each one goes through dev → stage → prod.

| # | Service | Shape in K3s | State to migrate | Notes |
| --- | --- | --- | --- | --- |
| 1 | **SearXNG** (+ valkey, searxng-mcp) | Deployments; valkey as a cache with no PVC | none (settings file → ConfigMap) | Migrated. Used by Hermes, Open WebUI and the web-memory worker. |
| 2 | **agent-testbench / agent-workbench** | Deployment per api/web | none (DB is external) | Migrated. Argo CD runs the database migration Jobs against each environment's PostgreSQL before its API and web Deployments. |
| 3 | **LiteLLM** | Deployment | none (config → ConfigMap, keys → ESO) | Migrated. DB on each env's PostgreSQL; OPNsense rules allow LLM backends. |
| 4 | **pgAdmin** | Deployment + small PVC | 428 KB | Migrated (prod only). Longhorn PVC + LLDAP auth. |
| 5 | **Vikunja** | Deployment + PVC for files | 2 MB files; DB already on PostgreSQL | Migrated (dev/stage/prod). Longhorn PVC + LLDAP auth. |
| 6 | **n8n** | Deployment + PVC | 11 MB (SQLite today) | Migrated (prod). Switched to PostgreSQL (`postgresql-prod`) + Longhorn PVC. |
| 7 | **Qdrant** (+ qdrant-mcp) | StatefulSet + Longhorn PVC | 5 MB | Migrated (prod). All 3 collections migrated; callers switched to HTTPS. |
| 8 | **AnythingLLM** | Deployment + PVC | 2 MB | Migrated (prod). Uses in-cluster LiteLLM and Qdrant + Longhorn PVC. |
| 9 | **Open WebUI** | Deployment + PVC | 890 MB | Migrated (prod). Synced to in-cluster LiteLLM, Qdrant, SearXNG + LLDAP. |

## Harbor, LLDAP and Traefik on Synology

- Managed by Ansible `nas-infra.yaml` (`roles/nas-infra`) on the Synology NAS
  (`192.168.50.10`) using the existing `lan-macvlan` network at `192.168.50.50`.
- `nas-infra.service` runs a shared `infra-netns` container holding `.50`,
  a minimal file-only `traefik:v3.8.3` (no Docker socket, wildcard cert from
  Vault `secret/infra/traefik/wildcard-tls`) terminating HTTPS for
  `harbor.taylor.lan`, `registry.taylor.lan` and `ldap.taylor.lan`, and
  `lldap:v0.6.4` serving `:3890` (LDAP) and `:17170` (web UI) backed by
  `postgresql-prod`.
- `nas-harbor.service` runs Harbor `v2.16.0` from `/volume1/docker/harbor`
  (migrated from `/opt/harbor`, 2.0 GB) connected to Traefik over an internal
  `infra-proxy` bridge network. Pre-cutover DB backups are on
  `postgresql-prod` under `/var/backups/postgresql/harbor-lldap-nas-20261225T063433Z/`.
- Verified all 8 Harbor components healthy, `https://ldap.taylor.lan` HTTP 200,
  and `:3890` reachable from LAN and K3s prod. Duplicate Compose Prometheus,
  Grafana, Portainer and `sample-compose-app` were retired; VM 102 (`docker`)
  is powered off intact for rollback until backed up and reclaimed.

## Open WebUI on K3s

- Runs in prod K3s (`chat.prod.lab` and `chat.taylor.lan`) with a 5 GiB
  Longhorn PVC (`open-webui-data`) populated from `/opt/open-webui/data`
  (890 MB, including `webui.db`, uploads, web-blocklist and model caches).
- Environment and saved SQLite `config` rows are synced exclusively to
  in-cluster LiteLLM (`http://litellm.litellm.svc.cluster.local:4000/v1`,
  removing stale `.93:8000` and duplicate `.94:8000` entries), in-cluster
  Qdrant (`http://qdrant.qdrant.svc.cluster.local:6333`), in-cluster SearXNG
  (`http://searxng.searxng.svc.cluster.local:8080/search`), Ollama
  (`192.168.50.51:11434`), and LLDAP (`192.168.50.50:3890`), with task models
  set to `use-chat`. Secrets live in Vault at `secret/k3s/prod/open-webui` and
  `open-webui-tls`.
- Pre-cutover SQLite backup is under `/var/backups/open-webui/k3s-cutover-*/`
  on `docker`. Docker `open-webui.service` is stopped and disabled
  (`/opt/open-webui` retained for rollback), and the local
  `/etc/cron.d/openwebui-web-memory` cron on `docker` was disabled
  (`.disabled`) since `webui.db` now lives in K3s.

## AnythingLLM on K3s

- Runs in prod K3s (`anythingllm.prod.lab` and `anythingllm.taylor.lan`) with
  a 2 GiB Longhorn PVC (`anythingllm-storage`) populated from
  `/opt/anythingllm/storage`, talking directly to in-cluster LiteLLM
  (`http://litellm.litellm.svc.cluster.local:4000/v1`) and Qdrant
  (`http://qdrant.qdrant.svc.cluster.local:6333`), plus Ollama on
  `192.168.50.51:11434`. Secrets live in Vault at `secret/k3s/prod/anythingllm`
  and `anythingllm-tls`. Docker `anythingllm.service` is stopped and disabled
  (`/opt/anythingllm` retained for rollback).

## n8n and Qdrant on K3s

- **n8n:** runs in prod K3s (`n8n.prod.lab` and `n8n.taylor.lan`) backed by a
  dedicated `n8n` PostgreSQL database on `postgresql-prod` (207 tables
  initialized; old SQLite DB had 0 workflows/credentials and `/opt/n8n/data` is
  retained for rollback) plus a 1 GiB Longhorn PVC (`n8n-data`). Secrets live
  in Vault at `secret/k3s/prod/n8n` and `n8n-tls`. Docker `n8n.service` is
  stopped and disabled.
- **Qdrant (+ qdrant-mcp):** runs in prod K3s (`qdrant.prod.lab`,
  `qdrant.taylor.lan`, `mcp-qdrant.prod.lab`, `mcp-qdrant.taylor.lan`) as a
  StatefulSet with a 5 GiB Longhorn PVC (`storage-qdrant-0`) and a separate
  `qdrant-mcp` Deployment. Migrated `/opt/qdrant/storage` (all 3 collections:
  `hermes-memory`, `open-webui_web-search`, `openwebui_web_memory`). Updated
  Open WebUI, AnythingLLM and the web-memory worker to
  `https://qdrant.taylor.lan`. Docker `qdrant.service` is stopped and disabled
  (`/opt/qdrant` retained for rollback).

## Longhorn backups, pgAdmin and Vikunja on K3s

- **Longhorn prod backups:** OPNsense (`opnsense.yaml`) allows all K3s VLANs
  to reach Synology SMB (`192.168.50.10:445`), LLDAP (`192.168.50.50:3890`)
  and Ollama (`192.168.50.51:11434`). Longhorn prod's `default` `BackupTarget`
  points to `cifs://192.168.50.10/Backups/k3s-longhorn/prod` with credentials
  from Vault (`secret/k3s/prod/longhorn-backup`), and `RecurringJob/daily-backup`
  backs up the `default` volume group daily at 03:00 UTC (retain 7).
- **pgAdmin:** runs in prod K3s (`pgadmin.prod.lab` and `pgadmin.taylor.lan`)
  with a 1 GiB Longhorn PVC (`pgadmin-data`) populated with the migrated
  `pgadmin4.db`, unprivileged port `8080`, LLDAP auth (`192.168.50.50:3890`),
  and secrets from `secret/k3s/prod/pgadmin`. Docker `pgadmin.service` is
  stopped and disabled (`/opt/pgadmin` retained for rollback).
- **Vikunja:** runs in dev (`kanban.dev.lab`), stage (`kanban.stage.lab`),
  and prod (`kanban.prod.lab` and `kanban.taylor.lan`) with a 1 GiB Longhorn
  PVC (`vikunja-files`), per-environment PostgreSQL databases, LLDAP auth,
  and secrets from `secret/k3s/<env>/vikunja`. Pre-cutover prod DB archive is
  at `/var/backups/postgresql/vikunja-k3s-20261225T045323Z/vikunja.dump`
  (verified with `pg_restore --list`). Docker `vikunja.service` is stopped and
  disabled (`/opt/vikunja` retained for rollback).

## LiteLLM on K3s

- Argo CD tracks `main` in dev (`litellm.dev.lab`), stage (`litellm.stage.lab`)
  and prod (`litellm.prod.lab` and `litellm.taylor.lan`). All three share the
  pinned `v1.114.2` image digest and a secret-free `config.yaml` ConfigMap
  using `os.environ/` references backed by Vault via External Secrets
  (`secret/k3s/<env>/litellm` and `secret/k3s/prod/litellm-tls`).
- OPNsense (`opnsense.yaml`) allows all three K3s VLANs to reach the LAN LLM
  inference backends (`192.168.50.112:8080`, `192.168.50.111:8001`,
  `192.168.50.94:8000`, `192.168.50.91:1234`). Dev and stage use dedicated
  `litellm` databases on `postgresql-dev` and `postgresql-stage`; prod reuses
  its existing `litellm` database on `postgresql-prod` (pre-cutover archive at
  `/var/backups/postgresql/litellm-k3s-20261225T030102Z/litellm.dump`, verified
  with `pg_restore --list`).
- `k3s-dev` was upgraded from kernel `7.0.0-48-generic` to `7.0.0-56-generic`
  (matching stage and prod) to resolve an Ubuntu 26.04 AppArmor signal stacking
  denial (`EACCES` on Prisma's `schema-engine` cleanup).
- Verified `/health/readiness`, `/v1/models` (35 models), and live chat
  completions in dev, stage and prod. Updated Open WebUI (including its saved
  `openai.api_base_urls` SQLite row, backed up under
  `/var/backups/open-webui/litellm-cutover-*/`), AnythingLLM (with
  `NODE_EXTRA_CA_CERTS`), and Hermes defaults to `https://litellm.taylor.lan/v1`.
- `litellm.taylor.lan` now points to `192.168.40.200` via
  `litellm-k3s.taylor.lan`. The Docker `litellm.service` is stopped and
  disabled, retaining `/opt/litellm` for rollback, with a temporary Traefik
  forwarding route on `docker` auto-expiring after 61 minutes.
- To roll back, start `litellm.service` on `docker`, repoint
  `litellm.taylor.lan` CNAME to `docker.taylor.lan`, and remove the temporary
  forwarding route.

## SearXNG on K3s

- Argo CD tracks `main` in all three environments. The overlays share the same
  pinned images, ephemeral Valkey cache and signing-key generator. Stage
  uses `search.stage.lab` and `mcp-searxng.stage.lab/mcp`. Production retains
  `search.taylor.lan` and `mcp-searxng.taylor.lan/mcp`. The production overlay
  preserves HTTP redirects and obtains the wildcard certificate from Vault
  at `secret/k3s/prod/searxng-tls`.
- Verified HTML and JSON search, MCP initialization and an MCP search in
  stage and prod. Open WebUI's saved search URL and the web-memory worker
  now use `https://search.taylor.lan/search` with the internal CA bundle.
- Both production names point to the K3s ingress at `192.168.40.200`.
  The old `searxng.service` on `docker` is stopped and disabled. Its Compose
  files and data are retained. The temporary Docker-host forwarding route
  automatically expires after the previous DNS cache window.
- To roll back, start the Compose stack and restore both DNS CNAMEs to
  `docker.taylor.lan`, then remove the forwarding route. The clients
  already use the public HTTPS address and can keep their new search URLs.

## Agent Testbench and Agent Workbench migration

- The `gitops/agent-apps` branch was merged into `main`. The dev, stage
  and prod root Applications now own the agent app Applications, which
  track `main`.
- The overlays pin Harbor image digests. The production rollout reused the
  running application and migration images. The Testbench SQL files are from
  revision `e791ce5` and run in a transaction with `ON_ERROR_STOP`. Argo CD
  runs both migration Jobs after External Secrets and before the Deployments.
  Each environment uses its existing PostgreSQL 19 databases and its own
  credentials under `secret/k3s/<env>/`.
- All four `taylor.lan` names and the former `compose.taylor.lan` target now
  resolve to the production ingress at `192.168.40.200`. VM 106 and its disks
  were reclaimed after backup verification. The consolidated Docker host
  served the original `.55` address temporarily for cached DNS clients.
- The pre-cutover database archives are on `postgresql-prod` under
  `/var/backups/postgresql/agent-apps-k3s-20261225T003620Z/`. Both passed
  `pg_restore --list`. The VMA backup for VM 106 is
  `proxmox-shared:dump/retired-compose-20261224/vzdump-qemu-106-2026_12_24-17_51_10.vma.zst`.
  For a Compose rollback, restore the VM with an isolated NIC or an unused
  address, start the original units, then repoint the four service CNAMEs.
  Both runtimes use the same production databases.

## mdv placement

mdv reads regular filesystem paths from `MDV_ROOTS`. Its default polling
mode detects changes on SMB shares, and the current deployment leaves
`MDV_WRITABLE_ROOTS` empty. The locally tagged `mdv:e6a8689` now
serves `content=/data/mnt/content` from QNAP `//192.168.50.4/Content`.
The Synology's local `/volume1/Content` contains different data.

| Option | What it requires |
| --- | --- |
| K3s with [SMB CSI](https://github.com/kubernetes-csi/csi-driver-smb/blob/master/docs/driver-parameters.md) | Deploy mdv with a static, retained PV/PVC for the existing share and mount it read-only. Install the SMB CSI driver and allow eligible nodes to reach QNAP TCP 445. Use a read-only SMB account and source its credentials from Vault through ESO. This lets mdv reschedule between eligible nodes. |
| K3s with [hostPath](https://kubernetes.io/docs/concepts/storage/volumes/#hostpath) | Mount CIFS on the eligible nodes, then give the pod read-only access to that specific mount. Limit scheduling to those nodes and verify that the share is actually mounted before marking the pod ready. Mount setup and recovery remain node-level responsibilities. |
| Synology Container Manager | Mount the existing QNAP share on the Synology and bind it into mdv read-only. Use a separate LAN address for HTTPS because DSM already binds port 443. |

The Synology is the simplest destination for this single workload. It can
already reach QNAP TCP 445, while the dev node and the tested stage and prod
servers and workers timed out. Dev currently has only the Longhorn CSI driver.
Revisit SMB CSI if more K3s workloads need direct access to existing SMB shares.

On 2026-12-24, mdv moved to Synology Container Manager at
`https://mdv.taylor.lan` using its existing address `192.168.50.58`. Ansible
`nas-mdv.yaml` manages the service and its read-only SMB 3.0 mount. The
staging and final checks confirmed TLS, the same directory entries and
matching sample Markdown bytes. VM 110 was removed after verification of the
VMA archive in `proxmox-shared:dump/retired-docker2-20261224/`.

## Prerequisites for further moves

1. **GitOps layout:** add `apps/workloads/<app>/{base,overlays/dev,stage,prod}`
   and an Argo CD app per env, matching the existing infrastructure apps.
2. **Images:** the agent app release images are in Harbor and pulled through
   a project-scoped robot account from Vault via ESO. The K3s nodes use
   `k3s-harbor-trust.yaml` to trust Harbor's internal CA over HTTPS.
3. **Firewall (OPNsense):** allow each K3s VLAN to reach what its apps need
   and nothing more: LLDAP `.50:3890`, Ollama `.51:11434`, oMLX `.94:8000`
   (and `.93:8090` if the MacBook is used), and the env's PostgreSQL (already
   allowed).
4. **Databases:** PostgreSQL 19.0 is online in dev, stage and prod. Dev and
   stage already have `testbench` and `agent_workbench` with the matching
   owners, and the tested K3s nodes reach their environment's PostgreSQL
   port. Wire the applications to their own environment credentials and
   verify authentication and migration Jobs during rollout.
5. **Names and TLS:** every K3s workload uses its environment's `*.lab` domain
   (`<app>.dev.lab`, `<app>.stage.lab`, `<app>.prod.lab`) managed via
   `external-dns` and `cert-manager` (`letsencrypt-lab`). Production services
   that also keep a user-facing `*.taylor.lan` name get a separate `Ingress`
   backed by the Vault wildcard cert (`infra/traefik/wildcard-tls` via ESO) so
   cert-manager and ESO never contend for the same TLS Secret.
6. **Backups:** Longhorn recurring backups to the Synology before any
   stateful app (n8n, Vikunja, Qdrant, Open WebUI) goes to prod.

## Per-service promotion flow

1. **Dev:** deploy with fresh or sample data; fix manifests until healthy.
2. **Stage:** deploy with a copy of the prod data (rsync `/opt/<app>` into the
   PVC; restore a `pg_dump` into `postgresql-stage`). Run the real workflow.
3. **Prod cutover:** stop the Compose service, copy final data, start in prod,
   repoint the `taylor.lan` CNAME, and verify. Keep the Compose data for a week
   for rollback (`docker compose up -d` and revert the CNAME).
4. **Scale down lower envs:** once a service is stable in prod, drop heavy,
   personal-use apps (Open WebUI, AnythingLLM, Qdrant, n8n, pgAdmin) from the
   dev/stage kustomizations, or set replicas to 0. Keep the agent apps and
   LiteLLM in all three environments because they're still developed.

## End state and capacity (decided 2026-12-24)

- Keep Harbor, LLDAP and their Traefik routes available outside K3s.
  The Synology is the candidate destination if registry pulls, directory
  logins, backups and restore can be verified independently of K3s. Keep
  Portainer while it manages the remaining Docker hosts. Right-size VM
  102 after application cutovers if these services still need it.
- A new small VM (about 2 GiB) runs a self-hosted GitHub Actions runner for
  local automatic review triggers, plus the outside check on prod monitoring.
- `worker-bee` is the single AI agent VM (`open-coder` retired 2026-12-24); it drops the sample app and shrinks to 8 GiB.
- The reclaimed memory grows the three prod agents from 8 GiB to 16 GiB, one
  at a time. After that, block ordinary workloads from the prod servers
  (K3s doesn't taint them by default).
- Add a 4th worker only with a 4th physical host or more host RAM; more VMs on
  the same three hosts add overhead, not redundancy.
- Every app in prod carries memory/CPU requests. Grow prod when requests
  approach what fits with one Proxmox host down.
- K3s VMs run with fixed memory (balloon minimum = memory; applied
  2026-12-24). Ballooning stays on for the Compose and utility VMs.

## Monitoring and alerting (built 2026-12-24)

- Each cluster runs its own kube-prometheus-stack (Prometheus + Grafana) from
  this repo, labelled `cluster: dev|stage|prod`. In-cluster Alertmanager is
  disabled; every Prometheus sends to `alerts.taylor.lan:9093`.
- The central Alertmanager sits on the Synology, off every cluster and
  Proxmox host, with a small Prometheus (blackbox probes of core
  infrastructure, SNMP v3 NAS health), ntfy (`ntfy.taylor.lan`, topic
  `homelab-alerts`) and a healthchecks.io dead-man heartbeat. Managed by
  `infra/ansible` `nas-alerting.yaml`.
- Planned: one Grafana in prod with the dev and stage Prometheus as data
  sources; then drop Grafana from dev and stage.

## Open items (2026-12-24)

- Right-size the infra VMs (postgresql ×3, vault, certs, genesis, dns) from
  8 GiB to 3–4 GiB; shrink stage; shrink `worker-bee` to 8 GiB (one reboot).
- Create the GitHub runner VM and grow the prod
  agents to 16 GiB, then taint the prod servers.
- Back up and reclaim VM 102 (`docker`, powered off after moving Harbor/LLDAP/Traefik to Synology `.50`).
- DNS primary on the NAS (keeping `.53`) with a secondary remains a separate option.
- Off-NAS backup: Hyper Backup to the QNAP once its admin login is recovered.
  Cloud Sync tasks `Rachel` and `Photos` (Dropbox) are in error and OneDrive
  needs relinking; those are the owner's to fix in DSM.
- Tailscale for remote access (Synology VPN Server was removed).
