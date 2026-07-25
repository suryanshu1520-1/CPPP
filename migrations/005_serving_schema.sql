-- ============================================================================
-- MIGRATION 005: Serving Schema (T4.1)
-- Project Tender / TenderTrace — Canonical Serving Layer
-- Target: PostgreSQL 15+ with TimescaleDB 2.x
--
-- AUTHORITY: CANONICAL_SPEC.md v1.0 (2026-07-16).
--   §2  architecture rulings   §3 serving schema (binding table definitions)
--   §4  indicator formulas + publication gates
--   §5  out-of-scope (95%-rule GMM, co-BIDDING networks, reservation prices,
--       bids_fact) — deliberately absent from this migration, no stubs.
--
-- CORE INVARIANT (spec §2.6 / charter §T4.1):
--   "Metrics live in materialized views with gates as WHERE clauses. An
--    ungated number must be unrepresentable, not merely discouraged."
--   Every published metric below is a materialized view whose WHERE clause
--   carries its §4 publication gate. There is no ungated publication path.
--
-- TIMESTAMPS (spec §2.5): all instants are TIMESTAMPTZ = ISO-8601 UTC.
--   Portal-displayed dates parse as Asia/Kolkata upstream; scraper stamps
--   carry +02 and convert. Display layer re-renders IST. Storage is UTC.
--
-- VERSIONING (spec §2.4): every derived table carries pipeline_version.
--   NOTE: §3's column lists omit pipeline_version on award_winners,
--   vendor_dim, vendor_alias, org_dim and coverage. §2.4 mandates it on
--   "every derived table". Reconciled in favour of §2.4 — see JUDGMENT #3.
--
-- RELATION TO MIGRATIONS 001-004:
--   001's aoc_clean / org_summary / vendor_summary are the LEGACY layer.
--   This migration does not touch, read, or FK to them. org_type_enum is
--   reused from 001 verbatim, per spec §3 ("org_type ENUM per migration 001").
-- ============================================================================


-- ============================================================================
-- SECTION 1 — ENUM TYPES
-- Value sets reproduced byte-for-byte from spec §3.
-- ============================================================================

-- awards_fact.value_status — spec §3
CREATE TYPE value_status_enum AS ENUM (
    'clean',        -- parsed, in-range, no adjustment
    'corrected',    -- adjusted under the >Rs 1,000cr review (decision #3, T1.2)
    'excluded',     -- review verdict 'excluded'; quarantined VALUE_EXCLUDED_REVIEW
    'missing'       -- no value on record; contract_value IS NULL
);

-- awards_fact.award_class — spec §3
-- 'zero_bid' is set when bids_received = 0 (spec §3 parsing constants:
-- direct/nomination pattern). Excluded from the IRI universe per §4, and
-- reported as its own metric with exclusion share disclosed.
CREATE TYPE award_class_enum AS ENUM (
    'competitive',
    'single_bid',
    'zero_bid',
    'unknown'
);

-- award_winners.attribution — spec §3 + locked decision #2 (unsplittable flag)
CREATE TYPE attribution_enum AS ENUM (
    'sole',            -- exactly one winner; value_attributed = award value
    'unattributable'   -- >1 winner; value_attributed MUST be NULL. No invented splits.
);

-- quarantine.reason_code — spec §3 closed set ("extend by spec amendment").
-- Enumerated (not CHECK) so that an unlisted code is a type error at write time.
CREATE TYPE quarantine_reason_enum AS ENUM (
    'DATE_UNPARSEABLE',
    'DATE_IMPOSSIBLE_YEAR',      -- outside 2005-01-01 .. 2027-12-31 (spec §3)
    'DATE_NEGATIVE_DURATION',
    'VALUE_UNPARSEABLE',
    'VALUE_EXCLUDED_REVIEW',
    'ID_GARBAGE',                -- tender_id in {'1','2000','NULL',''} etc.
    'ORG_PLACEHOLDER',           -- 'zz'
    'WINNER_UNPARSEABLE',
    'JSON_KEY_MISSING',
    'DUPLICATE_CONTENT',
    -- ---------------------------------------------------------------------
    -- PENDING SPEC AMENDMENT: 'VENDOR_UNRESOLVABLE' is NOT in the §3 closed
    -- set as published in CANONICAL_SPEC.md v1.0. It is added here because
    -- award_winners.vendor_id is nullable (a raw winner string that entity
    -- resolution cannot map must still be recorded and reason-coded rather
    -- than silently dropped — spec §2.4 "quarantine, never silently drop").
    -- Requires: evidence + version bump + changelog entry before it is
    -- treated as canonical. Do not emit this code until the amendment lands.
    -- ---------------------------------------------------------------------
    'VENDOR_UNRESOLVABLE'
);

COMMENT ON TYPE quarantine_reason_enum IS
    'Closed set per CANONICAL_SPEC.md §3. VENDOR_UNRESOLVABLE is a pending spec amendment, not yet canonical.';


-- ============================================================================
-- SECTION 2 — DIMENSIONS
-- ============================================================================

-- ----------------------------------------------------------------------------
-- TABLE: org_dim  (spec §3)
-- org_dim(org_id PK, canonical_name, org_type ENUM per migration 001, region,
--         parent_org_id NULL, pio_id NULL)
-- Built by T2.1 org master. 'zz' and state-name placeholders never land here —
-- they are quarantined ORG_PLACEHOLDER upstream (spec §3, charter §3.4).
-- ----------------------------------------------------------------------------
CREATE TABLE org_dim (
    org_id           UUID PRIMARY KEY,
    canonical_name   TEXT NOT NULL,
    org_type         org_type_enum NOT NULL,      -- reused from migration 001
    region           TEXT,
    parent_org_id    UUID REFERENCES org_dim(org_id) ON DELETE SET NULL,
    pio_id           UUID,                        -- T2.4; no PIO table exists yet (JUDGMENT #7)
    pipeline_version TEXT NOT NULL,               -- spec §2.4

    CONSTRAINT org_dim_canonical_name_not_empty CHECK (canonical_name <> ''),
    CONSTRAINT org_dim_not_own_parent CHECK (parent_org_id IS DISTINCT FROM org_id)
);

CREATE INDEX idx_org_dim_parent ON org_dim (parent_org_id) WHERE parent_org_id IS NOT NULL;
CREATE INDEX idx_org_dim_type_region ON org_dim (org_type, region);
CREATE INDEX idx_org_dim_name_trgm ON org_dim USING gin (canonical_name gin_trgm_ops);  -- spec §2.2

COMMENT ON TABLE org_dim IS 'Serving-layer org master (T2.1). Spec §3. Distinct from legacy org_summary (migration 001).';
COMMENT ON COLUMN org_dim.pio_id IS 'T2.4 PIO record reference. No FK: the PIO table does not exist yet (spec §8).';

-- ----------------------------------------------------------------------------
-- TABLE: vendor_dim  (spec §3)
-- vendor_dim(vendor_id PK, canonical_name, resolution_method, confidence,
--            manually_verified BOOL)
-- ----------------------------------------------------------------------------
CREATE TABLE vendor_dim (
    vendor_id          UUID PRIMARY KEY,
    canonical_name     TEXT NOT NULL,
    resolution_method  TEXT,
    confidence         NUMERIC,
    manually_verified  BOOLEAN NOT NULL DEFAULT FALSE,
    pipeline_version   TEXT NOT NULL,             -- spec §2.4

    CONSTRAINT vendor_dim_canonical_name_not_empty CHECK (canonical_name <> ''),
    CONSTRAINT vendor_dim_confidence_range CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1))
);

