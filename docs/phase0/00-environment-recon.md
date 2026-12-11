# Phase 0 — Environment & Repository Reconnaissance

Date: 2026-11-23 (Asia/Shanghai)
Status: measurement results, all reproduced on the actual target machine. No assumptions.

---

## 1. Repository state

| Check | Result |
|---|---|
| Workspace root (actual `pwd`) | `/tmp/arena/tenants/8ab8ff45-…/sessions/c1d671ad-…/workspace` |
| Contents | **Empty** (no files, no hidden files) |
| Git repository | **None** — `git status` → `fatal: not a git repository` |
| Existing code to preserve | None |

Note: `/home/user` does **not** exist in this sandbox; the working directory *is* the workspace
root. All paths in this project are therefore written relative to the workspace root.
Consequence: Phase 1 starts from a greenfield repo, so there is no existing functionality at
risk — but also no `.gitignore`, no lockfile, no conventions yet.

## 2. Compute

| Resource | Measured | Implication |
|---|---|---|
| OS | Debian 12 (bookworm), kernel 5.10.134, x86_64 | apt is available; run as `root` (uid 0) |
| CPU | **2 vCPU** (Intel Xeon, 1 thread/core) | 1 browser + 1 agent loop at a time. No meaningful parallelism |
| Memory | `MemTotal` 1,040 MiB; cgroup `memory.max` = **1,073,741,824 B (1 GiB)**; ~758 MiB available at idle | Hard ceiling. Chromium headless-shell page + Python + site ≈ 350–600 MiB. **1 browser context max** |
| `/dev/shm` | **64 MiB** | Must launch Chromium with `--disable-dev-shm-usage` |
| Disk | 9.9 GiB fs, **9.3 GiB free** | Chromium (~115 MB) + deps + artifacts (est. ≤ 0.5 GiB) fits comfortably |
| GPU | none (`nvidia-smi` absent) | No local LLM inference; no vision-model batching |

**The 1 GiB / 2 vCPU limit is the single most consequential environment fact.** It rules out
Docker-based benchmarks and dictates sequential execution with small traces.

## 3. Language & toolchain

| Tool | Status |
|---|---|
| Python | 3.11.2 (`/usr/bin/python3`) — satisfies the 3.11+ target |
| pip | **Not preinstalled**, but `python3 -m venv` works (bundled pip 23.0.1). Verified end-to-end: created a venv in `/tmp`, installed `iniconfig==2.1.0` from PyPI, import succeeded, venv size 25 MB. Probe venv was deleted; nothing persisted. |
| Third-party site-packages | **None installed.** Clean slate. |
| stdlib needed | `venv`, `sqlite3` (SQLite 3.40.1), `ssl`, `json`, `http.server` all import OK |
| Node | v20.20.2 + npm 10.8.2 present (Playwright driver runs on the bundled Node, so this is not a required dependency for us) |
| Missing | `uv`, `poetry`, `docker`, `make`, `gcc`, `curl`, `wget`, `sqlite3` CLI, any browser binary |
| git | present (`/usr/bin/git`), no repo |

Because `gcc` is absent, **any dependency needing a source build would fail**. All the packages
we want ship wheels (checked below), so this is a documented constraint rather than a problem.

## 4. Network egress (measured, not assumed)

| Endpoint | Result |
|---|---|
| `pypi.org/simple/` | 200 OK (~300 ms) |
| `files.pythonhosted.org` | reachable (404 at root path is expected) |
| `registry.npmjs.org` | 200 OK |
| `github.com`, `raw.githubusercontent.com`, `api.github.com` | 200 OK |
| `huggingface.co` | 200 OK |
| `deb.debian.org` | 200 OK (~6 ms) → apt install works |
| `api.openai.com` | reachable, **401 Unauthorized** (no credentials present) |
| HTTP proxy env vars | none set |

## 5. Playwright / Chromium feasibility — the important finding

Chromium's runtime libraries are **all currently missing** (`libnss3`, `libnspr4`, `libgbm1`,
`libxkbcommon0`, `libatk-1.0`, `libasound2`, `libpango`, `libcairo`, `libatspi`, `libX11` …),
and **no fonts are installed** (so screenshots would render as tofu boxes).

Both are fixable:

- `apt-get -s install --no-install-recommends` of the 21 Playwright/Chromium dependency packages
  + `fonts-liberation` resolves cleanly: **50 new packages, 0 errors** (simulation only; nothing installed).
- Debian also offers `chromium 156.0.8078.79` as an apt fallback (≈166 packages).

**Browser-download constraint found by probing the Playwright CDN** (`…/builds/chromium/<rev>/chromium-headless-shell-linux.zip`):

