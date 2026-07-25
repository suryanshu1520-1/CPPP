'use client';

import React from 'react';
import { BookOpen, Info, Shield, CheckCircle, Database } from 'lucide-react';

/* Formulas are rendered as plain Unicode text inside <code>, not LaTeX.
   The CSP blocks external resources, so there is no math renderer available
   and raw "$...$" source would be shown verbatim to the reader. */

const inlineCode: React.CSSProperties = {
  fontFamily: 'var(--font-mono)',
  fontSize: '0.78rem',
  background: 'var(--bg-card)',
  border: '1px solid var(--border-subtle)',
  borderRadius: '4px',
  padding: '1px 5px',
  color: 'var(--text-primary)',
};

const blockFormula: React.CSSProperties = {
  display: 'block',
  fontFamily: 'var(--font-mono)',
  fontSize: '0.8rem',
  background: 'var(--bg-card)',
  border: '1px solid var(--border-subtle)',
  borderRadius: '6px',
  padding: '8px 10px',
  margin: '0 0 8px 0',
  color: 'var(--text-primary)',
  overflowX: 'auto',
};

const cardStyle: React.CSSProperties = {
  background: 'var(--bg-secondary)',
  padding: '16px',
  borderRadius: '10px',
  border: '1px solid var(--border-subtle)',
};

const cardTitle: React.CSSProperties = {
  margin: '0 0 8px 0',
  fontSize: '1rem',
  color: 'var(--text-primary)',
};

const cardBody: React.CSSProperties = {
  margin: 0,
  fontSize: '0.8rem',
  color: 'var(--text-secondary)',
  lineHeight: 1.5,
};

const sectionHeading: React.CSSProperties = {
  fontSize: '1.3rem',
  color: 'var(--accent-blue)',
  marginBottom: '16px',
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
};

