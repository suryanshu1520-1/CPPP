#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
T4.2 — GOLDEN TESTS for the TenderTrace indicator layer.

Authority: CANONICAL_SPEC.md §4 (indicator formulas, binding) + §3 (parsing
constants / award_class enum) + DATA_READINESS_CHARTER.md §1 (the empirically
confirmed bugs of the old build, which become regression tests here) and §3
(per-indicator gates).

WHAT THIS FILE IS
  1. A *reference implementation* of every §4 formula as small pure functions.
     Phase-4 SQL / materialized views must reproduce these numbers exactly.
  2. Golden cases with HAND-COMPUTED expected values. Every expected literal is
     preceded by the arithmetic worked out step by step. The literals are NOT
     produced by calling the function under test.
  3. Property tests (invariants that must hold for all inputs).
  4. Regression tests for the charter §1 bugs.

DEPENDENCIES: standard library only (math, datetime). No pytest, no DB access.

RUN: python scripts/etl/test_golden_indicators.py     (exit 0 = all pass)

------------------------------------------------------------------------------
SPEC AMBIGUITIES ENCOUNTERED — flagged for Tyrant adjudication, NOT guessed
silently. See the block comment above r_window() (A1) and the notes A2..A5
inline. Summary:
  A1  r_window sign/branch: the literal §4 text is out of range [0,1].
  A2  components_present bit order is not specified anywhere.
  A3  r_delay upper bound: tanh never reaches 1.0 (half-open range).
  A4  HHI (0,10000] vs r_hhi divisor 5000: everything >= 5000 saturates at 1.0.
  A5  no quarantine reason code exists for a degenerate/mis-sourced bid window.
------------------------------------------------------------------------------
"""

import math
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PIPELINE_VERSION = "1.0"
SPEC_VERSION = "CANONICAL_SPEC.md v1.0 (2026-07-16)"

# =============================================================================
# SECTION 0 — CONSTANTS (byte-for-byte from CANONICAL_SPEC §3/§4)
# =============================================================================

C1_WINDOW = 0.5           # §4 r_window, "c1 = 0.5 provisional"
TAU_WINDOW_DAYS = 21.0    # §4 r_window, "provisional 21 days" (per-category at T4.4)
C2_DELAY = 0.1905         # §4 r_delay, "c2 = 0.1905 provisional"
HHI_DIVISOR = 5000.0      # §4 r_hhi, min(HHI_12m / 5000, 1.0)
HHI_CAP = 1.0
HHI_MAX_RAW = 10000.0     # charter §3 property: HHI in (0, 10000]

W_SINGLE = 0.40           # §4 IRI_contract weights (4-vector fraud-doc weighting)
W_WINDOW = 0.25
W_HHI = 0.20
W_DELAY = 0.15

HALF_LIFE_DAYS = 365.0    # §4 IRI_entity, "half-life 365 days"

LINK_CONFIDENCE_MIN = 0.85   # §4: award-side window needs link_confidence >= 0.85
WINDOW_MAX_DAYS = 730.0      # charter §3.2 gate: window >= 0 and <= 730
DELAY_REVIEW_DAYS = 1500.0   # charter §3.3 gate: delay <= 1500 else review

# §3 awards_fact.award_class ENUM
AWARD_CLASSES = ("competitive", "single_bid", "zero_bid", "unknown")
# §4: "(zero_bid/unknown excluded from IRI universe.)" — EXCLUDED, not scored 0.
IRI_UNIVERSE_CLASSES = ("competitive", "single_bid")
IRI_EXCLUDED_CLASSES = ("zero_bid", "unknown")

# A2 AMBIGUITY: §4 mandates a `components_present` bitmap but never defines the
# bit order. Declared here in §4 formula-listing order (single, window, hhi,
# delay). Phase 4 must adopt this order or amend the spec.
COMP_SINGLE = 1 << 0      # 1
COMP_WINDOW = 1 << 1      # 2
COMP_HHI = 1 << 2         # 4
COMP_DELAY = 1 << 3       # 8
COMP_ALL = COMP_SINGLE | COMP_WINDOW | COMP_HHI | COMP_DELAY   # 15

DEFAULT_REL_TOL = 1e-12
DEFAULT_ABS_TOL = 1e-12


class IRIUniverseExclusion(Exception):
    """Raised when a row is not a member of the IRI universe at all.

    §4: zero_bid / unknown awards are EXCLUDED. They must never surface as
    r_single = 0.0, because 0.0 is a legitimate score meaning "competitive".
    """


class GateViolation(Exception):
    """Raised when an input violates a charter §3 gate (should be quarantined
    upstream and must never reach the formula layer)."""


# =============================================================================
# SECTION 1 — REFERENCE IMPLEMENTATION (canonical; Phase 4 is checked against it)
# =============================================================================

def r_single(award_class):
    """§4: r_single = 1 if award_class = 'single_bid' else 0.
    zero_bid / unknown are excluded from the IRI universe (raise, never 0)."""
    if award_class not in AWARD_CLASSES:
        raise ValueError("award_class %r not in §3 enum %r" % (award_class, AWARD_CLASSES))
    if award_class in IRI_EXCLUDED_CLASSES:
        raise IRIUniverseExclusion(
            "award_class=%s excluded from IRI universe per §4" % award_class)
    return 1.0 if award_class == "single_bid" else 0.0


def r_window(w_days, tau=TAU_WINDOW_DAYS, c1=C1_WINDOW):
    """Bid-window rush score. Short advertisement window => high risk.

    ### A1 AMBIGUITY (sign/branch) — READ BEFORE CHANGING ###
    CANONICAL_SPEC §4 literally says:
        r_window = exp(-c1*(w - tau)) if w < tau else 0
    Taken literally this is OUT OF RANGE. For w < tau the exponent -c1*(w-tau)
    is POSITIVE, so exp(...) > 1:
        w=20 -> exp(-0.5*(20-21)) = exp(0.5)  = 1.6487...
        w=10 -> exp(-0.5*(10-21)) = exp(5.5)  = 244.69...
        w=0  -> exp(-0.5*(0-21))  = exp(10.5) = 36315.50...
    That contradicts the *same section's* binding sentence "All component scores
    in [0,1]" and would blow up IRI_contract. The literal form is preserved as
    _r_window_spec_literal() below and its defect is pinned by a test.

    BEST READING IMPLEMENTED HERE — the minimal correction that keeps every
    other property the spec text asserts:
        r_window = 1 - exp(-c1*(tau - w))   if w < tau
                 = 0                        if w >= tau
      * keeps the "else 0" branch verbatim (adequate window => no signal),
      * keeps c1 = 0.5 in an exp() of the (w, tau) gap,
      * is continuous at w = tau (both branches -> 0),
      * is monotone decreasing in w (shorter window => higher risk),
      * is bounded in [0, 1) as §4 requires.
    Rejected alternative #1: r_window = 1 if w <= tau else exp(-c1*(w-tau)) —
    also in range and also uses the literal exponent, but it discards the
    "else 0" branch entirely and calls every sub-threshold window maximal risk.
    Rejected alternative #2: r_window = exp(-c1*(tau - w)) for w < tau — the
    reading in scratch/g5_formula_review.json (antigravity, 2026-07-25). It is
    in range but DIRECTIONALLY INVERTED: it scores a 0-day window 0.0000275 and
    a 20-day window 0.6065, i.e. the more compressed the advertisement window
    the LOWER the risk. Pinned by G10 so the inversion cannot be adopted by
    accident. TYRANT: adjudicate all three before Phase 4 codes this into SQL.
    """
    if w_days is None:
        raise ValueError("w_days is None — caller must omit the component instead")
    if w_days < 0:
        raise GateViolation("bid_window_days < 0 (charter §3.2) — quarantine upstream")
    if w_days >= tau:
        return 0.0
    return 1.0 - math.exp(-c1 * (tau - w_days))


def _r_window_spec_literal(w_days, tau=TAU_WINDOW_DAYS, c1=C1_WINDOW):
    """The literal §4 text, kept ONLY to pin the defect (see A1). Not for use."""
    if w_days >= tau:
        return 0.0
    return math.exp(-c1 * (w_days - tau))


def _r_window_inverted_variant(w_days, tau=TAU_WINDOW_DAYS, c1=C1_WINDOW):
    """Rejected alternative #2 (see A1), kept ONLY to pin its inversion."""
    if w_days >= tau:
        return 0.0
    return math.exp(-c1 * (tau - w_days))


