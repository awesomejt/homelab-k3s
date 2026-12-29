# Homelab K3s GitOps

This repository holds steady-state cluster configuration for homelab K3s clusters.
Bootstrap-only work stays in the Ansible repository (install K3s, install Argo CD,
configure SOPS decryption key, add repository SSH credential, and create root app).

## Cluster Strategy

The repository is organized for three cluster environments:

- `clusters/dev`
- `clusters/stage`
- `clusters/prod`

Implementation is dev-first. Services are validated in `dev`, then promoted to `stage`, then `prod`.

## Core Services (Target State)

- MetalLB
- Traefik (ingress controller)
- cert-manager
- ExternalDNS
- Headlamp
- Argo Workflows
- kube-prometheus-stack (Prometheus + Grafana + Alertmanager)
- Longhorn
- Argo CD configuration managed from GitOps

Deliberately excluded from this repo:

- Harbor
- Reposilite

Nexus on a dedicated VM serves artifact registry duties. Harbor runs outside the
cluster and supplies container images for workloads, including dev.

## Repository Layout

```text
clusters/
  dev/                      # Root Argo CD app path for dev
  stage/                    # Root Argo CD app path for stage
  prod/                     # Root Argo CD app path for prod

apps/
  infrastructure/
    argocd/overlays/dev/                  # Argo CD self-managed config
    traefik-config/overlays/dev/          # K3s Traefik HelmChartConfig
    cert-manager/overlays/dev/values.yaml
    cert-manager-issuers/base/
    metallb-controller/overlays/dev/values.yaml
    metallb-config/overlays/{dev,stage,prod}/
    external-dns/overlays/dev/values.yaml
    headlamp/overlays/dev/values.yaml
    argo-workflows/overlays/dev/values.yaml
    kube-prometheus-stack/overlays/{dev,stage,prod}/values.yaml
    longhorn/overlays/dev/values.yaml
    metrics-server-config/overlays/dev/          # K3s metrics-server HelmChartConfig
    reloader/overlays/dev/values.yaml
    sealed-secrets/overlays/dev/values.yaml
    descheduler/overlays/dev/values.yaml
    node-problem-detector/overlays/dev/values.yaml
```

Helm values are split into dedicated files under `apps/infrastructure/<service>/overlays/<env>/values.yaml`.

Stage and prod are generated from dev: the same apps, chart versions and values, with
`<env>.lab` hostnames, `homelab-<env>` project/owner IDs, and these env differences:

| Setting | dev | stage | prod |
| --- | --- | --- | --- |
| MetalLB pool | `.90/32`, `.30-.39` | `.60-.69` | `.70-.89` |
| Longhorn replicas | 2 | 2 | 3 |
| ESO Vault paths | `secret/k3s/dev/*` (base) | `secret/k3s/stage/*` (overlay patch) | `secret/k3s/prod/*` (overlay patch) |

The external-dns and kube-prometheus-stack `overlays/<env>/kustomization.yaml` render only
the ExternalSecret; the `values.yaml` beside it is the Helm values file for the chart source.
Pools are on the flat `192.168.50.0/24` LAN and will change if stage/prod move to VLANs.

## App Of Apps Pattern

Each `clusters/<env>` path contains:

- An `AppProject` for that environment
- Child Argo CD `Application` resources for cluster services

For dev, applications are currently ordered by sync wave:

1. `argocd-config-dev`
2. `traefik-config-dev`
3. `metrics-server-config-dev`
4. `metallb-dev`
5. `cert-manager-dev`
6. `cert-manager-issuers-dev`
7. `metallb-config-dev`
8. `longhorn-dev`
9. `external-dns-dev`
10. `kube-prometheus-stack-dev`
11. `reloader-dev`
12. `headlamp-dev`
13. `argo-workflows-dev`
14. `sealed-secrets-dev`
15. `descheduler-dev`
16. `node-problem-detector-dev`

Argo CD is now exposed through Traefik ingress in each environment using this hostname pattern:

