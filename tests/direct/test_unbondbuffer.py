import json

HTML_CELESTIA_PARAMS = """
<!doctype html>
<html>
<head>
  <title>Parameters v12 - Celestia App Specifications</title>
  <script>
    window.__FAKE__ = "staking.UnbondingTime 3600 (1 hour) Duration of time for unbonding in seconds.";
  </script>
</head>
<body>
  <h1>Celestia App Specifications - Parameters v12</h1>
  <table>
    <tr>
      <td>fibre.WithdrawalDelay</td>
      <td>24h</td>
      <td>Delay between a withdrawal request from a fibre escrow account and its payout. Bounded to [12h10m, 168h].</td>
      <td>True</td>
    </tr>
    <tr>
      <td>staking.MaxValidators</td>
      <td>100</td>
      <td>Maximum number of validators.</td>
      <td>True</td>
    </tr>
    <tr>
      <td>staking.UnbondingTime</td>
      <td>1213200 (337 hours)</td>
      <td>Duration of time for unbonding in seconds.</td>
      <td>False</td>
    </tr>
  </table>
</body>
</html>
"""

HTML_POLKADOT_VS_KUSAMA = """
<!doctype html>
<html>
<head><title>Polkadot and Kusama - What's the Difference?</title></head>
<body>
  <h1>Polkadot and Kusama \u2014 What's the Difference?</h1>
  <table>
    <tr><th>POLKADOT</th><th>KUSAMA</th></tr>
    <tr><td>Minimum stake: 250 DOT</td><td>Minimum stake: 0.1 KSM</td></tr>
    <tr><td>Unbonding and slash defer: 28 days</td><td>Unbonding and slash defer: 7 days</td></tr>
    <tr><td>Era: 24 hours, Epoch: 4 hours</td><td>Era: 6 hours, Epoch: 1 hour</td></tr>
    <tr><td>Decision, 7 - 28 days</td><td>Decision, 7 - 14 days</td></tr>
  </table>
</body>
</html>
"""


def llm_json(payload: dict) -> str:
    """genlayer-test 0.30.x parses string mocks once via json.loads; double-encode
    so GenVM v0.4 receives the JSON string just as the live host returns it."""
    return json.dumps(json.dumps(payload))


def deploy_and_register_all(direct_vm, direct_deploy, direct_alice):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/unbondbuffer.py")

    s1 = contract.register_network(
        "Celestia",
        "Celestia",
        "https://celestiaorg.github.io/celestia-app/parameters_v12.html",
    )
    s2 = contract.register_network(
        "polkadot",
        "Polkadot",
        "https://developers.polkadot.com/wiki/learn/how-to/polkadot-vs-kusama/",
    )
    s3 = contract.register_network(
        "kusama",
        "Kusama",
        "https://developers.polkadot.com/wiki/learn/how-to/polkadot-vs-kusama/",
    )
    assert (s1, s2, s3) == ("celestia", "polkadot", "kusama")
    assert contract.get_network_count() == 3
    return contract


def mock_docs_and_llm(direct_vm, url_regex: str, html_body: str, llm_payload: dict):
    direct_vm.mock_web(url_regex, {"status": 200, "body": html_body})
    direct_vm.mock_llm(
        r".*Extract the protocol staking unbonding lockup duration.*",
        llm_json(llm_payload),
    )


