# Deploying FilingCheck on AWS with k3s

One EC2 machine running k3s (lightweight Kubernetes). Four services, only the web app public:

```
Internet ──HTTPS──▶ Traefik ingress ──▶ web (Next.js, 2 pods)
                                          │ API key + login token, inside the cluster
                                          ▼
                                        api (FastAPI, 1 pod) ──▶ db (Postgres + pgvector)
                                          │ filing_search only
                                          ▼
                                        embed (BGE-M3, 1 pod)
```

Files: `Dockerfile` (targets `api`, `embed`), `web/Dockerfile`, `deploy/k8s/base` (everything),
`deploy/k8s/aws` (adds your domain + Let's Encrypt HTTPS).

Measured on a local k3s cluster (11 Dec): embed 841 MiB, api 144 MiB, web ~38 MiB per pod,
db 34 MiB when idle. The machine needs room for Postgres caching and the image layers too.

## 1. Machine

- EC2, Ubuntu 24.04. **Graviton (arm64)** suits this setup: images built on an Apple Silicon
  Mac run on it unchanged. 8 GB RAM is enough by the numbers above; 16 GB leaves headroom.
- 50 GB gp3 disk. Security group: 80 and 443 from anywhere, 22 from your IP only.
- Elastic IP, and a DNS A record for your domain pointing at it.
- AWS Budgets alarm; daily EBS snapshots (Data Lifecycle Manager): the database holds user accounts.

## 2. Install k3s and cert-manager (on the machine)

```bash
curl -sfL https://get.k3s.io | sh -
sudo kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.16.2/cert-manager.yaml
```

Check the current cert-manager release before running the second line.

## 3. Images

Build on the machine (simplest), or on a Mac for a Graviton machine:

```bash
make images TAG=0.1
docker save filingcheck/api:0.1 filingcheck/embed:0.1 filingcheck/web:0.1 | sudo k3s ctr images import -
```

The embed image bakes in BGE-M3 at the revision the stored chunks were embedded with
(`BGE_REVISION` in the Dockerfile). Changing it means re-embedding every chunk.
For several machines, push to ECR instead and set `images:` in `deploy/k8s/base/kustomization.yaml`.

## 4. Secrets

```bash
cp deploy/k8s/base/secrets.env.example deploy/k8s/base/secrets.env   # gitignored
openssl rand -hex 32   # for API_KEYS / FILINGCHECK_API_KEY
```

Fill in a valid `ANTHROPIC_API_KEY`, `SEC_USER_AGENT`, and one Postgres password used in both
`POSTGRES_PASSWORD` and `DATABASE_URL`. Never commit this file; it is also kept out of images.

## 5. Deploy

Edit `deploy/k8s/aws/kustomization.yaml` (your domain) and `aws/cluster-issuer.yaml` (your email), then:

```bash
sudo kubectl apply -k deploy/k8s/aws
sudo kubectl -n filingcheck get pods -w
```

The API waits for Postgres and the embedding service before it starts.

## 6. Load the data (once)

Copy the local database instead of re-ingesting:

```bash
# on your Mac
docker exec capstone_project-db-1 pg_dump -U filingcheck -Fc filingcheck > filingcheck.dump
scp filingcheck.dump ubuntu@<server>:
# on the server
sudo kubectl -n filingcheck exec -i db-0 -- pg_restore -U filingcheck -d filingcheck --clean --if-exists < filingcheck.dump
```

## Limits to know

- **api stays at 1 replica**: rate limits live in process memory. Move them to Redis before scaling.
- The embedding service has no auth; NetworkPolicies allow only the api pods to reach it.
- Sessions, users and data live on the node's disk (k3s local-path). One machine = one point of
  failure; the EBS snapshots are the backup.
- Not included: Redis LLM cache, Langfuse tracing. Add when needed.

## Local test (what was run before writing this)

```bash
brew install k3d
k3d cluster create fc-test --agents 0 -p "8088:80@loadbalancer"
make images && k3d image import filingcheck/api:0.1 filingcheck/embed:0.1 filingcheck/web:0.1 -c fc-test
kubectl apply -k deploy/k8s/base     # then open http://localhost:8088
k3d cluster delete fc-test
```
