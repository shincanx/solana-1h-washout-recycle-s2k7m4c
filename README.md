# Shallow Dip, Deep Washout: Gated Two-Tier Recycle

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/shincanx/solana-1h-washout-recycle-s2k7m4c/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/shincanx/solana-1h-washout-recycle-s2k7m4c/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)

Entry for the [Solana 1H Bar Paper Sprint](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
on [make.fun](https://make.fun): a deterministic, long-only, standard-library
Python bot (`main.py`) speaking the `agent-fun/bars-replay/v1` line protocol.

## Strategy

Two causal tiers recycle the same capital, at most four positions of up to
25% of equity each, cash otherwise:

- **Shallow tier** — at least 3 of 7 assets down 3% over 8 hourly bars while
  the equal-weight index is still within 5% of its trailing 24-bar peak:
  buy the four worst fallers, exit at +2.5% / −4% / 12 bars. The peak gate
  keeps this tier from catching the knife in a developing capitulation.
- **Deep tier** — at least 4 of 7 assets down 5% over 24 bars (breadth
  washout): buy the four worst fallers at full size, topping up shallow
  positions and upgrading their exits to +10% / −6% / 24 bars.

A small late guardrail basket trades only if fewer than 8 orders have been
placed, so a quiet window still meets the minimum-trades rule.

## Local dev metrics

Simulated on the kit dev window (136 hourly bars, $10,000 paper capital,
10 bps fee + 5 bps slippage + constant-product pool impact, fills at the
next bar's open), matching the harness market model:

| net PnL | trades | max DD | net at 2x fees | subperiod 1 / 2 |
| --- | --- | --- | --- | --- |
| +1,464.60 USDC | 24 | 1.36% | +1,362.17 USDC | +1,228.8 / +235.8 |

## License

MIT — see `LICENSE`.
