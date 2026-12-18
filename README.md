# UnbondBuffer

`UnbondBuffer` is a GenLayer Intelligent Contract that audits whether a cross-chain liquid-staking vault, instant-redemption pool, or institutional staking treasury holds sufficient liquid withdrawal reserves to cover expected hourly redemptions across an external Proof-of-Stake (PoS) network's published unbonding lockup window.

External PoS networks publish and amend their protocol unbonding lockup periods in human-readable governance specifications and official network documentation rather than EVM-readable feeds, using heterogeneous time units (`days`, `weeks`, `hours`, or `seconds`). Governance upgrades also modify these lockup periods over time: for example, Celestia's governance upgrade changed `staking.UnbondingTime` from 21 days (`504 hours`) to `1213200 (337 hours)`, while Polkadot requires `28 days` (`672 hours`) and Kusama requires `7 days` (`168 hours`). `UnbondBuffer` uses GenLayer validator consensus to extract and ground the target network's live unbonding duration in whole hours and then executes deterministic integer reserve math to record an immutable solvency audit.

## Why GenLayer

A traditional EVM contract cannot read external L1 specifications on the web or adapt when an external network's governance updates its unbonding parameter. Conversely, relying on an ungrounded single-model LLM answer risks stale pre-upgrade assumptions (such as reporting 504 hours for Celestia instead of 337 hours) or mental-math errors on safety cushions and shortfall calculations.

`UnbondBuffer` separates non-deterministic web extraction from deterministic financial math:

1. **Consensus extraction and quote grounding (`gl.vm.run_nondet`)**: Leader and validator nodes fetch the registered public `https://` documentation page via `gl.nondet.web.get`, strip `<script>`, `<style>`, `<noscript>`, `<svg>`, and HTML comments, extract `(found, value, unit, quote)` for the target network, convert `(value, unit)` in Python into canonical `unbonding_hours`, and verify that `quote` appears verbatim in the normalized page text with both an explicit unbonding/unstaking/undelegation term and a duration token matching `unbonding_hours`.
2. **Deterministic reserve and lockup-cap math (outside `run_nondet`)**: Pure integer Python evaluates the vault's `(liquid_reserve_units, hourly_redemption_units, safety_cushion_pct, max_lockup_hours)` against the agreed `unbonding_hours` and records one of four verdicts (`COVERED`, `UNDER_RESERVED`, `LOCKUP_EXCEEDED`, or `UNCLEAR`).

## Consensus and Byzantine-Leader Hardening

Inside `_verify_published_unbonding`, the custom `validator_fn` enforces strict type, structural, and factual equivalence:

- **Error taxonomy and leader rotation**: If the leader fails with `[LLM_ERROR]` (malformed or non-JSON model output) or an unclassified error, `validator_fn` returns `False` so consensus rotates the leader. If the leader raises `[TRANSIENT]` (network error, HTTP 429, or HTTP 5xx) or `[EXTERNAL]` (other non-200 HTTP status), the validator performs its own fetch and agrees only if it observes the same error category.
- **Canonical runtime type and shape checks**: `_is_canonical_leader_payload` checks `type(leader_data) is dict`, exact key set `{"found", "unbonding_hours", "quote"}`, `type(leader_data["found"]) is bool`, `type(leader_data["unbonding_hours"]) is int`, and `type(leader_data["quote"]) is str`, blocking Python `0 == False`, `1 == True`, `True == 1`, and `float == int` type-confusion attacks.
- **Independent quote and duration verification**: `_verify_leader_payload` verifies against the validator's freshly fetched page text that `quote` is whitespace-normalized, appears as an exact substring of the stripped page, contains an unbonding/unstaking/undelegation keyword (blocking unrelated governance timers on the same page), excludes ambiguous ranges or sub-hour minute remainders, and contains an explicit duration expression equal to `unbonding_hours`. On `found is False`, `unbonding_hours == 0` and `quote == ""` are enforced.
- **Cross-unit canonical agreement**: Validators run their own extraction and compare `leader_data["found"] is own_data["found"]` and `leader_data["unbonding_hours"] == own_data["unbonding_hours"]`, allowing honest models that read `"1213200 (337 hours)"` either as `337 HOURS` or `1213200 SECONDS` to agree on `unbonding_hours = 337` while allowing valid variations in surrounding quote span.

## Deterministic Reserve Formulas and Verdicts

When `found is True`, pure Python evaluates `(liquid_reserve_units, hourly_redemption_units, safety_cushion_pct, max_lockup_hours)`:

- `base_reserve_units = unbonding_hours * hourly_redemption_units`
- `cushion_units = ceil(base_reserve_units * safety_cushion_pct / 100)` computed in integer math as `(base_reserve_units * safety_cushion_pct + 99) // 100`
- `required_reserve_units = base_reserve_units + cushion_units`
- `runway_hours = liquid_reserve_units // hourly_redemption_units`
- `coverage_bps = (liquid_reserve_units * 10000) // required_reserve_units`

