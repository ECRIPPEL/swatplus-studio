# SWAT+ai · UI prototype

Experimental Vite + React + TypeScript front end for SWAT+ai. It talks to the local API started by `swatplus-ai serve`, or to an in-memory mock dataset for offline work. It does not import anything from `src/swatplus_ai`; the shared contract is the generated `src/lib/schemas.ts`.

## How to run

Requires Node and [pnpm](https://pnpm.io) (CI uses Node 24 and pnpm 10). Commands below run from the repository root.

```bash
pnpm -C ui install
```

**Against the real backend** (the default). Start the API, then the dev server in a second terminal:

```bash
uv run swatplus-ai serve /path/to/project   # Editor project folder or TxtInOut folder; listens on 127.0.0.1:8765
pnpm -C ui dev                              # http://localhost:5173, proxies /api to 127.0.0.1:8765
```

**Mock mode.** Set `VITE_USE_MOCK=1` (uncomment the line in `ui/.env.development`, or put it in a git-ignored `ui/.env.development.local`) and run `pnpm -C ui dev`. Every call then goes to `src/lib/mockApi.ts`, which serves the JSON files in `src/mock/` with a short delay so loading states are visible.

**Built bundle.** `pnpm -C ui build` writes `ui/dist/`; `uv run swatplus-ai serve /path/to/project --static-dir ui/dist` serves it at http://127.0.0.1:8765.

Other scripts: `pnpm -C ui lint` (type check, as in CI), `pnpm -C ui preview`, and `pnpm -C ui gen:types`, which regenerates `src/lib/schemas.ts` from the Python API view-models (`scripts/gen_ts.py`, run through `uv`). A Python test fails when the committed file is out of date.

## Routes

- `/`: Home (project summary, basin location map, land-use breakdown, recent activity)
- `/setup`: Setup Check (findings from the bundled rules)
- `/calibration`: Calibration
- `/evaluation`: Evaluation

`/dashboard`, `/chat` and unknown paths redirect to `/`.

## What works against `serve`

`serve` implements `/api/project`, `/api/findings` and `/api/landuse`. The other endpoints (`/api/hydrograph`, `/api/iterations`, `/api/cal-parameters`, `/api/activity`) answer HTTP 501, and the UI shows a "not available yet" card in their place; a stopped server or a broken project shows a "could not load" card with the error instead. The Calibration and Evaluation pages therefore only show data in mock mode. The assistant bar is disabled outside mock mode; in mock mode it gives canned replies.

## Stack

React 18 + TypeScript, Vite 5, Tailwind CSS v3, shadcn/ui primitives (`src/components/ui/`), lucide-react, recharts, react-router-dom, react-simple-maps with bundled `world-atlas` data, react-markdown. Fonts are bundled through `@fontsource`.
