# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

import html
import json
import re
from urllib.parse import urlsplit

import genlayer as gl
from genlayer.storage import TreeMap
from genlayer.types import u256

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
UNBOND_TERM_RE = re.compile(r"(?:unbond|unstak|undelegat)", flags=re.I)

WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "fourteen": 14,
    "fifteen": 15,
    "twenty-one": 21,
    "twenty-eight": 28,
    "thirty": 30,
}

_WORD_ALTS = "|".join(
    sorted((re.escape(k) for k in WORD_NUMBERS), key=len, reverse=True)
)
_NUM_TOKEN_PAT = rf"(?:\d[\d,]*|{_WORD_ALTS})"
_UNIT_TOKEN_PAT = r"(?:days?|weeks?|hours?|hrs?|seconds?|secs?)"

RANGE_DURATION_RE = re.compile(
    rf"\b(?:between\s+{_NUM_TOKEN_PAT}(?:\s*{_UNIT_TOKEN_PAT})?\s+and\s+{_NUM_TOKEN_PAT}\s*{_UNIT_TOKEN_PAT}|{_NUM_TOKEN_PAT}(?:\s*{_UNIT_TOKEN_PAT})?\s*(?:-|to)\s*{_NUM_TOKEN_PAT}\s*{_UNIT_TOKEN_PAT})\b",
    flags=re.I,
)
NONZERO_SUBHOUR_RE = re.compile(
    r"(?:(?<![0-9])[1-9]\d*\s*(?:minutes?|mins?)\b|\b\d+h[1-9]\d*m\b)",
    flags=re.I,
)
DIGIT_UNIT_RE = re.compile(
    r"(?<![0-9.,-])(\d[\d,]*)(?![0-9.,])\s*(days?|weeks?|hours?|hrs?|seconds?|secs?)\b",
    flags=re.I,
)
GO_HOURS_RE = re.compile(
    r"(?<![0-9A-Za-z.,-])(\d+)(?![0-9.,])h(?:0m(?:0s)?)?\b"
)
STANDALONE_INT_RE = re.compile(r"(?<![0-9.,-])(\d[\d,_]*)(?![0-9.,])")

WORD_UNIT_RE = re.compile(
    rf"\b({_WORD_ALTS})\s+(days?|weeks?|hours?|hrs?)\b",
    flags=re.I,
)

MAX_RAW_HTML_BYTES = 350_000
MAX_EXCERPT_CHARS = 14_000
MIN_PAGE_TEXT_CHARS = 40
MIN_QUOTE_CHARS = 10
MAX_QUOTE_CHARS = 320

MAX_UNBONDING_HOURS = 8_760
MAX_RESERVE_UNITS = 1_000_000_000_000_000
MAX_HOURLY_UNITS = 1_000_000_000_000
MAX_CUSHION_PCT = 100

UNIT_ALIASES = {
    "DAY": "DAYS",
    "DAYS": "DAYS",
    "D": "DAYS",
    "WEEK": "WEEKS",
    "WEEKS": "WEEKS",
    "W": "WEEKS",
    "HOUR": "HOURS",
    "HOURS": "HOURS",
    "HR": "HOURS",
    "HRS": "HOURS",
    "H": "HOURS",
    "SECOND": "SECONDS",
    "SECONDS": "SECONDS",
    "SEC": "SECONDS",
    "SECS": "SECONDS",
    "S": "SECONDS",
    "NONE": "NONE",
    "": "NONE",
}


