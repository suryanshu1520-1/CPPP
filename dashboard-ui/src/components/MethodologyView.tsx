'use client';

import React from 'react';
import { BookOpen, Info, Shield, CheckCircle, Database } from 'lucide-react';

export default function MethodologyView() {
  return (
    <div
      style={{
        maxWidth: '900px',
        margin: '0 auto',
        padding: '30px',
        background: '#0F172A',
        color: '#E2E8F0',
        fontFamily: 'Inter, system-ui, sans-serif',
        borderRadius: '16px',
        border: '1px solid #1E293B',
        boxShadow: '0 10px 40px rgba(0, 0, 0, 0.4)',
      }}
    >
      {/* Header */}
      <div style={{ borderBottom: '1px solid #1E293B', paddingBottom: '20px', marginBottom: '30px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '10px' }}>
          <BookOpen size={28} style={{ color: '#00E676' }} />
          <h1 style={{ margin: 0, fontSize: '1.8rem', fontWeight: 700, color: '#F8FAFC' }}>
            TenderTrace Indicator Methodology & Adjustment Log
          </h1>
        </div>
        <p style={{ color: '#94A3B8', fontSize: '0.95rem', margin: 0 }}>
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
          background: 'rgba(255, 204, 0, 0.08)',
          border: '1px solid rgba(255, 204, 0, 0.25)',
          borderRadius: '10px',
          padding: '16px',
          marginBottom: '30px',
          display: 'flex',
          gap: '12px',
        }}
      >
        <Info size={22} style={{ color: '#FFCC00', flexShrink: 0, marginTop: '2px' }} />
        <div>
          <h4 style={{ margin: '0 0 6px 0', color: '#FFCC00', fontSize: '0.95rem' }}>
            Outlier Exclusion Disclosure (Decision #6)
          </h4>
          <p style={{ margin: 0, fontSize: '0.85rem', color: '#CBD5E1', lineHeight: 1.5 }}>
            Exactly <strong>312 unverifiable outlier award rows</strong> (face value ₹1,225.4 Lakh Cr) were excluded from published totals due to unresolvable portal source errors (e.g., test entries and raw input typos), and are permanently excluded from IRI risk scoring. Of the remaining 191 rows, <strong>57 are source-proven</strong> (the tender text or a live portal lookup confirms the amount) and <strong>134 pass a plausibility test only</strong> — a sector keyword plus a magnitude bound, which is not proof. Counts and per-rule evidence:{' '}
            <code>scratch/value_review_v2_summary.json</code> and{' '}
            <code>scratch/value_review_evidence_audit.json</code>.
          </p>
        </div>
      </div>

      {/* Indicator Formulas Section */}
      <div style={{ marginBottom: '40px' }}>
        <h2 style={{ fontSize: '1.3rem', color: '#38BDF8', marginBottom: '16px', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Shield size={20} /> Integrity Indicator Formulas
        </h2>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
          <div style={{ background: '#1E293B', padding: '16px', borderRadius: '10px', border: '1px solid #334155' }}>
            <h4 style={{ margin: '0 0 8px 0', color: '#F1F5F9' }}>Single-Bid Rate {'($r_{\\text{single}}$)'}</h4>
            <p style={{ margin: 0, fontSize: '0.8rem', color: '#94A3B8', lineHeight: 1.4 }}>
              Binary flag: <code>1.0</code> if awards received exactly 1 bid; <code>0.0</code> if competitive. Excludes zero-bid rows.
            </p>
          </div>

          <div style={{ background: '#1E293B', padding: '16px', borderRadius: '10px', border: '1px solid #334155' }}>
            <h4 style={{ margin: '0 0 8px 0', color: '#F1F5F9' }}>Rush Window Decay {'($r_{\\text{window}}$)'}</h4>
            <p style={{ margin: 0, fontSize: '0.8rem', color: '#94A3B8', lineHeight: 1.4 }}>
              Exponential decay: <code>1 - exp(-c1 * (tau - w))</code> {'for bid windows $w < \\tau=21$ days ($c_1=0.5$).'}
            </p>
          </div>

          <div style={{ background: '#1E293B', padding: '16px', borderRadius: '10px', border: '1px solid #334155' }}>
            <h4 style={{ margin: '0 0 8px 0', color: '#F1F5F9' }}>Award Delay Score {'($r_{\\text{delay}}$)'}</h4>
            <p style={{ margin: 0, fontSize: '0.8rem', color: '#94A3B8', lineHeight: 1.4 }}>
              Normalized delay above peer median: <code>1 - exp(-c2 * max(0, d - m))</code> ($c_2=0.1905$).
            </p>
          </div>

          <div style={{ background: '#1E293B', padding: '16px', borderRadius: '10px', border: '1px solid #334155' }}>
            <h4 style={{ margin: '0 0 8px 0', color: '#F1F5F9' }}>Market Concentration {'($r_{\\text{hhi}}$)'}</h4>
            <p style={{ margin: 0, fontSize: '0.8rem', color: '#94A3B8', lineHeight: 1.4 }}>
              Normalized Herfindahl-Hirschman Index: <code>min(1.0, HHI / 5000)</code> computed over vendor clusters.
            </p>
          </div>
        </div>
      </div>

      {/* Adjustment Log Section */}
      <div>
        <h2 style={{ fontSize: '1.3rem', color: '#38BDF8', marginBottom: '16px', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Database size={20} /> Methodology Adjustment Log
        </h2>

        <div style={{ borderLeft: '2px solid #334155', paddingLeft: '16px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <CheckCircle size={14} style={{ color: '#00E676' }} />
              <strong style={{ fontSize: '0.9rem', color: '#F1F5F9' }}>v1.2 — HHI Band & Gate Verifier Lock</strong>
              <span style={{ fontSize: '0.75rem', color: '#64748B' }}>2026-07-25</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: '#94A3B8' }}>
              Updated HHI sensitivity discriminator to confidence score thresholds (0.95 conservative vs 0.80 aggressive). Locked 11/11 Phase 2 verification gates.
            </p>
          </div>

          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <CheckCircle size={14} style={{ color: '#00E676' }} />
              <strong style={{ fontSize: '0.9rem', color: '#F1F5F9' }}>v1.1 — Rush Window Formula Correction</strong>
              <span style={{ fontSize: '0.75rem', color: '#64748B' }}>2026-07-25</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: '#94A3B8' }}>
              {'Corrected $r_{\\text{window}}$ formula to bounded range $[0, 1]$ for 0-day submission windows.'}
            </p>
          </div>

          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <CheckCircle size={14} style={{ color: '#00E676' }} />
              <strong style={{ fontSize: '0.9rem', color: '#F1F5F9' }}>v1.0 — Canonical Specification Published</strong>
              <span style={{ fontSize: '0.75rem', color: '#64748B' }}>2026-07-16</span>
            </div>
            <p style={{ margin: '4px 0 0 22px', fontSize: '0.8rem', color: '#94A3B8' }}>
              {'Initial release of the 4-indicator weighted Integrity Risk Index ($\\text{IRI}$) framework.'}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