def test_covered_celestia_337_hours_and_cross_unit_validator_agreement(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    mock_docs_and_llm(
        direct_vm,
        r".*celestiaorg\.github\.io.*",
        HTML_CELESTIA_PARAMS,
        {
            "found": True,
            "value": 337,
            "unit": "HOURS",
            "quote": "staking.UnbondingTime 1213200 (337 hours) Duration of time for unbonding in seconds.",
        },
    )

    audit_id = contract.audit_reserve("celestia", 400_000, 1_000, 10, 504)
    assert audit_id == 0
    assert contract.get_audit_count() == 1
    assert contract.is_reserve_safe(audit_id) is True

    audit = json.loads(contract.get_audit(audit_id))
    assert audit["verdict"] == "COVERED"
    assert audit["reserve_safe"] is True
    assert audit["unbonding_hours"] == 337
    assert audit["lockup_excess_hours"] == 0
    assert audit["base_reserve_units"] == 337_000
    assert audit["cushion_units"] == 33_700
    assert audit["required_reserve_units"] == 370_700
    assert audit["runway_hours"] == 400
    assert audit["coverage_bps"] == 10_790
    assert audit["surplus_units"] == 29_300
    assert audit["shortfall_units"] == 0

    # Validator whose LLM extracted the exact same duration as 1213200 SECONDS agrees
    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*celestiaorg\.github\.io.*",
        HTML_CELESTIA_PARAMS,
        {
            "found": True,
            "value": 1_213_200,
            "unit": "SECONDS",
            "quote": "staking.UnbondingTime 1213200 (337 hours) Duration of time for unbonding in seconds.",
        },
    )
    assert direct_vm.run_validator() is True


def test_under_reserved_kusama_7_days_shortfall_math(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    mock_docs_and_llm(
        direct_vm,
        r".*developers\.polkadot\.com.*",
        HTML_POLKADOT_VS_KUSAMA,
        {
            "found": True,
            "value": 7,
            "unit": "DAYS",
            "quote": "Unbonding and slash defer: 7 days",
        },
    )

    # 7 days = 168h; base = 168 * 500 = 84,000; cushion 15% = 12,600; required = 96,600
    audit_id = contract.audit_reserve("kusama", 70_000, 500, 15, 504)
    assert contract.is_reserve_safe(audit_id) is False

    audit = json.loads(contract.get_audit(audit_id))
    assert audit["verdict"] == "UNDER_RESERVED"
    assert audit["reserve_safe"] is False
    assert audit["unbonding_hours"] == 168
    assert audit["lockup_excess_hours"] == 0
    assert audit["base_reserve_units"] == 84_000
    assert audit["cushion_units"] == 12_600
    assert audit["required_reserve_units"] == 96_600
    assert audit["runway_hours"] == 140
    assert audit["coverage_bps"] == 7_246
    assert audit["surplus_units"] == 0
    assert audit["shortfall_units"] == 26_600
    assert direct_vm.run_validator() is True


def test_lockup_exceeded_polkadot_28_days_against_21_day_cap(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    mock_docs_and_llm(
        direct_vm,
        r".*developers\.polkadot\.com.*",
        HTML_POLKADOT_VS_KUSAMA,
        {
            "found": True,
            "value": 28,
            "unit": "DAYS",
            "quote": "Unbonding and slash defer: 28 days",
        },
    )

    # Even with plenty of reserve (1,000,000), 672h > max_lockup_hours (504h)
    audit_id = contract.audit_reserve("polkadot", 1_000_000, 1_000, 0, 504)
    assert contract.is_reserve_safe(audit_id) is False

    audit = json.loads(contract.get_audit(audit_id))
    assert audit["verdict"] == "LOCKUP_EXCEEDED"
    assert audit["reserve_safe"] is False
    assert audit["unbonding_hours"] == 672
    assert audit["lockup_excess_hours"] == 168
    assert audit["required_reserve_units"] == 672_000
    assert audit["surplus_units"] == 328_000
    assert audit["shortfall_units"] == 0
    assert direct_vm.run_validator() is True


def test_zero_liquid_reserve_is_allowed_and_reports_full_shortfall(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    mock_docs_and_llm(
        direct_vm,
        r".*developers\.polkadot\.com.*",
        HTML_POLKADOT_VS_KUSAMA,
        {
            "found": True,
            "value": 7,
            "unit": "DAYS",
            "quote": "Unbonding and slash defer: 7 days",
        },
    )

    audit_id = contract.audit_reserve("kusama", 0, 250, 0, 720)
    audit = json.loads(contract.get_audit(audit_id))
    assert audit["verdict"] == "UNDER_RESERVED"
    assert audit["required_reserve_units"] == 42_000
    assert audit["shortfall_units"] == 42_000
    assert audit["runway_hours"] == 0
    assert audit["coverage_bps"] == 0


def test_word_numbers_weeks_and_go_duration_formats_ground_cleanly(
    direct_vm, direct_deploy, direct_alice
):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/unbondbuffer.py")
    contract.register_network("chain-a", "Chain A", "https://docs.example.com/a")
    contract.register_network("chain-b", "Chain B", "https://docs.example.com/b")
    contract.register_network("chain-c", "Chain C", "https://docs.example.com/c")

    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/a.*",
        "<html><body><p>Delegators who unstake must wait seven days for funds to unlock.</p></body></html>",
        {
            "found": True,
            "value": 7,
            "unit": "DAYS",
            "quote": "Delegators who unstake must wait seven days for funds to unlock.",
        },
    )
    a0 = json.loads(contract.get_audit(contract.audit_reserve("chain-a", 2000, 10, 0, 720)))
    assert a0["verdict"] == "COVERED"
    assert a0["unbonding_hours"] == 168

    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/b.*",
        "<html><body><p>Protocol undelegation requires a lockup of 3 weeks before withdrawal.</p></body></html>",
        {
            "found": True,
            "value": 3,
            "unit": "WEEKS",
            "quote": "Protocol undelegation requires a lockup of 3 weeks before withdrawal.",
        },
    )
    a1 = json.loads(contract.get_audit(contract.audit_reserve("chain-b", 6000, 10, 0, 720)))
    assert a1["verdict"] == "COVERED"
    assert a1["unbonding_hours"] == 504

    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/c.*",
        "<html><body><p>Default staking unbonding_time is configured to 504h0m0s on mainnet.</p></body></html>",
        {
            "found": True,
            "value": 504,
            "unit": "HOURS",
            "quote": "Default staking unbonding_time is configured to 504h0m0s on mainnet.",
        },
    )
    a2 = json.loads(contract.get_audit(contract.audit_reserve("chain-c", 6000, 10, 0, 720)))
    assert a2["verdict"] == "COVERED"
    assert a2["unbonding_hours"] == 504