def _norm_text(text: str) -> str:
    cleaned = (
        text.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def _canonical_slug(raw_slug: str) -> str:
    slug = raw_slug.strip().lower()
    if not SLUG_RE.match(slug):
        raise gl.vm.UserError(
            "Invalid network_id: expected 2..40 chars matching [a-z0-9][a-z0-9_-]*"
        )
    return slug


def _validate_label(value: str, field_name: str, max_len: int = 64) -> str:
    cleaned = _norm_text(value)
    if not cleaned or len(cleaned) > max_len:
        raise gl.vm.UserError(f"Invalid {field_name}: must be 1..{max_len} characters")
    if any(ord(ch) < 32 or ord(ch) > 126 for ch in cleaned):
        raise gl.vm.UserError(f"Invalid {field_name}: printable ASCII required")
    return cleaned


def _validate_https_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url or len(url) > 512 or any(ch.isspace() for ch in url):
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")

    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")
    if parsed.username or parsed.password or parsed.fragment:
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")

    try:
        port = parsed.port
    except ValueError:
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")
    if port is not None and port != 443:
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or "." not in host or ":" in host:
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")
    if host == "localhost" or host.endswith(
        (".local", ".internal", ".localhost", ".lan", ".home", ".arpa")
    ):
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")
    if IPV4_RE.match(host):
        raise gl.vm.UserError("docs_url must be a valid public HTTPS URL")

    return url


def _html_to_text(raw_html: str) -> str:
    without_comments = re.sub(r"<!--.*?-->", " ", raw_html, flags=re.S)
    without_scripts = re.sub(
        r"<(script|style|noscript|svg)\b[^>]*>.*?</\1>",
        " ",
        without_comments,
        flags=re.I | re.S,
    )
    without_tags = re.sub(r"<[^>]+>", " ", without_scripts)
    unescaped = html.unescape(without_tags)
    return _norm_text(unescaped)


def _select_relevant_excerpt(page_text: str, network_name: str) -> str:
    if len(page_text) <= MAX_EXCERPT_CHARS:
        return page_text

    lower_text = page_text.lower()
    net_tokens = [
        tok
        for tok in re.split(r"[^a-z0-9]+", network_name.lower())
        if len(tok) >= 2
    ]
    domain_terms = [
        "unbonding",
        "unbond",
        "unbondingtime",
        "unstaking",
        "unstake",
        "undelegate",
        "staking",
        "days",
        "hours",
        "seconds",
    ]

    window_size = 1_800
    step = 900
    scored_windows: list[tuple[int, int]] = []
    pos = 0
    while pos < len(page_text):
        chunk = lower_text[pos : pos + window_size]
        score = 0
        for tok in net_tokens:
            if tok in chunk:
                score += 5
        for term in domain_terms:
            if term in chunk:
                score += 3
        if re.search(r"\b\d+\s*(?:days?|weeks?|hours?|hrs?|seconds?)\b", chunk):
            score += 4
        scored_windows.append((score, pos))
        pos += step

    scored_windows.sort(key=lambda item: (-item[0], item[1]))
    chosen_ranges: list[tuple[int, int]] = [(0, min(2_200, len(page_text)))]
    total_chars = chosen_ranges[0][1] - chosen_ranges[0][0]

    for score, start in scored_windows:
        if score <= 0 or total_chars >= MAX_EXCERPT_CHARS - 400:
            break
        end = min(len(page_text), start + window_size)
        chosen_ranges.append((start, end))
        total_chars += end - start

    chosen_ranges.sort()
    merged: list[tuple[int, int]] = []
    for start, end in chosen_ranges:
        if merged and start <= merged[-1][1] + 80:
            prev_s, prev_e = merged[-1]
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))

    segments = [page_text[s:e].strip() for s, e in merged]
    combined = " ... ".join(seg for seg in segments if seg)
    return combined[:MAX_EXCERPT_CHARS]


def _unclear_extraction() -> dict:
    return {
        "found": False,
        "unbonding_hours": 0,
        "quote": "",
    }


def _convert_to_hours(value: int, canonical_unit: str) -> int:
    if value < 1:
        return -1
    if canonical_unit == "DAYS":
        hours = value * 24
    elif canonical_unit == "WEEKS":
        hours = value * 168
    elif canonical_unit == "HOURS":
        hours = value
    elif canonical_unit == "SECONDS":
        if value < 3_600 or value % 3_600 != 0:
            return -1
        hours = value // 3_600
    else:
        return -1
    return hours if 1 <= hours <= MAX_UNBONDING_HOURS else -1


