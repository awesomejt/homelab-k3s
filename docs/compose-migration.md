# Docker Compose → K3s migration plan (2026-12-24)

Status: **evaluation — nothing has moved yet.** Start once dev, stage and prod
have run stably for a while (all three were rebuilt on their VLANs on
2026-12-24).

## What runs on Compose today

| VM | Services | Notes |
| --- | --- | --- |
| `docker` (VM 102, `.50`, 12 vCPU / 15 GiB, ~4 GiB used) | Harbor, Traefik, Portainer, LLDAP, LiteLLM, Open WebUI, AnythingLLM, Qdrant (+ qdrant-mcp), SearXNG (+ valkey, searxng-mcp), n8n, Vikunja, pgAdmin, Grafana, Prometheus, sample-compose-app | Data in `/opt/<app>`. Largest are Harbor 1.6 GB, Open WebUI 890 MB and Grafana 222 MB; the rest are under 150 MB. |
| `compose` (VM 106, `.55`) | agent-testbench (api, web), agent-workbench (api, web), Traefik, sample-compose-app | Locally built images; no volumes. Both APIs use databases on `postgresql-prod`. |
| `docker2` (VM 110, `.58`) | mdv | Serves the QNAP `Content` SMB share mounted at `/mnt/content`. |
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
| **mdv** | Single instance tied to the QNAP SMB mount; there's nothing to gain from three environments. Revisit if it needs HA or CI-driven deploys. |

### Retire

| Service | Why |
| --- | --- |
| **Prometheus (Compose)** | It scrapes only itself. Each cluster already runs kube-prometheus-stack. |
| **Grafana (Compose)** | Its only Prometheus source is that idle instance. Export any dashboards worth keeping into the prod kube-prometheus-stack Grafana first. |
| **sample-compose-app** ×4 | Test nginx on four VMs. |

### Move to K3s

Ordered from easiest to hardest. Each one goes through dev → stage → prod.

| # | Service | Shape in K3s | State to migrate | Notes |
| --- | --- | --- | --- | --- |
| 1 | **SearXNG** (+ valkey, searxng-mcp) | Deployments; valkey as a cache with no PVC | none (settings file → ConfigMap) | Good pilot: stateless, used by Hermes. |
| 2 | **agent-testbench / agent-workbench** | Deployment per api/web | none (DB is external) | Already designed for envs (`password_dev`/`password_stage` in Vault, `APP_ENV`). Needs images in Harbor and per-env databases on the env's PostgreSQL. The best fit for the dev → stage → prod flow. |
| 3 | **LiteLLM** | Deployment | none (config → ConfigMap, keys → ESO) | DB on the env's PostgreSQL. Needs firewall rules to the LLM backends. |
| 4 | **pgAdmin** | Deployment + small PVC | 428 KB | Prod only once promoted; it's an admin tool. |
| 5 | **Vikunja** | Deployment + PVC for files | 2 MB files; DB already on PostgreSQL | |
| 6 | **n8n** | Deployment + PVC | 11 MB (SQLite today) | Switch to PostgreSQL as part of the move. |
| 7 | **Qdrant** (+ qdrant-mcp) | StatefulSet + Longhorn PVC | 5 MB | Needed before AnythingLLM and Open WebUI. |
| 8 | **AnythingLLM** | Deployment + PVC | 2 MB | Depends on Qdrant and LiteLLM. |
| 9 | **Open WebUI** | Deployment + PVC | 890 MB | Depends on LiteLLM, Qdrant and LLDAP; the biggest data copy. Move it last. |

## Prerequisites before the first move

1. **GitOps layout:** add `apps/workloads/<app>/{base,overlays/dev,stage,prod}`
   and an Argo CD app per env, matching the existing infrastructure apps.
2. **Images:** custom images (agent-testbench, agent-workbench) built and
   pushed to Harbor by CI, plus a pull secret per cluster from Vault via ESO.
   Clusters already reach Harbor on `192.168.50.50:443`.
3. **Firewall (OPNsense):** allow each K3s VLAN to reach what its apps need
   and nothing more: LLDAP `.50:3890`, Ollama `.51:11434`, oMLX `.94:8000`
   (and `.93:8090` if the MacBook is used), and the env's PostgreSQL (already
   allowed).
4. **Databases:** create the app databases and roles on `postgresql-dev` and
   `postgresql-stage` (via `postgres-app-db.yaml` / `postgresql_databases`),
   so lower environments never touch prod data.
5. **Names and TLS:** keep the user-facing `*.taylor.lan` names. In dev and
   stage, apps live at `<app>.dev.lab` / `<app>.stage.lab`. At prod cutover, add
   the `taylor.lan` host to the prod ingress (wildcard cert from
   `infra/traefik/wildcard-tls` via ESO) and repoint the CNAME from
   `docker.taylor.lan` to the prod ingress.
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

- `docker` (VM 102) is the only Compose host: Harbor, LLDAP, Traefik,
  Portainer and mdv (moved from `docker2`). Shrink it from 16 GiB to 8 GiB
  once the apps leave.
- `compose` (VM 106) and `docker2` (VM 110) are retired: back each up to the
  Synology, delete it, and remove it from pve/systems, Ansible and DNS.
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

- SearXNG pilot in dev: the first Compose → K3s move.
- Right-size the infra VMs (postgresql ×3, vault, certs, genesis, dns) from
  8 GiB to 3–4 GiB; shrink stage; shrink `worker-bee` to 8 GiB (one reboot).
- Retire `compose` and `docker2`; create the GitHub runner VM; grow the prod
  agents to 16 GiB, then taint the prod servers.
- OPNsense rule for Longhorn backups from the K3s VLANs to the Synology
  (445 or 2049); VLAN → LAN is blocked by default.
- Synology options still open: DNS primary on the NAS (keeping `.53`) with a
  secondary; Harbor, LLDAP and Traefik on the NAS (keeping `.50`) to retire
  the `docker` VM; where mdv lands.
- Off-NAS backup: Hyper Backup to the QNAP once its admin login is recovered.
  Cloud Sync tasks `Rachel` and `Photos` (Dropbox) are in error and OneDrive
  needs relinking; those are the owner's to fix in DSM.
- Tailscale for remote access (Synology VPN Server was removed).
