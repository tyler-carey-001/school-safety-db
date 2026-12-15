# deploy/

Templates for the production host:

- `school-safety-db.service`: the systemd unit (uvicorn on 127.0.0.1:8001, sandboxed with `ProtectSystem=strict`, runs as a dedicated user)
- `school-safety-db.nginx.conf`: an nginx server block (`/api/` proxy, pre-rendered pages first, a narrow `@spa` fallback)

Deploys run through [`scripts/deploy.sh`](../scripts/deploy.sh) on the host. For the environment, deploy steps, nginx rules, permissions and troubleshooting, see [`docs/OPERATIONS.md`](../docs/OPERATIONS.md).