def test_eras_ranges_subhour_minutes_and_script_tags_fail_closed_to_unclear(
    direct_vm, direct_deploy, direct_alice
):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/unbondbuffer.py")
    contract.register_network("ambig", "AmbigChain", "https://docs.example.com/ambig")

    # 1) Era-only quote without wall-clock unit -> UNCLEAR
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/ambig.*",
        "<html><body><p>The unbonding period on AmbigChain is 28 eras before withdrawal.</p></body></html>",
        {
            "found": True,
            "value": 28,
            "unit": "DAYS",
            "quote": "The unbonding period on AmbigChain is 28 eras before withdrawal.",
        },
    )
    r0 = json.loads(contract.get_audit(contract.audit_reserve("ambig", 1000, 10, 0, 720)))
    assert r0["verdict"] == "UNCLEAR"
    assert r0["unbonding_hours"] == 0
    assert r0["supporting_quote"] == ""

    # 2) Ambiguous range "7 days to 28 days" -> UNCLEAR
    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/ambig.*",
        "<html><body><p>Validator unbonding takes 7 days to 28 days depending on queue depth.</p></body></html>",
        {
            "found": True,
            "value": 7,
            "unit": "DAYS",
            "quote": "Validator unbonding takes 7 days to 28 days depending on queue depth.",
        },
    )
    r1 = json.loads(contract.get_audit(contract.audit_reserve("ambig", 1000, 10, 0, 720)))
    assert r1["verdict"] == "UNCLEAR"

    # 3) Non-zero sub-hour minutes "1 hour 30 minutes" -> UNCLEAR
    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/ambig.*",
        "<html><body><p>Fast unbonding takes 1 hour 30 minutes on testnet.</p></body></html>",
        {
            "found": True,
            "value": 1,
            "unit": "HOURS",
            "quote": "Fast unbonding takes 1 hour 30 minutes on testnet.",
        },
    )
    r2 = json.loads(contract.get_audit(contract.audit_reserve("ambig", 1000, 10, 0, 720)))
    assert r2["verdict"] == "UNCLEAR"

    # 4) Script tag injection on Celestia page -> stripped, cannot ground 1 hour
    direct_vm.clear_mocks()
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/ambig.*",
        HTML_CELESTIA_PARAMS,
        {
            "found": True,
            "value": 1,
            "unit": "HOURS",
            "quote": "staking.UnbondingTime 3600 (1 hour) Duration of time for unbonding in seconds.",
        },
    )
    r3 = json.loads(contract.get_audit(contract.audit_reserve("ambig", 1000, 10, 0, 720)))
    assert r3["verdict"] == "UNCLEAR"


