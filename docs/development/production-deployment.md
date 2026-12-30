# Production Deployment Guide (v0.2.1)

This guide covers a hardened single-host self-hosted deployment of
Fox-MedKnowledge with Docker Compose. The default `docker-compose.yml` is a
development/self-hosted starting point; the steps below add TLS, secret
hardening, port isolation, resource limits, log rotation and backups.

> **Educational use only.** Fox-MedKnowledge is a study and research aid, not a
> clinical decision, diagnosis or prescribing system. Do not expose it as a
> medical service or rely on its output for patient care.

## 1. Prerequisites

- Linux host (or Docker Desktop for personal use) with Docker Engine 24+ and
  Docker Compose v2.24+.
- A domain name pointing at the host if you want automatic HTTPS (Caddy).
- 4 GB RAM minimum (8 GB+ recommended when using Qdrant, OCR/OCSR extras or
  large PDFs); adjust limits below to your hardware.
- Outbound network access only if you configure an external LLM/embedding
  provider or install optional OCSR engines/weights.

## 2. Prepare `.env` for production

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
APP_ENV=production
APP_NAME=Fox-MedKnowledge
APP_BASE_URL=https://your-domain.example
CORS_ORIGINS=https://your-domain.example

# Generate: python3 -c "import secrets; print(secrets.token_urlsafe(48))"
APP_SECRET_KEY=<at-least-32-random-chars>
# Generate: python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
APP_ENCRYPTION_KEY=<valid-fernet-key>

POSTGRES_PASSWORD=<strong-random-password>
DATABASE_URL=postgresql+psycopg://medknowledge:<same-password>@postgres:5432/medknowledge
MINIO_ROOT_PASSWORD=<strong-random-password>
S3_ACCESS_KEY=medknowledge
S3_SECRET_KEY=<same-as-minio-root-password>
S3_ENDPOINT=http://minio:9000
S3_BUCKET=medknowledge

AUTH_MODE=local_single_user
OCSR_ENGINE=disabled
OCR_ENGINE=disabled
```

Startup self-check (`Settings.validate_startup_security()`, called by both API
and worker): when `APP_ENV=production`, the process **refuses to start** if
`APP_SECRET_KEY` is a placeholder or shorter than 32 characters, if
`APP_ENCRYPTION_KEY` is missing/invalid, or if `STORAGE_BACKEND=s3` with empty
S3 credentials / placeholder secret. This is intentional fail-fast behavior.

> `APP_ENCRYPTION_KEY` encrypts provider API keys in the database. Back it up in
> a secret manager; changing it makes previously stored keys unreadable (users
> must re-enter them).

## 3. Network exposure and TLS

Production topology: **only the reverse proxy (Caddy/Nginx) is exposed to the
internet**. `postgres`, `redis`, `qdrant`, `minio`, `api` and `worker` stay on
the internal Compose network.

The default `docker-compose.yml` publishes `web: 3000:80` and `api: 8000:8000`
for local development. For production, either:

- remove the `api.ports` mapping and bind `web.ports` to loopback:
  ```yaml
  services:
    api:
      ports: !override []
    web:
      ports: !override ["127.0.0.1:3000:80"]
  ```
  (the `!override` tag requires Compose v2.24+), or apply the same edits
  directly in a private copy of the compose file.

Then run **Caddy** on the host as the TLS-terminating reverse proxy:

```caddyfile
# /etc/caddy/Caddyfile
{$DOMAIN} {
    encode zstd gzip
    reverse_proxy 127.0.0.1:3000 {
        # Required for SSE streaming endpoints (/api/v1/chat/...)
        flush_interval -1
    }
}
```

Caddy obtains and renews TLS certificates automatically. An Nginx TLS server
block is equivalent (`proxy_pass http://127.0.0.1:3000; proxy_buffering off;`
for `/api/`, and keep the container's existing Nginx config for SPA/`.mjs`
MIME handling). Ensure the firewall only allows 80/443 (and SSH as needed).

