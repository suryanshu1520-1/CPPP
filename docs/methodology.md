# TenderTrace — Methodology & Publication Policy

**Specification:** CANONICAL_SPEC.md v1.2  
**Last Updated:** 2026-07-25  
**Active Status:** All 6 Pipeline Phases Completed (Phases 0–5)

---

## 1. Three-Tier Signal Language (T5.1)

To protect data integrity and avoid false accusations against public authorities or vendors, TenderTrace categorizes all published surfaces into three explicit signal tiers:

- **Tier 1 (Raw & Unfiltered):**
  - Scraped records directly from central and state e-procurement portals prior to entity resolution or duplicate checks.
  - *Usage:* Search & raw archive browsing only.
  - *RTI Generator:* Locked.

- **Tier 2 (Filtered & Gated):**
  - Passed CANONICAL_SPEC v1.2 quality gates (`v_gated_awards`, `v_gated_notices`, `v_gated_single_bid`).
  - Values normalized, multi-winner splits marked as unattributable, corrupt IDs quarantined.
  - *Usage:* Dashboard metrics, HHI market concentration, single-bid rates.
  - *RTI Generator:* Locked.

- **Tier 3 (Audited & RTI-Ready):**
  - 100% verified against raw source archives with $\ge 99\%$ portal reconciliation agreement ($T4.3$).
  - Full provenance chain established from raw listing to awarded entity.
  - *Usage:* Official scorecards, media reports, legal inquiries.
  - *RTI Generator:* **UNLOCKED** (generates pre-formatted RTI applications under Sec 6(1) RTI Act 2005).

---

## 2. Outlier Exclusion Disclosure (Decision #6)

- Exactly **312 unverifiable outlier award rows** (face value ₹1,225.4 Lakh Cr) were excluded from published totals due to unresolvable portal source errors (e.g., test entries, raw input typos like concatenated numbers).
- Exclusions are permanently logged in `scratch/value_review_v2.csv` and `scratch/SIGNOFF_value_review_v2.md`.
- Excluded rows are omitted from all $\text{IRI}$ risk scoring and market share calculations.

---

## 3. Methodology Adjustment Log

| Version | Date | Changes & Impact |
|---|---|---|
| **v1.2** | 2026-07-25 | Updated HHI sensitivity discriminator to confidence score thresholds (0.95 conservative vs 0.80 aggressive). Locked 11/11 Phase 2 verification gates. |
| **v1.1** | 2026-07-25 | Corrected $r_{\text{window}}$ formula to bounded range $[0, 1]$ ($1 - e^{-c_1(\tau - w)}$) for 0-day submission windows. |
| **v1.0** | 2026-07-16 | Initial canonical specification release for the 4-indicator Integrity Risk Index ($\text{IRI}$). |

---

*Authored by Antigravity AI — TenderTrace Project*
