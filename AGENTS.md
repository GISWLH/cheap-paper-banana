# AGENTS.md

This file guides coding agents and maintainers working in this repository.

## Project Identity

- Project name: `cheap-paper-banana`
- In-product names:
  - `cheap-paper-banana`: method section + caption -> multiple academic figure candidates
  - `Banana`: prompt -> single image workspace
  - `Image Polish`: image refinement / upscaling workspace

The repo still contains upstream names in data paths, citations, and some internal symbols. Keep those only where they are required for attribution or compatibility, not as the primary product identity.

## Core Product Promise

This fork is not just a UI wrapper. Its core promise is to reduce unnecessary consumption:

- reduce token waste during retrieval
- lower dependence on expensive or hard-to-reach API paths
- keep zero-cost retrieval options available
- provide a more reliable public deployment path than exposing the dev proxy directly

When making product or architecture changes, preserve these invariants:

1. `retrieval_setting="auto"` should remain the cheap default
2. `auto-full` should remain clearly opt-in and clearly marked as expensive
3. `random` and `none` should stay viable
4. external/public deployment should prefer `FRP -> Caddy -> FastAPI / Streamlit`

## Architecture Overview

### Two-process web stack

```text
Browser -> FastAPI
          - serves index.html
          - handles login
          - sets JWT cookie
          - provides /auth/check for Caddy
          - redirects into Streamlit

        -> Streamlit
          - cheap-paper-banana workspace
          - Banana workspace
          - Image Polish workspace
```

### Production path

```text
FRP -> Caddy -> FastAPI / Streamlit
```

Use the built-in `Caddyfile` and `linux-start.sh` path for public exposure. Do not assume the dev proxy path is robust enough for long-running public use.

## First Files To Read

- `README.md`
- `server.py`
- `demo.py`
- `utils/paperviz_processor.py`
- `agents/retriever_agent.py`
- `providers/base.py`
- `providers/evolink.py`
- `linux-dev.sh`
- `linux-start.sh`
- `Caddyfile`

## Important Runtime Facts

### Auth lives in FastAPI, not Streamlit

- `server.py` owns login, JWT cookie issuance, `/auth/check`, `/app`, and logout
- `demo.py` should not grow its own login system
- in dev, authenticated users may be redirected to Streamlit's native port
- in production, authenticated users should stay on `/stream/*` behind Caddy

### The UI has three workspaces

`demo.py` contains:

1. `cheap-paper-banana` tab
2. `Banana` tab
3. `Image Polish` tab

If these workflows change, update both `README.md` and this file.

### Provider switch state is fragile

In `demo.py`, provider-switch detection must happen before widgets using `shared_*` keys are instantiated. Otherwise Streamlit can raise state mutation errors.

Keep this invariant intact when editing provider settings, defaults, or widget initialization order.

## Retrieval / Cost Rules

`agents/retriever_agent.py` is a high-sensitivity file for this fork.

- `auto` means caption + locally extracted methodology summary retrieval (`lite=True`)
- `auto-full` means full methodology retrieval (`lite=False`)
- cost messaging in the UI should stay aligned with real behavior
- do not silently turn expensive retrieval back into the default

If you touch retrieval prompts, candidate pool size, or retrieval defaults:

- update the cost explanation in `README.md`
- update any relevant help text in `demo.py`
- keep the cheap mode honest

## Provider Rules

Current provider routing is split across UI and utils:

- `providers/base.py`: abstract provider contract
- `providers/evolink.py`: reference provider implementation
- `utils/generation_utils.py`: client init and routed calls
- `demo.py`: UI defaults and model selectors

When adding or changing a provider:

1. implement or extend the provider layer
2. wire it into `demo.py`
3. document it in `README.md`
4. keep fallback behavior safe when API keys are absent

## Data Assumptions

Do not assume the full reference dataset is present.

The repo should remain able to start with only:

```text
data/PaperBananaBench/diagram/ref.json
data/PaperBananaBench/plot/ref.json
```

and those files may only contain `[]`.

This is intentional. First-run UX should not depend on downloading the whole benchmark.

## Startup Commands

### Linux local development

```bash
./linux-dev.sh
```

### Linux public / FRP deployment

```bash
./linux-start.sh
```

### Manual development split

Terminal 1:

```bash
.venv/bin/streamlit run demo.py --server.port 8501 --server.address 127.0.0.1 --server.headless true
```

Terminal 2:

```bash
.venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

### Syntax check

```bash
python -c "import ast; ast.parse(open('demo.py', encoding='utf-8').read()); print('OK')"
```

## Editing Guidance

### Keep docs synchronized

If you change any of the following, update `README.md` and this file in the same turn:

- auth flow
- ports
- deployment path
- provider list
- model defaults
- tab structure
- retrieval defaults
- project branding / hero assets

### Preserve attribution

This repo is built on top of the original PaperBanana work. Keep attribution to:

- the original PaperBanana repository
- the original paper
- the benchmark dataset

Do not present the fork as an unrelated greenfield project.

### Be careful with branding

`cheap-paper-banana` is the primary product name:

- keep `cheap-paper-banana` as the main workflow name
- keep `Banana` where it refers to the prompt-to-image workspace
- keep upstream names only for external artifacts such as the paper, dataset, or compatibility-sensitive paths

## Release Assets

The GitHub hero assets live in:

- `assets/cheap-paper-banana-hero.png`
- `assets/cheap-paper-banana-mascot.png`

Current product screenshots live in:

- `assets/cheap-paper-banana-workspace.png`
- `assets/cheap-paper-banana-landing.png`

If you regenerate the hero art:

- keep it README-friendly
- keep the `cheap-paper-banana` naming visible
- keep the visual message aligned with the project's cost-aware positioning
- prefer direct Banana prompt-to-image generation over local post-compositing unless the user explicitly asks for manual editing

## Security / Deployment Notes

- default login credentials exist for local convenience; production should override `PB_USER`, `PB_PASS`, and `PB_SECRET`
- public traffic should go through Caddy auth checks
- Streamlit should stay internal in the recommended production topology

## Default Review Checklist

When making non-trivial changes, verify:

1. local startup commands still match reality
2. provider defaults in `demo.py` are consistent with README claims
3. retrieval mode labels match actual retrieval behavior
4. FastAPI / Streamlit / Caddy routing assumptions are still true
5. README image links and screenshot paths still resolve
