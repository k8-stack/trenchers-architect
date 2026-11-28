# FE1: connect the Robinhood frontend to the new backend on ft-1, deployed on Vercel

## Goal
A Vercel deployment of the frontend (branch `hood-v3-fe` of `TrenchersAI/trenchers_fe`, which contains `ft-1-hood` plus T11b and T11c) that
talks to the NEW Robinhood backend on the testing tenant ft-1, so Anand can open the Robinhood screens in a browser and see the
rebuilt data and live trades. Produce the URL and a short check report.

## What exists (verify each)
- Frontend: `ft-1-hood` is the frontend code for the hood lane; `ft-1` is the branch already deployed on Vercel for the ft-1 tenant.
  `hood-v3-fe` = ft-1-hood + T11b (dollar chart, early buyers, unknown states) + T11c (pending trader, trader_update frame). Deploy THIS.
  Env read in `src/lib/env.ts`, `src/lib/hood-api.ts`, `src/lib/hood-env*`: `VITE_HOOD_API_BASE_URL` (or `VITE_HOOD_API_BASE`), `VITE_HOOD_WS_URL`. Find every variable the hood screens need.
- Backend on ft-1 (testing cluster, `KUBECONFIG=~/.kube/hood-testing`, namespace `ft-1`, you may use `kubectl -n ft-1 ...`):
  - `evm-api` (Ingress `t-hood-ft-1.trenchers.ai`): new reader on database `robinhood` for 13 routes (`ST_EVM_API_DB_V3=robinhood`, `ST_EVM_API_V3_ROUTES=...`). Routes: `docs/architecture/robinhood-v3/10-api-reader.md` on solana-terminal `feat/hood-v3`.
  - `st-ws-server` (Ingress `t-ws-ft-1.trenchers.ai`): forwards Redis channel `robinhood:pulse:events` (live trades from evm-fold). It is Running but NOT Ready (its Postgres `postgres` StatefulSet in ft-1 is at 0), so the Ingress may have no endpoint. Fix that the smallest safe way (scale `postgres` to 1 if that is all it needs, or adjust only what is needed in ft-1) and record what you changed.
  - `st-api` (Ingress `t-api-ft-1.trenchers.ai`) is at 0 replicas. Find out whether the hood screens need it (login, wallet, settings). Bring up only what is needed, in ft-1 only. Login whitelist: see memory note tenant-login-allowlist if relevant.
  - DO NOT touch `evm-fold`, `evm-enrich`, `clickhouse-evm`, `redis`, or databases `robinhood`, `robinhood_raw`, `pulse_evm`. Do not change resource quota or node pools.
- Vercel: token in `~/.vercel.env` (exported as VERCEL_TOKEN for you). Find the Vercel project that serves `ft-1` (`vercel project ls`, `vercel ls`; memory notes vercel-preview-privy-origins and vercel-dev-domain-custom-environment explain previews, Privy allowed origins and custom environments). Deploy `hood-v3-fe` as a PREVIEW (never production) with the hood env set for that preview/branch only. If Privy blocks the preview origin, say exactly which origin must be added (do not change Privy production settings yourself).
- Never print the Vercel token or any secret. Never deploy to production. Never modify `main`, `dev` or the `ft-1` branch itself.

## Do
1. Inventory: env vars, which backend hosts the hood screens call, CORS (does evm-api / ws-server allow the Vercel origin?), current ft-1 Vercel project and its env.
2. Backend reachability from outside: `curl https://t-hood-ft-1.trenchers.ai/robinhood/pulse`, a token route, and a WebSocket connect to `t-ws-ft-1` that receives a `terminal_trade` frame. Fix ft-1 only if needed (st-ws-server readiness, CORS env on evm-api).
3. Deploy the preview from `hood-v3-fe` with the right env. If a code change is needed (env name, CORS, small wiring), make it on a branch off `hood-v3-fe`, open a PR into `hood-v3-fe`, and build with `pnpm build` locally (type check) before deploying.
4. Check in the deployed app (fetch the pages and API calls; a headless browser if available): board loads tokens, a token page shows header, chart, trades, holders, top traders; live trades arrive; a pending trader fills in.
5. Report: preview URL, env set, every ft-1 change made (with how to undo), what works, what does not, with evidence (HTTP codes, a frame sample with no secrets). Status JSON as usual; `pr` may be null if no code change was needed.
