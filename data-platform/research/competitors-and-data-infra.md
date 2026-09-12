# Research: competitor terminals (Axiom, GMGN, BullX, Padre, Nova, Trojan, Photon, Bloom, Maestro) and data-infrastructure comparables

*Primary-source research, 2026-09-12. Tags: `[P]` = the vendor's own docs/pages, `[P-obs]` = first-hand observation (DNS, TLS, CT logs, headers, client bundle), `[S]` = secondary, `[INF]` = inference. The report is in several parts; the final part corrects two earlier findings (Nova, Trojan) and both versions are kept so the correction is visible. Input for `external-research.md` and `../multi-region-architecture.md`.*

---

# Infrastructure & Architecture of Crypto Trading Terminals and Their Data Platforms

**Research date:** 2026-09-12. **Method:** official docs, CT (Certificate Transparency) logs via crt.sh, DNS, live HTTP header/banner fingerprinting, GitHub code search, YC/job listings, and reverse-engineered third-party SDKs. WebSearch budget (200 calls) was exhausted mid-task; the later half is direct-URL fetching and network observation only.

**Source-quality legend:** `[P]` primary/first-party (vendor docs, own site, own repo, CT log, live response I observed). `[P-obs]` directly observed by me over the network this session. `[S]` secondary (third-party SDK, community reverse-engineering). `[INF]` my inference, never stated by a source.

---

## 1. Axiom (axiom.trade)

Axiom is by far the most legible of the terminals, because its serving tier leaks banners and its certificate history is public.

### FACT — company