def r_delay(d_days, median_d_days, c2=C2_DELAY):
    """§4: r_delay = tanh(c2 * max((d - median_d)/median_d, 0)),
    median over the org's org_type peer group. Negative d is impossible by gate.

    A3 AMBIGUITY: tanh() is asymptotic, so r_delay in [0,1) — it can never equal
    1.0. §4 says components are in [0,1]; the half-open interval satisfies that
    but no delay, however extreme, ever scores a full 1.0. Noted, not "fixed".
    """
    if d_days is None:
        raise ValueError("d_days is None — caller must omit the component instead")
    if d_days < 0:
        raise GateViolation(
            "award_delay_days=%r < 0 — DATE_NEGATIVE_DURATION, quarantine (charter §3.3)"
            % d_days)
    if median_d_days is None or median_d_days <= 0:
        raise ValueError("peer-group median must be > 0, got %r" % (median_d_days,))
    excess = max((d_days - median_d_days) / median_d_days, 0.0)
    return math.tanh(c2 * excess)


def hhi_from_values(values):
    """HHI on the 0-10000 scale: sum of squared percentage shares.
    §4: 12-month rolling award VALUE within the org_id market."""
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("empty market — HHI undefined")
    if any(v < 0 for v in vals):
        raise ValueError("negative award value in market")
    total = math.fsum(vals)
    if total <= 0:
        raise ValueError("market total value is 0 — HHI undefined (charter: HHI in (0,10000])")
    return math.fsum((v / total) ** 2 for v in vals) * 10000.0


def r_hhi(hhi_12m):
    """§4: r_hhi = min(HHI_12m / 5000, 1.0). 2500 (US-DOJ 'highly concentrated')
    maps to 0.5; monopoly 10000 maps to 1.0 after the cap.

    A4 AMBIGUITY (noted, implemented as written): the divisor 5000 with a hard
    cap means the entire upper half of the HHI range, 5000..10000, is flattened
    to r_hhi = 1.0 — a 50/50 duopoly and an outright monopoly score identically.
    """
    if hhi_12m is None:
        raise ValueError("hhi_12m is None — caller must omit the component instead")
    if not (0.0 < hhi_12m <= HHI_MAX_RAW + 1e-9):
        raise GateViolation("HHI=%r outside (0, 10000] (charter §3 property)" % (hhi_12m,))
    return min(hhi_12m / HHI_DIVISOR, HHI_CAP)


def iri_contract(rs=None, rw=None, rh=None, rd=None):
    """§4: IRI_contract = 0.40*r_single + 0.25*r_window + 0.20*r_hhi + 0.15*r_delay.
    Missing component (e.g. no linked notice -> no r_window): computed on the
    remaining weights RE-NORMALIZED, with a components_present bitmap stored.

    Returns (iri, components_present_bitmap).
    """
    parts = (
        (rs, W_SINGLE, COMP_SINGLE),
        (rw, W_WINDOW, COMP_WINDOW),
        (rh, W_HHI, COMP_HHI),
        (rd, W_DELAY, COMP_DELAY),
    )
    present = [(v, wt, bit) for (v, wt, bit) in parts if v is not None]
    if not present:
        raise ValueError("no components present — IRI undefined, suppress the slice")
    for v, _wt, _bit in present:
        if not (0.0 <= v <= 1.0):
            raise GateViolation("component score %r outside [0,1] (§4)" % (v,))
    weight_mass = math.fsum(wt for _v, wt, _b in present)
    iri = math.fsum(v * wt for v, wt, _b in present) / weight_mass
    bitmap = 0
    for _v, _wt, bit in present:
        bitmap |= bit
    return iri, bitmap


def renormalized_weights(bitmap):
    """Helper: the re-normalized §4 weights implied by a components_present
    bitmap. Always sums to 1.0 for any non-empty bitmap."""
    table = ((COMP_SINGLE, W_SINGLE), (COMP_WINDOW, W_WINDOW),
             (COMP_HHI, W_HHI), (COMP_DELAY, W_DELAY))
    present = [(bit, wt) for bit, wt in table if bitmap & bit]
    if not present:
        raise ValueError("empty components_present bitmap")
    mass = math.fsum(wt for _b, wt in present)
    return {bit: wt / mass for bit, wt in present}


def decay_weight(age_days, half_life=HALF_LIFE_DAYS):
    """Exponential time decay, half-life 365 days: 0.5 ** (age/half_life)."""
    if age_days < 0:
        raise GateViolation("negative contract age %r" % (age_days,))
    return 0.5 ** (age_days / half_life)


def iri_entity(contracts, half_life=HALF_LIFE_DAYS):
    """§4 IRI_entity (vendor/org): exponential time-decay weighted mean of
    contract IRIs, half-life 365 days.
    `contracts` = iterable of (iri_contract, age_days_at_reference_date)."""
    items = list(contracts)
    if not items:
        raise ValueError("no contracts — entity IRI undefined, suppress")
    weights = [decay_weight(age, half_life) for _iri, age in items]
    mass = math.fsum(weights)
    if mass <= 0:
        raise ValueError("total decay weight is 0")
    return math.fsum(iri * w for (iri, _age), w in zip(items, weights)) / mass


# ---- value attribution (§1 decision #2 / §3 award_winners) -------------------