CREATE INDEX idx_vendor_dim_name_trgm ON vendor_dim USING gin (canonical_name gin_trgm_ops);  -- spec §2.2
CREATE INDEX idx_vendor_dim_verified ON vendor_dim (vendor_id) WHERE manually_verified;

COMMENT ON TABLE vendor_dim IS 'Resolved vendor master (T2.2). Spec §3.';
COMMENT ON COLUMN vendor_dim.manually_verified IS 'Charter §3.4 gate (ii): top-10 vendors of an HHI slice must be manually verified.';

-- ----------------------------------------------------------------------------
-- TABLE: vendor_alias  (spec §3)
-- vendor_alias(vendor_raw, vendor_id, method, confidence)
-- ----------------------------------------------------------------------------
CREATE TABLE vendor_alias (
    vendor_raw        TEXT NOT NULL,
    vendor_id         UUID NOT NULL REFERENCES vendor_dim(vendor_id) ON DELETE RESTRICT,
    method            TEXT,
    confidence        NUMERIC,
    pipeline_version  TEXT NOT NULL,              -- spec §2.4

    CONSTRAINT vendor_alias_pk PRIMARY KEY (vendor_raw, vendor_id),
    CONSTRAINT vendor_alias_raw_not_empty CHECK (vendor_raw <> ''),
    CONSTRAINT vendor_alias_confidence_range CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1))
);

CREATE INDEX idx_vendor_alias_vendor ON vendor_alias (vendor_id);
CREATE INDEX idx_vendor_alias_raw_trgm ON vendor_alias USING gin (vendor_raw gin_trgm_ops);

COMMENT ON TABLE vendor_alias IS
    'Raw winner string -> resolved vendor. PK is composite (JUDGMENT #6). Spec gives no merge-policy column, which blocks the §4 HHI sensitivity band (JUDGMENT #1).';


-- ============================================================================
-- SECTION 3 — FACTS
-- ============================================================================

