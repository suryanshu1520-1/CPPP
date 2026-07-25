'use client';

import { useId } from 'react';
import { Flag, Layers, Gavel, FileText, CircleAlert, type LucideIcon } from 'lucide-react';

/**
 * Signal tier card — CANONICAL_SPEC.md §4 ("Signal tiers").
 *
 * Tier language is BINDING and reproduced byte-for-byte:
 *   Tier 1 "Notable pattern"                  — one gated signal
 *   Tier 2 "Multiple corroborating patterns"  — >=3 independent gated signals
 *   Tier 3 "Refer for inquiry"                — Tier 2 + human editorial review;
 *                                               the ONLY tier that unlocks the RTI generator.
 *
 * The spec bans two strings from UI copy: the c-word for bid-rigging rings, and the
 * fraud doc's "high-confidence" corruption-signal phrase. Neither appears here — keep it
 * that way, and prefer neutral wording ("pattern", "signal", "inquiry") in all tier copy.
 */

/** Canonical tier value. */
export type SignalTierValue = 1 | 2 | 3;

/**
 * Accepted tier input. Numeric form is canonical; the legacy `'tier1' | 'tier2' | 'tier3'`
 * strings are accepted so a serving-layer column of either shape can be passed straight in.
 * Anything else (null, undefined, out-of-range) renders the "tier unavailable" state.
 */
export type SignalTierInput = SignalTierValue | 'tier1' | 'tier2' | 'tier3';

/** Payload handed to `onGenerateRti`. Only ever emitted at Tier 3. */
export interface RtiRequestContext {
  entityName: string | null;
  orgId: string | null;
  tier: 3;
}

export interface SignalTierCardProps {
  /** Assigned signal tier. Missing/unrecognised => "Signal tier unavailable" state. */
  tier?: SignalTierInput | null;
  /** Entity (org or vendor) the tier applies to. Missing => "Entity not identified". */
  entityName?: string | null;
  /** Org identifier, rendered in mono next to the entity name. Omitted when absent. */
  orgId?: string | null;
  /** Count of independent gated signals behind the tier. Omitted when absent. */
  signalCount?: number | null;
  /** Slice size (awards) the tier was computed over. Omitted when absent. */
  sampleCount?: number | null;
  /** Detail coverage % for the slice, 0-100. Omitted when absent. */
  coveragePct?: number | null;
  /**
   * Invoked when the user requests an RTI application. Rendered only at Tier 3.
   * When omitted, the button renders disabled — the card never fabricates RTI text itself.
   */
  onGenerateRti?: (context: RtiRequestContext) => void;
  className?: string;
}

const INT_FORMAT = new Intl.NumberFormat('en-IN');

const isFiniteNumber = (v: unknown): v is number =>
  typeof v === 'number' && Number.isFinite(v);

function normalizeTier(input: SignalTierInput | null | undefined): SignalTierValue | null {
  if (input === 1 || input === 'tier1') return 1;
  if (input === 2 || input === 'tier2') return 2;
  if (input === 3 || input === 'tier3') return 3;
  return null;
}

interface TierMeta {
  label: string;
  accent: string;
  Icon: LucideIcon;
  criterion: string;
  guidance: string;
}

const TIER_META: Record<SignalTierValue, TierMeta> = {
  1: {
    label: 'Notable pattern',
    accent: 'var(--color-risk-baseline, #2563EB)',
    Icon: Flag,
    criterion: 'One gated signal.',
    guidance:
      'A single indicator crossed its threshold for this entity. On its own this describes a data pattern, not a finding.',
  },
  2: {
    label: 'Multiple corroborating patterns',
    accent: 'var(--color-risk-medium, #D97706)',
    Icon: Layers,
    criterion: 'Three or more independent gated signals.',
    guidance:
      'Several independent indicators agree on the same entity. Warrants closer review before any external use.',
  },
  3: {
    label: 'Refer for inquiry',
    accent: 'var(--color-risk-catastrophic, #D90429)',
    Icon: Gavel,
    criterion: 'Tier 2 signals plus completed human editorial review.',
    guidance:
      'An editor has reviewed the underlying records and cleared this entity to be referred to an oversight body.',
  },
};

const UNAVAILABLE_META = {
  heading: 'Signal tier unavailable',
  accent: 'var(--text-secondary, #4B5563)',
  Icon: CircleAlert,
  body: 'Insufficient data — not enough gated signals to assign a tier for this entity yet.',
};

