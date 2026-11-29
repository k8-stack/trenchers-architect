# Stream 11 web evidence, accessed 2026-10-29 (WebFetch returns a model summary; quotes are the extractor's quotations)

## docs.robinhood.com/chain/
- "a permissionless, Ethereum-compatible Layer-2 blockchain."
- "built on Arbitrum Dedicated Blockchains, a modular Layer-2 framework."
- "first-come, first-served sequencing model" (ordering by arrival time at the sequencer).
- "Robinhood Chain uses ETH as its native gas token."
- "Robinhood Chain is live." (no date on page). "first-class support for ERC-4337 account abstraction."
- Alchemy: "Recommended RPC provider; also supplies Data API, and Gasless Transaction Infrastructure."
- Block time: not stated. Token standards: not stated.

## docs.robinhood.com/chain/differences-from-ethereum/
- "Transactions receive a fast soft confirmation from the sequencer." Hard finality after post to and confirmation on Ethereum.
- "`block.number` returns an estimate of the L1 (Ethereum) block number, not the Robinhood Chain block number." Use ArbSys `arbBlockNumber()`.
- "Transaction fees have two components: L2 execution gas plus an L1 data (calldata) fee."
- Raising your fee does not move a tx ahead of those already queued. Page says nothing on reorgs or block time.

## docs.robinhood.com/chain/connecting
- Mainnet chain id 4663, testnet 46630. Explorer robinhoodchain.blockscout.com.
- Alchemy mainnet RPC/WSS: robinhood-mainnet.g.alchemy.com/v2/{API_KEY} (https/wss). "Alchemy is the recommended infrastructure provider for building on Robinhood Chain."
- Public endpoints "are rate-limited and not recommended for production use": rpc.mainnet.chain.robinhood.com.
- Sequencer feed wss://feed.mainnet.chain.robinhood.com; delayed backup feed wss://delayed-feed.mainnet.chain.robinhood.com ("about 500ms behind the primary feed and is the recommended fallback"); sequencer https://sequencer.mainnet.chain.robinhood.com.
- Other RPC providers listed: Chainstack, QuickNode, Blockdaemon, dRPC, Validation Cloud, GlobalStake, Pinax. Historical reads and indexing need an archive endpoint.
- No streaming provider named; a "Data Streams" page is linked but was not retrievable.

## blog.arbitrum.io/robinhood-chain-mainnet/ (dated 2026-07-01)
- "Configurable block times and preconfirmations to achieve 100ms latency." No block time given.
- Robinhood began in 2025 by "bringing tokenized U.S. stocks and ETPs to market on Arbitrum One" for customers in Europe.

## l2beat.com/scaling/projects/robinhood
- "Robinhood Chain is not even a Stage 0 project."
- "Fraud proofs only allow 2 WHITELISTED actors watching the chain to prove that the state is incorrect."
- "There is no guaranteed mechanism to have transactions included if the sequencer is down or censoring."
- "All of the data needed for proof construction is published on Ethereum L1." "There is a 6d 8h challenge period."
- "Anyone can become a Proposer after 28d of inactivity from the currently whitelisted Proposers."
- TVS $2.34 B (figure as fetched today).

## docs.arbitrum.io/how-arbitrum-works/deep-dives/finality
- "Soft finality refers to the preliminary confirmation of transactions based on the Sequencer's real-time feed."
- "The confirmations are provisional and rely on the Sequencer's integrity and availability."
- "In rare cases, if the Sequencer acts maliciously or encounters issues, the provisional ordering could change."
- "Once batches post, the transactions achieve parent-chain-level finality"; latency "~2 epochs, roughly 12-15 minutes"; batch poster defaults to referencing the L1 `safe` block.
- Page does not explicitly address feed reorgs.

## docs.arbitrum.io/how-arbitrum-works/sequencer
- Feed gives "a sub-second provisional confirmation that depends on the Sequencer behaving honestly."
- Batch poster posts "using either calldata or EIP-4844 blobs". No fixed cadence stated.

## docs.arbitrum.io/build-decentralized-apps/arbitrum-vs-ethereum/block-numbers-and-time
- `block.number` = "the block of the first non-Arbitrum ancestor chain"; "block production only occurs when there are transactions to sequence"; a block timestamp must be "equal to or greater than the previous" (equality allowed => several blocks can share a timestamp; extractor's inference).

## oakresearch.io (published 2026-07-17, updated 07-20)
- "Noxa is a memecoin launchpad that exploded on the Robinhood Chain immediately after launch"; successors "Bags, Flap, Clanker, Doppler, Trench, and Bow"; "pons.family currently appears to be standing out following Noxa's decision".
- "DEX volume has now surpassed $750 million"; Uniswap = 66.4% of application fees; "more than 99% of all trading volume recorded on the Robinhood Chain since launch has been related to memecoin activity".
- A web-search summary elsewhere claimed Uniswap handles ">99% of DEX volume"; that conflicts with the 66.4% fee share and was not confirmed on a primary page. Not used as fact.

## Not retrievable / not found
- alchemy.com/docs/chains/robinhood-chain returned 404 (Alchemy method list, CU pricing, getLogs range limits: UNKNOWN).
- Nothing dated October 2026 about chain status was found. All market facts are July 2026 or the 2026-09-14 measurements.