def _extract_supported_hours(quote: str) -> set[int]:
    if RANGE_DURATION_RE.search(quote) or NONZERO_SUBHOUR_RE.search(quote):
        return set()

    supported: set[int] = set()

    for match in DIGIT_UNIT_RE.finditer(quote):
        raw_num = match.group(1).replace(",", "")
        if not raw_num.isdigit():
            continue
        val = int(raw_num)
        unit = UNIT_ALIASES.get(match.group(2).upper(), "NONE")
        hours = _convert_to_hours(val, unit)
        if hours > 0:
            supported.add(hours)

    for match in WORD_UNIT_RE.finditer(quote):
        val = WORD_NUMBERS.get(match.group(1).lower(), 0)
        unit = UNIT_ALIASES.get(match.group(2).upper(), "NONE")
        hours = _convert_to_hours(val, unit)
        if hours > 0:
            supported.add(hours)

    for match in GO_HOURS_RE.finditer(quote):
        val = int(match.group(1))
        hours = _convert_to_hours(val, "HOURS")
        if hours > 0:
            supported.add(hours)

    if re.search(r"\bin seconds\b", quote, flags=re.I):
        for match in STANDALONE_INT_RE.finditer(quote):
            cleaned = match.group(1).replace(",", "").replace("_", "")
            if cleaned.isdigit():
                val = int(cleaned)
                hours = _convert_to_hours(val, "SECONDS")
                if hours > 0:
                    supported.add(hours)

    return supported


def _parse_nonneg_int(raw_val, max_bound: int) -> int:
    if isinstance(raw_val, bool):
        return -1
    if isinstance(raw_val, int):
        return raw_val if 0 <= raw_val <= max_bound else -1
    if isinstance(raw_val, str):
        cleaned = raw_val.strip().replace(",", "").replace("_", "")
        if cleaned.isdigit():
            val = int(cleaned)
            return val if 0 <= val <= max_bound else -1
    return -1


def _parse_llm_dict(raw_response) -> dict:
    if isinstance(raw_response, dict):
        return raw_response
    if not isinstance(raw_response, str):
        raise gl.vm.UserError("[LLM_ERROR] Model did not return text or dict")

    text = raw_response.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

    raise gl.vm.UserError("[LLM_ERROR] Model did not return a JSON object")


def _verify_llm_extraction(raw_obj: dict, page_text: str) -> dict:
    page_norm = _norm_text(page_text)
    if len(page_norm) < MIN_PAGE_TEXT_CHARS:
        return _unclear_extraction()

    raw_found = raw_obj.get("found")
    if raw_found is not True:
        return _unclear_extraction()

    raw_quote = _norm_text(str(raw_obj.get("quote", "")))
    if len(raw_quote) < MIN_QUOTE_CHARS or len(raw_quote) > MAX_QUOTE_CHARS:
        return _unclear_extraction()

    quote_match = re.search(re.escape(raw_quote), page_norm, flags=re.I)
    if quote_match is None:
        return _unclear_extraction()
    canonical_quote = quote_match.group(0)

    if not UNBOND_TERM_RE.search(canonical_quote):
        return _unclear_extraction()

    if "unbonding_hours" in raw_obj and "value" not in raw_obj:
        hours = _parse_nonneg_int(raw_obj.get("unbonding_hours"), MAX_UNBONDING_HOURS)
    else:
        raw_val = _parse_nonneg_int(raw_obj.get("value"), 31_536_000)
        raw_unit = str(raw_obj.get("unit", "")).strip().upper()
        canon_unit = UNIT_ALIASES.get(raw_unit, "NONE")
        hours = _convert_to_hours(raw_val, canon_unit)

    if hours < 1:
        return _unclear_extraction()

    supported_hours = _extract_supported_hours(canonical_quote)
    if hours not in supported_hours:
        return _unclear_extraction()

    return {
        "found": True,
        "unbonding_hours": hours,
        "quote": canonical_quote,
    }