| Playwright tag | Chromium headless-shell rev | Download from this sandbox |
|---|---|---|
| v1.52.0 | 1169 | OK, 106 MB |
| v1.54.0 | 1181 | OK, 110 MB |
| **v1.56.1** | **1194** | **OK, 109 MB** |
| **v1.57.0** | **1200** | **OK, 115 MB** |
| v1.58.0 | 1208 | **HTTP 400 — unavailable** |
| v1.60.0 / v1.62.0 / v1.64.0 | 1223 / 1234 / 1248 | HTTP 400 |
| v1.65.1 (current) | 1255 | HTTP 400 |
| `playwright.download.prss.microsoft.com` mirror, same revisions | — | identical behaviour (400 above the same cutoff) |

Conclusion: **`playwright` must be pinned to ≤ 1.57.0 in this environment**, even though 1.65.2 is
the latest on PyPI. Pinning `playwright==1.57.0` (Chromium rev 1200) is a verified, working choice;
`1.56.1` is the conservative fallback. This must be recorded in the lockfile and in
`docs/adr/` (Phase 1), otherwise the first Phase 3 browser run fails with an opaque 400.

## 6. Available package versions (queried live from PyPI)

| Package | Latest | `requires_python` | Note for us |
|---|---|---|---|
| playwright | 1.65.2 | >=3.10 | **pin 1.57.0 instead** (CDN constraint above) |
| pytest | 9.2.0 | >=3.10 | fine |
| pydantic | 2.14.4 | >=3.10 | fine (v2 API) |
| fastapi | 0.165.0 | >=3.11 | fine — matches our 3.11 |
| uvicorn | 0.54.0 | >=3.10 | fine |
| matplotlib | 3.11.2 | >=3.11 | fine |
| ruff | 0.17.6 | >=3.7 | fine — one tool for lint **and** format |
| httpx | 0.28.1 | >=3.8 | fine — our OpenAI-compatible client |
| openai | 3.57.0 | >=3.10 | exists at v3.x; **we deliberately do not depend on it** |
| browsergym-core | 0.14.3 | >3.9 | installable if we add the external-validity slice |
| browsergym-miniwob | 0.14.3 | >3.7 | installable; small wheel (9 KB) |
| numpy | 2.5.5 | **>=3.12** | on 3.11 pip resolves an older (2.3.x) build — fine, but pin explicitly |
| scipy | 1.18.1 | **>=3.12** | **not installable on Python 3.11.2 at all**; must pin `scipy<1.18` or avoid it |

The scipy/numpy finding changes the stack recommendation: avoid scipy, implement exact McNemar +
bootstrap ourselves (~60 lines, `math.comb` from stdlib). See `01-research-design.md` §9.

## 7. Credentials & model access (names inspected only — no values of secrets logged)

Env vars present:

- `LITELLM_PROXY_URL` → an internal Aliyun NLB URL ending `/v1`
- `DASHSCOPE_API_BASE` → the same host
- `OPENAI_MODEL=arena-default`

There are **zero** env vars whose name matches `*KEY*`/`*SECRET*`/`*TOKEN*`.

Interpretation and stance: these describe the platform's own inference route for *this assistant
session*, not a project research budget. Using `arena-default` to run 288+ experiment runs would be
unaccountable, unverifiable as a model identity, and silently couples the study to infrastructure we
do not own. **I have not called it, and Phase 0 recommends that experiments do not use it.**
Decision D1 in `03-decisions-needed.md` asks you to choose the provider/credential path.

## 8. What this environment rules out (evidence-based)

| Option | Verdict | Reason |
|---|---|---|
| **WebArena** (official) | **Not runnable here** | The project's own `environment_docker/README.md` recommends an AMI on `t3a.xlarge` with a **1000 GB EBS root volume**, and starts Magento shopping + Magento CMS + Reddit + GitLab + Kiwix + OpenStreetMap containers (multiple GB each, Postgres/MySQL/Elasticsearch). We have **no Docker, 1 GiB RAM, 9.3 GiB disk**. |
| VisualWebArena | Not runnable here | Same class of stack, plus Wikipedia/OpenStreetMap images. |
| WorkArena | Not runnable | Requires a ServiceNow developer instance (external, non-reproducible, rate-limited). |
| Live real websites | Excluded by project rules | Non-deterministic, ToS/anti-bot risk, no ground truth, unbounded cost. |
| MiniWoB++ via `browsergym-miniwob` | **Technically feasible**, but poor fit as primary | Local HTML, seeded, ~no deps beyond playwright + chromium which we already need; tasks are toy single-widget UIs (no overlays, variants, optimistic reverts) |
| Custom local sandbox | **Best fit here** | ~150 MiB RAM for server + SQLite, fully deterministic, our own objective oracles, zero extra infra. |
| Local LLM | Not runnable | 1 GiB RAM, no GPU. |

## 9. How every number above was obtained (reproduce in ~3 minutes)

