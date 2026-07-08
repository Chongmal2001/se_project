# T01 — Repo scaffolding & project setup

**Epic:** E0 Setup · **Milestone:** M0 · **Depends on:** —

## Goal
Stand up the public git repo and project skeleton so all later work has a home and the
submission's "reproducible from docs" requirement is achievable.

## Tasks
- [ ] Create public GitHub repo (group of 2 → add partner as collaborator).
- [ ] Add `LICENSE` (MIT) and initial `README.md` (placeholder sections: overview, architecture, deploy, run, benchmark).
- [ ] Repo layout:
  ```
  scalekv/
    app/            # FastAPI app, routing, wiring
    core/           # ring.py, ratelimit.py, admission.py, replication.py, storage.py
    Dockerfile
    requirements.txt
  infra/            # Terraform (main.tf, variables.tf, startup.sh)
  bench/            # Locust files + result CSVs + plotting script
  docs/             # architecture figure, design notes
  PLAN.md  tickets/
  ```
- [ ] `requirements.txt`: fastapi, uvicorn, httpx, locust (dev). Note in README which libs are "allowed-level" (web/HTTP/loadgen) vs. our own logic.
- [ ] `.gitignore` (Python, Terraform state, `*.aof`).
- [ ] CI-lite: a `make`/`pwsh` script to run app locally.

## Acceptance criteria
- Repo is public, has MIT license + README skeleton, partner has access.
- `pip install -r requirements.txt` succeeds; empty FastAPI app boots on `localhost`.