-- ----------------------------------------------------------------------------
-- TABLE: notices_fact  (spec §3)
-- notices_fact(notice_id PK, internal_id_raw, tender_ref_canonical, org_id FK,
--   portal_type, status, e_published_ts, submission_start_ts, submission_end_ts,
--   opening_ts, bid_window_days NUMERIC NULL, has_corrigendum BOOL, emd NUMERIC
--   NULL, category, location, pipeline_version)
-- Created before awards_fact because awards_fact.notice_id FKs to it.
-- ----------------------------------------------------------------------------
CREATE TABLE notices_fact (
    notice_id             UUID PRIMARY KEY,
    internal_id_raw       TEXT,
    tender_ref_canonical  TEXT,
    org_id                UUID REFERENCES org_dim(org_id) ON DELETE RESTRICT,
    portal_type           TEXT,                   -- free text (JUDGMENT #5)
    status                TEXT,                   -- free text (JUDGMENT #5)

    e_published_ts        TIMESTAMPTZ,
    submission_start_ts   TIMESTAMPTZ,
    submission_end_ts     TIMESTAMPTZ,
    opening_ts            TIMESTAMPTZ,

    bid_window_days       NUMERIC,
    has_corrigendum       BOOLEAN NOT NULL DEFAULT FALSE,
    emd                   NUMERIC,
    category              TEXT,
    location              TEXT,
    pipeline_version      TEXT NOT NULL,          -- spec §2.4

    -- Negative durations are corruption, quarantined DATE_NEGATIVE_DURATION
    -- upstream (spec §3 reason codes). They must not reach serving.
    CONSTRAINT notices_fact_bid_window_non_negative
        CHECK (bid_window_days IS NULL OR bid_window_days >= 0)
    -- Charter §3.2 also gates window <= 730 days at parse time. Not enforced
    -- here: spec §4 does not restate it as a serving constraint (JUDGMENT #8).
);

CREATE INDEX idx_notices_fact_org ON notices_fact (org_id);
CREATE INDEX idx_notices_fact_tender_ref ON notices_fact (tender_ref_canonical)
    WHERE tender_ref_canonical IS NOT NULL;
CREATE INDEX idx_notices_fact_epublished ON notices_fact (e_published_ts DESC);
CREATE INDEX idx_notices_fact_org_epublished ON notices_fact (org_id, e_published_ts DESC);
CREATE INDEX idx_notices_fact_category ON notices_fact (category) WHERE category IS NOT NULL;

COMMENT ON TABLE notices_fact IS 'Tender notice fact (VPS-side). Spec §3.';
COMMENT ON COLUMN notices_fact.has_corrigendum IS
    'Charter §3.2: corrigendum-flagged notices mark the window as possibly understated/overstated. Disclosure obligation, not an exclusion.';

-- ----------------------------------------------------------------------------
-- TABLE: awards_fact  (spec §3)
-- awards_fact(award_id PK, internal_id_raw, tender_ref_canonical, org_id FK,
--   portal_type, title, contract_value NUMERIC, value_status ENUM, bids_received
--   INT NULL, award_class ENUM, published_ts, closing_ts, contract_ts,
--   award_delay_days NUMERIC NULL, notice_id FK NULL, link_confidence NUMERIC
--   NULL, dedup_group_id, pipeline_version)
-- ----------------------------------------------------------------------------
CREATE TABLE awards_fact (
    award_id              UUID PRIMARY KEY,       -- no default: ETL supplies a
                                                  -- deterministic id (spec §2.4
                                                  -- reproducibility) — JUDGMENT #4
    internal_id_raw       TEXT,
    tender_ref_canonical  TEXT,                   -- repaired at T1.5
    org_id                UUID REFERENCES org_dim(org_id) ON DELETE RESTRICT,
    portal_type           TEXT,                   -- free text (JUDGMENT #5)
    title                 TEXT,

    contract_value        NUMERIC,                -- NULL iff value_status = 'missing'
    value_status          value_status_enum NOT NULL,

    bids_received         INTEGER,
    award_class           award_class_enum NOT NULL,

    published_ts          TIMESTAMPTZ,
    closing_ts            TIMESTAMPTZ,
    contract_ts           TIMESTAMPTZ,
    award_delay_days      NUMERIC,

    notice_id             UUID REFERENCES notices_fact(notice_id) ON DELETE SET NULL,
    link_confidence       NUMERIC,
    dedup_group_id        UUID,                   -- DUPLICATE_CONTENT clustering
    pipeline_version      TEXT NOT NULL,          -- spec §2.4

    CONSTRAINT awards_fact_bids_non_negative
        CHECK (bids_received IS NULL OR bids_received >= 0),

    -- Spec §4: "Negative d is impossible by gate (quarantined upstream)."
    CONSTRAINT awards_fact_delay_non_negative
        CHECK (award_delay_days IS NULL OR award_delay_days >= 0),

    -- Spec §3 parsing constants: bids_received = 0 -> award_class = 'zero_bid'.
    -- Encoded as the one-directional implication the spec actually states.
    CONSTRAINT awards_fact_zero_bid_class
        CHECK (bids_received IS DISTINCT FROM 0 OR award_class = 'zero_bid'),

    -- link_confidence is compared against 0.85 in §4; a probability scale is
    -- implied. Range enforced, threshold is not (that lives in the views).
    CONSTRAINT awards_fact_link_confidence_range
        CHECK (link_confidence IS NULL OR (link_confidence >= 0 AND link_confidence <= 1)),

    -- A link_confidence without a link is meaningless.
    CONSTRAINT awards_fact_link_confidence_needs_notice
        CHECK (link_confidence IS NULL OR notice_id IS NOT NULL)
);

-- Serving-query indexes (org_id, vendor_id via award_winners, tender_ref_canonical, published_ts)
CREATE INDEX idx_awards_fact_org ON awards_fact (org_id);
CREATE INDEX idx_awards_fact_org_published ON awards_fact (org_id, published_ts DESC);
CREATE INDEX idx_awards_fact_tender_ref ON awards_fact (tender_ref_canonical)
    WHERE tender_ref_canonical IS NOT NULL;
CREATE INDEX idx_awards_fact_published ON awards_fact (published_ts DESC);
CREATE INDEX idx_awards_fact_contract_ts ON awards_fact (contract_ts DESC);
CREATE INDEX idx_awards_fact_notice ON awards_fact (notice_id) WHERE notice_id IS NOT NULL;
CREATE INDEX idx_awards_fact_dedup_group ON awards_fact (dedup_group_id) WHERE dedup_group_id IS NOT NULL;
CREATE INDEX idx_awards_fact_class ON awards_fact (award_class);
-- IRI universe scan: competitive + single_bid only (spec §4)
CREATE INDEX idx_awards_fact_iri_universe ON awards_fact (org_id, published_ts DESC)
    WHERE award_class IN ('competitive', 'single_bid');
-- Value-bearing rows only (value metrics exclude 'excluded'/'missing')
CREATE INDEX idx_awards_fact_value_usable ON awards_fact (org_id, contract_value DESC)
    WHERE value_status IN ('clean', 'corrected');
CREATE INDEX idx_awards_fact_pipeline_version ON awards_fact (pipeline_version);

COMMENT ON TABLE awards_fact IS 'Award-of-contract fact. Spec §3. Full contract value lives here only (decision #2).';
COMMENT ON COLUMN awards_fact.link_confidence IS
    'Notice<->award linkage confidence. Spec §4: award-side r_window requires link_confidence >= 0.85.';
COMMENT ON COLUMN awards_fact.award_class IS
    'zero_bid = bids_received 0 (direct/nomination). Excluded from IRI universe per §4; exclusion share always disclosed.';

-- ----------------------------------------------------------------------------
-- TABLE: award_winners  (spec §3 + locked decision #2)
-- award_winners(award_id FK, vendor_id FK, vendor_raw TEXT, winner_ordinal,
--               value_attributed NUMERIC NULL, attribution ENUM(sole,unattributable))
-- ----------------------------------------------------------------------------
CREATE TABLE award_winners (
    award_id          UUID NOT NULL REFERENCES awards_fact(award_id) ON DELETE CASCADE,
    vendor_id         UUID REFERENCES vendor_dim(vendor_id) ON DELETE RESTRICT,  -- NULL = unresolved
    vendor_raw        TEXT NOT NULL,
    winner_ordinal    INTEGER NOT NULL,
    value_attributed  NUMERIC,
    attribution       attribution_enum NOT NULL,
    pipeline_version  TEXT NOT NULL,              -- spec §2.4

    CONSTRAINT award_winners_pk PRIMARY KEY (award_id, winner_ordinal),   -- JUDGMENT #6
    CONSTRAINT award_winners_ordinal_positive CHECK (winner_ordinal >= 1),
    CONSTRAINT award_winners_raw_not_empty CHECK (vendor_raw <> ''),

    -- Locked decision #2 (unsplittable flag): >1 winner => value_attributed
    -- NULL AND attribution 'unattributable'. No invented splits, ever.
    CONSTRAINT award_winners_unattributable_has_no_value
        CHECK (attribution <> 'unattributable' OR value_attributed IS NULL),
    CONSTRAINT award_winners_value_non_negative
        CHECK (value_attributed IS NULL OR value_attributed >= 0)
);

CREATE INDEX idx_award_winners_vendor ON award_winners (vendor_id) WHERE vendor_id IS NOT NULL;
CREATE INDEX idx_award_winners_award ON award_winners (award_id);
CREATE INDEX idx_award_winners_attribution ON award_winners (attribution);
CREATE INDEX idx_award_winners_vendor_raw_trgm ON award_winners USING gin (vendor_raw gin_trgm_ops);

COMMENT ON TABLE award_winners IS
    'Award -> winner bridge. Decision #2: multi-winner rows are unattributable, value_attributed NULL. Vendor-level value metrics exclude them and report the exclusion share.';
COMMENT ON COLUMN award_winners.vendor_id IS
    'NULL when entity resolution fails. Such rows are reason-coded VENDOR_UNRESOLVABLE in quarantine — pending spec amendment (see quarantine_reason_enum).';


-- ============================================================================
-- SECTION 4 — COVERAGE & QUARANTINE
-- ============================================================================

-- ----------------------------------------------------------------------------
-- TABLE: coverage  (spec §3)
-- coverage(org_id, year, listings_n, details_n, coverage_pct, value_coverage_pct)
-- This is the gate table. Every published metric joins it and requires
-- coverage_pct >= 90 (spec §4).
-- ----------------------------------------------------------------------------
CREATE TABLE coverage (
    org_id              UUID NOT NULL REFERENCES org_dim(org_id) ON DELETE CASCADE,
    year                INTEGER NOT NULL,
    listings_n          BIGINT NOT NULL,
    details_n           BIGINT NOT NULL,
    coverage_pct        NUMERIC NOT NULL,      -- details_n / listings_n * 100
    value_coverage_pct  NUMERIC,               -- share of listings with a usable value
    pipeline_version    TEXT NOT NULL,         -- spec §2.4

    CONSTRAINT coverage_pk PRIMARY KEY (org_id, year),   -- JUDGMENT #9
    CONSTRAINT coverage_year_plausible CHECK (year BETWEEN 2005 AND 2027),  -- spec §3 date range
    CONSTRAINT coverage_counts_non_negative CHECK (listings_n >= 0 AND details_n >= 0),
    CONSTRAINT coverage_pct_range CHECK (coverage_pct >= 0 AND coverage_pct <= 100),
    CONSTRAINT coverage_value_pct_range
        CHECK (value_coverage_pct IS NULL OR (value_coverage_pct >= 0 AND value_coverage_pct <= 100))
);

CREATE INDEX idx_coverage_year ON coverage (year);
-- Partial index over publishable slices only — every gated view hits this.
CREATE INDEX idx_coverage_publishable ON coverage (org_id, year) WHERE coverage_pct >= 90;

COMMENT ON TABLE coverage IS 'org x year detail-coverage. Spec §3 / §4 gate: a slice publishes only at coverage_pct >= 90.';

-- ----------------------------------------------------------------------------
-- TABLE: quarantine  (spec §3)
-- quarantine(source_db, source_table, source_pk, field, raw_value, reason_code,
--            pipeline_version, quarantined_at)
-- Spec §2.4: "Quarantine, never silently drop or coerce."
-- ----------------------------------------------------------------------------
CREATE TABLE quarantine (
    quarantine_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- JUDGMENT #10
    source_db         TEXT NOT NULL,        -- e.g. 'aoc_tenders.db', 'tenders_vps.db'
    source_table      TEXT NOT NULL,
    source_pk         TEXT NOT NULL,
    field             TEXT,
    raw_value         TEXT,                 -- verbatim, never coerced
    reason_code       quarantine_reason_enum NOT NULL,
    pipeline_version  TEXT NOT NULL,        -- spec §2.4
    quarantined_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT quarantine_source_db_not_empty CHECK (source_db <> ''),
    CONSTRAINT quarantine_source_table_not_empty CHECK (source_table <> ''),
    CONSTRAINT quarantine_source_pk_not_empty CHECK (source_pk <> '')
);

CREATE INDEX idx_quarantine_reason ON quarantine (reason_code, quarantined_at DESC);
CREATE INDEX idx_quarantine_source ON quarantine (source_db, source_table, source_pk);
CREATE INDEX idx_quarantine_pipeline_version ON quarantine (pipeline_version, reason_code);
CREATE INDEX idx_quarantine_at_brin ON quarantine USING brin (quarantined_at) WITH (pages_per_range = 32);

COMMENT ON TABLE quarantine IS
    'Reason-coded rejects. Phase exit gate (charter §5): >=99% parsed-or-quarantined per field, zero silent coercion.';
COMMENT ON COLUMN quarantine.raw_value IS 'Verbatim source text. Never normalised — this row is the evidence.';


-- ============================================================================
-- SECTION 5 — INDICATOR FUNCTIONS (spec §4)
--
-- Constants below are taken verbatim from CANONICAL_SPEC.md §4 and are marked
-- PROVISIONAL where the spec marks them provisional pending T4.4 calibration.
-- All component scores are in [0,1]; display scale is 0-100 (UI concern).
--
-- Honesty clause (spec §7.5): until T4.4 executes, every IRI surface must
-- carry "weights: documented convention (v1.0), calibration pending."
-- ============================================================================

-- r_single (spec §4): 1 if award_class = 'single_bid' else 0.
-- zero_bid / unknown are NOT scored here — they are excluded from the IRI
-- universe by the gated views, so this function never sees them.
CREATE OR REPLACE FUNCTION iri_r_single(p_award_class award_class_enum)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN p_award_class = 'single_bid'  THEN 1::NUMERIC
        WHEN p_award_class = 'competitive' THEN 0::NUMERIC
        ELSE NULL   -- zero_bid / unknown: outside the IRI universe (spec §4)
    END;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_r_single IS 'Spec §4 r_single. NULL for zero_bid/unknown = outside IRI universe.';

-- r_window (spec §4): exp(-c1*(w - tau)) if w < tau else 0.
--   c1  = 0.5  PROVISIONAL (spec §4, pending T4.4)
--   tau = 21 days PROVISIONAL (spec §4; replaced at T4.4 by per-category
--         empirical 10th percentile, floor 3, cap 21 — spec §7.3)
--
-- SPEC DEFECT (flagged, not silently repaired) — see JUDGMENT #2:
--   The literal formula exceeds 1 for every w < tau (at w=0, tau=21 it yields
--   exp(10.5) ~= 36315), contradicting §4's own binding opening sentence
--   "All component scores in [0,1]". LEAST(..., 1.0) is applied to satisfy the
--   [0,1] invariant, mirroring the min(...,1.0) cap the spec itself uses for
--   r_hhi. Also note the discontinuity at w = tau: the limit from below is 1,
--   the stated value at w = tau is 0. Both need adjudication before T4.4.
CREATE OR REPLACE FUNCTION iri_r_window(
    p_window_days NUMERIC,
    p_tau         NUMERIC DEFAULT 21      -- spec §4 provisional
)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN p_window_days IS NULL OR p_tau IS NULL THEN NULL
        WHEN p_window_days < p_tau
            THEN LEAST(EXP(-0.5 * (p_window_days - p_tau)), 1.0)   -- c1 = 0.5
        ELSE 0::NUMERIC
    END;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_r_window IS
    'Spec §4 r_window. c1=0.5, tau=21d, both PROVISIONAL pending T4.4. Capped at 1.0 to honour the §4 [0,1] invariant — see migration comment (spec defect).';

-- r_delay (spec §4): tanh(c2 * max((d - median_d)/median_d, 0))
--   c2 = 0.1905 PROVISIONAL — fraud-doc constant "adopted as convention, not
--   'optimal', pending T4.4" (spec §4, verbatim).
--   median_d = median award_delay_days over the org's org_type peer group.
CREATE OR REPLACE FUNCTION iri_r_delay(
    p_delay_days        NUMERIC,
    p_median_delay_days NUMERIC
)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN p_delay_days IS NULL OR p_median_delay_days IS NULL OR p_median_delay_days <= 0
            THEN NULL
        ELSE TANH(
                (0.1905 * GREATEST((p_delay_days - p_median_delay_days) / p_median_delay_days, 0))
                ::DOUBLE PRECISION
             )::NUMERIC
    END;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_r_delay IS 'Spec §4 r_delay. c2=0.1905 PROVISIONAL (convention, not fitted). Peer group = org_type median.';

-- r_hhi (spec §4): min(HHI_12m / 5000, 1.0). 2500 (US-DOJ "highly
-- concentrated") maps to 0.5 — that is the spec's stated calibration anchor.
CREATE OR REPLACE FUNCTION iri_r_hhi(p_hhi_12m NUMERIC)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN p_hhi_12m IS NULL THEN NULL
        ELSE LEAST(p_hhi_12m / 5000.0, 1.0)
    END;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_r_hhi IS 'Spec §4 r_hhi = min(HHI_12m/5000, 1.0). HHI 2500 -> 0.5.';

-- components_present bitmap (spec §4: "with components_present bitmap stored").
-- Bit order is NOT specified by the spec — see JUDGMENT #11.
--   bit 0 (1) = r_single, bit 1 (2) = r_window, bit 2 (4) = r_hhi, bit 3 (8) = r_delay
-- Order follows the weight expression in §4: 0.40 / 0.25 / 0.20 / 0.15.
CREATE OR REPLACE FUNCTION iri_components_present(
    p_r_single NUMERIC, p_r_window NUMERIC, p_r_hhi NUMERIC, p_r_delay NUMERIC
)
RETURNS SMALLINT AS $$
    SELECT (
          (CASE WHEN p_r_single IS NULL THEN 0 ELSE 1 END)
        | (CASE WHEN p_r_window IS NULL THEN 0 ELSE 2 END)
        | (CASE WHEN p_r_hhi    IS NULL THEN 0 ELSE 4 END)
        | (CASE WHEN p_r_delay  IS NULL THEN 0 ELSE 8 END)
    )::SMALLINT;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_components_present IS
    'Spec §4 components_present bitmap. 1=r_single 2=r_window 4=r_hhi 8=r_delay. Bit order is a local convention (spec silent). UI MUST disclose missing components.';

-- IRI_contract (spec §4):
--   0.40*r_single + 0.25*r_window + 0.20*r_hhi + 0.15*r_delay
-- The 4-vector fraud-doc weighting is adopted; the older three-vector
-- 0.4/0.4/0.2 variant is VOID (spec §4, explicit).
-- Missing components: weights re-normalized over the components present.
CREATE OR REPLACE FUNCTION iri_contract(
    p_r_single NUMERIC, p_r_window NUMERIC, p_r_hhi NUMERIC, p_r_delay NUMERIC
)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN w.weight_total = 0 THEN NULL     -- no components -> no number
        ELSE ROUND(w.weighted_sum / w.weight_total, 6)
    END
    FROM (
        SELECT
              COALESCE(0.40 * p_r_single, 0)
            + COALESCE(0.25 * p_r_window, 0)
            + COALESCE(0.20 * p_r_hhi,    0)
            + COALESCE(0.15 * p_r_delay,  0)              AS weighted_sum,
              (CASE WHEN p_r_single IS NULL THEN 0 ELSE 0.40 END)
            + (CASE WHEN p_r_window IS NULL THEN 0 ELSE 0.25 END)
            + (CASE WHEN p_r_hhi    IS NULL THEN 0 ELSE 0.20 END)
            + (CASE WHEN p_r_delay  IS NULL THEN 0 ELSE 0.15 END) AS weight_total
    ) w;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_contract IS
    'Spec §4 IRI_contract, weights 0.40/0.25/0.20/0.15 re-normalized over present components. Weights are documented convention v1.0; T4.4 calibration pending.';

-- IRI_entity time-decay weight (spec §4): exponential decay, half-life 365 days.
CREATE OR REPLACE FUNCTION iri_decay_weight(
    p_age_days       NUMERIC,
    p_half_life_days NUMERIC DEFAULT 365    -- spec §4
)
RETURNS NUMERIC AS $$
    SELECT CASE
        WHEN p_age_days IS NULL OR p_half_life_days IS NULL OR p_half_life_days <= 0 THEN NULL
        ELSE POWER(0.5::NUMERIC, GREATEST(p_age_days, 0) / p_half_life_days)
    END;
$$ LANGUAGE sql IMMUTABLE;

COMMENT ON FUNCTION iri_decay_weight IS 'Spec §4 IRI_entity decay. Half-life 365 days.';


-- ============================================================================
-- SECTION 6 — GATED UNIVERSE
--
-- Everything published downstream is built on this view and nothing else.
-- The coverage >= 90% gate (spec §4) is applied ONCE, here, so that no metric
-- view can accidentally bypass it.
-- ============================================================================

-- Slice year: the spec does not say which timestamp defines an award's
-- coverage year. published_ts is preferred; AOC-side awards frequently lack it
-- (charter §3.2), so contract_ts is the fallback. Awards with neither cannot
-- be joined to coverage and are therefore NOT publishable — see JUDGMENT #12.
CREATE OR REPLACE VIEW v_awards_universe_gated AS
SELECT
    a.award_id,
    a.org_id,
    EXTRACT(YEAR FROM COALESCE(a.published_ts, a.contract_ts))::INT AS slice_year,
    date_trunc('month', COALESCE(a.published_ts, a.contract_ts))    AS bucket_month,
    COALESCE(a.published_ts, a.contract_ts)                         AS reference_ts,
    a.award_class,
    a.bids_received,
    a.contract_value,
    a.value_status,
    a.award_delay_days,
    a.notice_id,
    a.link_confidence,
    a.portal_type,
    a.tender_ref_canonical,
    a.pipeline_version,
    c.coverage_pct,
    c.value_coverage_pct
FROM awards_fact a
JOIN coverage c
  ON c.org_id = a.org_id
 AND c.year   = EXTRACT(YEAR FROM COALESCE(a.published_ts, a.contract_ts))::INT
WHERE c.coverage_pct >= 90                                  -- spec §4 gate
  AND a.award_class IN ('competitive', 'single_bid');       -- spec §4 IRI universe
-- JUDGMENT #17: spec §4 says "coverage >= 90%" without saying which of the two
-- coverage columns it means. Detail coverage (coverage_pct) is used everywhere,
-- including for the value-based HHI where value_coverage_pct is arguably the
-- correct gate. value_coverage_pct is carried through to every gated view so
-- the stricter reading can be switched on with a one-line change.

COMMENT ON VIEW v_awards_universe_gated IS
    'Spec §4: the only publishable award universe. coverage_pct >= 90 and award_class in (competitive, single_bid). zero_bid/unknown excluded by construction; their shares are disclosed by mv_org_exclusion_shares.';


-- ============================================================================
-- SECTION 7 — DISCLOSURE: exclusion shares
--
-- Spec §4 gates, last sentence: "Zero-bid and unattributable-value exclusion
-- shares always disclosed." Computed on the FULL award set (pre-universe),
-- because the point of the disclosure is to quantify what the universe drops.
-- ============================================================================

CREATE MATERIALIZED VIEW mv_org_exclusion_shares AS
SELECT
    a.org_id,
    EXTRACT(YEAR FROM COALESCE(a.published_ts, a.contract_ts))::INT AS slice_year,
    date_trunc('month', COALESCE(a.published_ts, a.contract_ts))    AS bucket_month,
    COUNT(*)                                                            AS awards_n_all_classes,
    COUNT(*) FILTER (WHERE a.award_class = 'zero_bid')                  AS zero_bid_n,
    COUNT(*) FILTER (WHERE a.award_class = 'unknown')                   AS unknown_class_n,
    ROUND(100.0 * COUNT(*) FILTER (WHERE a.award_class = 'zero_bid')
          / NULLIF(COUNT(*), 0), 4)                                     AS zero_bid_share_pct,
    COUNT(*) FILTER (WHERE a.value_status = 'excluded')                 AS value_excluded_n,
    COUNT(*) FILTER (WHERE a.value_status = 'missing')                  AS value_missing_n,
    COUNT(*) FILTER (WHERE w.attribution = 'unattributable')            AS unattributable_award_n,
    ROUND(100.0 * COUNT(*) FILTER (WHERE w.attribution = 'unattributable')
          / NULLIF(COUNT(*), 0), 4)                                     AS unattributable_share_pct,
    -- Value mass sitting in unattributable awards: the number decision #2
    -- obliges us to publish instead of splitting.
    SUM(a.contract_value) FILTER (
        WHERE w.attribution = 'unattributable'
          AND a.value_status IN ('clean', 'corrected'))                 AS unattributable_value,
    ROUND(100.0 * COALESCE(SUM(a.contract_value) FILTER (
              WHERE w.attribution = 'unattributable'
                AND a.value_status IN ('clean', 'corrected')), 0)
          / NULLIF(SUM(a.contract_value) FILTER (
              WHERE a.value_status IN ('clean', 'corrected')), 0), 4)   AS unattributable_value_share_pct,
    MAX(a.pipeline_version)                                             AS pipeline_version
FROM awards_fact a
LEFT JOIN LATERAL (
    SELECT aw.attribution
    FROM award_winners aw
    WHERE aw.award_id = a.award_id
    ORDER BY aw.winner_ordinal
    LIMIT 1
) w ON TRUE
WHERE COALESCE(a.published_ts, a.contract_ts) IS NOT NULL
GROUP BY 1, 2, 3;

CREATE UNIQUE INDEX idx_mv_exclusion_shares_pk
    ON mv_org_exclusion_shares (org_id, bucket_month);
CREATE INDEX idx_mv_exclusion_shares_year
    ON mv_org_exclusion_shares (org_id, slice_year);

COMMENT ON MATERIALIZED VIEW mv_org_exclusion_shares IS
    'Spec §4 mandatory disclosure: zero-bid and unattributable-value exclusion shares. Ungated on purpose — this view exists to quantify exclusions, not to publish a metric.';


-- ============================================================================
-- SECTION 8 — PEER-GROUP DELAY BENCHMARK (input to r_delay)
--
-- Spec §4: median over the org's org_type peer group. This is a benchmark,
-- not a published figure, so it carries no publication gate — but it is built
-- from the gated universe so that low-coverage slices cannot skew the median.
-- ============================================================================

CREATE MATERIALIZED VIEW mv_delay_median_by_org_type AS
SELECT
    o.org_type,
    COUNT(*)                                                                    AS delay_observations_n,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY u.award_delay_days)::NUMERIC    AS median_delay_days,
    -- Spec §7.3: delay alarm threshold = 90th percentile per org_type.
    -- Stored for T4.4; not used as a gate here.
    percentile_cont(0.9) WITHIN GROUP (ORDER BY u.award_delay_days)::NUMERIC    AS p90_delay_days,
    MAX(u.pipeline_version)                                                     AS pipeline_version
FROM v_awards_universe_gated u
JOIN org_dim o ON o.org_id = u.org_id
WHERE u.award_delay_days IS NOT NULL
GROUP BY o.org_type;

CREATE UNIQUE INDEX idx_mv_delay_median_org_type ON mv_delay_median_by_org_type (org_type);

COMMENT ON MATERIALIZED VIEW mv_delay_median_by_org_type IS
    'Spec §4 r_delay peer-group median, by org_type. p90 stored for the §7.3 delay-alarm threshold (T4.4).';


-- ============================================================================
-- SECTION 9 — HHI / MARKET CONCENTRATION (spec §4 r_hhi, charter §3.4)
--
-- Built on the 12-month rolling pattern of migration 002.
-- NOTE ON "CONTINUOUS AGGREGATE": spec §4 says HHI is "computed via Timescale
-- continuous aggregate (migration 002 pattern)". Migration 002 as it exists on
-- disk is headed "Standard PostgreSQL Materialized Views ... Standard PG
-- Fallback" and creates plain materialized views, not Timescale caggs. The
-- pattern is followed; the Timescale mechanism is not assumed. JUDGMENT #13.
--
-- Value basis: only 'sole'-attributed winners with a usable value. Decision #2
-- forbids splitting multi-winner value; those awards are excluded here and
-- their share is published by mv_org_exclusion_shares.
-- ============================================================================

-- Base layer: org x vendor x month attributed value.
CREATE MATERIALIZED VIEW mv_org_vendor_month AS
SELECT
    u.bucket_month,
    u.org_id,
    w.vendor_id,
    COUNT(*)                    AS awards_n,
    SUM(w.value_attributed)     AS vendor_value,
    MAX(u.pipeline_version)     AS pipeline_version
FROM v_awards_universe_gated u
JOIN award_winners w ON w.award_id = u.award_id
WHERE w.attribution      = 'sole'          -- decision #2
  AND w.vendor_id       IS NOT NULL        -- resolved vendors only (charter §3.4)
  AND w.value_attributed IS NOT NULL
  AND u.value_status IN ('clean', 'corrected')   -- excluded/missing carry no value mass
GROUP BY 1, 2, 3;

CREATE UNIQUE INDEX idx_mv_org_vendor_month_pk
    ON mv_org_vendor_month (org_id, vendor_id, bucket_month);
CREATE INDEX idx_mv_org_vendor_month_vendor
    ON mv_org_vendor_month (vendor_id, bucket_month DESC);

COMMENT ON MATERIALIZED VIEW mv_org_vendor_month IS
    'Base layer for HHI. Sole-attributed, value-bearing, resolved-vendor awards inside the gated universe only.';

-- 12-month rolling HHI per org market. UNGATED — internal input only.
CREATE MATERIALIZED VIEW mv_org_hhi_12m AS
WITH months AS (
    SELECT DISTINCT bucket_month, org_id FROM mv_org_vendor_month
),
rolling_vendor AS (
    SELECT
        m.bucket_month,
        m.org_id,
        v.vendor_id,
        SUM(v.awards_n)     AS awards_n_12m,
        SUM(v.vendor_value) AS vendor_value_12m
    FROM months m
    JOIN mv_org_vendor_month v
      ON v.org_id       = m.org_id
     AND v.bucket_month <= m.bucket_month
     AND v.bucket_month >  m.bucket_month - INTERVAL '12 months'
    GROUP BY 1, 2, 3
),
ranked AS (
    SELECT
        rv.*,
        COALESCE(vd.manually_verified, FALSE) AS manually_verified,
        ROW_NUMBER() OVER (
            PARTITION BY rv.bucket_month, rv.org_id
            ORDER BY rv.vendor_value_12m DESC, rv.vendor_id
        ) AS value_rank
    FROM rolling_vendor rv
    LEFT JOIN vendor_dim vd ON vd.vendor_id = rv.vendor_id
)
SELECT
    bucket_month,
    org_id,
    SUM(awards_n_12m)                    AS awards_n_12m,
    SUM(vendor_value_12m)                AS total_value_12m,
    COUNT(DISTINCT vendor_id)            AS distinct_vendors_12m,
    -- HHI on value share, 0..10000 scale (migration 002 formula).
    CASE
        WHEN SUM(vendor_value_12m) > 0
        THEN (SUM(vendor_value_12m * vendor_value_12m)
              / (SUM(vendor_value_12m) * SUM(vendor_value_12m))) * 10000
        ELSE NULL
    END                                  AS hhi_12m,
    -- Charter §3.4 gate (ii): the slice's top-10 vendors by value must all
    -- have passed entity-resolution review.
    bool_and(manually_verified) FILTER (WHERE value_rank <= 10)
                                         AS top10_vendors_verified
FROM ranked
GROUP BY 1, 2;

CREATE UNIQUE INDEX idx_mv_org_hhi_12m_pk ON mv_org_hhi_12m (org_id, bucket_month);

COMMENT ON MATERIALIZED VIEW mv_org_hhi_12m IS
    'NOT PUBLISHABLE. Raw 12-month rolling HHI per org market. Input to mv_hhi_gated only. Spec §2.6 forbids surfacing this directly.';

-- Gated HHI. Spec §4 + charter §3.4 gates as WHERE clauses.
CREATE MATERIALIZED VIEW mv_hhi_gated AS
SELECT
    h.org_id,
    h.bucket_month,
    EXTRACT(YEAR FROM h.bucket_month)::INT AS slice_year,
    h.awards_n_12m,
    h.distinct_vendors_12m,
    h.total_value_12m,
    h.hhi_12m                              AS hhi_point,
    iri_r_hhi(h.hhi_12m)                   AS r_hhi,          -- spec §4, min(HHI/5000, 1.0)
    c.coverage_pct,
    c.value_coverage_pct,
    x.zero_bid_share_pct,                                     -- §4 mandatory disclosure
    x.unattributable_value_share_pct,                         -- §4 mandatory disclosure
    -- Charter §3.4 gate (v): HHI ships with a conservative-vs-aggressive
    -- vendor-merge sensitivity band. The band CANNOT be computed: vendor_alias
    -- as specified in §3 carries no merge-policy discriminator. Hard-coded to
    -- the pending state so that the publication view below yields nothing.
    -- See JUDGMENT #1 — this needs a spec amendment, not a code workaround.
    'PENDING_T2_3_MERGE_POLICY'::TEXT      AS band_status,
    NULL::NUMERIC                          AS hhi_conservative,
    NULL::NUMERIC                          AS hhi_aggressive,
    c.pipeline_version
FROM mv_org_hhi_12m h
JOIN coverage c
  ON c.org_id = h.org_id
 AND c.year   = EXTRACT(YEAR FROM h.bucket_month)::INT
LEFT JOIN mv_org_exclusion_shares x
  ON x.org_id = h.org_id
 AND x.bucket_month = h.bucket_month
WHERE c.coverage_pct           >= 90       -- spec §4 gate
  AND h.awards_n_12m           >= 30       -- spec §4 / charter §3.4 (iv)
  AND h.distinct_vendors_12m   >= 5        -- spec §4 / charter §3.4 (iv)
  AND h.hhi_12m               IS NOT NULL
  AND h.top10_vendors_verified IS TRUE;    -- charter §3.4 (ii)

CREATE UNIQUE INDEX idx_mv_hhi_gated_pk ON mv_hhi_gated (org_id, bucket_month);
CREATE INDEX idx_mv_hhi_gated_month ON mv_hhi_gated (bucket_month DESC);

COMMENT ON MATERIALIZED VIEW mv_hhi_gated IS
    'Spec §4 HHI with countable gates encoded (coverage>=90, n>=30, >=5 vendors, top-10 vendors verified). Still not publishable: the §3.4(v) sensitivity band is unavailable — consume v_hhi_publishable.';

-- Publication surface. Adds the one gate mv_hhi_gated cannot satisfy yet.
-- By construction this returns ZERO ROWS until the sensitivity band exists.
-- That is the intended behaviour of spec §2.6, not a bug.
CREATE OR REPLACE VIEW v_hhi_publishable AS
SELECT *
FROM mv_hhi_gated
WHERE band_status = 'BAND_COMPUTED';

COMMENT ON VIEW v_hhi_publishable IS
    'Spec §2.6: an ungated number must be unrepresentable. Returns zero rows until the charter §3.4(v) conservative/aggressive merge band is computable (blocked on a vendor_alias merge-policy column — spec amendment required).';


-- ============================================================================
-- SECTION 10 — CONTRACT-LEVEL IRI (spec §4)
--
-- Built exclusively on the gated universe, so a contract IRI cannot exist for
-- an under-covered slice. r_hhi is sourced from mv_hhi_gated (never from the
-- raw mv_org_hhi_12m) so an IRI can never embed an ungated HHI; when the HHI
-- gate fails, r_hhi is NULL and §4's re-normalization handles it.
-- ============================================================================

CREATE MATERIALIZED VIEW mv_iri_contract AS
SELECT
    u.award_id,
    u.org_id,
    u.slice_year,
    u.bucket_month,
    u.reference_ts,
    u.award_class,
    u.contract_value,
    u.value_status,
    u.tender_ref_canonical,

    -- r_single (spec §4)
    iri_r_single(u.award_class)                                   AS r_single,

    -- r_window (spec §4). Award-side use requires link_confidence >= 0.85.
    iri_r_window(n.bid_window_days)                               AS r_window,
    n.notice_id                                                   AS linked_notice_id,
    u.link_confidence,
    n.has_corrigendum,        -- charter §3.2 disclosure: window may be mis-stated

    -- r_hhi (spec §4), gated source only
    g.r_hhi                                                       AS r_hhi,
    g.hhi_point                                                   AS hhi_12m_gated,

    -- r_delay (spec §4), org_type peer-group median
    iri_r_delay(u.award_delay_days, d.median_delay_days)          AS r_delay,
    u.award_delay_days,
    d.median_delay_days                                           AS peer_median_delay_days,

    iri_contract(
        iri_r_single(u.award_class),
        iri_r_window(n.bid_window_days),
        g.r_hhi,
        iri_r_delay(u.award_delay_days, d.median_delay_days)
    )                                                             AS iri_contract,

    iri_components_present(
        iri_r_single(u.award_class),
        iri_r_window(n.bid_window_days),
        g.r_hhi,
        iri_r_delay(u.award_delay_days, d.median_delay_days)
    )                                                             AS components_present,

    u.pipeline_version
FROM v_awards_universe_gated u
JOIN org_dim o
  ON o.org_id = u.org_id
LEFT JOIN notices_fact n
  ON n.notice_id = u.notice_id
 AND u.link_confidence >= 0.85            -- spec §4 linkage threshold
LEFT JOIN mv_hhi_gated g
  ON g.org_id = u.org_id
 AND g.bucket_month = u.bucket_month
LEFT JOIN mv_delay_median_by_org_type d
  ON d.org_type = o.org_type;

CREATE UNIQUE INDEX idx_mv_iri_contract_pk ON mv_iri_contract (award_id);
CREATE INDEX idx_mv_iri_contract_org ON mv_iri_contract (org_id, reference_ts DESC);
CREATE INDEX idx_mv_iri_contract_score ON mv_iri_contract (iri_contract DESC)
    WHERE iri_contract IS NOT NULL;
CREATE INDEX idx_mv_iri_contract_tender_ref ON mv_iri_contract (tender_ref_canonical)
    WHERE tender_ref_canonical IS NOT NULL;

COMMENT ON MATERIALIZED VIEW mv_iri_contract IS
    'Spec §4 IRI_contract on the gated universe. components_present bitmap stored; UI MUST disclose missing components and carry the §7.5 honesty clause.';


-- ============================================================================
-- SECTION 11 — SINGLE-BID RATE (spec §4 gate: coverage >= 90%, n >= 50;
--                               charter §3.1: bid count present & >0 on >=90%
--                               of the slice, portal type reported alongside)
-- Grain: org x year, matching the coverage table's grain. JUDGMENT #14.
-- ============================================================================

CREATE MATERIALIZED VIEW mv_org_single_bid_gated AS
WITH slice AS (
    SELECT
        a.org_id,
        EXTRACT(YEAR FROM COALESCE(a.published_ts, a.contract_ts))::INT AS slice_year,
        COUNT(*)                                                                    AS awards_n_all_classes,
        COUNT(*) FILTER (WHERE a.award_class IN ('competitive', 'single_bid'))       AS n_iri_universe,
        COUNT(*) FILTER (WHERE a.award_class = 'single_bid')                         AS single_bid_n,
        COUNT(*) FILTER (WHERE a.award_class = 'zero_bid')                           AS zero_bid_n,
        COUNT(*) FILTER (WHERE a.bids_received IS NOT NULL AND a.bids_received > 0)  AS bids_present_n,
        array_agg(DISTINCT a.portal_type) FILTER (WHERE a.portal_type IS NOT NULL)   AS portal_types,
        MAX(a.pipeline_version)                                                      AS pipeline_version
    FROM awards_fact a
    WHERE COALESCE(a.published_ts, a.contract_ts) IS NOT NULL
    GROUP BY 1, 2
)
SELECT
    s.org_id,
    s.slice_year,
    s.n_iri_universe,
    s.single_bid_n,
    ROUND(100.0 * s.single_bid_n / NULLIF(s.n_iri_universe, 0), 4)        AS single_bid_rate_pct,
    ROUND(100.0 * s.bids_present_n / NULLIF(s.awards_n_all_classes, 0), 4) AS bids_present_pct,
    s.portal_types,                                                       -- charter §3.1
    s.zero_bid_n,
    ROUND(100.0 * s.zero_bid_n / NULLIF(s.awards_n_all_classes, 0), 4)    AS zero_bid_share_pct,
    x.unattributable_award_share_pct,     -- spec §4 mandatory disclosure
    x.unattributable_value,
    c.coverage_pct,
    c.value_coverage_pct,
    s.pipeline_version
FROM slice s
JOIN coverage c
  ON c.org_id = s.org_id
 AND c.year   = s.slice_year
LEFT JOIN (
    -- Award-count share of unattributable (multi-winner) awards, plus the
    -- absolute value mass they carry. Decision #2 forbids splitting that mass;
    -- spec §4 obliges us to disclose it.
    SELECT org_id, slice_year,
           ROUND(100.0 * SUM(unattributable_award_n) / NULLIF(SUM(awards_n_all_classes), 0), 4)
               AS unattributable_award_share_pct,
           SUM(unattributable_value) AS unattributable_value
    FROM mv_org_exclusion_shares
    GROUP BY org_id, slice_year
) x
  ON x.org_id = s.org_id
 AND x.slice_year = s.slice_year
WHERE c.coverage_pct    >= 90        -- spec §4 gate
  AND s.n_iri_universe  >= 50        -- spec §4 gate
  AND (100.0 * s.bids_present_n / NULLIF(s.awards_n_all_classes, 0)) >= 90;  -- charter §3.1 gate

CREATE UNIQUE INDEX idx_mv_single_bid_gated_pk ON mv_org_single_bid_gated (org_id, slice_year);
CREATE INDEX idx_mv_single_bid_gated_rate ON mv_org_single_bid_gated (single_bid_rate_pct DESC);

COMMENT ON MATERIALIZED VIEW mv_org_single_bid_gated IS
    'Spec §4 single-bid rate. Gates in the WHERE clause: coverage_pct>=90, n>=50 in the IRI universe, bid count present on >=90% of the slice (charter §3.1). Zero-bid share disclosed alongside.';


-- ============================================================================
-- SECTION 12 — VENDOR PROFILES (spec §4 gate: n >= 10; charter §3.5)
--
-- charter §3.5, verbatim constraint: "phrase strictly as win-composition,
-- never win-rate" — we cannot see a vendor's losses. Column names below obey
-- that: single_bid_win_composition_pct, not win_rate.
-- ============================================================================

CREATE MATERIALIZED VIEW mv_vendor_profile_gated AS
WITH vendor_awards AS (
    SELECT
        w.vendor_id,
        i.award_id,
        i.award_class,
        i.iri_contract,
        i.reference_ts,
        w.attribution,
        w.value_attributed,
        i.value_status,
        iri_decay_weight(
            EXTRACT(EPOCH FROM (NOW() - i.reference_ts)) / 86400.0
        ) AS decay_w                                   -- spec §4, half-life 365 days
    FROM mv_iri_contract i
    JOIN award_winners w ON w.award_id = i.award_id
    WHERE w.vendor_id IS NOT NULL                      -- charter §3.5 "resolved vendor"
),
agg AS (
    SELECT
        vendor_id,
        COUNT(*)                                                          AS awards_n,
        COUNT(*) FILTER (WHERE award_class = 'single_bid')                AS single_bid_wins_n,
        COUNT(DISTINCT award_id)                                          AS distinct_awards_n,
        MIN(reference_ts)                                                 AS first_award_ts,
        MAX(reference_ts)                                                 AS last_award_ts,
        -- Spec §4 IRI_entity: exponential time-decay weighted mean of contract IRIs.
        SUM(iri_contract * decay_w) FILTER (WHERE iri_contract IS NOT NULL)
            / NULLIF(SUM(decay_w) FILTER (WHERE iri_contract IS NOT NULL), 0)
                                                                          AS iri_entity,
        COUNT(*) FILTER (WHERE iri_contract IS NOT NULL)                  AS iri_contributing_n,
        COUNT(*) FILTER (WHERE attribution = 'unattributable')            AS unattributable_award_n,
        SUM(value_attributed) FILTER (
            WHERE attribution = 'sole' AND value_status IN ('clean', 'corrected'))
                                                                          AS attributed_value
    FROM vendor_awards
    GROUP BY vendor_id
)
SELECT
    a.vendor_id,
    vd.canonical_name,
    vd.resolution_method,
    vd.confidence            AS resolution_confidence,
    vd.manually_verified,
    a.awards_n,
    a.single_bid_wins_n,
    -- charter §3.5: win COMPOSITION, never win rate.
    ROUND(100.0 * a.single_bid_wins_n / NULLIF(a.awards_n, 0), 4) AS single_bid_win_composition_pct,
    ROUND(a.iri_entity, 6)   AS iri_entity,
    a.iri_contributing_n,
    a.attributed_value,
    a.unattributable_award_n,
    ROUND(100.0 * a.unattributable_award_n / NULLIF(a.awards_n, 0), 4)
                             AS unattributable_share_pct,   -- spec §4 mandatory disclosure
    a.first_award_ts,
    a.last_award_ts,
    vd.pipeline_version
FROM agg a
JOIN vendor_dim vd ON vd.vendor_id = a.vendor_id
WHERE a.awards_n >= 10;      -- spec §4 gate / charter §3.5

CREATE UNIQUE INDEX idx_mv_vendor_profile_pk ON mv_vendor_profile_gated (vendor_id);
CREATE INDEX idx_mv_vendor_profile_iri ON mv_vendor_profile_gated (iri_entity DESC)
    WHERE iri_entity IS NOT NULL;
CREATE INDEX idx_mv_vendor_profile_name_trgm
    ON mv_vendor_profile_gated USING gin (canonical_name gin_trgm_ops);

COMMENT ON MATERIALIZED VIEW mv_vendor_profile_gated IS
    'Spec §4 vendor profile, gate n>=10 in the WHERE clause. Universe is already coverage-gated. IRI_entity = 365-day half-life decay-weighted mean of contract IRIs, measured as-of refresh time.';
COMMENT ON COLUMN mv_vendor_profile_gated.single_bid_win_composition_pct IS
    'Charter §3.5: share of this vendor''s WINS that were single-bid. Never to be rendered or described as a win rate — losses are unobservable.';


-- ============================================================================
-- SECTION 13 — DELIBERATE OMISSIONS
--
-- 1. ORG-LEVEL IRI_entity is NOT created. Spec §4 defines IRI_entity for
--    "vendor/org" but the publication gates enumerate an n-threshold only for
--    single-bid (50), HHI (30 / 5 vendors) and vendor profiles (10). There is
--    no stated gate for an org entity score, and §2.6 forbids an ungated
--    number. Creating one would mean inventing a threshold. JUDGMENT #15 —
--    needs adjudication (proposal: reuse the org x year single-bid gate).
--
-- 2. TIMESCALE HYPERTABLES are NOT created on awards_fact / notices_fact.
--    Reason is mechanical, not preferential: create_hypertable() requires the
--    partitioning column to be part of every UNIQUE/PRIMARY KEY constraint.
--    Spec §3 fixes "awards_fact(award_id PK, ...)" and "notices_fact(notice_id
--    PK, ...)" — a bare single-column PK. Converting would force the PK to
--    (award_id, published_ts), contradicting a binding §3 definition, and
--    published_ts is nullable on AOC-side rows so it cannot be a partition
--    key anyway. Migration 002 already operates in standard-PG mode. Deferred
--    to an explicit ruling. JUDGMENT #16.
--
-- 3. OUT OF SCOPE per spec §5 and absent by design — no tables, no columns,
--    no views, no stubs: 95%-rule GMM, co-BIDDING networks, reservation-price
--    analytics, bids_fact. These are not buildable from current data and
--    §5 forbids even schema stubs before the §9 acquisition lands.
--    (Co-WINNER rotation network + rotation Gini remain feasible per charter
--    §3.6 but are a separate deliverable, not part of T4.1.)
-- ============================================================================


-- ============================================================================
-- SECTION 14 — REFRESH ORDER
--
-- Dependencies are strict. Refresh in exactly this order; each may use
-- CONCURRENTLY (every materialized view above has a unique index).
--
--   1. mv_org_exclusion_shares        (awards_fact, award_winners)
--   2. mv_delay_median_by_org_type    (v_awards_universe_gated, org_dim)
--   3. mv_org_vendor_month            (v_awards_universe_gated, award_winners)
--   4. mv_org_hhi_12m                 (mv_org_vendor_month, vendor_dim)
--   5. mv_hhi_gated                   (mv_org_hhi_12m, coverage, mv_org_exclusion_shares)
--   6. mv_iri_contract                (mv_hhi_gated, mv_delay_median_by_org_type, notices_fact)
--   7. mv_org_single_bid_gated        (awards_fact, coverage, mv_org_exclusion_shares)
--   8. mv_vendor_profile_gated        (mv_iri_contract, award_winners, vendor_dim)
--
-- v_awards_universe_gated and v_hhi_publishable are plain views — nothing to
-- refresh. mv_vendor_profile_gated's decay weighting is measured as-of refresh
-- time (NOW()), so its IRI_entity values move with the refresh cadence; record
-- the refresh timestamp wherever the figure is published.
-- ============================================================================

-- ============================================================================
-- END OF MIGRATION 005
-- ============================================================================
