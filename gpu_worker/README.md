# Co-PM GPU worker

An optional, tiny service for the GPU workstation. It lets the Co-PM server queue **ComfyUI** workflows on this
machine over Tailscale, and report whether the GPU is free. Co-PM works fully without it.

- **Who decides:** Co-PM. A job only arrives here after the director's typed YES, the budget and gate checks, and
  only while outbound calls are allowed. This worker just runs what it is sent.
- **Who may call it:** requests need the shared token (`COPM_WORKER_TOKEN`) **and** must come from an address in
  `COPM_WORKER_ALLOW_FROM` (the Co-PM VM's Tailscale IP). Tailscale ACLs add a third layer (docs/DEPLOY.md §9).
- **What it can do:** `GET /v1/health`, `POST /v1/jobs` (one ComfyUI API-format workflow), `GET /v1/jobs/<id>`.
  It never runs commands it was sent and never reads files on request. Each Co-PM action is queued at most once.
- **Pausing:** create a file named `PAUSED` next to `copm_worker.py` (gaming, maintenance, own renders). New jobs
  are refused, Co-PM shows the worker as "not accepting jobs", and approved jobs wait with their approval intact.
  Delete the file to resume.

Setup, service install (Windows and Linux) and verification are in [docs/DEPLOY.md §9](../docs/DEPLOY.md#9-optional-remote-gpu-worker-over-tailscale).

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
```

```bash
.venv/bin/python copm_worker.py                  # Windows: .venv\Scripts\python copm_worker.py
```

WanGP and other Gradio apps have no stable job API, so they are not wired in. Wan video models run through
ComfyUI's Wan nodes instead. Getting finished files back into Co-PM's asset folders is not automated yet; job
status lists the output file names (in ComfyUI's `output/` folder).