- `[P]` YC profile (https://www.ycombinator.com/companies/axiom): **Winter 2025 batch**, "Trade memecoins, perpetuals, and earn yield." Founders **Henry Zhang (CEO)**, ex-TikTok generative AI for ads; **Preston Ellis (CTO)**, ex-Doordash intern, EECS at UC Berkeley. Team size listed as **2**. HQ San Francisco; **all engineering roles posted in Austin, TX**.
- `[P]` Six open roles: Founding Engineer ($150K–$500K + 0.5–1.5% equity), and **Rust Engineer / Backend / Frontend / Full Stack / Systems Engineer, all at $320K–$465K**. The individual descriptions are behind a YC login (workatastartup.com/jobs/104822-104826 return title-only), so the only stack signal extractable from job posts is **the existence of a dedicated Rust Engineer role**. Salary band is itself a signal about who they are competing with for latency engineers.
- `[P]` Docs (https://docs.axiom.trade/) are a GitBook, 34 pages, consumer-facing only. The FAQ still says *"Axiom currently supports Solana with many more chains to be implemented."* — **this is stale relative to their infrastructure** (see below).

### FACT — serving tier, observed

- `[P-obs]` **The API and WebSocket tier runs uWebSockets.** `https://api.axiom.trade/server-time`, `api3`, `api8`, `cluster-global2`, and `orders-v2` all return `<html><body><h1>File Not Found</h1><hr><i>uWebSockets/20 Server</i></body></html>`. That is the uWS C++ HTTP/WS library (commonly `uWebSockets.js` under Node) serving both HTTP and WS from one process.
- `[P-obs]` **`cluster-*.axiom.trade` hosts are the WebSocket servers.** `https://cluster-global2.axiom.trade/` and `https://cluster-gcp-mec1.axiom.trade/` both return the literal string **`Welcome to the main Axiom WebSocket server!`**.
- `[P-obs]` **Frontend is Next.js on Vercel behind Cloudflare.** `axiom.trade/favicon.ico` returns `x-vercel-id`, `x-vercel-cache: HIT`, `x-matched-path: /[[...notFound]]` (Next.js App Router catch-all), with `server: cloudflare` and `cf-ray` in front. `docs.axiom.trade` is GitBook, also on Vercel (`x-gitbook-route-site`), also behind Cloudflare.
- `[P-obs]` `api.axiom.trade` returns `405` on GET with `access-control-allow-origin: https://axiom.trade` — a POST-only, origin-locked API. Root page CSP includes only `https://challenges.cloudflare.com`, i.e. **Cloudflare Turnstile** gates the app.
- `[P-obs]` `telemetry.axiom.trade` returns `{"message":"Route GET:/ not found","error":"Not Found","statusCode":404}` — the exact Fastify 404 envelope. So not everything is uWS.
- `[P-obs]` `base.axiom.trade` 302-redirects to `vercel.com/sso-api?...` — a Vercel project with Deployment Protection enabled.

### FACT — regions, from Certificate Transparency

`[P]` crt.sh returns **153 distinct names under axiom.trade**. The region set is unambiguous:

```
cluster-gcp-usc1  cluster-gcp-use1  cluster-gcp-usw1
cluster-gcp-euc1  cluster-gcp-euw1
cluster-gcp-asia1 cluster-gcp-aus1  cluster-gcp-sae1  cluster-gcp-mec1 (and mec-1)
```

These map one-to-one onto **GCP region short names** — `us-central1`, `us-east1`, `us-west1`, `europe-central2`, `europe-west1`, `asia-*`, `australia-southeast1`, `southamerica-east1`, `me-central1` — and onto the region-picker labels (US-C, US-E, US-W, EU-C, EU-W, ASIA, AUS, SA-E, ME-C) named in the brief. `[P-obs]` All nine resolve and are live: eight return HTTP 444 with body `{}`, `cluster-gcp-mec1` returns 200 with the WebSocket banner.

A **second, non-GCP generation** exists alongside: `cluster-usc2`, `cluster-use2`, `cluster-usw2`, `cluster-euc2`, `cluster-euw2`, `cluster-asia2`, `cluster-global2`, `cluster-global1-heavy`, `cluster-base-global1/2`, and plain `cluster2`…`cluster9`.

`[S]` A reverse-engineered Rust SDK (https://github.com/vibheksoni/axiomtrade-rs, `docs/src/reference/endpoints.md`) maps the numbered clusters to regions: `cluster3` = US Central, `cluster5` = US East, `cluster6` = EU West, `cluster2` = EU Central, `cluster8` = EU East, `cluster4` = Asia, `cluster7` = Australia, `cluster9` = Global, `socket8` = US West/Global. `[INF]` The `cluster-gcp-*` names are the newer generation and the bare-numbered ones the legacy set; Axiom appears to have run two region fleets concurrently.

### FACT — multi-chain, from CT and captured traffic

`[P]` CT names reveal per-chain API fleets that the docs never mention: `base-api1..4` / `api1-base`, `bnb-api1..4` / `api1-bnb` / `api2-bnb`, `eth-api1..4`, **`robinhood-api1..4`**, `pred-api1/2` + `pred-search` + `pred-context` (prediction markets), plus `orders-bnb`, `orders-eth`, `orders-robinhood`, `pulse-bnb1/2`, `pulse-rh1/2`, and a per-chain `eucalyptus` service family (`eucalyptus`, `eucalyptus-base`, `eucalyptus-bnb`, `eucalyptus-eth`, `eucalyptus-robinhood`).

`[S]` Captured browser traffic (https://github.com/ChipaDevTeam/AxiomTradeAPI-py, `data/init-curls.txt`) confirms live EVM endpoints: `api.axiom.trade/batched-evm-balance`, `/batched-evm-token-balances`, `/batched-bnb-nonces`, and `api2-bnb.axiom.trade/tracked-wallets-v2`.

**Pattern:** Axiom's multi-chain model is **a separate service fleet per chain, replicated by name**, not a chain-agnostic pipeline. `eucalyptus`, `pulse`, `orders`, and `api` each get a `-base` / `-bnb` / `-eth` / `-robinhood` sibling. That is fan-out-by-copy, and it is visible in the DNS.

### FACT — the transaction path is deliberately *not* behind the CDN

This is the single most interesting finding.

- `[P-obs]` `tx.axiomext.net` resolves to `54.169.55.91` → rDNS `ec2-54-169-55-91.ap-southeast-1.compute.amazonaws.com` — **bare AWS EC2 in Singapore, no Cloudflare**. It serves `nginx/1.28.0`, a Let's Encrypt `*.axiomext.net` cert, `access-control-allow-origin: *`, and 405 on GET (POST-only). DNS for axiomext.net is on **Route 53**.
- `[P-obs]` Everything on `axiom.trade` is Cloudflare-proxied; `axiomext.net` is not.

`[INF]` Axiom split its *write* path onto a separate apex on raw EC2 precisely so transaction submission does not traverse Cloudflare. This mirrors what Nozomi publishes for its own product — `[P]` https://use.temporal.xyz/nozomi/endpoints.md offers each of its 9 regions twice: a **direct** host ("the lowest possible latency for servers and co-located infrastructure") and a **Cloudflare** host ("for users on home or mobile connections… TLS termination at the edge"). Axiom has built the same split internally.

### FACT — the client races five transaction-landing providers

`[S]` The captured page-load traffic shows the Axiom **web client itself** health-pings, on load:

```
https://nozomi.temporal.xyz/ping
https://axiom-ca.gateway.astralane.io/gethealth?api-key=Axiomozy...
https://slc.mainnet.block-engine.jito.wtf/api/v1/getTipAccounts
https://sender.helius-rpc.com/ping
```

and the Rust SDK's endpoint reference adds `tx.axiomext.net/ping` plus the full **0slot** fleet (`la1`, `ny3`, `de1`, `ams1`, `jp1.0slot.trade/health`) and the full **Nozomi** fleet (`lax1`, `ewr1`, `ams1`, `fra2`, `ash1`, `sgp1`, `tyo1`, `pit1`).

`[P-obs]` I verified these are real: `https://axiom-fra.gateway.astralane.io/gethealth` returns 200; `tx.axiomext.net/ping` returns 200. The Astralane API key is literally prefixed `Axiom` and the gateway hostnames are `axiom-fra` / `axiom-ca` — **Astralane runs Axiom-dedicated gateways**.

`[P]` Corroborating the provider set: 0slot publishes "Frankfurt, Amsterdam, New York, Tokyo and Los Angeles" and "dedicated Stake Weighted Quality of Service that is not shared with others" (https://0slot.trade/); Nozomi claims "same-slot at median, 1 slot at p90" (https://temporal.xyz/); Jito documents 8 mainnet block-engine regions, 5-transaction all-or-nothing bundles, 1000-lamport minimum tip, "parallel auctions… at 50ms ticks" (https://docs.jito.wtf/lowlatencytxnsend/).

**Pattern:** Axiom does not pick a transaction relay server-side. It **measures latency to ~5 independent relays from the user's browser and routes accordingly.** Combine that with the `cluster-gcp-*` region picker and the model is: *let the client choose both its read path (nearest WS cluster) and its write path (fastest relay).*

### FACT — other named third parties

`[S]` from captured traffic: **Turnkey** for key management (`api.turnkey.com/public/v1/query/whoami`, header `x-client-version: @turnkey/sdk-server@1.7.3`; login response carries `org_id`/`user_id`/`client_secret` as Turnkey identifiers). **QuickNode** for Arbitrum RPC (`hardworking-magical-replica.arbitrum-mainnet.quiknode.pro`) — `[INF]` for the Hyperliquid bridge. **Hyperliquid** direct (`api.hyperliquid.xyz/info`). **Helius Sender**. `[P]` CT also shows `sendy-api` / `sendy-real-api.axiom.trade`, `[INF]` an internal wrapper around Helius Sender.

`[S]` A notable endpoint: `api3.axiom.trade/user-nonce-accounts` — `[INF]` Solana **durable nonce accounts**, the standard technique for pre-signing transactions that don't expire with the blockhash. That is a latency optimization, not a convenience feature.

### INFERENCE — Axiom

- The `cluster-gcp-*` naming is strong but circumstantial evidence of **Google Cloud** for the WebSocket fleet. Every host is Cloudflare-proxied, so I could not confirm an origin ASN. `[INF]`
- `test-latency-ams3`, `test-latency-nyc3`, `test-latency-sgp1` in CT use **DigitalOcean region slugs** (ams3/nyc3/sgp1). `[INF]` Axiom benchmarked or ran DO capacity at some point.
- Data stores: **nothing public.** No CT name, header, or doc reveals ClickHouse, Postgres, Redis, or Kafka. Do not assert any.

### What this demonstrates

Region-pinned stateful WebSocket fan-out as a *user-selectable* setting; per-chain service replication rather than a unified multi-chain pipeline; and a hard architectural split between the CDN-fronted read path and a bare-metal, client-raced write path.

---

## 2. GMGN (gmgn.ai)

### FACT — chains and API

- `[P]` https://github.com/GMGNAI/gmgn-skills (`skills/gmgn-swap/SKILL.md`) — **supported chains: `sol / bsc / base / eth / robinhood / arc / stable`**. Note `robinhood` (Robinhood Chain), `arc`, `stable` — GMGN and Axiom both added Robinhood Chain.
- `[P]` API host is **`https://openapi.gmgn.ai`** (`src/config.ts`, hardcoded). Auth: `X-APIKEY` + timestamp + `client_id`; swaps additionally require an **Ed25519 signature** (`X-Signature`) from a locally-held private key.
- `[P]` Rate limiting is a **leaky bucket, `rate=20` / `capacity=20`, with per-route weights** (`POST /v1/trade/swap` weight 5). The older Cooperation API docs state "one call every 5 seconds" per key and "default rate limit is 1 request per second" (https://docs.gmgn.ai/index/cooperation-api-data-crawling-ip-whitelist).
- `[P]` Solana trading API (https://docs.gmgn.ai/index/cooperation-api-integrate-gmgn-solana-trading-api): three endpoints — `/defi/router/v1/sol/tx/get_swap_route`, `/txproxy/v1/send_transaction`, `/defi/router/v1/sol/tx/get_transaction_status`. Client signs locally; GMGN proxies submission. **"JITO Anti-MEV"** via `is_anti_mev`, with *"If `is_anti_mev` is `true`, `fee` needs to be at least 0.002"* SOL.
- `[P]` Order state machine: `pending → processed → confirmed`, or `failed` / `expired`.
- `[P]` EVM API (https://docs.gmgn.ai/index/cooperation-api-integrate-gmgn-eth-base-bsc-trading-api) uses "normal rpc or **anti-pinch rpc**" — no named private-mempool provider. Anti-MEV is **not supported on Base**.

### FACT — the one infrastructure claim they publish

`[P]` gmgn-skills `Readme.md`, verbatim: **"Same RPC routing as GMGN's web trading interface, multi-region deployment, millisecond response — order submission under 0.3 seconds end-to-end."**

That is GMGN's only public multi-region statement. No region list, no picker, no endpoint per region.

`[P]` Also verbatim, and telling: *"No more scraping web pages or getting blocked by Cloudflare."* GMGN treats its own Cloudflare bot wall as the thing the API exists to bypass.

`[P]` And a candid disclaimer: *"We do not currently offer enterprise-grade High Availability (HA) or High Throughput APIs."*

### FACT — transaction settings (consumer docs)

`[P]` https://docs.gmgn.ai/index/gmgn-fees-settings: **Priority Fee** ("used to bribe nodes to prioritize your tx", max 2 SOL) + **Tip Fee** ("Paid to private nodes for faster processing"). Three anti-MEV tiers, verbatim: *"Off protection: transactions sent to all nodes, very fast"* / *"Reduced protection: transactions sent to limited nodes, fast, may be front-run"* / *"Secure protection: transactions sent to safe nodes, slightly slower, with compensation."* Users may supply a **custom RPC** for simultaneous submission. **Jito is not named in the consumer docs**, only in the developer API.

### FACT — observed infrastructure

- `[P-obs]` DNS on **Route 53**; serving via **Cloudflare** (`server: cloudflare`, Turnstile, `cf-mitigated: challenge` on `ws.gmgn.ai`). `openapi.gmgn.ai` and `ws.gmgn.ai` are `CNAME → *.cdn.cloudflare.net`.
- `[P-obs]` `openapi.gmgn.ai` returns **`x-envoy-upstream-service-time: 0`**. Envoy sits between Cloudflare and the application. `[INF]` That implies an Envoy-based ingress or service mesh, i.e. Kubernetes.
- `[P-obs]` CT logs for gmgn.ai return only **5 names** (`*.gmgn.ai` wildcard, `gmgn.ai`, `docs`, `memecoin`, `test-ip`). A wildcard cert deliberately hides the subdomain surface — the exact opposite of Axiom's posture, and worth noting as a defensive choice.
- `[P-obs]` Their production **CSP header is a bill of materials**. `connect-src` includes `wss://beta.helius-rpc.com` (**Helius**), `https://gmgn-upload-video.s3.us-west-2.amazonaws.com` (**AWS S3, us-west-2**), `https://gmgn-cooking.s3.filebase.com` (**Filebase**), `https://*.sentry.io`, `https://*.intercom.io`, and public RPCs `eth.merkle.io`, `mainnet.base.org`, `56.rpc.thirdweb.com`, `bsc-rpc.publicnode.com`, `cloudflare-eth.com`. `img-src` reveals the token-image fallback chain: `pump.mypinata.cloud`, `ipfs.io`, `cf-ipfs.com`, `gateway.pinata.cloud`, `*.ipfs.nftstorage.link`, `*.quicknode-ipfs.com`, `gateway.irys.xyz`, `static.alchemyapi.io`, `dd.dexscreener.com`. `frame-src` shows the analytics partners they embed: `bubblemaps.io`, `insightx.network`, `faster100x.com`, `pro.chaininsight.vip`.
- `[P]` A quiet operational detail with real consequences: **"Only IPv4 requests are supported; IPv6 is currently not supported."**
- `[S]` A third-party client (christianfm10/ravexutils) records internal path prefixes `/pf/api/v1`, `/vas/api/v1`, `/td/api/v1`, `[INF]` suggesting service decomposition behind one hostname.

### INFERENCE — GMGN

Their published "multi-region deployment" is **not surfaced to the user** — there is no region picker, no per-region hostname in CT or DNS. `[INF]` GMGN does multi-region as a server-side routing concern behind one anycast Cloudflare hostname; Axiom exposes it as a user setting. These are opposite philosophies on the same problem.

### What this demonstrates

Single-hostname, CDN-anycast, server-side-routed multi-region — plus an unusually rich public API-as-product surface (Ed25519-signed trading API, agent skills, leaky-bucket weights) that most terminals do not offer at all.

---

## 3. Photon, BullX, Trojan, Padre, Nova

A parallel docs/search sweep on these five was still running when I wrote this; everything below is my own direct network and CT observation, which is the more reliable half anyway. **Public engineering material for all five is essentially nil** — no engineering blogs, no status pages, no conference talks, no GitHub orgs found.

### BullX (bullx.io / neo.bullx.io)

- `[P-obs]` Cloudflare DNS + proxy; **frontend on Vercel** (`x-vercel-id` behind `server: cloudflare`). `neo.bullx.io` is `CNAME → cname.vercel-dns.com` and serves `server: Vercel` **unproxied**.
- `[P]` CT (27 names) reveals the service split: `api.bullx.io`, `api-edge.bullx.io`, `api-neo-edge.bullx.io`, `data.bullx.io`, **`stream.bullx.io` / `stream2` / `streamv2`** (the WS tier), `image.bullx.io`, `legacy`, `v8`, `backup` / `backup2` / `neo-backup`, `qa1`, `sandbox`, `staging`, `beta`.
- `[P]` Per-chain hosts: **`sol.bullx.io`**, **`tron.bullx.io`**, **`hyper-router.bullx.io`**. `[P-obs]` `tron.bullx.io` and `sol.bullx.io` are Vercel deployments — per-chain *frontends*, not per-chain backends.
- `[INF]` **No region-suffixed hostnames exist.** BullX uses "edge" naming (`api-edge`, `api-neo-edge`) instead of an Axiom-style region fleet. Either they rely on CDN anycast, or regional routing happens invisibly.

### Padre (trade.padre.gg)

- `[P-obs]` Cloudflare in front, **Vercel** frontend (`trade.padre.gg`, `submit.padre.gg` both `x-vercel-cache: HIT`). Backend hosts are Cloudflare-proxied; origins hidden.
- `[P]` CT (31 names) shows the most granular service decomposition of the five: `backend1`, `backend2`, `backend3`, `backend2137`, **`candles.padre.gg` / `candles2`** (a dedicated OHLCV service), `live-pnl`, `pnl-cards`, `cards`, `thumbnails`, `media-cache`, `user-content`, `custom-backgrounds`, `auth`, **`sentry2.padre.gg`** (self-hosted Sentry), `alpha-v2`, `intro`, `docs`.
- `[P]` Two **wildcard** certs are the interesting part: **`*.txn-service.padre.gg`** and **`*.dd.padre.gg`**. `[INF]` A wildcard under `txn-service` strongly implies **per-region or per-provider transaction submission hosts** — the same shape as Axiom's `tx-asia` / `tx-pro` / `tx-custom`. `[P-obs]` `dd.padre.gg` returns 405 (POST-only).
- `[P-obs]` `docs.padre.gg` 302-redirects to the SPA; there is no readable documentation site.

### Nova (tradeonnova.io)

The outlier, and the most architecturally distinctive.

- `[P-obs]` **Not on Cloudflare and not on Vercel.** Nameservers are `ns1/ns2.kirklanddc.com`; the A record `64.31.3.235` has rDNS `235-3-31-64.static.reverse.lstn.net` — a colocation/bare-metal provider, not a hyperscaler.
- `[P-obs]` Every host — `tradeonnova.io`, `api.tradeonnova.io`, `dubai.tradeonnova.io`, `docs.tradeonnova.io` — returns **`server: Cowboy`**. Cowboy is the **Erlang/OTP** HTTP server, i.e. an Erlang or Elixir (Phoenix) backend.
- `[P]` CT (27 names) includes **`dubai.tradeonnova.io`** — an explicit region host — plus `api`, `api2`, `dashboard-api`, `waitlist-api`, `click` / `click2`, `pnl-card`, `download`, and a full mobile mirror set (`m.click`, `m.dashboard`, `m.pnl-card`, `m.waitlist`).
- `[INF]` Erlang/Elixir on colo bare metal is a deliberate choice for massive concurrent WebSocket fan-out — the BEAM's core competence — and rejects the CDN entirely. This is the only one of the six that looks like a from-scratch realtime system rather than a Node/Vercel stack.

### Trojan (trojan.xyz)

- `[P-obs]` `server: openresty` (nginx + Lua) on **AWS us-west-2** (`ec2-44-232-173-249.us-west-2.compute.amazonaws.com`), DNS at Spaceship. **Not on Cloudflare.**
- `[P]` CT returns only **3 names** (`*.trojan.xyz`, apex, `www`) — a wildcard hides everything. `[INF]` Trojan is a Telegram-first bot; the marketing site is the only web surface, so the absence of a service fleet in DNS is expected rather than informative.

### Photon (photon-sol.tinyastro.io)

- `[P-obs]` Cloudflare, returns **403 with a bot challenge** to non-browser clients.
- `[P]` CT for `tinyastro.io` (13 names) is small but pointed: **`ws-token-sol.tinyastro.io`** and `ws-token.tinyastro.io` (a per-chain WS naming convention), `ws-token-staging-sol`, `img.tinyastro.io`, **`ippfs.tinyastro.io` and `ippfs-gateway.tinyastro.io`** (their own IPFS gateway for token metadata/images), `trippynode.tinyastro.io` (`[INF]` a self-run node), `photon-staging`, `reveal`.
- `[P-obs]` **No docs site exists** — `docs.photon-sol.tinyastro.io`, `docs.tinyastro.io`, and `photondocs.com` all fail to resolve.
- `[INF]` The `ws-token-sol` suffix implies Photon planned or shipped the same per-chain WebSocket split as Axiom's `eucalyptus-*` family.

### What this demonstrates

Four of five converge on **Cloudflare + Vercel frontend, opaque proxied backend**, with the interesting architecture hidden behind the CDN. The signal that survives is naming: `stream*` (BullX), `candles*` + `*.txn-service` (Padre), `ws-token-*` (Photon). Nova is the exception that proves the point — Erlang on colo, no CDN, an explicit Dubai region.

---

## 4. Data-infra comparables

### Helius LaserStream — the reference for Solana streaming with replay

`[P]` https://www.helius.dev/docs/laserstream — "wire-compatible with the open Yellowstone gRPC protocol," ingesting **shreds directly from Solana leaders** rather than reading a Geyser plugin on one node.

**Replay window (the load-bearing number):** `[P]` https://www.helius.dev/docs/laserstream/historical-replay — *"You can replay up to ~24 hours (~216,000 slots) of history, regardless of which commitment level you subscribe with."* But it is **two-tier**: *"LaserStream keeps roughly the last ~20 minutes of slots in memory"* with full fork semantics, and *"Anything older is served from a historical store that holds finalized blocks only… you won't see forked or dropped slots or intra-slot account updates in that range, even on a processed or confirmed subscription."* Out of window → `Operation was attempted past the valid range`.

**This is the trap to design around:** "resume from slot" is *not* a transparent gap-fill. An outage longer than ~20 minutes silently changes the semantics of the backfilled range.

**Reorg model:** `[P]` https://www.helius.dev/docs/laserstream/delivery-guarantees — *"a processed slot may later be skipped or forked away. **Geyser does not send explicit rollback notifications for forked-away updates.**"* Fork reconciliation is entirely the consumer's problem. Commitment table: processed ~400ms (may break ordering during forks), confirmed a few seconds, finalized ~12–15s.

**Reconnection:** `[P]` https://www.helius.dev/docs/laserstream/clients — *"the client automatically reconnects and resumes streaming from your last processed slot."*

**Regions:** `[P]` 9 mainnet endpoints — `ewr`, `pitt`, `slc`, `lax`, `lon`, `ams`, `fra`, `tyo`, `sgp` (`laserstream-mainnet-<region>.helius-rpc.com`).

**Filters/limits:** `[P]` `SubscribeRequest` with accounts/transactions/slots/blocks/blocksMeta/entry maps; AND between fields, OR within arrays; opt-in **zstd** ("70-80% bandwidth reduction"); default **10 KB log truncation**; **cuckoo filters** above ~10,000 accounts (~3–4 bytes/account, <1% false positives, never false negatives).

**Two documented inconsistencies** worth not quoting blindly: the delivery-guarantees page says **exactly-once**, the overview page says **at-least-once**; the launch blog says Professional $999/mo for mainnet, the pricing page says **Business $499/mo**.

`[P]` **Yellowstone gRPC itself** (github.com/rpcpool/yellowstone-grpc, Triton One): `from_slot` is **field 11 in the upstream proto** — slot-resume is part of the open protocol, not a Helius extension. What providers differ on is *how deep* they back it. `[P]` **Shyft**: *"maximum lookback depth is 150 slots"* (~60s) — 1,440× shallower than LaserStream. Shyft also runs "5 regional clusters - NY, VA, Fra, Ams, Sgp" and describes "a proprietary Rust-based accounts engine" (docs.shyft.to/llms-full.txt).

### StreamingFast Firehose / Substreams — the reference for cursors + undo

`[P]` **Ingest:** the Reader Node spawns the chain binary as a **subprocess and reads Firehose Protocol lines from stdout** (`FIRE BLOCK <num> <hash> <parent_num> <parent_hash> <lib_num> <ts> <base64>`). Two flavors: instrumented node (Extended Block) or `fireeth tools poller` against RPC (Base Block — "only the data exposed by an RPC endpoint"). Components: reader → merger → relayer → firehose → substreams.

`[P]` **Durable log:** not Kafka. **Merged block files in object storage** — dbin-packed protobuf, bundles of exactly **100 blocks**, via the `dstore` abstraction over local FS / GCS / S3 / Azure / MinIO / Ceph ("For production deployments outside of cloud providers, StreamingFast recommends Ceph"). Three separate stores: one-block, merged-blocks, and **forked-blocks**.

`[P]` **Cursors** (from `sf/firehose/v2/firehose.proto`): `string cursor` — **opaque**. *"Controls where the stream of blocks will start which will be immediately after the Block pointed by this opaque cursor… This value takes precedence over `start_block_num`."* A `Fetch.Block` RPC resolves a cursor back to its exact block on its exact fork.

`[P]` **Reorg:** `enum ForkStep { STEP_NEW=1; STEP_UNDO=2; STEP_FINAL=3; }` (v2 renamed `STEP_IRREVERSIBLE` → `STEP_FINAL`). `final_blocks_only` gives you only `STEP_FINAL`. Substreams uses a **watermark, not per-block undos** — `BlockUndoSignal`, verbatim: *"delete all stored data for blocks whose number is strictly greater than `last_valid_block.number`, then resume the stream using `last_valid_cursor`… A single BlockUndoSignal may revert multiple consecutive blocks."* And the critical discipline: *"Best practice: atomically delete reversible data AND persist `last_valid_cursor` together in the same transaction."*

`[P]` Server-side this is **ForkDB**, "a graph-based data structure that mimics the forking logic used by the native blockchain node," emitting `new 1b, new 2b, undo 2b, new 2a, new 3a`. Forked blocks are pruned at a **default 50,000-block distance**.

`[P]` **The SQL sink implementation is publishable prior art**: a `substreams_history` table (`op` char I/U/D, `table_name`, `pk`, `prev_value` JSON, `block_num`), populated only in the reversible segment, replayed in reverse on undo, and pruned at finality. Stated limits: primary keys required on all tables; "ClickHouse sink supports re-org handling but with a slight delay compared to PostgreSQL."

`[P]` **Solana is first-class**: `mainnet.sol.streamingfast.io:443` plus a separate `accounts.mainnet.sol.streamingfast.io:443`. Their Yellowstone-migration page frames the cost difference bluntly — Yellowstone bills credit units, Substreams bills TB consumed, with caches for "blocks without voting transactions" and "transactions filtered by program ID."

### Goldsky — Mirror is legacy; Turbo is the product

`[P]` https://docs.goldsky.com/mirror/introduction: *"Mirror is Goldsky's original pipeline product, **superseded by Turbo**."* Turbo uses **Apache DataFusion** instead of Flink; data moves as **RecordBatches**.

`[P]` **Reorg model** (https://docs.goldsky.com/turbo-pipelines/delivery-guarantees), verbatim: *"When Goldsky first ingests a block it verifies a continuous block-hash chain; if the parent hash doesn't match… the platform walks backwards issuing deletes and updates into the dataset until the chain is consistent again. Those deletes and updates flow through your pipeline like any other record… For append-only destinations (Kafka, S3, webhooks), your consumer sees the correction records and must apply them itself."*

The mechanism is a **CDC changelog column, `_gs_op`** (`c`/`i` insert, `u` update, `d` delete — Debezium convention; published as the Kafka header `dbz.op`). ClickHouse sinks are auto-created as `ReplacingMergeTree(insert_time, is_deleted)`.

`[P]` **Delivery:** *"at-least-once… Turbo does not provide exactly-once delivery."* Two-phase checkpointing: sinks flush and commit at an epoch marker, then sources commit their read position only after **every** sink ACKs. Interval is "low-seconds" and **not configurable**.

`[P]` Sinks: Postgres, Postgres-aggregation, ClickHouse, MySQL, Webhook, Kafka, S3, SQS, EventBridge, Pub/Sub, S2, Blackhole. `[P]` Their own blog confirms they **run Firehose internally**: "a reader node (modified geth), merger node, indexer node, object store, relayer node, and Firehose node," with S3 as the object store.

`[P]` **Solana on Goldsky is Turbo-only, "with full history from genesis"** — `solana.blocks/transactions/instructions/token_transfers/native_balances/token_balances/rewards`. **NOT FOUND:** any Goldsky page describing Solana slot-fork corrections. All reorg prose is EVM-shaped.

### SQD (Subsquid)

`[P]` Workers + scheduler + **Portal** over **Parquet chunks in object storage**; 130–140 networks (their own pages disagree). Portal *"tracks chain-specific finality rules and communicates reorgs as **structured rollback events in the stream**"*, with a separate `/finalized-stream` endpoint and NDJSON responses. The SDK's `TypeormDatabase` supports hot blocks by default; file stores consume the finalized stream instead. Explicit caveat: *"Database rollback does not undo external side effects such as Kafka messages or HTTP requests."*

`[P]` **Solana**: 6 tables (instructions, transactions, balances, token_balances, rewards, logs), from genesis, **"sub-second hot-path latency"**, free dev endpoint `portal.sqd.dev/datasets/solana-mainnet`. Solana-specific fork semantics: **NOT FOUND**.

### Envio HyperSync

`[P]` "Built from the ground up in Rust," "**Up to 2000x faster than RPC**," historical backfills at "**30,000+ events per second**." Query model is block-range + filter + **field selection**, with a `rollback_guard` in the response that *"Detects chain reorganizations between successive queries"* and a `next_block` for gap-free pagination. `[P]` HyperIndex reorg support: `rollback_on_reorg` on by default, `max_reorg_depth` **default 200 blocks all chains**; *"Reorg detection is guaranteed when using HyperSync as your data source."*

`[P]` **Solana is early-access/beta and gated** ("talking to us… on Discord"); `hypersync-client-solana` at 0.2.0. **NOT FOUND:** Envio's internal storage format. Parquet/Arrow appear only as *client output* formats. Claims circulating about ClickHouse/S3/Cap'n Proto internals are third-party and unverified — do not cite them.

### Dune

`[P]` Three generations, all documented by Dune: **Postgres** (per-chain, "over a million IOPS across our ethereum read-replicas", died on operational fragility) → **Spark/Databricks** ("not performant and not interactive enough") → **DuneSQL, a Trino fork**. Scale from their Trino Fest 2023 talk: ">4,000 CPUs hourly, >100 billion S3 requests/month, 10+ clusters."

`[P]` **Storage: Parquet + Delta Lake internally** (https://docs.dune.com/query-engine/dunesql-architecture.md), **Iceberg only for S3 export**. **ClickHouse at Dune: NOT FOUND** — your suspicion is confirmed against the most architecture-detailed Dune source that exists.

`[P]` Latency: decoding "within 15 to 60 seconds following the ingestion of raw data," but raw ingestion is **deliberately delayed on reorg-prone chains** ("Chains like Polygon and Ethereum"). Curated tables hourly. **Solana curated tables run on a 6-hour schedule.** Solana fork handling: **NOT FOUND**.

### Nansen

`[P]` **ClickHouse confirmed**, first-party (https://clickhouse.com/blog/unlocking-the-power-of-onchain-analytics-how-nansen-transformed-their-data-infrastructure-with-clickhouse-cloud). Migrated **from BigQuery** ("costs were quickly becoming unsustainable"), evaluated and rejected AlloyDB and Apache Druid, and *"moved from running batch queries hourly… to real-time streaming using materialized views in ClickHouse."* **>100 TB compressed.** A Nansen job posting corroborates: "ClickHouse, Postgres, Python, and dbt… 500M+ labeled addresses." The pre-ClickHouse world (GCP case study) was BigQuery + **Pub/Sub** + Composer + GKE. **Databricks/Delta/Spark at Nansen: NOT FOUND. Kafka: not named anywhere.**

### Allium — the best-documented reorg semantics of the set

`[P]` They run their own nodes. Detection is parent-hash walkback: *"When a newly fetched block does not descend from the block we already hold at the previous height, that is a reorg: we walk back to the common ancestor and re-fetch the replaced range."* Two stream tiers: **Default** ("Published after the chain's confirmation depth, so reorged blocks are filtered out before emission") and **Latest** ("Streamed from the tip; **may include reorged data, which is the price of the lower latency**"). Crucially: *"Records superseded by a reorg are **removed or replaced rather than left in place**"* — **no retraction message on the stream**.

`[P]` Their per-chain finality table is the single most useful artifact here. **Solana: `1 slot`, "under 1s", "Ingested at `confirmed` commitment rather than a block count."** Ethereum 12, Base 15, Arbitrum 300, Bitcoin 0 ("Ingested at tip; reorged records flagged"). Latency by product: Datastreams 3–5s (Kafka/PubSub/SNS), Beam P50 <2s, Realtime APIs 1–8s, Datashares 1–3h (Snowflake/Databricks/BigQuery/S3/GCS).

`[P]` Their four consumer rules are worth stealing verbatim: *"Store the block hash, not just the number" · "Make writes idempotent" · "Recompute derived state rather than incrementing it" · "Set your confirmation threshold by exposure, not by habit."*

### Bitquery — Kafka, protobuf, and an undocumented reorg story

`[P]` Topics `<chain>.<type>`, all **protobuf**. Real Solana topics: `solana.transactions.proto`, `solana.tokens.proto`, `solana.dextrades.proto`, `solana.perpetual.proto` — **no `solana.broadcasted.*`**, i.e. no Solana mempool variant. Brokers `rpk{0,1,2}.bitquery.io:9093`, SCRAM-SHA-512. Partition key = block slot (Solana) / block hash (EVM).

`[P]` Honest delivery caveats: *"Messages in topic may have duplicates… your code must have a storage or cache to remember which messages are already processed"* and *"It is not guaranteed that the message will come in sequence of the block number, time or any other attribute."* Retention is stated as both **4 hours** and **24 hours** on different pages. No server-side filtering.

**Reorg: effectively undocumented.** The only claim is one blog table cell — "Handled upstream" — which is never defined, and sits against *"Protobuf topics are produced before the block-closing message appears on the node."* Their `BlockHeader` proto carries only `Slot/Hash/ParentSlot/Height/Timestamp/ParentHash` — **no commitment enum, no rollback flag, no retraction type.** Bitquery's real reorg model (the "Blockchain Reorg Tree" with `trunk`/`tree`/`branches` selectors) exists **only in GraphQL**, with no Kafka equivalent.

### QuickNode Streams — best-specified reorg *mechanics*, EVM-only

`[P]` https://www.quicknode.com/docs/streams/reorg-handling: *"A reorg is detected when a new block's parent hash does not match the hash of the previous block that was streamed."* They then **re-stream blocks**, opt-in via **`fix_block_reorgs: 1`**, with a probabilistic `keep_distance_from_tip` lever that "does not guarantee immunity." The useful part is the payload contract: **`metadata.reorgs`** (header `Batch-Reorgs`) and **`metadata.blocks_reorged`** (header `Batch-Blocks-Reorged`), plus a non-monotonic `batch_start_range` as the overwrite signal.

`[P]` Destinations: Webhook, S3-compatible, Azure Blob, Postgres, Kafka. Filters are sandboxed **Go or JavaScript**; return `null` to skip. **Credits bill on blocks processed, not delivered** — filtering does not reduce cost. Their FAQ claims exactly-once while the destinations page documents restart re-delivery; `[INF]` real semantics are at-least-once. **Kafka has no reorg section. Solana is 2 datasets and the reorg page never mentions it**; QuickNode's own guide routes latency-sensitive Solana users to Yellowstone gRPC instead.

### Alchemy — the canonical `removed: true` language

`[P]` https://www.alchemy.com/docs/reference/logs, verbatim: *"When a chain reorganization occurs, logs that are part of blocks on the old chain will be emitted again with the property removed set to `true`. Logs that are part of the blocks on the new chain are also emitted so it is possible to see logs for the same transaction multiple times."* And the trap: *"**If `removed` is not included in the response payload then the logs are still a part of the canonical chain.**"* — `removed` is effectively **tri-state** (true / false / absent), so `if (log.removed === false)` is a bug.

`[P]` `newHeads` re-emits all headers for the new chain with no `removed` flag; *"the later (highest) block number should be taken as the correct one."* `alchemy_minedTransactions` re-emits only if `includeRemoved` is set. **Custom Webhooks have no `removed` equivalent** — only `sequenceNumber`, "An incrementing integer used for client-side re-org handling," with no further explanation.

**"Pipelines": NOT FOUND.** `alchemy.com/docs/pipelines` 404s, the data-product index doesn't list it, and the launch-blog slug now serves Smart Websockets content. `[INF]` sunset or folded in; no first-party deprecation notice exists. Do not cite third-party descriptions of it.

### Ponder

`[P]` RPC ETL (historical backfill then realtime), optional `eth_subscribe` WebSocket with automatic fallback to polling. Store is **Postgres** (PGlite for dev only), with a durable `ponder_sync` RPC cache that explicitly "does not store unfinalized data."

`[P]` **Reorg reconciliation is a trigger-based transaction log**, verbatim: *"The indexing engine records all changes (insert, update, delete) to each table… using a trigger-based transaction log"*, then evict non-canonical RPC cache → roll back to the common ancestor → re-fetch → re-run handlers; finalized entries are periodically dropped. `log.removed` is always `false` because Ponder has already handled it. Crash recovery rolls back **the entire transaction log** and resumes from the finalized block, gated on a `build_id` content hash. Source shows a fatal path: a reorg deeper than the finality window **crashes** rather than reconciles. `finalityBlockCount` is hardcoded (mainnet 65, Polygon 200, Arbitrum 240, default 30) and is **not** a documented user option.

---

## 5. Summary table

| Platform | Ingest | Durable log? | Reorg model | Store | Multi-region model | Source quality |
|---|---|---|---|---|---|---|
| **Axiom** | not public | not public | not public | not public | **User-selectable**: 9 `cluster-gcp-<region>` WS endpoints + client-raced tx relays (Jito/Nozomi/0slot/Astralane/Helius Sender + own `tx.axiomext.net` on bare AWS ap-southeast-1) | Primary (CT, live banners `uWebSockets/20`, Vercel/Cloudflare headers) + secondary (reverse-eng. SDKs) |
| **GMGN** | not public | not public | not public | not public | **Server-side, invisible**: one anycast Cloudflare host, Envoy ingress; only claim is "multi-region deployment… order submission under 0.3 seconds end-to-end" | Primary (own repo/docs, CSP header, Envoy header); no architecture material |
| **BullX** | not public | not public | not public | not public | "edge" hostnames (`api-edge`, `api-neo-edge`), no region fleet in DNS; `stream*` WS tier | Primary (CT/DNS/headers) only; no docs found |
| **Padre** | not public | not public | not public | not public | `*.txn-service.padre.gg` wildcard ⇒ `[INF]` per-region tx submission; dedicated `candles*` service | Primary (CT/DNS/headers) only |
| **Nova** | not public | not public | not public | not public | `dubai.tradeonnova.io`; **Erlang/Elixir (Cowboy) on colo bare metal, no CDN** | Primary (headers/rDNS/CT) only |
| **Photon** | not public | not public | not public | not public | `ws-token-sol` per-chain WS; own IPFS gateway; no docs site exists | Primary (CT/DNS) only |
| **Trojan** | not public | not public | not public | not public | openresty on AWS us-west-2, wildcard cert hides all | Primary (headers/rDNS) only |
| **Helius LaserStream** | Shreds direct from leaders, multi-node dedup | In-memory slot buffer (~20 min) + finalized historical store (24h/216k slots) | **None at processed** — "Geyser does not send explicit rollback notifications"; consumer's problem | n/a (stream) | 9 named regions; automatic within-region failover; slot-resume on reconnect | Primary (docs + proto) |
| **Shyft** | Yellowstone/Geyser | 150-slot lookback | not documented | "proprietary Rust accounts engine" | 5 clusters (NY, VA, FRA, AMS, SGP), geo-routed | Primary (docs) |
| **Firehose / Substreams** | Instrumented node via stdout, **or** RPC poller | **Yes** — dbin/protobuf merged blocks (100/bundle) in GCS/S3/Azure/Ceph, + separate forked-block store | **Best in class**: opaque cursors; `STEP_NEW/UNDO/FINAL`; `BlockUndoSignal{last_valid_block, last_valid_cursor}` watermark; ForkDB; 50k-block fork retention | Object storage; sinks to Postgres/ClickHouse/KV/files | Self-hostable; hosted endpoints per chain | Primary (docs + .proto files) |
| **Goldsky Turbo** | Own Firehose (modified geth) → curated datasets | S3 object store (internal) | Parent-hash walkback at ingest → **`_gs_op` CDC changelog** (`c`/`u`/`d`) flows to sinks; append-only sinks must apply corrections themselves | Sink-defined (PG/ClickHouse/MySQL/Kafka/S3…) | not documented | Primary (docs + own blog) |
| **SQD** | Workers over Parquet chunks; RPC for the tip | **Yes** — Parquet in object storage, HotblocksDB for unfinalized | **Structured rollback events in the stream**; `/finalized-stream` alternative | Parquet + Postgres/TypeORM at the squid | Decentralized worker network + Portal | Primary (docs) |
| **Envio HyperSync** | not published | not published | `rollback_guard` in query response; HyperIndex auto-rollback, **200-block default depth** | **not published** (Parquet is client output only) | not documented | Primary docs, but storage layer undisclosed |
| **Dune** | Batch; deliberate ingest delay on reorg-prone chains | n/a | Avoidance by delay; no fork model published | **Trino over Parquet + Delta Lake on S3**; Iceberg for export | n/a (analytics) | Primary (blog + docs + Trino Fest talk) |
| **Nansen** | streaming + batch | not disclosed (Pub/Sub in the BigQuery era) | not published | **ClickHouse** (>100TB compressed), was BigQuery | not published | Primary (ClickHouse case study + job post + GCP case study) |
| **Allium** | Own nodes, parent-hash walkback | Kafka / Pub/Sub / SNS | **Two tiers**: Default (post-confirmation-depth) vs Latest ("may include reorged data"); corrections are **remove-or-replace with no retraction message** | Snowflake/Databricks/BigQuery/S3 shares | 80–150 chains; per-chain finality table (**Solana = 1 slot, `confirmed`**) | Primary (docs incl. live chain-availability API) |
| **Bitquery** | node → protobuf, "ahead of block close" | **Kafka** (4h or 24h retention, docs disagree) | **Undocumented** for Kafka ("Handled upstream"); no rollback field in the proto; reorg tree exists only in GraphQL | n/a (stream) | 3 brokers, no regions documented | Primary docs, but the key semantics are absent |
| **QuickNode Streams** | RPC polling | Destination-defined (incl. Kafka) | Parent-hash mismatch → **re-stream blocks**, `fix_block_reorgs`, `metadata.reorgs` / `blocks_reorged` | Webhook/S3/Azure/Postgres/Kafka | not documented | Primary (docs); Solana reorg unaddressed |
| **Alchemy** | RPC / node | n/a | **`removed: true`** on logs (tri-state: true/false/**absent**); `newHeads` re-emits; Custom Webhooks only `sequenceNumber` | n/a | n/a | Primary; "Pipelines" no longer exists |
| **Ponder** | `eth_getLogs` / `debug_traceBlock*`, optional WS | `ponder_sync` Postgres RPC cache (finalized only) | **Trigger-based per-row transaction log** → rewind to common ancestor → re-run; crash recovery rolls back the whole log | **Postgres** (PGlite dev only) | single-instance | Primary (docs + source) |

---

## 6. What I could not find — stated plainly

- **No trading terminal publishes anything about its data stores.** Zero evidence for ClickHouse, Postgres, Redis, or Kafka at Axiom, GMGN, BullX, Photon, Trojan, Padre, or Nova. Anyone asserting otherwise is guessing.
- **No engineering blogs, conference talks, or podcast interviews about infrastructure** from any of the seven terminals. Axiom's founders have a YC profile; that is the extent of it.
- **No GitHub orgs** for Axiom, BullX, Photon, Padre, Nova, or Trojan. GMGN is the sole exception (`GMGNAI/gmgn-skills`), and it is an agent-SDK repo, not infrastructure.
- **No status pages** found for any terminal.
- **Axiom job descriptions are login-gated** on workatastartup.com. The titles (Rust Engineer, Systems Engineer, Backend) are all that is public.
- **Axiom origin cloud is unconfirmed.** The `cluster-gcp-*` naming is suggestive of GCP but every host is Cloudflare-proxied. The only confirmed origin is `tx.axiomext.net` on AWS ap-southeast-1.
- **Solana fork/reorg semantics are undocumented almost everywhere.** Allium is the *only* platform that states a Solana policy (`confirmed`, 1 slot). Goldsky, SQD, Dune, QuickNode, and Bitquery all write their reorg documentation in EVM terms and say nothing about slot forks.
- **Envio's internal storage engine is not published.** Third-party claims about ClickHouse/S3/Cap'n Proto are unverified.
- **Alchemy "Pipelines" does not exist** in current docs; Dune's Sim docs now redirect to a sunset post; Allium's Datastreams Transformations is deprecated in favor of Beam; Alchemy's Mined/Dropped Transaction webhooks 404.
- One parallel research sweep on Photon/BullX/Trojan/Padre/Nova docs and job postings had not returned when this was written; the section above rests on my own direct network and CT evidence, which is the harder half of that evidence anyway.

---

## 7. The three patterns worth carrying into the architecture doc

1. **Split the read path from the write path at the DNS level.** Axiom fronts everything on `axiom.trade` with Cloudflare and Vercel, then runs transaction submission on a *different apex* (`axiomext.net`), on bare EC2, on nginx, with no CDN. Nozomi ships the same idea as a product feature (direct vs Cloudflare endpoint per region). The CDN is right for the UI and wrong for the trade.

2. **Region selection is a product decision, not just an infra one.** Axiom exposes nine GCP-named WebSocket regions to the user *and* has the browser race five independent transaction relays. GMGN hides the same capability behind one anycast hostname and a single sentence ("multi-region deployment… under 0.3 seconds end-to-end"). Both are defensible; they are opposite bets on whether users will tune their own latency.

3. **Reorg handling separates the serious data platforms from the rest, and Solana is where everyone stops writing.** The mature EVM designs are well-specified and mutually distinct — Substreams' cursor + `BlockUndoSignal` watermark, Goldsky's `_gs_op` CDC changelog, Alchemy's tri-state `removed`, QuickNode's re-streamed blocks with `blocks_reorged` metadata, Ponder's trigger-based transaction log, Allium's confirmed-vs-latest tiering. On Solana, Helius says it outright: *"Geyser does not send explicit rollback notifications for forked-away updates."* Whoever consumes a processed-level Solana stream owns fork reconciliation, and the 20-minute fork-faithful replay boundary inside LaserStream's 24-hour window is the specific edge that will bite a resume-from-slot design.

---

Verified — the agent was right and I was wrong on two points. Corrections and the completed terminal section below.

---

# CORRECTIONS to my previous report

Two of my own findings were wrong. Both were domain-identity errors, independently caught and now re-verified by me:

### ❌ RETRACT — Nova is not "Erlang/Cowboy on colo bare metal with a Dubai region"

`[P-obs]` **`tradeonnova.io` is a wildcard-parked zone.** `zzzrandom1234.tradeonnova.io` resolves (37.48.72.213, NForce Entertainment B.V., NL) and returns `HTTP 302 → location: http://survey-smiles.com` with `server: Cowboy`. Every host I probed — `api.`, `dubai.`, `docs.` — returned that identical response because **they are all the parking wildcard**. The `server: Cowboy` banner belongs to the parking provider, not Nova. I failed to run the wildcard control test.

`[P-obs]` The live Nova domains are **`tradeonnova.net`** (Cloudflare, HTTP 200; `zzzrandom1234.tradeonnova.net` does **not** resolve, so no wildcard) with docs at `docs.tradeonnova.net` and `light-docs.nova.trade`, both GitBook. `nova.trade` returns 404 from Vercel.

The CT names under `tradeonnova.io` (`dubai.`, `api2.`, `waitlist-api.`, `m.*`) are real historical certificates — Nova did operate that zone — but they prove nothing about today's infrastructure.

### ❌ RETRACT — `trojan.xyz` is not Trojan

`[P-obs]` `https://trojan.xyz/` returns `<title>Trojan.xyz for sale | Spaceship.com` — **a parked domain listing**. My "openresty on AWS us-west-2" finding described a domain broker's parking page. (`trojan.xyz` is also a name collision with the well-known trojan-gfw proxy project.)

`[P-obs]` The real product is **`trojan.com`** — Cloudflare-fronted, 403 to non-browser clients — with 44 doc pages at `docs.trojan.com` (GitBook).

**Lesson worth carrying:** always run `zzzrandom1234.<domain>` before treating DNS/banner evidence as infrastructure. I used that control on axiom.trade and gmgn.ai (both correctly showed no wildcard) and skipped it on the competitors.

---

# SECTION 3, REPLACED: Photon, BullX, Trojan, Padre, Nova (+ Bloom, Maestro)

The docs sweep landed. **GitBook `/llms.txt` indexes were the highest-yield source** — six of seven vendors publish one, and appending `.md` to any GitBook URL returns clean markdown. Roughly 400 doc pages were read.

## BullX — the most explicit region and relay disclosure in the category

`[P]` https://bullx.gitbook.io/bullx-neo-docs/fees-and-gas.md is remarkable. BullX defines its own vocabulary and names its own private network:

- *"BDNs (Blockchain Distribution Networks): Specialized routers designed to broadcast transactions with high reliability."*
- *"**HyperRouter** (BullX-exclusive BDN, built by a team closely working with us. Public launch planned for the future.)"*
- *"Popular BDN Services: BloxRoute, NextBlock, Temporal, HyperRouter"*
- Failover, verbatim: *"If HyperRouter is unavailable, transactions are automatically rerouted via BloxRoute or similar services."*
- **Regions, verbatim:** *"At 0.002 SOL, HyperRouter validates broadcasts across all edge locations, including: ✅ Tokyo ✅ Frankfurt ✅ Amsterdam ✅ London ✅ US West ✅ US East"* — a **6-region edge footprint, gated behind a fee tier rather than offered as a picker.**
- MEV Only Mode ON → *"Your transaction goes only to Jito's infrastructure"* (+0.002 SOL static); OFF → broadcasts to Jito **and** standard leaders. Defaults 0.01 SOL bribe / 0.01 SOL priority. *"Bribes exceeding 0.002 SOL generally result in diminishing returns."*
- `[P]` Legal entity: **Future Bridge Inc.** (Terms of Use, `legal@bullx.io`).

`[P-obs]` **Backend confirmed, and it is surprising:** `api.bullx.io` → `d-1iqg303qj5.execute-api.us-east-1.amazonaws.com` (**AWS API Gateway, us-east-1**) and `api-neo.bullx.io` → `d2dkn1w1yp1kuy.cloudfront.net` (`server: CloudFront`, `x-amz-cf-pop: DEL51-P6`). No wildcard DNS, so these are real. Frontend on Vercel behind Cloudflare (matching my earlier observation).

`[INF]` A managed API Gateway + CloudFront backend sits oddly next to a self-branded low-latency BDN. The read path is conventional serverless AWS; the write path is where the engineering went.

## Padre / "Terminal" — the most architecturally distinctive design found

`[P]` "Inferno Mode" (docs.padre.gg/app-guide/trading/transaction-settings), verbatim:

> *"Multiple transactions are sent simultaneously to top Solana builders (**bloXroute, NextBlock, Temporal, and Jito**)."*
> *"Only one transaction will be successful – **a custom Solana program ensures that the fastest transaction is finalized, while the rest are automatically discarded**."*
> *"Inferno Mode is pre-configured and not user-adjustable."*

**This solves the duplicate-fill problem of fan-out submission on-chain rather than in the client** — the program itself arbitrates the race, so you pay a tip only on the winning route. Nobody else in the set does this.

`[P]` Chains: **Solana, Ethereum, Base, BNB** (4). `[P]` Key management: *"Padre wallets are fully non-custodial, secured by **Turnkey's** scalable infrastructure… air-gapped architecture."* — **the same vendor Axiom uses.** `[S]` Acquired by Pump.fun and rebranded "Terminal" (secondary, partially unverifiable; the docs are titled "Terminal (formerly Padre)" throughout, which is consistent).

⚠️ `docs.padre.gg` 302-redirects every non-browser request to the app, so its content is only reachable via search-engine extraction. My earlier `*.txn-service.padre.gg` wildcard inference now reads as **the per-builder submission fleet behind Inferno Mode** — which is a much better explanation than "per-region tx service."

## Nova — routing exposed as a user-selectable enum

`[P]` docs.tradeonnova.net/configuration/settings/processor.md — the most granular user-facing routing control anywhere:

| Processor | Doc wording |
|---|---|
| **Jito** | "Submits transactions through Jito's block engine (bundles & MEV Protects your transaction)" |
| **Node** | "Submits transactions through our **custom staked node** (NO MEV Protect)" |
| **Ultra** | "Submits to both Jito and Node concurrently" — "Whichever includes your transaction in the next available block gains priority" |
| **Temporal** | "Submits to Temporal (0.001 minimum buy tip required)" |
| **NextBlock** | "Submits to NextBlock (0.001 minimum buy tip required)" |
| **Ultra V2** | "a new paradigm of sniping technology… 0.001 Buy Tip Minimum to access the node" |
| **Demon Mode** | "a speed-enhanced version of Ultra V2 which utilizes **multi-processor submission** with the lowest fees and tips" |

`[P]` Regions: **3 Telegram bots (🇺🇸 / 🇪🇺 / 🇺🇸)** — *"if one bot experiences higher load, you can switch to a less busy region"* — plus a **Region Selection dropdown (EU1/US1)** in the Chrome extension. US/EU granularity only, no city-level naming.

`[P]` **Solana only.** Built by the "**Smile Tools** Team." No entity, no investors named.

`[P]` Strategically notable: Nova Click injects into **"Axiom, Padre, GMGN, Photon, Neo BullX"** and its own Phase-1 CTA points at `https://axiom.trade/@tradenova`. Nova monetizes as an **execution layer on top of competitors' UIs**.

⚠️ Nova's docs say **"Temporal"**, never "Nozomi." Equating them is inference, not fact.

## Trojan — the only public hiring trail, and it is the single best stack disclosure in this research

`[P]` 13 live roles at https://web3.career/web3-companies/trojantrading. **Senior Platform Engineer, Europe remote, $250k–$500k** names, verbatim:

- *"Production experience operating at least one stateful or data infrastructure system in Kubernetes. **Kafka/RedPanda or Postgres**"*
- *"Deep experience with **AWS** and production Kubernetes, especially **EKS**"*
- *"**ClickHouse or Flink** are also highly relevant. **Spark and Trino/Presto** count"*
- *"Strong background in **Terraform**"*, *"**Prometheus, Grafana, or Datadog**"*
- *"Familiarity with **Solana RPCs, indexing nodes, or validator management**"*

Backend roles ($150k–$350k) specify *"**Node.js/Bun.js and TypeScript** with 7+ years"* and *"Strong command of **Postgres and/or Clickhouse**"*; a Senior Data Engineer post adds *"stream-processing systems using tools like **Kafka** for real-time price feeds"* and *"in-memory databases (e.g., **Redis**) for active trading data"*; an older post names **Opensearch**. Frontend: *"**React/NextJS, TypeScript, and Jotai**"* with *"websocket management."* A **Backend Engineer, EVM** role confirms an EVM lane in progress.

**Trojan stack:** TypeScript on **Bun.js/Node.js** microservices · **Postgres** primary + **ClickHouse** analytics + **Redis** hot state + **Opensearch** · **Kafka/RedPanda** · **AWS EKS + Terraform** · Prometheus/Grafana/Datadog · React/Next.js/Jotai · self-run **Solana RPCs, indexing nodes, validators**. **No Rust in any Trojan posting** — a direct contrast with Axiom's $320–465K Rust Engineer role.

`[P]` Product: Solana spot only; perps *"powered by Hyperliquid."* **Only Jito is named** for transaction landing. *"Trade in milliseconds"* is the only ms-flavoured claim in the whole category, and it is unquantified.

## Photon — the multi-chain story is over

`[P-obs]` `photon-base.tinyastro.io` and `photon.tinyastro.io` (the ETH product) both **301-redirect to `photon-sol.tinyastro.io`**; `photon-bnb`, `photon-tron`, `photon-blast` do not resolve; no wildcard. **Photon is effectively Solana-only today.** Secondary sources claiming 6 chains describe a historical state.

`[P]` Their routing policy is bribe-thresholded, which is unusually explicit: **Fast Mode** routes bribes under **0.001** to **Jito** and higher bribes to **bloXroute**; **Secure Mode** does the same at **0.002**. **Auto Speed** *"dynamically adjusts priority and bribe amounts based on recent successful transactions."*

`[P]` Their FAQ contains the closest thing to an execution-strategy disclosure anyone publishes: *"a **proprietary method for submitting transactions on every block** to ensure that you have the highest probability of success."* Operated by **Tiny Astro Inc.**; `github.com/tinyastro` exists with **zero public repositories**.

## Bloom and Maestro (bonus coverage)

`[P]` **Bloom** — 151 doc pages, the largest corpus. **7 chains: Solana, ETH, BSC, Base, Robinhood, Arc, HyperEVM.** Regions: **DE + US for Solana, DE-only for EVM**, with an extension dropdown *"Region | Select the region used for transaction routing: EU1 or US1. Solana only."* `[P-obs]` I verified `eu.solana.bloombot.app` and `us.solana.bloombot.app` both resolve (Cloudflare, no wildcard). Rationale, verbatim: *"to optimize proximity to various validators."* Relays: **Jito** (Solana), **bloXroute** (EVM), plus an unnamed fan-out — *"Transactions are broadcasted to all supported processors… The fastest processor is automatically used."* Bloom **hides** the routing choice behind one boolean; Nova **exposes** it as a seven-way enum. Same infrastructure problem, opposite product philosophy.

`[P]` **Maestro** — **12 chains**, the widest in the set (Solana, BSC, Base, ETH, Monad, Sonic, Avalanche, Arbitrum, HyperEVM, Robinhood, Tron, TON). Names *"private relays (**Jito, Temporal or NextBlock**)"* for Solana. No region selection, no entity named.

---

# REVISED comparison tables

## Transaction-landing providers named in each vendor's own docs

| Vendor | Jito | bloXroute | NextBlock | Temporal | Nozomi | 0slot | Astralane | Helius Sender | Own relay |
|---|---|---|---|---|---|---|---|---|---|
| **Axiom** (observed, not documented) | ✅ | — | — | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ `tx.axiomext.net` |
| **BullX** | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ **HyperRouter** |
| **Padre** | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ on-chain arbiter program |
| **Nova** | ✅ | ❌ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ "custom staked node" |
| **Maestro** | ✅ | ❌ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | "private relay" (EVM) |
| **Photon** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | "proprietary method… every block" |
| **Bloom** | ✅ | ✅ (EVM) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ "custom node" |
| **Trojan** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **GMGN** | ✅ ("JITO Anti-MEV") | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | "safe nodes" tier |

**The sharpest single finding in this research:** **Nozomi, 0slot, Astralane and Helius Sender are named by none of the nine vendors' documentation — yet Axiom's browser client demonstrably health-pings all four on page load.** The documented consensus set is Jito + bloXroute + NextBlock + Temporal. Axiom's *observed* provider set is strictly broader than anything any competitor publishes, and it is discoverable only by watching the client, not by reading docs.

## Chains

| Vendor | Count | Chains |
|---|---|---|
| Maestro | **12** | Solana, BSC, Base, ETH, Monad, Sonic, Avalanche, Arbitrum, HyperEVM, Robinhood, Tron, TON |
| Bloom | **7** | Solana, ETH, BSC, Base, Robinhood, Arc, HyperEVM |
| GMGN | **7** | sol, bsc, base, eth, robinhood, arc, stable |
| Axiom | **~5–6** *(infra evidence)* | Solana, Base, BNB, ETH, Robinhood, + prediction markets — docs still say "Solana only" |
| Padre | **4** | Solana, ETH, Base, BNB |
| Trojan | **1 + perps** | Solana spot; Hyperliquid perps |
| Nova | **1** | Solana |
| Photon | **1** (effectively) | Solana; ETH/Base hosts now 301 → photon-sol |
| BullX | not enumerated | "Multi-Chain"; CT shows `sol`, `tron`, `hyper-router` |

**Robinhood Chain and Arc appear in GMGN, Bloom, Maestro, and Axiom's CT records** — a convergent, very recent chain addition worth noting.

## Region model

| Vendor | Granularity | Evidence |
|---|---|---|
| **Axiom** | **9 GCP-named WS regions**, user-selectable, + client-raced relays | CT + live banners `[P-obs]` |
| **BullX** | **6 named edges** (Tokyo, Frankfurt, Amsterdam, London, US-W, US-E), fee-gated | own docs `[P]` |
| **Nova** | 3 bots (US/EU/US) + EU1/US1 extension dropdown | own docs `[P]` |
| **Bloom** | DE + US (Solana), DE-only (EVM), EU1/US1 dropdown | own docs `[P]` + DNS `[P-obs]` |
| **GMGN** | claimed but not surfaced — one anycast host | own repo `[P]` |
| Photon / Trojan / Padre / Maestro | **NOT FOUND** | — |

## Observed hosting

| Vendor | Frontend | Backend |
|---|---|---|
| **Axiom** | Next.js on **Vercel** + Cloudflare | **uWebSockets/20** everywhere; tx path on **bare AWS EC2 ap-southeast-1, nginx, no CDN**; Turnkey |
| **BullX** | **Vercel** + Cloudflare | **AWS API Gateway us-east-1** + **CloudFront** |
| **Padre** | Cloudflare → **Vercel** | opaque; **Turnkey** for keys |
| **Bloom** | **Vercel** | `eu./us.solana.` Cloudflare-fronted |
| **GMGN** | Cloudflare (Route 53 DNS) | **Envoy** upstream `[INF ⇒ k8s]`; Helius, AWS S3 us-west-2, Filebase |
| **Trojan** | Cloudflare | **AWS EKS + Terraform** — the only vendor where this is *documented*, via job posts |
| **Maestro** | **Vercel** | opaque |
| **Photon** | Cloudflare | own IPFS gateway (`ippfs.tinyastro.io`) |
| **Nova** | Cloudflare (`tradeonnova.net`) | opaque; `tradeonnova.io` is **parked, ignore** |

---

# Three additions to the closing patterns

**4. Fan-out submission has three published solutions to the duplicate-fill problem, and they are not equivalent.** Padre arbitrates **on-chain** with a custom Solana program that finalizes the winner and discards the rest. Nova's "Ultra" races Jito against its own staked node and lets block inclusion decide. Axiom races **client-side** by latency-pinging five relays before choosing. Padre's is the only one where you provably pay a tip on exactly one route.

**5. Nobody in this category publishes a number.** Across ~400 doc pages plus Axiom's and GMGN's material: **zero milliseconds, zero percentiles, zero benchmarks.** The best anyone offers is Bloom's *"Your orders hit the chain before the terminal's native button does"* and GMGN's *"order submission under 0.3 seconds end-to-end."* Meanwhile the **relay vendors** do publish numbers (Nozomi "same-slot at median, 1 slot at p90"; Jito "50ms ticks"). The latency claims live one layer down from the terminals.

**6. Public API / SDK / status page / populated GitHub: NOT FOUND for all nine terminals** — except GMGN, which is the sole exception on API and SDK, and even then has no status page. This is a uniform, deliberate category posture, and it is why CT logs, CSP headers, server banners, and job postings were the only productive sources here.

## Traps for anyone re-running this

1. **Always test `zzzrandom1234.<domain>` first.** `tradeonnova.io` wildcards to a survey-site parking page with a misleading `server: Cowboy` banner — it cost me a wrong conclusion.
2. **`trojan.xyz` is a domain for sale**; the product is `trojan.com`.
3. **`docs.padre.gg` 302s all non-browser fetches** to the app; content is only reachable via search extraction.
4. **Name collisions on job boards:** "Photon" (Dallas digital-services firm) and "Nova" (2022 marketing roles) on web3.career are different companies.
5. **Bloom's two FAQ pages are stale** on chain lists; the welcome pages are authoritative.
6. **GitBook `/llms.txt` + `.md` suffix** is the highest-yield primary source for every vendor with docs.

Everything in my previous message **except the Nova and Trojan entries in Section 3 and their rows in the summary table** stands as written — in particular the Axiom findings (uWebSockets/20 banners, the nine `cluster-gcp-*` regions in CT, `tx.axiomext.net` on bare AWS Singapore, the five-relay client race, Turnkey, durable nonce accounts) and the entire data-infra comparables section, all of which I verified directly.