def test_byzantine_leader_int_bool_type_confusion_on_unclear_and_active_pages(
    direct_vm, direct_deploy, direct_alice
):
    """Regression suite for Byzantine leader type confusion (0 for False, 1 for True,
    True for int 1, float for int, non-empty quote on UNCLEAR, extra/missing keys)."""
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/unbondbuffer.py")
    contract.register_network("unclear-net", "UnclearNet", "https://docs.example.com/u")
    contract.register_network("one-hr-net", "OneHrNet", "https://docs.example.com/one")

    # Case A: Unclear page (own_data = {"found": False, "unbonding_hours": 0, "quote": ""})
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/u.*",
        "<html><body><p>General overview of consensus architecture without lockup figures.</p></body></html>",
        {"found": False, "value": 0, "unit": "NONE", "quote": ""},
    )
    uid = contract.audit_reserve("unclear-net", 5000, 10, 0, 720)
    assert json.loads(contract.get_audit(uid))["verdict"] == "UNCLEAR"
    assert direct_vm.run_validator() is True

    bad_unclear_payloads = [
        {"found": 0, "unbonding_hours": 0, "quote": ""},  # 0 == False trap!
        {"found": False, "unbonding_hours": False, "quote": ""},  # False == 0 trap!
        {"found": False, "unbonding_hours": 0.0, "quote": ""},  # 0.0 == 0 trap!
        {"found": False, "unbonding_hours": 24, "quote": ""},
        {"found": False, "unbonding_hours": 0, "quote": "General overview of consensus"},
        {"found": False, "unbonding_hours": 0, "quote": "", "extra": 1},
        {"found": False, "unbonding_hours": 0},
        "not-a-dict",
        None,
    ]
    for payload in bad_unclear_payloads:
        assert direct_vm.run_validator(leader_result=payload) is False

    # Case B: Active 1-hour page (own_data = {"found": True, "unbonding_hours": 1, ...})
    direct_vm.clear_mocks()
    one_hr_quote = "Protocol unbonding period is exactly 1 hour on fastnet."
    mock_docs_and_llm(
        direct_vm,
        r".*docs\.example\.com/one.*",
        f"<html><body><p>{one_hr_quote}</p></body></html>",
        {"found": True, "value": 1, "unit": "HOURS", "quote": one_hr_quote},
    )
    aid = contract.audit_reserve("one-hr-net", 50, 10, 0, 720)
    assert json.loads(contract.get_audit(aid))["verdict"] == "COVERED"
    assert direct_vm.run_validator() is True

    bad_active_payloads = [
        {"found": 1, "unbonding_hours": 1, "quote": one_hr_quote},  # 1 == True trap!
        {"found": True, "unbonding_hours": True, "quote": one_hr_quote},  # True == 1 trap!
        {"found": True, "unbonding_hours": 1.0, "quote": one_hr_quote},  # 1.0 == 1 trap!
        {"found": True, "unbonding_hours": 1, "quote": f"  {one_hr_quote}  "},  # unnormalized ws
        {"found": True, "unbonding_hours": 1, "quote": one_hr_quote.upper()},  # altered case
        {"found": True, "unbonding_hours": 1, "quote": one_hr_quote, "extra": True},
    ]
    for payload in bad_active_payloads:
        assert direct_vm.run_validator(leader_result=payload) is False