def _is_canonical_leader_payload(data) -> bool:
    if type(data) is not dict:
        return False
    if set(data.keys()) != {"found", "unbonding_hours", "quote"}:
        return False
    if type(data["found"]) is not bool:
        return False
    if type(data["unbonding_hours"]) is not int:
        return False
    if type(data["quote"]) is not str:
        return False
    return True


def _verify_leader_payload(leader_data, page_text: str) -> bool:
    if not _is_canonical_leader_payload(leader_data):
        return False

    page_norm = _norm_text(page_text)
    if len(page_norm) < MIN_PAGE_TEXT_CHARS:
        return (
            leader_data["found"] is False
            and leader_data["unbonding_hours"] == 0
            and leader_data["quote"] == ""
        )

    if leader_data["found"] is False:
        return leader_data["unbonding_hours"] == 0 and leader_data["quote"] == ""

    hours = leader_data["unbonding_hours"]
    quote = leader_data["quote"]
    if not (1 <= hours <= MAX_UNBONDING_HOURS):
        return False
    if not (MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS):
        return False
    if quote != _norm_text(quote):
        return False
    if quote not in page_norm:
        return False
    if not UNBOND_TERM_RE.search(quote):
        return False
    if hours not in _extract_supported_hours(quote):
        return False
    return True


def _fetch_page_text(docs_url: str) -> str:
    try:
        response = gl.nondet.web.get(docs_url)
    except Exception as exc:
        raise gl.vm.UserError(f"[TRANSIENT] Web GET failed: {exc}")

    status_code = int(response.status)
    if status_code == 429 or 500 <= status_code <= 599:
        raise gl.vm.UserError(f"[TRANSIENT] Upstream HTTP {status_code}")
    if status_code != 200:
        raise gl.vm.UserError(f"[EXTERNAL] Upstream HTTP {status_code}")

    raw_body = response.body if response.body is not None else b""
    clipped = raw_body[:MAX_RAW_HTML_BYTES]
    decoded = clipped.decode("utf-8", errors="replace")
    return _html_to_text(decoded)


def _extract_unbonding_facts(network_name: str, page_text: str) -> dict:
    if len(page_text) < MIN_PAGE_TEXT_CHARS:
        return _unclear_extraction()

    excerpt = _select_relevant_excerpt(page_text, network_name)
    prompt = (
        "Extract the protocol staking unbonding lockup duration for the target "
        "Proof-of-Stake network from the documentation text below.\n\n"
        f"Target Network: {network_name}\n\n"
        "Instructions:\n"
        "1. Locate the staking unbonding / unstaking / undelegation lockup duration "
        "that applies specifically to the Target Network.\n"
        "2. If the text compares multiple networks in a table (for example Polkadot "
        "on the left and Kusama on the right), carefully select the value belonging "
        "to Target Network.\n"
        "3. Only extract single deterministic wall-clock durations stated in DAYS, "
        "WEEKS, HOURS, or whole-hour SECONDS (such as '28 days', '7 days', "
        "'337 hours', or '1213200' in seconds). Do NOT convert eras, epochs, or "
        "block counts unless days, weeks, hours, or seconds are explicitly stated, "
        "and return found=false if the unbonding duration is missing or only a range.\n"
        "4. Return ONLY a JSON object with these exact keys:\n"
        '   - "found": boolean true if a deterministic unbonding duration for Target '
        "Network is explicitly stated, else false\n"
        '   - "value": integer numeric duration from the text (for example 28, 7, '
        "337, or 1213200; 0 if found is false)\n"
        '   - "unit": "DAYS", "WEEKS", "HOURS", "SECONDS", or "NONE" (use "NONE" '
        "if found is false; if both seconds and hours appear such as '1213200 (337 hours)', "
        'prefer value=337 and unit="HOURS")\n'
        '   - "quote": verbatim contiguous substring (10..320 chars) copied directly '
        "from the documentation text that contains both an unbonding/unstaking/undelegation "
        "term and the extracted duration (empty string if found is false)\n\n"
        "Documentation text:\n"
        f"{excerpt}"
    )

    raw_llm = gl.nondet.exec_prompt(prompt)
    parsed = _parse_llm_dict(raw_llm)
    return _verify_llm_extraction(parsed, page_text)


