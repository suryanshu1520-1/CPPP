import { CircleCheck, Info, TriangleAlert, CircleAlert, type LucideIcon } from 'lucide-react';

/**
 * Coverage badge — DATA_READINESS_CHARTER.md T5.2 ("Data covers 92% of this org's awards,
 * 2012-2026"). Discloses detail coverage for a slice so a reader never reads a metric
 * without knowing how much of the underlying data it rests on.
 *
 * States:
 *   >= 95%      "Comprehensive coverage"
 *   80% - <95%  "Moderate coverage"
 *   < 80%       "Partial coverage — interpret with caution"
 *   unknown     "Coverage unknown" + insufficient-data note
 *
 * The serving-layer coverage table has NO year column yet, so `yearRange` is expected to be
 * undefined in current wiring — the range is simply omitted, never printed as "undefined".
 */

/** Inclusive year span the coverage figure was computed over. */
export interface CoverageYearRange {
  from: number;
  to: number;
}

export interface CoverageBadgeProps {
  /** Detail coverage percentage, 0-100. Missing/non-finite => "Coverage unknown" state. */
  coveragePct?: number | null;
  /**
   * Inclusive year span behind the figure. Omit (or pass null) when unavailable — the
   * coverage table has no year column today, so this is the expected default.
   */
  yearRange?: CoverageYearRange | null;
  /** Listing-level record count, for the "(details / listings)" detail. */
  listingsCount?: number | null;
  /** Detail-level record count, for the "(details / listings)" detail. */
  detailsCount?: number | null;
  /** Show the raw "(details / listings)" counts when both are present. Default true. */
  showCounts?: boolean;
  className?: string;
}

const INT_FORMAT = new Intl.NumberFormat('en-IN');

const isFiniteNumber = (v: unknown): v is number =>
  typeof v === 'number' && Number.isFinite(v);

const isYear = (v: unknown): v is number =>
  isFiniteNumber(v) && Number.isInteger(v) && v >= 1900 && v <= 2200;

/**
 * Display percentage to 1dp, rounding DOWN. Rounding to nearest would let 94.99% print as
 * "95.0%" while the state stays "Moderate coverage" (the >=95% rule is evaluated on the true
 * value), producing a badge that contradicts itself. Flooring also means a coverage figure is
 * never overstated. The epsilon absorbs float representation error so 8.7 does not print 8.6.
 */
const formatPct = (pct: number): string => (Math.floor(pct * 10 + 1e-9) / 10).toFixed(1);

interface CoverageState {
  label: string;
  accent: string;
  Icon: LucideIcon;
}

function resolveState(pct: number): CoverageState {
  if (pct >= 95) {
    return {
      label: 'Comprehensive coverage',
      accent: 'var(--color-risk-baseline, #2563EB)',
      Icon: CircleCheck,
    };
  }
  if (pct >= 80) {
    return {
      label: 'Moderate coverage',
      accent: 'var(--color-risk-medium, #D97706)',
      Icon: Info,
    };
  }
  return {
    label: 'Partial coverage — interpret with caution',
    accent: 'var(--color-risk-catastrophic, #D90429)',
    Icon: TriangleAlert,
  };
}

const UNKNOWN_STATE: CoverageState = {
  label: 'Coverage unknown',
  accent: 'var(--text-secondary, #4B5563)',
  Icon: CircleAlert,
};

/** Renders "2012–2026", or "2019" when the span is a single year, or null when unusable. */
function formatYearRange(range: CoverageYearRange | null | undefined): string | null {
  if (!range || !isYear(range.from) || !isYear(range.to)) return null;
  const lo = Math.min(range.from, range.to);
  const hi = Math.max(range.from, range.to);
  return lo === hi ? String(lo) : `${lo}–${hi}`;
}

export default function CoverageBadge({
  coveragePct = null,
  yearRange = null,
  listingsCount = null,
  detailsCount = null,
  showCounts = true,
  className,
}: CoverageBadgeProps) {
  const known = isFiniteNumber(coveragePct);
  const pct = known ? Math.min(100, Math.max(0, coveragePct)) : null;
  const { label, accent, Icon } = pct === null ? UNKNOWN_STATE : resolveState(pct);

  const pctText = pct === null ? null : `${formatPct(pct)}%`;
  const years = formatYearRange(yearRange);

  // Guard with isFiniteNumber, not truthiness — a genuine 0 count must still render.
  const hasCounts =
    showCounts && isFiniteNumber(detailsCount) && isFiniteNumber(listingsCount);
  const countsText = hasCounts
    ? `${INT_FORMAT.format(Math.max(0, Math.round(detailsCount)))} / ${INT_FORMAT.format(
        Math.max(0, Math.round(listingsCount)),
      )}`
    : null;

  // Single coherent announcement; every visible fact is restated here because the
  // badge is exposed to assistive tech as one image-like unit.
  const ariaLabel = [
    `Coverage status: ${label}.`,
    pctText ? `Data covers ${pctText} of awards${years ? `, ${years.replace('–', ' to ')}` : ''}.` : null,
    pctText ? null : 'Insufficient data to compute coverage for this slice.',
    countsText ? `${countsText.replace(' / ', ' detail records of ')} listings.` : null,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <span
      className={className}
      role="img"
      aria-label={ariaLabel}
      style={{
        boxSizing: 'border-box',
        display: 'inline-flex',
        alignItems: 'center',
        gap: '7px',
        maxWidth: '100%',
        padding: '5px 12px',
        borderRadius: '20px',
        background: `color-mix(in srgb, ${accent} 12%, var(--bg-card))`,
        border: '1px solid var(--border-subtle)',
        color: 'var(--text-primary)',
        fontFamily: 'var(--font-body)',
        fontSize: '0.78rem',
        fontWeight: 600,
        lineHeight: 1.4,
        transition: 'var(--theme-transition)',
      }}
    >
      <Icon size={14} aria-hidden="true" style={{ color: accent, flexShrink: 0 }} />

      {/* Text always carries the meaning — colour is never the sole signal. */}
      <span>{label}</span>

      {pctText && (
        <span
          style={{
            fontFamily: 'var(--font-mono)',
            fontWeight: 600,
            padding: '1px 7px',
            borderRadius: '10px',
            background: 'var(--bg-secondary)',
            color: 'var(--text-primary)',
            flexShrink: 0,
          }}
        >
          {pctText}
        </span>
      )}

      {/* Omitted entirely when the coverage table yields no year span. */}
      {years && (
        <span
          style={{
            fontFamily: 'var(--font-mono)',
            fontWeight: 400,
            color: 'var(--text-secondary)',
            flexShrink: 0,
          }}
        >
          {years}
        </span>
      )}

      {!pctText && (
        <span style={{ fontWeight: 400, color: 'var(--text-secondary)' }}>insufficient data</span>
      )}

      {countsText && (
        <span
          style={{
            fontFamily: 'var(--font-mono)',
            fontSize: '0.72rem',
            fontWeight: 400,
            color: 'var(--text-secondary)',
            borderLeft: '1px solid var(--border-subtle)',
            paddingLeft: '7px',
            flexShrink: 0,
          }}
        >
          {countsText}
        </span>
      )}
    </span>
  );
}