def attribute_award_value(contract_value, winners):
    """§1 decision #2 (Unsplittable flag): full value lives at award level only.
    1 winner  -> value_attributed = contract_value, attribution = 'sole'
    >1 winner -> value_attributed = None,           attribution = 'unattributable'
    No invented splits.
    Returns [(vendor, value_attributed, attribution), ...]."""
    if not winners:
        raise ValueError("award with no winners — WINNER_UNPARSEABLE, quarantine")
    if len(winners) == 1:
        return [(winners[0], float(contract_value), "sole")]
    return [(v, None, "unattributable") for v in winners]


def attribution_shares(contract_value, rows):
    """Shares of the award value actually attributed. Sums to 1.0 for a sole
    winner; empty (and therefore excluded from vendor value metrics) when
    unattributable."""
    return [va / float(contract_value) for _v, va, attrib in rows
            if attrib == "sole" and va is not None]


def exclusion_share(all_awards):
    """Charter/§4 disclosure duty: share of market value dropped because it is
    unattributable. `all_awards` = [(value, n_winners), ...]."""
    total = math.fsum(v for v, _n in all_awards)
    if total <= 0:
        return 0.0
    dropped = math.fsum(v for v, n in all_awards if n > 1)
    return dropped / total


# ---- date helpers + gates (charter §3.2 / §3.3) ------------------------------

def bid_window_days(e_published_ts, submission_end_ts):
    return (submission_end_ts - e_published_ts).total_seconds() / 86400.0


def award_delay_days(closing_ts, contract_ts):
    return (contract_ts - closing_ts).total_seconds() / 86400.0


def gate_bid_window(w_days, source, link_confidence=None):
    """charter §3.2 + §4 provenance rule. Returns (ok, reason).
    source in {'notice', 'award_linked'}; 'award_self' is the charter §1 bug —
    the award-publication timestamp is NOT a notice publish date.

    A5 AMBIGUITY: §3's closed quarantine-reason set has no code for
    'window derived from the wrong timestamp' or for a degenerate 0-day window.
    The labels below are GATE-failure labels, not §3 quarantine reason codes.
    A spec amendment is needed if these must persist to `quarantine`.
    """
    if source == "award_self":
        return False, "WINDOW_SOURCE_INVALID"
    if source == "award_linked":
        if link_confidence is None or link_confidence < LINK_CONFIDENCE_MIN:
            return False, "WINDOW_LINK_CONFIDENCE_BELOW_0.85"
    elif source != "notice":
        return False, "WINDOW_SOURCE_UNKNOWN"
    if w_days is None:
        return False, "WINDOW_MISSING"
    if w_days < 0:
        return False, "DATE_NEGATIVE_DURATION"
    if w_days == 0:
        return False, "WINDOW_DEGENERATE_ZERO"
    if w_days > WINDOW_MAX_DAYS:
        return False, "WINDOW_IMPLAUSIBLE_GT_730"
    return True, None


def gate_award_delay(d_days):
    """charter §3.3. Returns (ok, reason)."""
    if d_days is None:
        return False, "DELAY_MISSING"
    if d_days < 0:
        return False, "DATE_NEGATIVE_DURATION"
    if d_days > DELAY_REVIEW_DAYS:
        return False, "DELAY_GT_1500_REVIEW"
    return True, None


# =============================================================================
# SECTION 2 — TEST HARNESS (no pytest; plain asserts + a main() runner)
# =============================================================================

_TESTS = []


def test(fn):
    _TESTS.append(fn)
    return fn


def close(actual, expected, rel_tol=DEFAULT_REL_TOL, abs_tol=DEFAULT_ABS_TOL):
    return math.isclose(actual, expected, rel_tol=rel_tol, abs_tol=abs_tol)


def assert_close(actual, expected, label, rel_tol=DEFAULT_REL_TOL, abs_tol=DEFAULT_ABS_TOL):
    assert close(actual, expected, rel_tol, abs_tol), (
        "%s: got %.17g, expected %.17g (delta %.3g)" % (label, actual, expected, actual - expected))