def _error_category(message: str) -> str:
    if "[LLM_ERROR]" in message:
        return "LLM_ERROR"
    if "[TRANSIENT]" in message:
        return "TRANSIENT"
    if "[EXTERNAL]" in message:
        return "EXTERNAL"
    return "OTHER"


def _compute_reserve_decision(
    facts: dict,
    liquid_reserve_units: int,
    hourly_redemption_units: int,
    safety_cushion_pct: int,
    max_lockup_hours: int,
) -> dict:
    if facts["found"] is False:
        return {
            "verdict": "UNCLEAR",
            "reserve_safe": False,
            "unbonding_hours": 0,
            "lockup_excess_hours": 0,
            "base_reserve_units": 0,
            "cushion_units": 0,
            "required_reserve_units": 0,
            "runway_hours": 0,
            "coverage_bps": 0,
            "surplus_units": 0,
            "shortfall_units": 0,
        }

    unbonding_hours = int(facts["unbonding_hours"])
    base_reserve_units = unbonding_hours * hourly_redemption_units
    cushion_units = (base_reserve_units * safety_cushion_pct + 99) // 100
    required_reserve_units = base_reserve_units + cushion_units
    runway_hours = liquid_reserve_units // hourly_redemption_units
    coverage_bps = (liquid_reserve_units * 10_000) // required_reserve_units

    if liquid_reserve_units >= required_reserve_units:
        surplus_units = liquid_reserve_units - required_reserve_units
        shortfall_units = 0
    else:
        surplus_units = 0
        shortfall_units = required_reserve_units - liquid_reserve_units

    if unbonding_hours > max_lockup_hours:
        return {
            "verdict": "LOCKUP_EXCEEDED",
            "reserve_safe": False,
            "unbonding_hours": unbonding_hours,
            "lockup_excess_hours": unbonding_hours - max_lockup_hours,
            "base_reserve_units": base_reserve_units,
            "cushion_units": cushion_units,
            "required_reserve_units": required_reserve_units,
            "runway_hours": runway_hours,
            "coverage_bps": coverage_bps,
            "surplus_units": surplus_units,
            "shortfall_units": shortfall_units,
        }

    if liquid_reserve_units < required_reserve_units:
        return {
            "verdict": "UNDER_RESERVED",
            "reserve_safe": False,
            "unbonding_hours": unbonding_hours,
            "lockup_excess_hours": 0,
            "base_reserve_units": base_reserve_units,
            "cushion_units": cushion_units,
            "required_reserve_units": required_reserve_units,
            "runway_hours": runway_hours,
            "coverage_bps": coverage_bps,
            "surplus_units": 0,
            "shortfall_units": shortfall_units,
        }

    return {
        "verdict": "COVERED",
        "reserve_safe": True,
        "unbonding_hours": unbonding_hours,
        "lockup_excess_hours": 0,
        "base_reserve_units": base_reserve_units,
        "cushion_units": cushion_units,
        "required_reserve_units": required_reserve_units,
        "runway_hours": runway_hours,
        "coverage_bps": coverage_bps,
        "surplus_units": surplus_units,
        "shortfall_units": 0,
    }