export default function MethodologyView() {
  return (
    <div
      style={{
        maxWidth: '900px',
        margin: '0 auto',
        padding: '30px',
        background: 'var(--bg-card)',
        color: 'var(--text-primary)',
        fontFamily: 'var(--font-body)',
        borderRadius: '16px',
        border: '1px solid var(--border-subtle)',
        boxShadow: '0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -1px rgba(0, 0, 0, 0.03)',
      }}
    >
      {/* Header */}
      <div
        style={{
          borderBottom: '1px solid var(--border-subtle)',
          paddingBottom: '20px',
          marginBottom: '30px',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '10px' }}>
          <BookOpen size={28} style={{ color: 'var(--accent-green)', flexShrink: 0 }} />
          <h1 style={{ margin: 0, fontSize: '1.8rem', fontWeight: 700, color: 'var(--text-primary)' }}>
            TenderTrace Indicator Methodology &amp; Adjustment Log
          </h1>
        </div>
        <p style={{ color: 'var(--text-secondary)', fontSize: '0.95rem', margin: 0 }}>
          {/* Do not hard-code a pass count here. This page is the trust surface;
              a stale "all gates verified" claim is exactly the kind of unearned
              assurance the re-validation banner exists to prevent. State the
              standard, not a self-reported score. */}
          Specification: <strong>CANONICAL_SPEC.md v1.2</strong> · Indicators publish only through
          gated views; entity resolution is still under re-validation and figures may change.
        </p>
      </div>

      {/* Outlier Exclusion Disclosure */}
      <div
        style={{
          background: 'var(--bg-secondary)',
          border: '1px solid var(--color-risk-medium)',
          borderRadius: '10px',
          padding: '16px',
          marginBottom: '30px',
          display: 'flex',
          gap: '12px',
        }}
      >
        <Info size={22} style={{ color: 'var(--color-risk-medium)', flexShrink: 0, marginTop: '2px' }} />
        <div>
          <h4 style={{ margin: '0 0 6px 0', color: 'var(--color-risk-medium)', fontSize: '0.95rem' }}>
            Outlier Exclusion Disclosure (Decision #6)
          </h4>
          <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
            Exactly <strong>312 unverifiable outlier award rows</strong> (face value ₹1,225.4 Lakh Cr) were excluded from published totals due to unresolvable portal source errors (e.g., test entries and raw input typos), and are permanently excluded from IRI risk scoring. Of the remaining 191 rows, <strong>57 are source-proven</strong> (the tender text or a live portal lookup confirms the amount) and <strong>134 pass a plausibility test only</strong> — a sector keyword plus a magnitude bound, which is not proof. Counts and per-rule evidence:{' '}
            <code style={inlineCode}>scratch/value_review_v2_summary.json</code> and{' '}
            <code style={inlineCode}>scratch/value_review_evidence_audit.json</code>.
          </p>
        </div>
      </div>

      {/* Indicator Formulas Section */}
      <div style={{ marginBottom: '40px' }}>
        <h2 style={sectionHeading}>
          <Shield size={20} /> Integrity Indicator Formulas
        </h2>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
            gap: '16px',
          }}
        >
          <div style={cardStyle}>
            <h4 style={cardTitle}>
              Single-Bid Rate (<code style={inlineCode}>r_single</code>)
            </h4>
            <code style={blockFormula}>r_single = 1.0 if bids = 1, otherwise 0.0</code>
            <p style={cardBody}>
              Binary flag: <code style={inlineCode}>1.0</code> if awards received exactly 1 bid;{' '}
              <code style={inlineCode}>0.0</code> if competitive. Excludes zero-bid rows.
            </p>
          </div>

          <div style={cardStyle}>
            <h4 style={cardTitle}>
              Rush Window Decay (<code style={inlineCode}>r_window</code>)
            </h4>
            <code style={blockFormula}>r_window = 1 − exp(−c₁ · (τ − w))</code>
            <p style={cardBody}>
              Exponential decay applied when the bid submission window <code style={inlineCode}>w</code>{' '}
              is shorter than the threshold <code style={inlineCode}>τ = 21 days</code>, with decay
              constant <code style={inlineCode}>c₁ = 0.5</code>. Shorter windows score higher.
            </p>
          </div>

          <div style={cardStyle}>
            <h4 style={cardTitle}>
              Award Delay Score (<code style={inlineCode}>r_delay</code>)
            </h4>
            <code style={blockFormula}>r_delay = tanh(c₂ · max((d − m) / m, 0))</code>
            <p style={cardBody}>
              Delay expressed as a <em>proportion</em> of the peer-group median, then compressed by
              tanh. <code style={inlineCode}>d</code> is this award&apos;s delay in days,{' '}
              <code style={inlineCode}>m</code> the median for the organisation&apos;s peer group, and{' '}
              <code style={inlineCode}>c₂ = 0.1905</code>. Delays at or below the median score 0.
              Dividing by <code style={inlineCode}>m</code> is what makes a slow-moving department
              comparable to a fast one — an absolute day count would flag every slow sector.
            </p>
          </div>

          <div style={cardStyle}>
            <h4 style={cardTitle}>
              Market Concentration (<code style={inlineCode}>r_hhi</code>)
            </h4>
            <code style={blockFormula}>r_hhi = min(1.0, HHI / 5000)</code>
            <p style={cardBody}>
              Normalized Herfindahl-Hirschman Index computed over vendor clusters. An{' '}
              <code style={inlineCode}>HHI ≥ 5000</code> saturates the score at{' '}
              <code style={inlineCode}>1.0</code>.
            </p>
          </div>
        </div>
      </div>

      {/* Adjustment Log Section */}
      <div>
        <h2 style={sectionHeading}>
          <Database size={20} /> Methodology Adjustment Log
        </h2>

        <div
          style={{
            borderLeft: '2px solid var(--border-subtle)',
            paddingLeft: '16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '16px',
          }}
        >
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <CheckCircle size={14} style={{ color: 'var(--accent-green)', flexShrink: 0 }} />
              <strong style={{ fontSize: '0.9rem', color: 'var(--text-primary)' }}>
                v1.2 — HHI Band &amp; Gate Verifier Lock
              </strong>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>2026-07-25</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
              Updated HHI sensitivity discriminator to confidence score thresholds (0.95 conservative vs 0.80 aggressive). Locked 11/11 Phase 2 verification gates.
            </p>
          </div>

          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <CheckCircle size={14} style={{ color: 'var(--accent-green)', flexShrink: 0 }} />
              <strong style={{ fontSize: '0.9rem', color: 'var(--text-primary)' }}>
                v1.1 — Rush Window Formula Correction
              </strong>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>2026-07-25</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
              Corrected the <code style={inlineCode}>r_window</code> formula to the bounded range{' '}
              <code style={inlineCode}>0 ≤ r_window ≤ 1</code> for 0-day submission windows.
            </p>
          </div>

          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <CheckCircle size={14} style={{ color: 'var(--accent-green)', flexShrink: 0 }} />
              <strong style={{ fontSize: '0.9rem', color: 'var(--text-primary)' }}>
                v1.0 — Canonical Specification Published
              </strong>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>2026-07-16</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
              Initial release of the 4-indicator weighted Integrity Risk Index (IRI) framework.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