- `argocd.dev.lab`
- `argocd.stage.lab`
- `argocd.prod.lab`

DNS records are created automatically by ExternalDNS from the Argo CD ingress annotation
`external-dns.alpha.kubernetes.io/hostname`.

## Bootstrap Flow

1. Provision nodes and base OS from Proxmox/Ansible.
2. Run Ansible K3s playbook for the environment.
3. Run Ansible bootstrap playbook to install Argo CD and seed repo/age keys.
4. Argo CD syncs `clusters/<env>` from this repository.
5. Child apps reconcile continuously.

## SOPS Secret Management

Runtime secrets are committed only as SOPS-encrypted manifests.

### `.sops.yaml`

`.sops.yaml` is safe to commit because it contains the age public key, not the private key.

Current rule:

```yaml
creation_rules:
  - path_regex: ^apps/.*\.yaml$
    age: age1hsjjjnyycyz2r2c4rm9zkctcm0wz9nm4pwcq0ka5pzpypvthxfaqgqn888
```

### Secrets That Must Be SOPS-Encrypted

- `external-dns-rfc2136` TSIG secret (`external-dns` namespace)
- `grafana-admin` secret (`monitoring` namespace)
- Any Argo Workflows SSO/OIDC client secrets (if enabled later)
- Any Longhorn backup target credentials (if using S3/NFS backup target)
- Any additional app credentials introduced under `apps/**`

Current encrypted secret manifests in this repository:

- `apps/infrastructure/external-dns/base/secret.yaml` (already encrypted and committed)
- `apps/infrastructure/kube-prometheus-stack/base/secret.yaml` (already encrypted and committed)

Bootstrap-only secrets stay in Ansible Vault, not this repository:

- Argo CD repository SSH private key
- SOPS age private key

## Dev Implementation Checklist

- [x] Remove Harbor and Reposilite from cluster kustomizations
- [x] Add dev AppProject and child Applications for core services
- [x] Split dev Helm values into `apps/infrastructure/*/overlays/dev/values.yaml`
- [x] Add dev Traefik config via `HelmChartConfig`
- [x] Add dev Longhorn and Argo Workflows applications
- [x] Add dev Argo CD config application
- [x] Encrypt and commit dev `external-dns-rfc2136` secret manifest
- [x] Encrypt and commit dev `grafana-admin` secret manifest
- [x] Add dev `metrics-server-config` application and HelmChartConfig
- [x] Add dev `reloader` application
- [x] Add dev `sealed-secrets` application
- [x] Add dev `descheduler` application
- [x] Add dev `node-problem-detector` application
- [ ] Sync dev and validate health for all core services
- [x] Promote working manifests to `stage` (2026-12-23, all 18 dev apps; committed, not pushed)
- [x] Promote working manifests to `prod` (2026-12-23, all 18 dev apps; committed, not pushed)
- [ ] Create Vault paths `secret/k3s/{stage,prod}/external-dns-tsig` and `secret/k3s/{stage,prod}/grafana`, and confirm the ESO AppRole policy can read them
- [ ] Build the stage/prod clusters (Proxmox VMs in the `systems` repo, then Ansible `k3s-cluster.yaml` and `k3s-bootstrap.yaml`)

## Additional Services Implemented In Dev

- `metrics-server-config-dev`: tunes packaged K3s metrics-server args
- `reloader-dev`: auto-rolls workloads when ConfigMaps/Secrets change
- `sealed-secrets-dev`: optional encrypted secret workflow for contributors
- `descheduler-dev`: periodic cleanup/rebalancing of suboptimal pod placement
- `node-problem-detector-dev`: node-level problem events and metrics

## Notes

- `step-ca` is already hosted on a dedicated VM and can be integrated later as an issuer backend.
- This repo assumes Traefik as ingress controller (no NGINX ingress usage).
- Keep bootstrap and break-glass procedures in Ansible; keep steady-state in GitOps.