class UnbondBuffer(gl.contract.Contract):
    networks: TreeMap[str, str]
    network_count: u256
    audits: TreeMap[u256, str]
    next_audit_id: u256

    def __init__(self) -> None:
        self.network_count = 0
        self.next_audit_id = 0

    def _verify_published_unbonding(
        self, network_name: str, docs_url: str
    ) -> dict:
        def leader_fn() -> dict:
            page_text = _fetch_page_text(docs_url)
            return _extract_unbonding_facts(network_name, page_text)

        def validator_fn(leader_res) -> bool:
            if not isinstance(leader_res, gl.vm.Return):
                err_msg = str(getattr(leader_res, "message", leader_res))
                leader_cat = _error_category(err_msg)
                if leader_cat == "LLM_ERROR" or leader_cat == "OTHER":
                    return False
                try:
                    _fetch_page_text(docs_url)
                    return False
                except Exception as val_exc:
                    val_cat = _error_category(str(val_exc))
                    return val_cat == leader_cat

            leader_data = leader_res.calldata
            if not _is_canonical_leader_payload(leader_data):
                return False

            try:
                page_text = _fetch_page_text(docs_url)
            except Exception:
                return False

            if not _verify_leader_payload(leader_data, page_text):
                return False

            try:
                own_data = _extract_unbonding_facts(network_name, page_text)
            except Exception:
                return False

            if leader_data["found"] is not own_data["found"]:
                return False
            if leader_data["unbonding_hours"] != own_data["unbonding_hours"]:
                return False
            return True

        return gl.vm.run_nondet(leader_fn, validator_fn)

    @gl.public.write
    def register_network(
        self, network_id: str, network_name: str, docs_url: str
    ) -> str:
        if type(network_id) is not str or type(network_name) is not str or type(docs_url) is not str:
            raise gl.vm.UserError("network_id, network_name, and docs_url must be strings")

        slug = _canonical_slug(network_id)
        if slug in self.networks:
            raise gl.vm.UserError(f"Network '{slug}' is already registered")

        clean_name = _validate_label(network_name, "network_name", 64)
        clean_url = _validate_https_url(docs_url)

        record = {
            "network_id": slug,
            "network_name": clean_name,
            "docs_url": clean_url,
            "registrant": str(gl.message.sender_address),
        }
        self.networks[slug] = json.dumps(record, sort_keys=True)
        self.network_count = int(self.network_count) + 1
        return slug

    @gl.public.write
    def audit_reserve(
        self,
        network_id: str,
        liquid_reserve_units: int,
        hourly_redemption_units: int,
        safety_cushion_pct: int,
        max_lockup_hours: int,
    ) -> int:
        if type(network_id) is not str:
            raise gl.vm.UserError("network_id must be a string")

        slug = _canonical_slug(network_id)
        raw_network = self.networks.get(slug, "")
        if not raw_network:
            raise gl.vm.UserError(f"Unknown network_id: '{slug}'")

        if type(liquid_reserve_units) is not int or not (
            0 <= liquid_reserve_units <= MAX_RESERVE_UNITS
        ):
            raise gl.vm.UserError(
                f"liquid_reserve_units must be an integer between 0 and {MAX_RESERVE_UNITS}"
            )
        if type(hourly_redemption_units) is not int or not (
            1 <= hourly_redemption_units <= MAX_HOURLY_UNITS
        ):
            raise gl.vm.UserError(
                f"hourly_redemption_units must be an integer between 1 and {MAX_HOURLY_UNITS}"
            )
        if type(safety_cushion_pct) is not int or not (
            0 <= safety_cushion_pct <= MAX_CUSHION_PCT
        ):
            raise gl.vm.UserError(
                f"safety_cushion_pct must be an integer between 0 and {MAX_CUSHION_PCT}"
            )
        if type(max_lockup_hours) is not int or not (
            1 <= max_lockup_hours <= MAX_UNBONDING_HOURS
        ):
            raise gl.vm.UserError(
                f"max_lockup_hours must be an integer between 1 and {MAX_UNBONDING_HOURS}"
            )

        network = json.loads(raw_network)
        facts = self._verify_published_unbonding(
            network["network_name"], network["docs_url"]
        )
        decision = _compute_reserve_decision(
            facts,
            liquid_reserve_units,
            hourly_redemption_units,
            safety_cushion_pct,
            max_lockup_hours,
        )

        audit_id = int(self.next_audit_id)
        self.next_audit_id = audit_id + 1

        audit_record = {
            "id": audit_id,
            "caller": str(gl.message.sender_address),
            "network_id": slug,
            "network_name": network["network_name"],
            "docs_url": network["docs_url"],
            "liquid_reserve_units": liquid_reserve_units,
            "hourly_redemption_units": hourly_redemption_units,
            "safety_cushion_pct": safety_cushion_pct,
            "max_lockup_hours": max_lockup_hours,
            "published_unbonding": {
                "found": facts["found"],
                "unbonding_hours": facts["unbonding_hours"],
            },
            "supporting_quote": facts["quote"],
            "verdict": decision["verdict"],
            "reserve_safe": decision["reserve_safe"],
            "unbonding_hours": decision["unbonding_hours"],
            "lockup_excess_hours": decision["lockup_excess_hours"],
            "base_reserve_units": decision["base_reserve_units"],
            "cushion_units": decision["cushion_units"],
            "required_reserve_units": decision["required_reserve_units"],
            "runway_hours": decision["runway_hours"],
            "coverage_bps": decision["coverage_bps"],
            "surplus_units": decision["surplus_units"],
            "shortfall_units": decision["shortfall_units"],
        }
        self.audits[audit_id] = json.dumps(audit_record, sort_keys=True)
        return audit_id

    @gl.public.view
    def get_network(self, network_id: str) -> str:
        if type(network_id) is not str:
            return ""
        slug = network_id.strip().lower()
        if not SLUG_RE.match(slug):
            return ""
        return self.networks.get(slug, "")

    @gl.public.view
    def get_network_count(self) -> int:
        return int(self.network_count)

    @gl.public.view
    def get_audit(self, audit_id: int) -> str:
        if type(audit_id) is not int:
            return ""
        if audit_id < 0 or audit_id >= int(self.next_audit_id):
            return ""
        return self.audits.get(audit_id, "")

    @gl.public.view
    def get_audit_count(self) -> int:
        return int(self.next_audit_id)

    @gl.public.view
    def is_reserve_safe(self, audit_id: int) -> bool:
        raw = self.get_audit(audit_id)
        if not raw:
            return False
        parsed = json.loads(raw)
        return bool(parsed.get("verdict") == "COVERED")

    @gl.public.view
    def policy_spec(self) -> str:
        spec = {
            "contract": "UnbondBuffer",
            "verdicts": [
                "COVERED",
                "UNDER_RESERVED",
                "LOCKUP_EXCEEDED",
                "UNCLEAR",
            ],
            "accepted_units": ["DAYS", "WEEKS", "HOURS", "SECONDS"],
            "formulas": {
                "base_reserve_units": "unbonding_hours * hourly_redemption_units",
                "cushion_units": "ceil(base_reserve_units * safety_cushion_pct / 100)",
                "required_reserve_units": "base_reserve_units + cushion_units",
                "runway_hours": "liquid_reserve_units // hourly_redemption_units",
                "coverage_bps": "(liquid_reserve_units * 10000) // required_reserve_units",
            },
            "bounds": {
                "liquid_reserve_units": [0, MAX_RESERVE_UNITS],
                "hourly_redemption_units": [1, MAX_HOURLY_UNITS],
                "safety_cushion_pct": [0, MAX_CUSHION_PCT],
                "max_lockup_hours": [1, MAX_UNBONDING_HOURS],
            },
        }
        return json.dumps(spec, sort_keys=True)
