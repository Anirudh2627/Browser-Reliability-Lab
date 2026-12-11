# ADR-0001: Pin Playwright to 1.57.0 (not latest), with a distro-Chromium fallback

Status: **Accepted** (2026-11-23, Phase 1)

## Context

`brl.runtime` needs real browser control (actionability checks, network events, screenshots), so
Playwright is a base dependency. Two measured facts from Phase 0 recon (§5) drive this record:

1. The sandbox has **no Chromium runtime libraries and no fonts**; `apt-get -s install` of the 21
   dependency packages + `fonts-liberation` resolves cleanly (50 packages, 0 errors) as root.
2. Playwright's browser CDN **refuses recent revisions from this network**. Probed directly:

   | Playwright | Chromium headless-shell rev | download attempt |
   |---|---|---|
   | 1.52.0 / 1.54.0 / 1.56.1 | 1169 / 1181 / 1194 | 200 OK (106–109 MB) |
   | **1.57.0** | **1200** | **200 OK (115 MB)** |
   | 1.58.0 / 1.60.0 / 1.62.0 / 1.64.0 / 1.65.1 | 1208 / 1223 / 1234 / 1248 / 1255 | **HTTP 400** |

   The same behaviour was reproduced on the `cdn.playwright.dev` and
   `playwright.download.prss.microsoft.com` hosts, so it is not a single-mirror artefact.
   PyPI offers 1.65.2 as latest; `pip install playwright` would therefore pick a version whose
   browser **cannot be fetched here**, and the failure would surface as an opaque 400 during a
   Phase 3 browser run — months of engineering away from the cause.

3. Root cause of the 400s is **not established** (sandbox egress policy vs. build publication
   path). This record is a decision under a measured constraint, not an explanation.

## Decision

Pin `playwright==1.57.0` in `pyproject.toml`; install only the `chromium-headless-shell` target
(≈115 MB, no full Chromium, no Firefox/WebKit — we do not use them). `scripts/bootstrap_dev.sh`
and `bootstrap_run.sh` **abort** if the installed version differs from the pin, and
`brl doctor` checks it (`toolchain.packages`, `toolchain.playwright_pin`, `egress.playwright_cdn`).

Documented fallback, recorded rather than improvised: if a host cannot fetch the pinned build,
`apt-get install chromium` and set `browser.executable_path` (Playwright drives it over CDP). That
substitution changes the browser identity, so doctor reports the resolved `executable_path` and the
revision, and `env_config_hash` differs — **traces from a distro-Chromium host and a
Playwright-Chromium host must not be pooled.**

Chromium launch flags are fixed in `configs/default.toml` because the environment demands them:
`--disable-dev-shm-usage` (`/dev/shm` is 64 MiB), `--disable-gpu`, `--no-sandbox` (root in a
sandboxed container), `--renderer-process-limit=1` (1 GiB RAM ceiling).

## Consequences

* Reproducible, verified browser identity per host; `brl doctor --compare` can detect drift.
* We sit ~8 Playwright releases behind, so upstream fixes we might want are unavailable; the pin is
  revisited by re-running the recon §5 probe script, not by hoping.
* Only headless-shell is installed: `headless=False` (headed debugging) and Playwright's
  `channel="chrome"` paths are unsupported here, which is acceptable for a measurement harness.
* Phase 1's smoke test is a genuine gate (it launches and screenshots), so a broken environment is
  discovered in week 1 rather than in Phase 6.

## Alternatives considered

* **Latest Playwright (1.65.2)** — fails: browser download returns 400 here.
* **Distro Chromium only** — works and is our fallback, but no version control across hosts, and a
  moving target between runs; unsuitable as the primary for a published dataset.
* **Selenium + chromedriver** — comparable setup burden, weaker actionability/locator model, and we
  would reimplement what Playwright gives us.
* **Browserless/container provider** — needs Docker (absent) and adds a network dependency.

## Revisit when

* the experiment host can or cannot reach the same CDN revisions (its `doctor.json` will say);
* a Playwright bug blocks Phase 3 capture (e.g. DOM digest or screenshot correctness);
* we add headed/vision modes (Phase 10 demo or a D4 change), which need the full Chromium build.