def assert_raises(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return True
    except Exception as other:      # noqa: BLE001 - deliberate: wrong type is a failure
        raise AssertionError("expected %s, got %s: %s" % (exc.__name__, type(other).__name__, other))
    raise AssertionError("expected %s, nothing raised" % exc.__name__)


# =============================================================================
# SECTION 3 — GOLDEN CASES (hand-computed expected values)
# =============================================================================

# ---- G1..G3 : r_single -------------------------------------------------------

@test
def G01_r_single_single_bid_is_one():
    # §4: r_single = 1 if award_class = 'single_bid'. No arithmetic.
    assert_close(r_single("single_bid"), 1.0, "r_single(single_bid)")


@test
def G02_r_single_competitive_is_zero():
    # §4: ... else 0. 'competitive' is IN the universe and scores 0.0.
    assert_close(r_single("competitive"), 0.0, "r_single(competitive)")


@test
def G03_r_single_excluded_classes_are_absent_not_zero():
    # §4: "(zero_bid/unknown excluded from IRI universe.)"
    # §3: bids_received = 0 -> award_class = 'zero_bid' -> "excluded from IRI,
    # reported as its own metric". EXCLUSION != score of 0.
    assert_raises(IRIUniverseExclusion, r_single, "zero_bid")
    assert_raises(IRIUniverseExclusion, r_single, "unknown")
    # and a class outside the §3 enum is a hard error, not a silent 0
    assert_raises(ValueError, r_single, "direct_award")


# ---- G4..G9 : r_window -------------------------------------------------------

@test
def G04_r_window_w10_tau21():
    # w = 10, tau = 21, c1 = 0.5.  w < tau -> rush branch.
    #   tau - w      = 21 - 10 = 11
    #   c1*(tau - w) = 0.5 * 11 = 5.5
    #   exp(-5.5)    = 1/244.69193226422038 = 0.004086771438464067
    #   r_window     = 1 - 0.004086771438464067 = 0.995913228561535933
    assert_close(r_window(10.0), 0.995913228561536, "r_window(10)")


@test
def G05_r_window_w20_one_day_under_threshold():
    #   tau - w = 1 ; c1*(tau-w) = 0.5 ; exp(-0.5) = 0.6065306597126334
    #   r_window = 1 - 0.6065306597126334 = 0.3934693402873666
    assert_close(r_window(20.0), 0.3934693402873666, "r_window(20)")


@test
def G06_r_window_w7_seven_day_rush():
    #   tau - w = 14 ; c1*(tau-w) = 7.0 ; exp(-7) = 0.0009118819655545162
    #   r_window = 1 - 0.0009118819655545162 = 0.9990881180344455
    assert_close(r_window(7.0), 0.9990881180344455, "r_window(7)")


@test
def G07_r_window_w0_degenerate_max_rush():
    #   tau - w = 21 ; c1*(tau-w) = 10.5 ; exp(-10.5) = 2.7536449349747158e-05
    #   r_window = 1 - 2.7536449349747158e-05 = 0.9999724635506503
    # NOTE: w = 0 is *formula-valid* but *gate-invalid* — see R01/R02.
    assert_close(r_window(0.0), 0.9999724635506503, "r_window(0)")


@test
def G08_r_window_at_and_above_tau_is_exactly_zero():
    # §4 "... else 0": w >= tau -> 0 exactly (no epsilon, no negative score).
    assert r_window(21.0) == 0.0, "r_window(21) must be exactly 0.0"
    assert r_window(30.0) == 0.0, "r_window(30) must be exactly 0.0"
    assert r_window(730.0) == 0.0, "r_window(730) must be exactly 0.0"


@test
def G09_r_window_continuous_at_tau():
    # continuity check of the A1 reading: as w -> tau- the score -> 0.
    #   w = 20.999 : tau-w = 0.001 ; exp(-0.0005) = 0.9995001249791693
    #   r_window = 1 - 0.9995001249791693 = 0.0004998750208307
    assert_close(r_window(20.999), 0.0004998750208313751, "r_window(20.999)",
                 rel_tol=1e-9, abs_tol=1e-15)


@test
def G10_r_window_literal_spec_text_is_out_of_range_DEFECT():
    # A1 pinned: the literal §4 text yields >> 1 for every w < tau, violating
    # the same section's "All component scores in [0,1]".
    #   exp(-0.5*(10-21)) = exp(5.5) = 244.69193226422038
    #   exp(-0.5*(20-21)) = exp(0.5) =   1.6487212707001282
    assert_close(_r_window_spec_literal(10.0), 244.69193226422038, "literal(10)")
    assert_close(_r_window_spec_literal(20.0), 1.6487212707001282, "literal(20)")
    assert _r_window_spec_literal(10.0) > 1.0, "defect must reproduce"
    # ... while the adopted reading stays in range:
    assert 0.0 <= r_window(10.0) <= 1.0


@test
def G10b_r_window_inverted_variant_is_directionally_wrong_DEFECT():
    # A1 rejected alternative #2 (scratch/g5_formula_review.json, antigravity):
    #   exp(-c1*(tau - w)) is in [0,1] but RISES with w:
    #     w = 0  : exp(-0.5*21) = exp(-10.5) = 2.7536449349747158e-05
    #     w = 7  : exp(-0.5*14) = exp(-7)    = 0.0009118819655545162
    #     w = 20 : exp(-0.5*1)  = exp(-0.5)  = 0.6065306597126334
    # A zero-day advertisement window would score ~0 risk and a nearly-compliant
    # 20-day window would score 0.61 — the indicator's claim reversed.
    assert_close(_r_window_inverted_variant(0.0), 2.7536449349747158e-05, "inv(0)")
    assert_close(_r_window_inverted_variant(7.0), 0.0009118819655545162, "inv(7)")
    assert_close(_r_window_inverted_variant(20.0), 0.6065306597126334, "inv(20)")
    assert _r_window_inverted_variant(0.0) < _r_window_inverted_variant(20.0), \
        "inversion must reproduce"
    # the adopted reading has the opposite (correct) ordering
    assert r_window(0.0) > r_window(20.0), "adopted reading must fall with w"


# ---- G11..G15 : r_delay ------------------------------------------------------

@test
def G11_r_delay_at_peer_median_is_zero():
    # d = 100, median = 100 -> (100-100)/100 = 0 -> max(0,0) = 0 -> tanh(0) = 0
    assert r_delay(100.0, 100.0) == 0.0, "r_delay at median must be exactly 0.0"


@test
def G12_r_delay_faster_than_median_clamps_to_zero():
    # d = 50, median = 100 -> (50-100)/100 = -0.5 -> max(-0.5, 0) = 0 -> tanh(0) = 0
    # Being FASTER than peers is never a risk signal.
    assert r_delay(50.0, 100.0) == 0.0, "sub-median delay must be exactly 0.0"


@test
def G13_r_delay_double_the_median():
    # d = 200, median = 100
    #   excess = (200-100)/100 = 1.0
    #   c2*excess = 0.1905
    #   tanh(0.1905) = (e^0.381 - 1)/(e^0.381 + 1)
    #                = (1.4637475... - 1)/(1.4637475... + 1)
    #                = 0.4637475.../2.4637475... = 0.18822853623133443
    assert_close(r_delay(200.0, 100.0), 0.18822853623133443, "r_delay(200,100)")


@test
def G14_r_delay_two_and_a_half_x_median():
    # d = 250, median = 100 -> excess = 1.5 -> c2*excess = 0.28575
    #   tanh(0.28575) = 0.27821844045664285
    assert_close(r_delay(250.0, 100.0), 0.27821844045664285, "r_delay(250,100)")


@test
def G15_r_delay_extreme_approaches_but_never_reaches_one():
    # d = 1500 (charter §3.3 review ceiling), median = 100
    #   excess = (1500-100)/100 = 14.0 ; c2*excess = 2.667
    #   tanh(2.667) = 0.990396867677692
    assert_close(r_delay(1500.0, 100.0), 0.990396867677692, "r_delay(1500,100)")
    assert r_delay(1500.0, 100.0) < 1.0, "A3: tanh is asymptotic, never 1.0"


@test
def G16_r_delay_non_round_peer_median():
    # d = 365, org_type peer median = 180
    #   excess = (365-180)/180 = 185/180 = 1.0277777777777777
    #   c2*excess = 0.1905 * 1.0277777777777777 = 0.19579166666666666
    #   tanh(...) = 0.19332759277208308
    assert_close(r_delay(365.0, 180.0), 0.19332759277208308, "r_delay(365,180)")


# ---- G17..G22 : HHI / r_hhi --------------------------------------------------

@test
def G17_hhi_monopoly_is_10000_and_r_hhi_is_one():
    # single vendor, 100% share: HHI = 100^2 = 10000 (the (0,10000] ceiling)
    # r_hhi = min(10000/5000, 1.0) = min(2.0, 1.0) = 1.0  <- the cap binds
    h = hhi_from_values([250000.0])
    assert_close(h, 10000.0, "HHI monopoly")
    assert_close(r_hhi(h), 1.0, "r_hhi monopoly")


@test
def G18_hhi_2500_maps_to_exactly_half():
    # Spec §4 calls this out: 2500 (US-DOJ "highly concentrated") -> 0.5.
    # 4 equal vendors: shares 25% each -> 4 * 25^2 = 4 * 625 = 2500
    # r_hhi = 2500/5000 = 0.5 exactly.
    h = hhi_from_values([100.0, 100.0, 100.0, 100.0])
    assert_close(h, 2500.0, "HHI 4 equal vendors")
    assert r_hhi(2500.0) == 0.5, "r_hhi(2500) must be exactly 0.5"
    assert_close(r_hhi(h), 0.5, "r_hhi from computed 2500")


@test
def G19_hhi_5000_is_the_saturation_point():
    # 50/50 duopoly: 2*50^2 = 5000 -> r_hhi = 5000/5000 = 1.0 (A4: everything
    # above 5000 is indistinguishable from monopoly).
    h = hhi_from_values([500.0, 500.0])
    assert_close(h, 5000.0, "HHI duopoly")
    assert r_hhi(5000.0) == 1.0, "r_hhi(5000) must be exactly 1.0"


@test
def G20_hhi_unequal_market():
    # shares 50 / 30 / 20 (percent):
    #   50^2 + 30^2 + 20^2 = 2500 + 900 + 400 = 3800
    #   r_hhi = 3800/5000 = 0.76
    h = hhi_from_values([50.0, 30.0, 20.0])
    assert_close(h, 3800.0, "HHI 50/30/20")
    assert_close(r_hhi(h), 0.76, "r_hhi 50/30/20")


@test
def G21_hhi_ten_equal_vendors_competitive():
    # 10 vendors at 10% each: 10 * 10^2 = 1000 -> r_hhi = 1000/5000 = 0.2
    h = hhi_from_values([7.0] * 10)
    assert_close(h, 1000.0, "HHI 10 equal", rel_tol=1e-12, abs_tol=1e-9)
    assert_close(r_hhi(h), 0.2, "r_hhi 10 equal", rel_tol=1e-12, abs_tol=1e-12)


@test
def G22_hhi_out_of_range_is_a_gate_violation():
    # charter §3 property: HHI in (0, 10000]. 0 and >10000 are impossible.
    assert_raises(GateViolation, r_hhi, 0.0)
    assert_raises(GateViolation, r_hhi, -1.0)
    assert_raises(GateViolation, r_hhi, 10000.1)
    assert_raises(ValueError, hhi_from_values, [])
    assert_raises(ValueError, hhi_from_values, [0.0, 0.0])


# ---- G23..G27 : IRI_contract -------------------------------------------------

@test
def G23_iri_contract_all_four_components():
    # single_bid award, w = 10 days, market HHI = 3800, d = 200 vs peer median 100
    #   r_single = 1.0
    #   r_window = 0.995913228561536
    #   r_hhi    = 0.76
    #   r_delay  = 0.18822853623133443
    # weighted:
    #   0.40 * 1.0                 = 0.400000000000000
    #   0.25 * 0.995913228561536   = 0.248978307140384
    #   0.20 * 0.76                = 0.152000000000000
    #   0.15 * 0.18822853623133443 = 0.028234280434700162
    #   sum                        = 0.8292125875750842
    # weight mass = 1.0 -> no re-normalization
    iri, bitmap = iri_contract(rs=1.0, rw=0.995913228561536, rh=0.76,
                               rd=0.18822853623133443)
    assert_close(iri, 0.8292125875750842, "IRI full 4-vector")
    assert bitmap == COMP_ALL == 15, "bitmap must be 0b1111 = 15, got %d" % bitmap


@test
def G24_iri_contract_clean_competitive_award():
    # competitive, w = 30 (>= tau), HHI = 1000, d = 50 vs median 100
    #   r_single = 0.0 ; r_window = 0.0 ; r_hhi = 0.2 ; r_delay = 0.0
    #   IRI = 0.40*0 + 0.25*0 + 0.20*0.2 + 0.15*0 = 0.04
    iri, bitmap = iri_contract(rs=0.0, rw=0.0, rh=0.2, rd=0.0)
    assert_close(iri, 0.04, "IRI clean competitive")
    assert bitmap == 15


@test
def G25_iri_contract_three_components_renormalized():
    # NO LINKED NOTICE -> no r_window (§4: "Missing component ... IRI computed on
    # remaining weights re-normalized, with components_present bitmap stored").
    #   present weights: 0.40 + 0.20 + 0.15 = 0.75
    #   re-normalized:   0.40/0.75 = 0.5333333333333333
    #                    0.20/0.75 = 0.26666666666666666
    #                    0.15/0.75 = 0.19999999999999996   (sum = 1.0)
    #   inputs: r_single = 1.0, r_hhi = 0.5 (HHI 2500), r_delay = 0.0
    #   IRI = (0.40*1.0 + 0.20*0.5 + 0.15*0.0)/0.75
    #       = (0.40 + 0.10 + 0.0)/0.75 = 0.50/0.75 = 0.6666666666666666
    iri, bitmap = iri_contract(rs=1.0, rh=0.5, rd=0.0)
    assert_close(iri, 0.6666666666666665, "IRI 3-component renormalized",
                 rel_tol=1e-12, abs_tol=1e-12)
    assert bitmap == (COMP_SINGLE | COMP_HHI | COMP_DELAY) == 13, \
        "bitmap must be 0b1101 = 13, got %d" % bitmap
    # the re-normalized weights themselves must sum to exactly 1.0
    wts = renormalized_weights(bitmap)
    assert_close(math.fsum(wts.values()), 1.0, "renormalized weight mass", abs_tol=1e-15)
    assert_close(wts[COMP_SINGLE], 0.5333333333333333, "renorm w_single")
    assert_close(wts[COMP_HHI], 0.26666666666666666, "renorm w_hhi")
    assert_close(wts[COMP_DELAY], 0.19999999999999996, "renorm w_delay")


@test
def G26_iri_contract_two_components_window_and_delay():
    # award with no bid count and no market (unresolved vendors): only the two
    # date-derived vectors survive.
    #   present weights: 0.25 + 0.15 = 0.40 -> renorm 0.625 and 0.375
    #   r_window = 0.995913228561536, r_delay = 0.18822853623133443
    #   IRI = (0.25*0.995913228561536 + 0.15*0.18822853623133443)/0.40
    #       = (0.248978307140384 + 0.028234280434700162)/0.40
    #       = 0.277212587575084162/0.40 = 0.6930314689377104
    iri, bitmap = iri_contract(rw=0.995913228561536, rd=0.18822853623133443)
    assert_close(iri, 0.6930314689377104, "IRI window+delay renormalized")
    assert bitmap == (COMP_WINDOW | COMP_DELAY) == 10, "bitmap 0b1010 = 10"


@test
def G27_iri_contract_single_component_equals_that_component():
    # degenerate re-normalization: one component at weight 0.40/0.40 = 1.0
    iri, bitmap = iri_contract(rs=1.0)
    assert iri == 1.0, "single-component IRI must equal that component"
    assert bitmap == COMP_SINGLE == 1
    iri2, bitmap2 = iri_contract(rh=0.5510204081632653)
    assert_close(iri2, 0.5510204081632653, "single-component (hhi) IRI")
    assert bitmap2 == COMP_HHI == 4
    # nothing present at all -> suppress, never 0.0
    assert_raises(ValueError, iri_contract)


# ---- G28..G31 : IRI_entity ---------------------------------------------------

@test
def G28_iri_entity_two_contracts_one_at_half_life():
    # §4: exponential time-decay weighted mean, half-life 365 days.
    #   contract X: IRI 0.8, age   0 d -> weight 0.5^(0/365)   = 1.0
    #   contract Y: IRI 0.4, age 365 d -> weight 0.5^(365/365) = 0.5
    #   numerator   = 0.8*1.0 + 0.4*0.5 = 0.8 + 0.2 = 1.0
    #   denominator = 1.0 + 0.5 = 1.5
    #   IRI_entity  = 1.0/1.5 = 0.6666666666666666
    assert_close(decay_weight(0.0), 1.0, "decay weight at t=0")
    assert_close(decay_weight(365.0), 0.5, "decay weight at one half-life")
    assert_close(iri_entity([(0.8, 0.0), (0.4, 365.0)]), 0.6666666666666666,
                 "IRI_entity two contracts")


@test
def G29_iri_entity_three_contracts_two_half_lives():
    #   (1.0, age 0)   -> w = 1.0     contribution 1.00
    #   (0.0, age 365) -> w = 0.5     contribution 0.00
    #   (1.0, age 730) -> w = 0.25    contribution 0.25
    #   numerator = 1.25 ; denominator = 1.75
    #   IRI_entity = 1.25/1.75 = 5/7 = 0.7142857142857143
    assert_close(decay_weight(730.0), 0.25, "decay weight at two half-lives")
    assert_close(iri_entity([(1.0, 0.0), (0.0, 365.0), (1.0, 730.0)]),
                 0.7142857142857143, "IRI_entity three contracts")


@test
def G30_iri_entity_equal_ages_reduce_to_plain_mean():
    # identical ages -> identical weights -> the decay cancels out.
    #   (0.2, 100), (0.6, 100) -> weights both 0.5^(100/365) = 0.8270390740421484
    #   IRI_entity = (0.2+0.6)/2 = 0.4
    assert_close(iri_entity([(0.2, 100.0), (0.6, 100.0)]), 0.4,
                 "IRI_entity equal ages = plain mean")


@test
def G31_iri_entity_single_contract_is_that_contract():
    # one contract, any age: weight cancels in numerator/denominator.
    #   (0.9, 182.5) -> w = 0.5^0.5 = 0.7071067811865476 -> 0.9*w/w = 0.9
    assert_close(iri_entity([(0.9, 182.5)]), 0.9, "IRI_entity single contract")
    assert_raises(ValueError, iri_entity, [])


# ---- G32..G34 : value attribution (§1 decision #2) ---------------------------

@test
def G32_sole_winner_gets_full_value_share_one():
    rows = attribute_award_value(1_250_000.0, ["ACME ENGINEERING PVT LTD"])
    assert rows == [("ACME ENGINEERING PVT LTD", 1250000.0, "sole")], rows
    shares = attribution_shares(1_250_000.0, rows)
    assert_close(math.fsum(shares), 1.0, "sole attribution shares sum")


@test
def G33_multi_winner_is_unattributable_never_split():
    # §1 decision #2: value_attributed = NULL, attribution = 'unattributable'.
    # An equal split (625000 each) is explicitly BANNED ("No invented splits").
    rows = attribute_award_value(1_250_000.0, ["TARUN GHOSH", "ANANYA ENTERPRISE"])
    assert all(va is None for _v, va, _a in rows), rows
    assert all(a == "unattributable" for _v, _va, a in rows), rows
    assert attribution_shares(1_250_000.0, rows) == [], "no attributable shares"


@test
def G34_exclusion_share_is_reported():
    # market: 3 sole awards (100, 80, 60) + 1 two-winner award (120). total 360.
    #   dropped = 120 ; exclusion share = 120/360 = 0.3333333333333333
    awards = [(100.0, 1), (80.0, 1), (60.0, 1), (120.0, 2)]
    assert_close(exclusion_share(awards), 1.0 / 3.0, "exclusion share")


# =============================================================================
# SECTION 4 — PROPERTY TESTS
# =============================================================================

@test
def P01_award_delay_never_negative_by_gate():
    # charter §3.3 / §4: "Negative d is impossible by gate (quarantined upstream)."
    assert_raises(GateViolation, r_delay, -0.001, 100.0)
    assert_raises(GateViolation, r_delay, -1233.0, 100.0)
    ok, reason = gate_award_delay(-1233.0)
    assert not ok and reason == "DATE_NEGATIVE_DURATION", (ok, reason)
    # every admissible delay is >= 0 and scores >= 0
    for d in [0.0, 0.5, 1.0, 30.0, 100.0, 365.0, 1499.0, 1500.0]:
        ok, _ = gate_award_delay(d)
        assert ok, "delay %r should pass gate" % d
        assert r_delay(d, 100.0) >= 0.0


@test
def P02_all_component_scores_in_unit_interval():
    # §4: "All component scores in [0,1]."
    for cls in IRI_UNIVERSE_CLASSES:
        assert 0.0 <= r_single(cls) <= 1.0
    for w in [0.0, 0.25, 1.0, 3.0, 7.0, 13.5, 20.0, 20.9999, 21.0, 45.0, 730.0]:
        assert 0.0 <= r_window(w) <= 1.0, "r_window(%r) out of range" % w
    for median in [1.0, 7.0, 100.0, 365.0]:
        for d in [0.0, 1.0, 50.0, 100.0, 500.0, 1500.0]:
            assert 0.0 <= r_delay(d, median) <= 1.0, "r_delay(%r,%r) out of range" % (d, median)
    for h in [0.01, 1.0, 833.33, 1000.0, 2500.0, 4999.9, 5000.0, 7500.0, 10000.0]:
        assert 0.0 <= r_hhi(h) <= 1.0, "r_hhi(%r) out of range" % h


@test
def P03_component_monotonicity():
    # r_window strictly decreasing in w on [0, tau); r_delay non-decreasing in d;
    # r_hhi non-decreasing in HHI. Directionality is part of the claim each
    # indicator makes (charter §3.2/§3.3/§3.4).
    prev = None
    for w in [0.0, 1.0, 5.0, 10.0, 15.0, 20.0, 20.9]:
        cur = r_window(w)
        if prev is not None:
            assert cur < prev, "r_window not decreasing at w=%r" % w
        prev = cur
    prev = None
    for d in [0.0, 100.0, 200.0, 400.0, 800.0, 1500.0]:
        cur = r_delay(d, 100.0)
        if prev is not None:
            assert cur >= prev, "r_delay not non-decreasing at d=%r" % d
        prev = cur
    prev = None
    for h in [100.0, 1000.0, 2500.0, 5000.0, 10000.0]:
        cur = r_hhi(h)
        if prev is not None:
            assert cur >= prev, "r_hhi not non-decreasing at HHI=%r" % h
        prev = cur


@test
def P04_hhi_in_open_zero_to_10000():
    # charter §3 property: HHI in (0, 10000].
    markets = [
        [1.0], [1.0, 1.0], [999999.0, 1.0], [5.0] * 3, [5.0] * 25,
        [100.0, 80.0, 60.0, 40.0, 20.0], [1e9, 1.0, 1.0], [0.0, 7.0],
    ]
    for m in markets:
        h = hhi_from_values(m)
        assert 0.0 < h <= HHI_MAX_RAW + 1e-9, "HHI %r out of (0,10000] for %r" % (h, m)
    # n equal vendors => HHI = 10000/n exactly
    for n in [1, 2, 4, 5, 8, 10, 20, 100]:
        assert_close(hhi_from_values([3.0] * n), 10000.0 / n,
                     "HHI of %d equal vendors" % n, rel_tol=1e-9, abs_tol=1e-6)


@test
def P05_attribution_shares_sum_to_one_where_attributable():
    cases = [
        (100.0, ["A"]), (1.0, ["SOLO PVT LTD"]), (987654321.0, ["X"]),
    ]
    for value, winners in cases:
        rows = attribute_award_value(value, winners)
        shares = attribution_shares(value, rows)
        assert_close(math.fsum(shares), 1.0, "attributable shares sum for %r" % (winners,))
    for value, winners in [(100.0, ["A", "B"]), (100.0, ["A", "B", "C"])]:
        rows = attribute_award_value(value, winners)
        assert attribution_shares(value, rows) == [], \
            "unattributable award must contribute NO shares"
    assert_raises(ValueError, attribute_award_value, 100.0, [])


@test
def P06_iri_contract_in_unit_interval_before_display_scaling():
    # §4: display scale is 0-100, but the stored score is in [0,1].
    grid = [0.0, 0.25, 0.5, 0.75, 1.0]
    count = 0
    for a in grid:
        for b in grid:
            for c in grid:
                for d in grid:
                    iri, bm = iri_contract(rs=a, rw=b, rh=c, rd=d)
                    assert 0.0 <= iri <= 1.0, "IRI %r out of [0,1]" % iri
                    assert bm == COMP_ALL
                    count += 1
    assert count == 625, count
    # extremes are exact
    assert iri_contract(rs=0.0, rw=0.0, rh=0.0, rd=0.0)[0] == 0.0
    assert_close(iri_contract(rs=1.0, rw=1.0, rh=1.0, rd=1.0)[0], 1.0,
                 "all-max IRI must be 1.0", abs_tol=1e-15)
    # out-of-range component must be rejected, not clamped silently
    assert_raises(GateViolation, iri_contract, 1.5, 0.0, 0.0, 0.0)
    assert_raises(GateViolation, iri_contract, -0.1, 0.0, 0.0, 0.0)


@test
def P07_every_component_subset_renormalizes_to_weight_mass_one():
    # §4 re-normalization rule, exhaustively over all 15 non-empty subsets.
    for bitmap in range(1, 16):
        wts = renormalized_weights(bitmap)
        assert_close(math.fsum(wts.values()), 1.0,
                     "weight mass for bitmap %d (0b%s)" % (bitmap, format(bitmap, "04b")),
                     abs_tol=1e-15)
        assert len(wts) == bin(bitmap).count("1")
    assert_raises(ValueError, renormalized_weights, 0)


@test
def P08_renormalized_iri_equals_full_iri_when_missing_component_is_absent():
    # Structural property: dropping a component and re-normalizing is NOT the
    # same as scoring it 0 — it is the same as assuming it equals the weighted
    # mean of the present ones. Pin both directions so Phase 4 cannot conflate.
    present_only, bm = iri_contract(rs=1.0, rh=1.0, rd=1.0)      # window missing
    assert_close(present_only, 1.0, "renormalized all-max = 1.0", abs_tol=1e-15)
    zero_filled, _ = iri_contract(rs=1.0, rw=0.0, rh=1.0, rd=1.0)
    assert_close(zero_filled, 0.75, "zero-filled variant", abs_tol=1e-15)
    assert present_only != zero_filled, \
        "missing component must NOT be equivalent to a 0 score"
    assert bm == 13


@test
def P09_iri_entity_bounded_by_its_inputs():
    # A weighted mean can never leave the [min, max] envelope of its inputs.
    cases = [
        [(0.1, 0.0), (0.9, 365.0)],
        [(0.5, 10.0), (0.5, 2000.0)],
        [(0.0, 0.0), (1.0, 1.0), (0.3, 900.0)],
        [(0.82, 45.0)],
    ]
    for items in cases:
        val = iri_entity(items)
        lo = min(i for i, _a in items)
        hi = max(i for i, _a in items)
        assert lo - 1e-15 <= val <= hi + 1e-15, "IRI_entity %r outside [%r,%r]" % (val, lo, hi)
        assert 0.0 <= val <= 1.0


@test
def P10_decay_weight_halves_every_365_days():
    for k in range(0, 6):
        assert_close(decay_weight(365.0 * k), 0.5 ** k,
                     "decay weight at %d half-lives" % k)
    assert decay_weight(1.0) < decay_weight(0.0)
    assert_raises(GateViolation, decay_weight, -1.0)


@test
def P11_iri_universe_membership_is_binary_and_explicit():
    # No award_class may be silently coerced. Exactly two classes are scorable.
    scorable, excluded = [], []
    for cls in AWARD_CLASSES:
        try:
            r_single(cls)
            scorable.append(cls)
        except IRIUniverseExclusion:
            excluded.append(cls)
    assert scorable == list(IRI_UNIVERSE_CLASSES), scorable
    assert excluded == list(IRI_EXCLUDED_CLASSES), excluded


# =============================================================================
# SECTION 5 — REGRESSION TESTS for the charter §1 bugs of the old build
# =============================================================================

@test
def R01_award_publication_timestamp_is_not_a_notice_publish_date():
    # charter §1 row 1: aoc_clean had published_date == closing_date ==
    # 2026-01-20 18:55:00 -> bid_window_days = 0.0, because the ETL used the
    # AWARD-publication timestamp for both fields.
    pub = datetime(2026, 1, 20, 18, 55, 0)
    close_ = datetime(2026, 1, 20, 18, 55, 0)
    w = bid_window_days(pub, close_)
    assert w == 0.0, w
    # The formula would happily emit near-maximum rush risk from this garbage:
    #   r_window(0) = 1 - exp(-10.5) = 0.9999724635506503
    assert_close(r_window(w), 0.9999724635506503, "false max-risk from bug row")
    # ... so the GATE, not the formula, is what must stop it. §4: award-side
    # windows only via linkage with link_confidence >= 0.85.
    ok, reason = gate_bid_window(w, source="award_self")
    assert not ok and reason == "WINDOW_SOURCE_INVALID", (ok, reason)
    # even from a notice, a 0-day window is degenerate and must not publish
    ok2, reason2 = gate_bid_window(0.0, source="notice")
    assert not ok2 and reason2 == "WINDOW_DEGENERATE_ZERO", (ok2, reason2)
    # a linked award below the confidence floor is also refused
    ok3, reason3 = gate_bid_window(14.0, source="award_linked", link_confidence=0.84)
    assert not ok3 and reason3 == "WINDOW_LINK_CONFIDENCE_BELOW_0.85", (ok3, reason3)
    # and the legitimate paths pass
    assert gate_bid_window(14.0, source="notice") == (True, None)
    assert gate_bid_window(14.0, source="award_linked", link_confidence=0.85) == (True, None)


@test
def R02_negative_award_delay_must_quarantine_not_compute():
    # charter §1 row 2: publish 2018-03-22, closing 2018-04-16, contract
    # 2014-11-30 -> the old build reported award_delay_days = +59.4.
    # Truth: 2014-11-30 minus 2018-04-16 = -1233.0 days.
    closing = datetime(2018, 4, 16)
    contract = datetime(2014, 11, 30)
    d = award_delay_days(closing, contract)
    assert_close(d, -1233.0, "true delay of the charter §1 bug row", abs_tol=1e-9)
    assert d != 59.4, "the old build's value must never reproduce"
    ok, reason = gate_award_delay(d)
    assert not ok and reason == "DATE_NEGATIVE_DURATION", (ok, reason)
    assert_raises(GateViolation, r_delay, d, 100.0)


@test
def R03_no_constant_fractional_offset_in_delay():
    # charter §1 row 3: delays 51.2118055555..., 60.2118055555...,
    # 59.3993055555... shared an identical fractional tail = a constant
    # time-offset artifact baked into every value.
    pairs = [
        (datetime(2019, 1, 10), datetime(2019, 3, 1)),   # 50 days
        (datetime(2020, 2, 1), datetime(2020, 3, 1)),    # 29 days (leap year)
        (datetime(2021, 12, 15), datetime(2022, 1, 4)),  # 20 days
    ]
    deltas = [award_delay_days(a, b) for a, b in pairs]
    assert deltas == [50.0, 29.0, 20.0], deltas
    for d in deltas:
        assert float(d).is_integer(), "date-only inputs must give whole days, got %r" % d
    # a buggy implementation with a constant +0.2118055555 offset is detectable:
    buggy = [d + 0.2118055555 for d in deltas]
    tails = {round(b % 1.0, 9) for b in buggy}
    assert len(tails) == 1, "regression harness itself must reproduce the artifact"
    assert not any(float(b).is_integer() for b in buggy)


@test
def R04_fused_multi_winner_string_corrupts_HHI():
    # charter §1 row 5: 'TARUN GHOSH,ANANYA ENTERPRISE' stored as ONE vendor.
    # org market, 12m value: A=100, B=80, C=60, D=40, and one 2-winner award=120.
    # (a) BUG — fused pair counted as a single vendor (total 400):
    #     shares 25/20/15/10/30 -> 625+400+225+100+900 = 2250 -> r_hhi = 0.45
    # (b) BANNED — invented equal split 60/60 (total 400):
    #     625+400+225+100+225+225 = 1800 -> r_hhi = 0.36
    # (c) SPEC-CORRECT (§1 decision #2) — unattributable row EXCLUDED (total 280):
    #     shares 35.714285.../28.571428.../21.428571.../14.285714...
    #     = 1275.510204 + 816.326530 + 459.183673 + 204.081632 = 2755.1020408163263
    #     r_hhi = 2755.1020408163263/5000 = 0.5510204081632653
    #     exclusion share 120/400 = 0.3 must be disclosed alongside.
    fused = hhi_from_values([100.0, 80.0, 60.0, 40.0, 120.0])
    invented_split = hhi_from_values([100.0, 80.0, 60.0, 40.0, 60.0, 60.0])
    spec_correct = hhi_from_values([100.0, 80.0, 60.0, 40.0])
    assert_close(fused, 2250.0, "HHI with fused vendor string")
    assert_close(invented_split, 1800.0, "HHI with banned equal split")
    assert_close(spec_correct, 2755.1020408163263, "HHI with unattributable excluded")
    assert_close(r_hhi(fused), 0.45, "r_hhi fused")
    assert_close(r_hhi(invented_split), 0.36, "r_hhi invented split")
    assert_close(r_hhi(spec_correct), 0.5510204081632653, "r_hhi spec-correct")
    # all three differ materially — entity resolution is not cosmetic
    assert r_hhi(spec_correct) > r_hhi(fused) > r_hhi(invented_split)
    assert_close(exclusion_share([(100.0, 1), (80.0, 1), (60.0, 1), (40.0, 1), (120.0, 2)]),
                 0.3, "disclosed exclusion share")


@test
def R05_zero_bid_award_is_its_own_metric_not_an_iri_row():
    # charter §3.1 + §3 parsing constant: bids_received = 0 -> award_class
    # 'zero_bid' (direct/nomination pattern). The old build's failure mode was
    # treating such rows as ordinary awards. They must not enter IRI at all.
    universe = []
    excluded = []
    corpus = [("a1", "single_bid"), ("a2", "competitive"), ("a3", "zero_bid"),
              ("a4", "unknown"), ("a5", "single_bid")]
    for award_id, cls in corpus:
        try:
            universe.append((award_id, r_single(cls)))
        except IRIUniverseExclusion:
            excluded.append((award_id, cls))
    assert [a for a, _ in universe] == ["a1", "a2", "a5"], universe
    assert excluded == [("a3", "zero_bid"), ("a4", "unknown")], excluded
    # denominator honesty: 3 of 5 rows are scorable, 2 reported separately
    assert_close(len(universe) / len(corpus), 0.6, "IRI universe coverage")


# =============================================================================
# SECTION 6 — RUNNER
# =============================================================================

def main():
    golden = [t for t in _TESTS if t.__name__.startswith("G")]
    props = [t for t in _TESTS if t.__name__.startswith("P")]
    regs = [t for t in _TESTS if t.__name__.startswith("R")]

    print("=" * 78)
    print("  T4.2 GOLDEN TESTS — TenderTrace indicator layer")
    print("  spec: %s | pipeline_version: %s" % (SPEC_VERSION, PIPELINE_VERSION))
    print("  constants: c1=%s tau=%s c2=%s hhi_div=%s weights=%s/%s/%s/%s half_life=%s"
          % (C1_WINDOW, TAU_WINDOW_DAYS, C2_DELAY, HHI_DIVISOR,
             W_SINGLE, W_WINDOW, W_HHI, W_DELAY, HALF_LIFE_DAYS))
    print("  %d golden cases | %d property tests | %d regression tests"
          % (len(golden), len(props), len(regs)))
    print("=" * 78)

    failures = []
    for group_name, group in (("GOLDEN CASES", golden),
                              ("PROPERTY TESTS", props),
                              ("REGRESSION TESTS (charter §1 bugs)", regs)):
        print("\n-- %s " % group_name + "-" * max(0, 74 - len(group_name)))
        for fn in group:
            name = fn.__name__
            try:
                fn()
            except AssertionError as e:
                failures.append((name, str(e)))
                print("  FAIL  %-58s %s" % (name, e))
            except Exception as e:      # noqa: BLE001 - any error is a failure
                failures.append((name, "%s: %s" % (type(e).__name__, e)))
                print("  ERROR %-58s %s: %s" % (name, type(e).__name__, e))
            else:
                print("  PASS  %s" % name)

    total = len(_TESTS)
    print("\n" + "=" * 78)
    print("  RESULT: %d passed, %d failed, %d total" % (total - len(failures), len(failures), total))
    if failures:
        print("  FAILED:")
        for name, msg in failures:
            print("    - %s :: %s" % (name, msg))
    print("=" * 78)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