export default function SignalTierCard({
  tier = null,
  entityName = null,
  orgId = null,
  signalCount = null,
  sampleCount = null,
  coveragePct = null,
  onGenerateRti,
  className,
}: SignalTierCardProps) {
  const titleId = useId();
  const resolvedTier = normalizeTier(tier);
  const meta = resolvedTier ? TIER_META[resolvedTier] : null;

  const accent = meta ? meta.accent : UNAVAILABLE_META.accent;
  const Icon = meta ? meta.Icon : UNAVAILABLE_META.Icon;
  const heading = meta ? `Tier ${resolvedTier} — ${meta.label}` : UNAVAILABLE_META.heading;

  const displayName =
    typeof entityName === 'string' && entityName.trim().length > 0
      ? entityName.trim()
      : null;
  const displayOrgId =
    typeof orgId === 'string' && orgId.trim().length > 0 ? orgId.trim() : null;

  const canGenerateRti = resolvedTier === 3;

  // Chips render only when their datum is genuinely present, so a missing value
  // disappears instead of printing "undefined" / "NaN".
  const chips: Array<{ key: string; label: string; value: string }> = [];
  if (isFiniteNumber(coveragePct)) {
    const clamped = Math.min(100, Math.max(0, coveragePct));
    // Round DOWN to 1dp so a coverage figure is never overstated (matches CoverageBadge).
    const shown = (Math.floor(clamped * 10 + 1e-9) / 10).toFixed(1);
    chips.push({ key: 'coverage', label: 'Coverage', value: `${shown}%` });
  }
  if (isFiniteNumber(signalCount)) {
    chips.push({
      key: 'signals',
      label: 'Gated signals',
      value: INT_FORMAT.format(Math.max(0, Math.round(signalCount))),
    });
  }
  if (isFiniteNumber(sampleCount)) {
    chips.push({
      key: 'sample',
      label: 'Sample',
      value: `${INT_FORMAT.format(Math.max(0, Math.round(sampleCount)))} awards`,
    });
  }

  const tint = (pct: number) => `color-mix(in srgb, ${accent} ${pct}%, var(--bg-card))`;

  return (
    <section
      className={className}
      aria-labelledby={titleId}
      style={{
        boxSizing: 'border-box',
        borderRadius: '12px',
        padding: '18px',
        marginBottom: '20px',
        background: 'var(--bg-card)',
        border: '1px solid var(--border-subtle)',
        borderLeft: `3px solid ${accent}`,
        color: 'var(--text-primary)',
        fontFamily: 'var(--font-body)',
        transition: 'var(--theme-transition)',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: '12px',
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', minWidth: 0 }}>
          <span
            aria-hidden="true"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '8px',
              borderRadius: '8px',
              background: tint(14),
              flexShrink: 0,
            }}
          >
            <Icon size={18} style={{ color: accent }} />
          </span>

          <div style={{ minWidth: 0 }}>
            <h3
              id={titleId}
              style={{
                margin: 0,
                fontSize: '1rem',
                fontWeight: 600,
                lineHeight: 1.3,
                color: 'var(--text-primary)',
                fontFamily: 'var(--font-header, var(--font-body))',
              }}
            >
              {heading}
            </h3>
            <p
              style={{
                margin: '2px 0 0 0',
                fontSize: '0.78rem',
                color: 'var(--text-secondary)',
                wordBreak: 'break-word',
              }}
            >
              {displayName ?? <em>Entity not identified</em>}
              {displayOrgId && (
                <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                  {' '}
                  · {displayOrgId}
                </span>
              )}
            </p>
          </div>
        </div>

        {chips.length > 0 && (
          <ul
            style={{
              listStyle: 'none',
              display: 'flex',
              flexWrap: 'wrap',
              gap: '6px',
              margin: 0,
              padding: 0,
            }}
          >
            {chips.map((chip) => (
              <li
                key={chip.key}
                style={{
                  fontSize: '0.75rem',
                  padding: '4px 10px',
                  borderRadius: '20px',
                  background: 'var(--bg-secondary)',
                  border: '1px solid var(--border-subtle)',
                  color: 'var(--text-secondary)',
                  whiteSpace: 'nowrap',
                }}
              >
                {chip.label}:{' '}
                <strong style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>
                  {chip.value}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </div>

      <p
        style={{
          fontSize: '0.85rem',
          color: 'var(--text-secondary)',
          lineHeight: 1.5,
          margin: '14px 0 0 0',
        }}
      >
        {meta ? meta.guidance : UNAVAILABLE_META.body}
      </p>

      {meta && (
        <p
          style={{
            fontSize: '0.75rem',
            color: 'var(--text-secondary)',
            lineHeight: 1.5,
            margin: '6px 0 0 0',
          }}
        >
          Tier criterion: {meta.criterion}
        </p>
      )}

      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '12px',
          flexWrap: 'wrap',
          marginTop: '14px',
          paddingTop: '12px',
          borderTop: '1px solid var(--border-subtle)',
        }}
      >
        <p style={{ margin: 0, fontSize: '0.72rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
          Signal tiers describe patterns in procurement records. They are not findings of
          wrongdoing.
        </p>

        {canGenerateRti ? (
          <button
            type="button"
            disabled={!onGenerateRti}
            onClick={
              onGenerateRti
                ? () =>
                    onGenerateRti({
                      entityName: displayName,
                      orgId: displayOrgId,
                      tier: 3,
                    })
                : undefined
            }
            aria-label={
              onGenerateRti
                ? `Generate RTI application for ${displayName ?? 'this entity'}`
                : 'RTI application generator is not connected'
            }
            title={onGenerateRti ? undefined : 'RTI generator not connected'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '8px 14px',
              borderRadius: '6px',
              border: '1px solid var(--border-subtle)',
              background: onGenerateRti ? tint(16) : 'var(--bg-secondary)',
              color: onGenerateRti ? 'var(--text-primary)' : 'var(--text-secondary)',
              fontFamily: 'var(--font-body)',
              fontWeight: 600,
              fontSize: '0.8rem',
              cursor: onGenerateRti ? 'pointer' : 'not-allowed',
              transition: 'var(--theme-transition)',
              flexShrink: 0,
            }}
          >
            <FileText size={14} aria-hidden="true" /> Generate RTI application
          </button>
        ) : (
          <p
            style={{
              margin: 0,
              fontSize: '0.72rem',
              color: 'var(--text-secondary)',
              fontStyle: 'italic',
              flexShrink: 0,
            }}
          >
            RTI application generator unlocks at Tier 3 — Refer for inquiry.
          </p>
        )}
      </div>
    </section>
  );
}
