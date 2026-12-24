# SWAT+ Studio · UI

Vite + React + TypeScript front end for SWAT+ Studio. It talks to the local API started by `swatplus-studio serve` (or by the desktop app), or to an in-memory mock dataset for offline work. It does not import anything from `src/swatplus_studio`; the shared contract is the generated `src/lib/schemas.ts`.

## How to run

Requires Node and [pnpm](https://pnpm.io) (CI uses Node 24 and pnpm 10). Commands below run from the repository root.

```bash
pnpm -C ui install
```

**Against the real backend** (the default). Start the API, then the dev server in a second terminal:

```bash
uv run swatplus-studio serve /path/to/project   # Editor project folder or TxtInOut folder; listens on 127.0.0.1:8765
pnpm -C ui dev                              # proxies /api to 127.0.0.1:8765
```

Every `/api/` request needs the session key `serve` makes at start, so open the address it prints, which carries the key, for example (the key is made up here; use the one your terminal shows):

```text
serve: or, with the Vite dev server, at http://localhost:5173/#token=EXAMPLE-not-a-real-key
```

The page keeps the key for the tab and removes it from the address. An address without it gets HTTP 403 from the API. Do not paste an address with a key into a report or an issue.

**Mock mode.** Set `VITE_USE_MOCK=1` (uncomment the line in `ui/.env.development`, put it in a git-ignored `ui/.env.development.local`, or start with `VITE_USE_MOCK=1 pnpm -C ui dev`). Every call then goes to `src/lib/mockApi.ts`, which serves example data (the Robit example that ships with SWAT+, and `src/mock/`) with a short delay so loading states are visible; the sidebar says *Demo*. Streamflow at gauges shows what the app's Python code computes on an example series (`scripts/mock_evaluation.py` writes `src/mock/evaluation.json`). The mock is for working on the screens: its numbers are not a reference.

**Built bundle.** `pnpm -C ui build` writes `ui/dist/`; `uv run swatplus-studio serve /path/to/project --static-dir ui/dist` serves it at the address it prints (with the key).

Other scripts: `pnpm -C ui lint` (type check, as in CI), `pnpm -C ui test` (Vitest and Testing Library, in a jsdom window; the tests sit beside the code as `*.test.ts(x)`), `pnpm -C ui preview`, and `pnpm -C ui gen:types`, which regenerates `src/lib/schemas.ts` from the Python API view-models (`scripts/gen_ts.py`, run through `uv`). A Python test fails when the committed file is out of date.

## Routes

- `/`: Home (the project, the river network with the observed stations, land use and soils, observed data)
- `/setup`: Setup Check (step 1)
- `/run` and `/run/sensitivity`: Run SWAT+ and Sensitivity Analysis (step 2)
- `/calibration`: Calibration (step 3)
- `/validation`: Validation (step 4)
- `/evaluation/balance`, `/evaluation/streamflow`: Evaluation (step 5)
- `/rules`, `/settings`: the rule catalog and Settings

`/dashboard`, `/chat` and unknown paths redirect to `/`.

## Stack

React 18 + TypeScript, Vite 5, Tailwind CSS v3, shadcn/ui primitives (`src/components/ui/`), lucide-react, recharts, react-router-dom, react-simple-maps with bundled `world-atlas` data, react-markdown; Vitest and Testing Library for the tests. Fonts are bundled through `@fontsource`, so the UI makes no third-party requests; the server sends a content security policy that keeps it that way.