def test_byzantine_leader_quote_swapping_and_wrong_network_rejected(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    mock_docs_and_llm(
        direct_vm,
        r".*developers\.polkadot\.com.*",
        HTML_POLKADOT_VS_KUSAMA,
        {
            "found": True,
            "value": 28,
            "unit": "DAYS",
            "quote": "Unbonding and slash defer: 28 days",
        },
    )
    contract.audit_reserve("polkadot", 800_000, 1_000, 0, 720)
    assert direct_vm.run_validator() is True

    # 1) Governance row happens to contain "28 days" ("Decision, 7 - 28 days") -> no unbonding term & is a range
    assert (
        direct_vm.run_validator(
            leader_result={
                "found": True,
                "unbonding_hours": 672,
                "quote": "Decision, 7 - 28 days",
            }
        )
        is False
    )

    # 2) Kusama quote ("7 days") paired with Polkadot hours (672)
    assert (
        direct_vm.run_validator(
            leader_result={
                "found": True,
                "unbonding_hours": 672,
                "quote": "Unbonding and slash defer: 7 days",
            }
        )
        is False
    )

    # 3) Kusama hours (168) + Kusama quote when auditing Polkadot (own_data = 672)
    assert (
        direct_vm.run_validator(
            leader_result={
                "found": True,
                "unbonding_hours": 168,
                "quote": "Unbonding and slash defer: 7 days",
            }
        )
        is False
    )


def test_error_classification_and_validator_error_equivalence(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)
    from genlayer import vm as gl_vm

    mock_docs_and_llm(
        direct_vm,
        r".*celestiaorg\.github\.io.*",
        HTML_CELESTIA_PARAMS,
        {
            "found": True,
            "value": 337,
            "unit": "HOURS",
            "quote": "staking.UnbondingTime 1213200 (337 hours) Duration of time for unbonding in seconds.",
        },
    )
    contract.audit_reserve("celestia", 400_000, 1_000, 0, 720)

    # LLM_ERROR from leader is never accepted
    assert (
        direct_vm.run_validator(
            leader_error=gl_vm.UserError("[LLM_ERROR] Model did not return a JSON object")
        )
        is False
    )

    # TRANSIENT error from leader rejected when upstream returns 200 for validator
    assert (
        direct_vm.run_validator(
            leader_error=gl_vm.UserError("[TRANSIENT] Upstream HTTP 503")
        )
        is False
    )

    # When upstream genuinely returns 503 for validator too, validator agrees on TRANSIENT
    direct_vm.clear_mocks()
    direct_vm.mock_web(
        r".*celestiaorg\.github\.io.*",
        {"status": 503, "body": "Service Unavailable"},
    )
    assert (
        direct_vm.run_validator(
            leader_error=gl_vm.UserError("[TRANSIENT] Upstream HTTP 503")
        )
        is True
    )
    # Category mismatch (EXTERNAL vs TRANSIENT) -> rejected
    assert (
        direct_vm.run_validator(
            leader_error=gl_vm.UserError("[EXTERNAL] Upstream HTTP 404")
        )
        is False
    )


def test_long_page_excerpt_empty_shell_and_upstream_reverts(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)

    # 1) Long page > 20k chars surfaces deep unbonding section
    filler = "General consensus background prose without staking lockup figures. " * 380
    deep_html = (
        f"<html><body><p>{filler}</p>"
        "<h2>Polkadot Staking</h2>"
        "<p>On Polkadot, delegator unbonding requires 28 days before funds unlock.</p>"
        "</body></html>"
    )
    mock_docs_and_llm(
        direct_vm,
        r".*developers\.polkadot\.com.*",
        deep_html,
        {
            "found": True,
            "value": 28,
            "unit": "DAYS",
            "quote": "On Polkadot, delegator unbonding requires 28 days before funds unlock.",
        },
    )
    aid = contract.audit_reserve("polkadot", 700_000, 1_000, 0, 720)
    assert json.loads(contract.get_audit(aid))["verdict"] == "COVERED"

    # 2) Empty SPA shell returns UNCLEAR without calling LLM
    direct_vm.clear_mocks()
    direct_vm.mock_web(
        r".*celestiaorg\.github\.io.*",
        {"status": 200, "body": "<html><body><div id='root'></div></body></html>"},
    )
    direct_vm._strict_mock_mode = True
    uid = contract.audit_reserve("celestia", 400_000, 1_000, 0, 720)
    assert json.loads(contract.get_audit(uid))["verdict"] == "UNCLEAR"
    assert direct_vm.run_validator() is True

    # 3) HTTP 503 and HTTP 404 revert without mutating audit count
    before_count = contract.get_audit_count()
    direct_vm.clear_mocks()
    direct_vm.mock_web(
        r".*celestiaorg\.github\.io.*",
        {"status": 503, "body": "Service Unavailable"},
    )
    with direct_vm.expect_revert("[TRANSIENT] Upstream HTTP 503"):
        contract.audit_reserve("celestia", 400_000, 1_000, 0, 720)
    assert contract.get_audit_count() == before_count

    direct_vm.clear_mocks()
    direct_vm.mock_web(
        r".*celestiaorg\.github\.io.*",
        {"status": 404, "body": "Not Found"},
    )
    with direct_vm.expect_revert("[EXTERNAL] Upstream HTTP 404"):
        contract.audit_reserve("celestia", 400_000, 1_000, 0, 720)
    assert contract.get_audit_count() == before_count


def test_immutable_registry_url_hygiene_and_strict_int_bounds(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = deploy_and_register_all(direct_vm, direct_deploy, direct_alice)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("already registered"):
        contract.register_network(
            "celestia", "Fake Celestia", "https://evil.example.com/docs"
        )

    bad_urls = [
        "http://celestia.org/docs",
        "https://localhost/docs",
        "https://127.0.0.1/docs",
        "https://celestia.org:8443/docs",
        "https://user@celestia.org/docs",
        "https://celestia.org/docs#section",
        "https://node.internal.local/docs",
    ]
    for idx, url in enumerate(bad_urls):
        with direct_vm.expect_revert("valid public HTTPS URL"):
            contract.register_network(f"bad-{idx}", "Bad", url)

    direct_vm._strict_mock_mode = True
    with direct_vm.expect_revert("Unknown network_id"):
        contract.audit_reserve("missing-net", 1000, 10, 0, 720)

    # Booleans rejected for int arguments in write AND view methods
    with direct_vm.expect_revert("liquid_reserve_units"):
        contract.audit_reserve("celestia", False, 10, 0, 720)
    with direct_vm.expect_revert("hourly_redemption_units"):
        contract.audit_reserve("celestia", 1000, True, 0, 720)
    with direct_vm.expect_revert("safety_cushion_pct"):
        contract.audit_reserve("celestia", 1000, 10, False, 720)
    with direct_vm.expect_revert("max_lockup_hours"):
        contract.audit_reserve("celestia", 1000, 10, 0, True)

    assert contract.get_audit(False) == ""
    assert contract.get_audit(True) == ""
    assert contract.is_reserve_safe(False) is False
    assert contract.is_reserve_safe(99) is False

    spec = json.loads(contract.policy_spec())
    assert spec["contract"] == "UnbondBuffer"
    assert spec["verdicts"] == [
        "COVERED",
        "UNDER_RESERVED",
        "LOCKUP_EXCEEDED",
        "UNCLEAR",
    ]