Verdict priority order:

1. `UNCLEAR`: No single deterministic wall-clock unbonding duration for the target network could be grounded from the page (all derived numeric metrics are `0`).
2. `LOCKUP_EXCEEDED`: `unbonding_hours > max_lockup_hours` (`lockup_excess_hours = unbonding_hours - max_lockup_hours`), blocking capital allocation to networks whose unbonding freeze exceeds the vault's policy cap.
3. `UNDER_RESERVED`: `unbonding_hours <= max_lockup_hours` and `liquid_reserve_units < required_reserve_units` (`shortfall_units = required_reserve_units - liquid_reserve_units`).
4. `COVERED`: `unbonding_hours <= max_lockup_hours` and `liquid_reserve_units >= required_reserve_units` (`surplus_units = liquid_reserve_units - required_reserve_units`, `reserve_safe = True`).

`is_reserve_safe(audit_id)` returns `True` if and only if the stored audit verdict is `COVERED`.

## Contract Interface

Source file: [`contracts/unbondbuffer.py`](contracts/unbondbuffer.py) (`# v0.4.0`)

### Write Methods

- `register_network(network_id: str, network_name: str, docs_url: str) -> str`
  Registers an immutable PoS network slug (`[a-z0-9][a-z0-9_-]{1,39}`) mapped to a display name and a validated public `https://` documentation URL (blocking `http://`, localhost, private suffixes, raw IPs, credentials, non-443 ports, and URL fragments).
- `audit_reserve(network_id: str, liquid_reserve_units: int, hourly_redemption_units: int, safety_cushion_pct: int, max_lockup_hours: int) -> int`
  Fetches the registered network's documentation under validator consensus, evaluates `(liquid_reserve_units, hourly_redemption_units, safety_cushion_pct, max_lockup_hours)` with strict `int` checks (`liquid_reserve_units` in `0..10^15`, `hourly_redemption_units` in `1..10^12`, `safety_cushion_pct` in `0..100`, `max_lockup_hours` in `1..8760`), stores the JSON audit receipt, and returns `audit_id`.

### View Methods

- `get_network(network_id: str) -> str`: Returns the JSON network record or `""` if unknown.
- `get_network_count() -> int`: Total registered PoS networks.
- `get_audit(audit_id: int) -> str`: Returns the full JSON audit receipt or `""` if out of range.
- `get_audit_count() -> int`: Total stored reserve audits.
- `is_reserve_safe(audit_id: int) -> bool`: Boolean gate (`True` only when `verdict == "COVERED"`).
- `policy_spec() -> str`: Returns the JSON specification of verdicts, accepted units, formulas, and input bounds.

## Repository Layout

```text
contracts/unbondbuffer.py            # GenVM v0.4.0 Intelligent Contract
tests/direct/test_unbondbuffer.py    # 11 Direct Mode unit and adversarial consensus tests
evidence/studio_deployment.json      # Verified live GenLayer Studio (Studionet) evidence
requirements.txt                     # Test, lint, and typecheck dependencies
```

## Local Verification (Simulated / Direct Mode)

All local checks below run offline with `genvm-linter` and `genlayer-test` Direct Mode mocks (reported separately from the live Studio deployment below):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. GenVM v0.4 AST + SDK lint and Pyright typecheck
genvm-lint download
genvm-lint check contracts/unbondbuffer.py
genvm-lint typecheck contracts/unbondbuffer.py

# 2. Run all 11 Direct Mode tests
pytest tests/direct -v
```

Local test coverage (`11 passed`) includes:

- `COVERED` (`Celestia`, `337 hours` from `"1213200 (337 hours)"` with cross-unit validator agreement between `337 HOURS` and `1213200 SECONDS`), `UNDER_RESERVED` (`Kusama`, `7 days` = `168 hours` with `15%` safety cushion and zero-reserve edge case), and `LOCKUP_EXCEEDED` (`Polkadot`, `28 days` = `672 hours` against a `504`-hour policy cap).
- Word-number (`"seven days"`), week (`"3 weeks"`), and Go duration (`"504h0m0s"`) grounding.
- Fail-closed `UNCLEAR` handling on era-only specifications without wall-clock units (`"28 eras"`), ambiguous ranges (`"7 days to 28 days"`), non-zero sub-hour minutes (`"1 hour 30 minutes"`), `<script>` tag injections, and empty SPA HTML shells.
- Adversarial Byzantine-leader fuzzing via `direct_vm.run_validator`: `0` for `False`, `1` for `True`, `True` for `1`, `float` for `int`, non-empty quotes on `UNCLEAR`, extra/missing keys, unnormalized whitespace/altered-case quotes, governance timer quote-swapping (`"Decision, 7 - 28 days"`), mismatched network columns, `[LLM_ERROR]` leader rotation, and `[TRANSIENT]`/`[EXTERNAL]` HTTP error equivalence.
- Immutable network registry, SSRF URL hygiene, and strict `type(x) is int` validation on both write and view methods.

## Live GenLayer Studio Evidence (Studionet)

`UnbondBuffer` was deployed and tested live on **GenLayer Studio (`Studionet`, Chain ID `61999`)** against official Celestia (`https://celestiaorg.github.io/celestia-app/parameters_v12.html`) and Polkadot (`https://developers.polkadot.com/wiki/learn/how-to/polkadot-vs-kusama/`) documentation. Complete on-chain readbacks are saved in [`evidence/studio_deployment.json`](evidence/studio_deployment.json).

