# SaddleBench-20 scoring server

The website's **Score** button posts the uploaded files here (`site/config.js` → `scoreUrl`). The server holds the
answer key, so the reference saddles are never sent to the browser.

## What it does

- `POST /score`: multipart field `files`, one or more extended XYZ files. The site names each file
  `<case>__<original name>`. Files without that prefix are matched to a structure by their atoms, which must be
  the same atoms in the same order.
- It checks every frame: same atoms in the same order as the minimum, cell within 0.05 Å, finite positions.
  Files that fail are listed under `_meta.problems` and not scored.
- Matching is saddlebench's own code: `BatchedAnchorFilter` (an exact necessary condition, so it never drops a
  match) followed by `core_drift_maxdev` at 0.20 Å. A frame that matches
  nothing at 0.20 Å still finds the closest reference saddle within 0.50 Å whose barrier agrees within 5 meV (twin rule;
  needs `energy=` in the file). Symmetric copies and twins form one group (`g` in the key), and each group counts once.
- The reply holds all 20 structures: `{"case0001": {"frames": n, "found": k, "total": m}, ..., "_meta": {...}}`.
- `GET /health` returns the counts, the key name and the limits.

## Limits (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `SB_MAX_FILE_MB` | 50 | Largest single file |
| `SB_MAX_TOTAL_MB` | 200 | Largest request |
| `SB_MAX_FILES` | 60 | Files per request |
| `SB_MAX_FRAMES_PER_STRUCTURE` | 5000 | Frames per structure |
| `SB_MAX_SECONDS` | 120 (300 in the Dockerfile) | Matching time per request |
| `SB_REQUESTS_PER_MINUTE` | 6 | Requests per client address |
| `SB_ALLOWED_ORIGINS` | `*` | CORS origins; set this to the GitHub Pages address |

For scale, an honest 50,000-force-call run produces a few hundred converged saddles per structure, about 1–10 MB.

## Measured (Dec 30 2026, laptop, one process)

- A full 50,000-call submission (20 files, 19 MB): about 13 s on Render's free plan, peak memory 187 MB.

## Where the key comes from

- `SB_KEY_PATH`: a local JSON file, or
- `SB_KEY_REPO` + `SB_KEY_FILE` (+ `SB_KEY_REVISION`): a file in a **private** Hugging Face dataset, read with the
  `HF_TOKEN` secret. Use a read-only token.

The format is the same as the site's preview key: `{case: {numbers, cell, pbc, e0, refs: [{b, p, g}]}}`, where `p` holds base64
float32 positions. **Never commit a key file**; `.gitignore` excludes `*key*.json` here.

## Run it

```
pip install -r server/requirements.txt
SB_KEY_PATH=/path/to/sb20_key.json PYTHONPATH=. uvicorn --app-dir server app:app --port 7860
SB_KEY_PATH=... PYTHONPATH=.:server python server/test_server.py /path/to/test_files     # API test, needs httpx
```

Container (Hugging Face Space with the Docker SDK, or any host): `docker build -f server/Dockerfile .` from the repository root.