```bash
# 1. Repo & system
pwd; ls -la; git status
cat /etc/os-release | head -3; uname -m
nproc; head -4 /proc/meminfo; cat /sys/fs/cgroup/memory.max; df -h / /dev/shm
nvidia-smi -L || echo "no GPU"

# 2. Toolchain
python3 -VV; python3 -m pip --version
for t in git node npm uv docker gcc curl sqlite3 chromium; do printf "%-9s " $t; command -v $t || echo MISSING; done

# 3. stdlib sanity
python3 -c "import venv,sqlite3,ssl,json,http.server;print('stdlib OK',sqlite3.sqlite_version)"

# 4. venv + PyPI install path (throwaway, outside the workspace)
python3 -m venv /tmp/brl_probe && /tmp/brl_probe/bin/python -m pip -q install iniconfig==2.1.0 \
  && /tmp/brl_probe/bin/python -c "import iniconfig;print('pip works')"; rm -rf /tmp/brl_probe

# 5. Egress
python3 - <<'PY'
import urllib.request
for u in ["https://pypi.org/simple/","https://registry.npmjs.org/","https://deb.debian.org/debian/",
          "https://api.openai.com/v1/models","https://raw.githubusercontent.com/"]:
    try: print(u, urllib.request.urlopen(u, timeout=12).status)
    except Exception as e: print(u, type(e).__name__, getattr(e,"code",""))
PY

# 6. Chromium deps installable? (simulate — makes no changes)
apt-get update -qq
apt-get -s install -y --no-install-recommends libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
  libcups2 libdrm2 libdbus-1-3 libxcb1 libxkbcommon0 libatspi2.0-0 libx11-6 libxcomposite1 \
  libxdamage1 libxext6 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 fonts-liberation \
  | grep -E "^[0-9]+ upgraded|^E:"

# 7. Which Playwright Chromium builds can this sandbox actually download?
python3 - <<'PY'
import json, urllib.request
tags=["v1.56.1","v1.57.0","v1.58.0","v1.64.0","v1.65.1"]
for t in tags:
    u=f"https://raw.githubusercontent.com/microsoft/playwright/{t}/packages/playwright-core/browsers.json"
    rev={b["name"]:b["revision"] for b in json.load(urllib.request.urlopen(u))["browsers"]}["chromium-headless-shell"]
    z=f"https://cdn.playwright.dev/dbazure/download/playwright/builds/chromium/{rev}/chromium-headless-shell-linux.zip"
    try:
        r=urllib.request.urlopen(z); r.read(256); print(t,rev,"OK",int(r.headers['Content-Length'])/1e6)
    except Exception as e: print(t,rev,"FAIL",getattr(e,"code",e))
PY
```

## 10. Environment risks carried forward

| ID | Risk | Severity | Mitigation (owner: Phase 1 / 3) |
|---|---|---|---|
| E1 | 1 GiB RAM OOM during long runs | High | Single browser, single context, per-run context teardown; `--disable-dev-shm-usage --disable-gpu --no-sandbox --renderer-process-limit=1`; RSS guard in the runner; artifact caps. A RAM spike in Phase 3 §spike decides whether screenshots stay on for full runs. |
| E2 | Chromium download pinned to ≤ Playwright 1.57.0 | Medium | Exact pin + `docs/adr/0001`, plus `apt-get install chromium` fallback with `executable_path`. Verify at Phase 1 with a 1-page smoke test, **not** at Phase 6. |
| E3 | 2 vCPU → ~4.8 h serial wall-clock for 288 runs | Medium | Checkpoint/resume per run; `runs` table makes partial progress durable; `--condition`/`--task` filters for sub-batches. |
| E4 | No LLM credentials | Blocking for Phase 5/6 | Decision D1. Until resolved, all harness/tests run against a scripted (non-LLM) agent policy. |
| E5 | `gcc` absent → no source builds | Low | Wheels-only allowlist in the lockfile; any source-only package needs an ADR. |
| E6 | Platform proxy/model env vars could be used by mistake | Medium | `.env.example` + a startup assertion that refuses to build an LLM client from `LITELLM_PROXY_URL`/`arena-default`; keys only from an explicit project env file that is git-ignored. |
| E7 | Nothing persists except `/workspace` (apt installs, venvs, browsers are ephemeral) | High for reproducibility | Phase 1 ships `scripts/bootstrap_env.sh` that idempotently reinstalls apt deps, venv, pinned playwright and `playwright install chromium-headless-shell`. This is a documented part of the reproduction instructions, not an accident. |

**One operational note:** because installed packages/caches are not captured in workspace snapshots,
the environment must be re-bootstrapped at the start of later sessions. `scripts/bootstrap_env.sh`
(Phase 1) exists specifically to make that a one-line step.