- **Contract Address**: [`0x138Af5b8ef45D39c39a23F7497b43feDc9406F2b`](https://explorer-studio.genlayer.com/address/0x138Af5b8ef45D39c39a23F7497b43feDc9406F2b)
- **Deployer**: `0x1C95Ba0bC5EccCe362eaEb8aD5aD5F60B9604d4f`

| Step | Call | Transaction Hash | Status / Consensus |
| :--- | :--- | :--- | :--- |
| 1. Deploy | Deploy `UnbondBuffer` | [`0xd334437a...862f4325`](https://explorer-studio.genlayer.com/tx/0xd334437a7ddfbfa4c9f9a34e2610c7fa9f38b3a09df9c41594ec111c862f4325) | `FINALIZED` / `MAJORITY_AGREE` |
| 2. Register Celestia | `register_network("celestia", "Celestia", "https://celestiaorg.github.io/celestia-app/parameters_v12.html")` | [`0xdeca1161...c55a944a`](https://explorer-studio.genlayer.com/tx/0xdeca1161d909f92eda58d4b5268fcd9ed710d24322efeaa60558e922c55a944a) | `FINALIZED` / `MAJORITY_AGREE` |
| 3. Register Polkadot | `register_network("polkadot", "Polkadot", "https://developers.polkadot.com/wiki/learn/how-to/polkadot-vs-kusama/")` | [`0x9de0e629...69d45cab9`](https://explorer-studio.genlayer.com/tx/0x9de0e629b958627ffc95c1c0f3433ceeb4afa689d85e7663d5a08f469d45cab9) | `FINALIZED` / `MAJORITY_AGREE` |
| 4. Audit #0 (`COVERED`) | `audit_reserve("celestia", 400000, 1000, 10, 504)` | [`0x2e55964f...06081289f`](https://explorer-studio.genlayer.com/tx/0x2e55964fd79dd13da4056c94c671167931ead98a1d1b39164bdc29706081289f) | `FINALIZED` / `MAJORITY_AGREE` |
| 5. Audit #1 (`UNDER_RESERVED`) | `audit_reserve("polkadot", 500000, 1000, 10, 720)` | [`0xf4a03353...42e200bf`](https://explorer-studio.genlayer.com/tx/0xf4a033531d8143863eedcd0ce0f614ade10c8789c9f30a31409c3eb042e200bf) | `FINALIZED` / `MAJORITY_AGREE` |

Summary of live on-chain audits read back from `0x138Af5b8ef45D39c39a23F7497b43feDc9406F2b`:

- **Audit `0` (`celestia`)**: `verdict = "COVERED"`, `unbonding_hours = 337`, `supporting_quote = "staking.UnbondingTime 1213200 (337 hours) Duration of time for unbonding in seconds."`, `required_reserve_units = 370700`, `surplus_units = 29300`, `coverage_bps = 10790`, `runway_hours = 400`, `is_reserve_safe(0) == True`.
- **Audit `1` (`polkadot`)**: `verdict = "UNDER_RESERVED"`, `unbonding_hours = 672`, `supporting_quote = "Unbonding and slash defer: 28 days"`, `required_reserve_units = 739200`, `shortfall_units = 239200`, `coverage_bps = 6764`, `runway_hours = 500`, `is_reserve_safe(1) == False`.

## Known Limitations

- **Static HTML documentation only**: `UnbondBuffer` fetches documentation via `gl.nondet.web.get`. Client-rendered single-page applications or pages behind bot-challenge walls revert on non-200 HTTP status or resolve to `UNCLEAR`.
- **Published protocol lockup vs dynamic exit queues**: The contract audits the protocol's published unbonding lockup duration (such as `337 hours` on Celestia or `28 days` on Polkadot); variable validator churn queues that depend on real-time active validator exits are out of scope unless stated as a fixed wall-clock lockup.
- **Whole-hour wall-clock units**: Unbonding periods expressed solely in eras, epochs, or block heights without an explicit wall-clock unit (`days`, `weeks`, `hours`, or whole-hour `seconds`), or non-whole-hour minute durations, fail closed to `UNCLEAR`.
- **Immutable network bindings**: Registered `network_id` slugs cannot be pointed to a new URL after registration; protocol documentation version upgrades should be registered under a new versioned slug (for example `celestia-v13`).

## License

MIT
