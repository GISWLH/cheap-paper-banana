# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

**Start both servers (development):**
```powershell
# Terminal 1 — Streamlit drawing engine
.\.venv\Scripts\streamlit run demo.py --server.port 8501 --server.address 127.0.0.1 --server.headless true

# Terminal 2 — FastAPI main server (auto-reloads on save)
.\.venv\Scripts\uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

**Install dependencies:**
```bash
pip install -r requirements.txt
```

**Check syntax:**
```bash
python -c "import ast; ast.parse(open('demo.py', encoding='utf-8').read()); print('OK')"
```

**Kill a port (PowerShell):**
```powershell
Get-Process -Name streamlit -ErrorAction SilentlyContinue | Stop-Process -Force
```

## Architecture Overview

### Two-Process Web Stack

```
Browser → FastAPI :8000  (index.html, auth, JWT cookies)
              │ login success (DEV_MODE=true)
              └─→ redirect to Streamlit :8501  (drawing UI)
```

- **`server.py`** — FastAPI. Serves `index.html`, handles `POST /api/login` (JWT cookie), `GET /auth/check` (for Caddy `forward_auth`), `GET /app` (auth gate), `GET /logout`. In dev (`PB_DEV=true`), `/app` redirects directly to Streamlit's native port. In production with Caddy, `/stream/*` is proxied by Caddy to Streamlit running with `--server.baseUrlPath /stream`.
- **`demo.py`** — Streamlit app. No login logic (auth is FastAPI's job). Reads username from `st.query_params.get("user", "研究员")`.
- **`index.html`** — Static landing page served by FastAPI. Login modal POSTs to `/api/login` via `fetch()`.
- **`Caddyfile`** — Production reverse proxy. Routes `/stream/*` → Streamlit with `forward_auth` checking `/auth/check`, all else → FastAPI. Handles HTTPS automatically when domain is set.

**Key env vars for `server.py`:** `PB_SECRET`, `PB_USER` (default: `admin`), `PB_PASS` (default: `paperbanana`), `PB_DEV` (default: `true`), `STREAMLIT_PORT` (default: `8501`).

### Agent Pipeline

The core logic in `utils/paperviz_processor.py` orchestrates 5 agents (all async, run in parallel across candidates):

```
RetrieverAgent → PlannerAgent → StylistAgent → VisualizerAgent ⟵⟶ CriticAgent
                                                                    (iterates up to max_critic_rounds)
```

- All agents inherit `BaseAgent` (`agents/base_agent.py`) and implement `async def process(data, **kwargs) -> dict`.
- Pipeline mode `demo_planner_critic` skips StylistAgent for speed.
- `VanillaAgent` is a single-shot baseline (no pipeline).
- `PolishAgent` handles image refinement (Tab 2 in the UI).

### Provider Abstraction

`providers/base.py` defines two abstract methods every provider must implement:
- `generate_text(model_name, contents, ...)` → `List[str]`
- `generate_image(model_name, prompt, ...)` → `List[str]` (base64)

`contents` uses a generic format `[{"role": ..., "parts": [...]}]` — not provider-specific. `providers/evolink.py` is the reference implementation. To add a new provider, implement `BaseProvider` and wire it into `demo.py`'s `_provider_defaults` dict and `ExpConfig`.

### Configuration

- **`configs/model_config.yaml`** (not committed, copy from `model_config.template.yaml`) — fallback for model names and API keys when not set via the Streamlit UI.
- **`utils/config.py`** — `ExpConfig` dataclass. Consumed by all agents and `PaperVizProcessor`. Key fields: `task_name` (`diagram`|`plot`), `retrieval_setting` (`auto`|`auto-full`|`random`|`none`), `exp_mode`, `provider`, `model_name`, `image_model_name`.

### Reference Data

Agents look up reference examples from `data/PaperBananaBench/diagram/ref.json` and `data/PaperBananaBench/plot/ref.json`. Set `retrieval_setting="none"` to skip (no data directory needed).

### UI Styles

- **`_APP_CSS`** in `demo.py` — "Research Atelier" dark warm theme injected via `st.markdown(..., unsafe_allow_html=True)`. Uses CSS custom properties (`--bg`, `--accent`, etc.). Targets Streamlit's `data-testid` selectors.
- Sidebar is hidden entirely via CSS (`section[data-testid="stSidebar"] { display: none }`). All settings live in a shared expander above the tabs.
- API config (provider, key, models) is stored in `st.session_state` under `shared_*` keys. Provider-switching detection must run **before** any widget with those keys is instantiated to avoid `StreamlitAPIException`.