> Do **not** publish `5432`, `6379`, `6333`, `9000`, `9001` or `8000` to the
> public internet. If you need Qdrant snapshots or S3 tooling from the host,
> bind them to `127.0.0.1` temporarily or run the tool via `docker compose exec`.

## 4. Resource limits and log rotation

Add limits and log rotation per service (example for `api`; apply similarly to
`worker`, `web`, `postgres`, `redis`, `qdrant`, `minio`):

```yaml
services:
  api:
    deploy:
      resources:
        limits:
          cpus: "2.0"
          memory: 2g
        reservations:
          memory: 512m
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "5"
  worker:
    deploy:
      resources:
        limits:
          cpus: "2.0"
          memory: 4g   # PDF parsing + optional OCSR inference can be memory-heavy
```

Recommended starting limits: `postgres` 1 CPU / 1 GB, `redis` 0.5 CPU / 512 MB,
`qdrant` 1 CPU / 1 GB, `minio` 1 CPU / 1 GB, `web` 0.5 CPU / 256 MB. Monitor
`docker stats` and adjust. For OCR/OCSR extras, see ADR-0004: DECIMER 3 ONNX CPU
measured ~1.37 GB peak RSS per process on a single image; add memory headroom or
run a separate worker/queue.

## 5. Object storage: `pgsty/silo` and alternatives

The Compose `minio` service uses **`pgsty/silo:RELEASE.2026-12-26T00-00-00Z`**,
a community-maintained S3-compatible fork of the open-source MinIO server
(AGPL-3.0, published by Pigsty; not affiliated with MinIO, Inc.). Upstream MinIO
removed its community Docker Hub/Quay images in 2026. Silo preserves the S3 API,
`MINIO_*` environment variables and `.minio.sys` data format. Pin by digest in
production:

```yaml
services:
  minio:
    image: pgsty/silo@sha256:4689ceceda2aa0fd266c3c25036442a5c3af47abff78598a29c6df567c0942b8
```

**No lock-in:** Fox-MedKnowledge talks standard S3 (boto3, path-style) using
`S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`.
You can point `S3_ENDPOINT` at AWS S3, Cloudflare R2, Ceph RGW, Garage,
SeaweedFS or any S3-compatible service (use HTTPS for remote endpoints). To
avoid an AGPL container entirely, either use a permissively licensed S3 service
or set `STORAGE_BACKEND=local`; when using `local` in Compose, **api and worker
must mount the same volume** for `STORAGE_LOCAL_PATH` (e.g. add
`volumes: ["storage_data:/app/data/storage"]` and set
`STORAGE_LOCAL_PATH=/app/data/storage`).

## 6. Backups and restore

Back up **PostgreSQL, object storage (S3/Silo or local volume) and optionally
Qdrant**. For a consistent backup, briefly stop writers:

```bash
docker compose stop api worker
mkdir -p backup
```

### PostgreSQL

```bash
# Backup (custom format)
docker compose exec -T postgres pg_dump -U medknowledge -d medknowledge -Fc \
  > backup/medknowledge-$(date +%F).dump

# Restore into a fresh/empty database
cat backup/medknowledge-YYYY-MM-DD.dump | \
  docker compose exec -T postgres pg_restore -U medknowledge -d medknowledge --clean --if-exists
```

### Object storage

Preferred (works for Silo and any S3 provider, no downtime for reads): mirror
the bucket with an S3 client such as `mc` or `aws s3`:

```bash
# Example with AWS CLI v2 against a loopback-bound S3 endpoint
aws --endpoint-url http://127.0.0.1:9000 s3 sync s3://medknowledge backup/objects/
```

Or snapshot the Docker volume while the stack is stopped:

```bash
docker run --rm -v fox-medknowledge_minio_data:/data -v "$PWD/backup":/backup alpine \
  tar czf /backup/minio_data-$(date +%F).tgz -C /data .
# restore:
docker run --rm -v fox-medknowledge_minio_data:/data -v "$PWD/backup":/backup alpine \
  sh -c 'rm -rf /data/* && tar xzf /backup/minio_data-YYYY-MM-DD.tgz -C /data'
```

For `STORAGE_BACKEND=local`, tar the shared `STORAGE_LOCAL_PATH` volume/directory
instead.

### Qdrant (optional; derived data)

Qdrant vectors can always be rebuilt from PostgreSQL + object storage via
`POST /api/v1/settings/embeddings/rebuild` after configuring the embedding
provider. For faster recovery you can snapshot collections (bind Qdrant to
loopback temporarily or exec inside the container):

```bash
curl -X POST http://127.0.0.1:6333/collections/<collection>/snapshots
```

After restoring, run `docker compose start api worker` and verify
`curl -fsS http://127.0.0.1:3000/health`.

## 7. Upgrade procedure

```bash
# 1) Back up first (see above)
git fetch --tags && git checkout v0.2.1   # or the desired release tag
# 2) Build and start; the API container runs `alembic upgrade head` automatically
docker compose build
docker compose up -d
# 3) Verify
curl -fsS http://127.0.0.1:3000/health
docker compose ps
docker compose logs --tail=100 api worker
```

Migrations run in the `api` container before `uvicorn` starts; `worker` waits
for the API healthcheck. For zero-downtime upgrades or multi-replica API
deployments, run `alembic upgrade head` as a separate one-off job before
starting new API replicas.

## 8. Optional OCR / OCSR engines

The core `api`/`worker` images contain neither TensorFlow/PyTorch nor model
weights. OCSR is disabled by default; users can still manually enter/correct
SMILES and get RDKit validation + SVG rendering. Every OCSR result also goes
through the engine-agnostic post-OCSR sanity checks (metal atoms not mentioned
in the caption/page text, wildcard `*`, radicals, high formal charge, uncommon
elements, unusually long SMILES) which surface as structured `sanity_findings`
in the structure drawer and force `needs_review` when needed.

### Recommended: HTTP sidecar (`--profile ocsr-decimer`)

The sidecar keeps DECIMER 3.0.0 resident in its own container; the worker calls
it over internal HTTP (`OCSR_ENGINE=http`), so the default worker image stays
ML-free and never reloads the model per crop.

1. Verify code and weight licenses and hardware requirements in
   [ADR-0004](../decisions/ADR-0004-optional-ocsr-engines.md).
2. In `.env`:

   ```dotenv
   OCSR_ENGINE=http
   OCSR_SIDECAR_URL=http://ocsr-decimer:8000
   OCSR_SIDECAR_TOKEN=<optional-shared-token>
   OCSR_SIDECAR_TIMEOUT_SECONDS=30
   ```

3. Start the stack with the profile (the sidecar is internal-only, no published
   ports; the worker waits for its healthcheck with `required: false`, so the
   default stack still starts without the profile):

   ```bash
   docker compose --profile ocsr-decimer up -d --build
   ```

   > **Starting the container alone does not enable OCSR.** The worker only
   > calls the sidecar when **both** `OCSR_ENGINE=http` and
   > `OCSR_SIDECAR_URL=http://ocsr-decimer:8000` are set in `.env` (plus
   > `OCSR_SIDECAR_TOKEN` on both sides if you use a token). Recreate
   > `api`/`worker` after changing `.env` (`docker compose up -d`).

   The profile also starts a one-shot `ocsr-decimer-warmup` service that calls
   `POST /warmup` once, so weights are downloaded and the model is loaded
   before the first parse. **On the first start this takes ~3 minutes**; wait
   until `docker compose --profile ocsr-decimer ps -a` shows
   `ocsr-decimer-warmup` exited with code 0, or until
   `docker compose exec ocsr-decimer python -c "import urllib.request,json;print(json.load(urllib.request.urlopen('http://127.0.0.1:8000/health'))['model_loaded'])"`
   prints `True`, before uploading the first PDF. Manual warmup is the same
   command the one-shot service runs:
   `docker compose exec ocsr-decimer python -m app.ocsr_sidecar.warmup`.

   > **Cold-start timeout trap:** the worker's default
   > `OCSR_SIDECAR_TIMEOUT_SECONDS` is 30 s, while the first cold call can take
   > ~3 min. If a PDF is parsed before warmup finishes, those structures are
   > saved as `needs_review` (the parse itself still succeeds) — reparse after
   > warmup, or temporarily set `OCSR_SIDECAR_TIMEOUT_SECONDS=300` for the
   > first run. `GET /health` returns `model_loaded: true|false` so scripts and
   > orchestrators can wait for readiness.

4. **Memory / disk:** measured DECIMER 3.0.0 CPU peak RSS is ~1.5 GB per
   process; the Compose service sets `mem_limit: 4g` and budget **3–4 GB** for
   the sidecar host. Model weights (~790 MB zip, ~807 MB unpacked) are
   downloaded on the first `/warmup` or `/recognize` call into the `ocsr_models`
   volume (`PYSTOW_HOME=/models` → `/models/DECIMER-V3/decimer_v3_onnx`). On a
   Linux x86_64 container the first call took ~2 min 49 s (download ~4 MB/s +
   unpack + model load) and warm calls take ~1.4–1.5 s; the image is ~1.2 GB.
   For offline deployments pre-populate the volume with
   `/models/DECIMER-V3/decimer_v3_onnx/{encoder.onnx,encoder.onnx.data,step.onnx,step.onnx.data,decimer3.json}`
   (or set `DECIMER_MODEL_DIR` to a directory containing `decimer_v3_onnx/`,
   which makes DECIMER never download).
5. **Failure isolation:** if the sidecar is down, returns non-200 or times out,
   the parse job continues; the structure is saved with `needs_review` and a
   warning, and the user can still enter/correct SMILES manually. Requests are
   capped at 8 MB per crop; set `OCSR_SIDECAR_TOKEN` on both sides to require
   the `X-OCSR-Token` header.
6. **CI policy:** PR CI only runs the HTTP protocol / timeout-degradation
   contract tests (`backend/tests/test_ocsr_http.py`). The full sidecar image
   build (`backend/Dockerfile.ocsr`) lives in the manual/tag workflow
   `.github/workflows/ocsr-sidecar.yml` and is not built on every PR.

### Alternative: in-process extra (custom worker image)

1. Build a custom worker image installing the optional extra
   (`pip install ".[ocsr-decimer]"` or `pip install ".[ocsr-molscribe]"`), and
   pre-populate weights (`DECIMER_MODEL_DIR` / `OCSR_MODEL_PATH`) for offline
   deployments.
2. Set `OCSR_ENGINE=decimer|molscribe` and `OCSR_MODEL_PATH`/`OCSR_DEVICE` in
   `.env`; ensure the worker has enough memory/disk (DECIMER 3 ~1.37 GB peak
   RSS measured on CPU; MolScribe checkpoint ~1.13 GB).

## 9. Security checklist

- [ ] `APP_ENV=production` with strong random secrets and a backed-up Fernet key.
- [ ] TLS terminated at Caddy/Nginx; only 80/443 exposed publicly.
- [ ] `postgres`, `redis`, `qdrant`, `minio`, `api` not published publicly.
- [ ] Resource limits and log rotation configured.
- [ ] Backups scheduled and a restore drill performed.
- [ ] Object storage image pinned (digest) or replaced with your S3 provider.
- [ ] `AUTH_MODE=local_single_user` only; multi-user `accounts` mode is not yet
      supported (see `SECURITY.md` SSRF requirements before enabling it).
- [ ] Non-clinical disclaimer visible in the UI and in your internal docs.
