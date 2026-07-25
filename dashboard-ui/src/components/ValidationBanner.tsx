'use client';

import { useSyncExternalStore } from 'react';
import { AlertTriangle, X } from 'lucide-react';

// Session-scoped dismissal: sessionStorage clears when the browser tab/session
// ends, so the banner reappears on session change per charter T0.1.
const DISMISS_KEY = 'tt-revalidation-banner-dismissed';

// Build-time config flag for the Phase 4 cutover. Banner is ON unless the env
// explicitly disables it: NEXT_PUBLIC_METRICS_REVALIDATION_BANNER=false
const FLAG = (process.env.NEXT_PUBLIC_METRICS_REVALIDATION_BANNER ?? 'true').toLowerCase();
const ENABLED = FLAG !== 'false' && FLAG !== '0' && FLAG !== 'off';

let listeners: Array<() => void> = [];

function subscribe(listener: () => void) {
  listeners.push(listener);
  return () => {
    listeners = listeners.filter((l) => l !== listener);
  };
}

function dismiss() {
  sessionStorage.setItem(DISMISS_KEY, '1');
  listeners.forEach((l) => l());
}

const isDismissed = () => sessionStorage.getItem(DISMISS_KEY) === '1';
// Server snapshot: dismissed, so SSR emits no banner and the client shows it
// after hydration without a mismatch.
const serverIsDismissed = () => true;

interface ValidationBannerProps {
  /** True when the current surface shows computed metrics (IRI, HHI, delays,
   *  windows, scorecards). Raw search/browse surfaces pass false. */
  active: boolean;
}

export default function ValidationBanner({ active }: ValidationBannerProps) {
  const dismissed = useSyncExternalStore(subscribe, isDismissed, serverIsDismissed);

  if (!ENABLED || !active || dismissed) return null;

  const riskMedium = 'var(--color-risk-medium, #FFCC00)';

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '10px',
        padding: '10px 16px',
        marginBottom: '20px',
        borderRadius: '8px',
        border: '1px solid var(--border-subtle)',
        borderLeft: `3px solid ${riskMedium}`,
        background: `color-mix(in srgb, ${riskMedium} 14%, var(--bg-card))`,
        color: 'var(--text-primary)',
        fontFamily: 'var(--font-body)',
        fontSize: '0.85rem',
        lineHeight: 1.4,
      }}
    >
      <AlertTriangle size={16} style={{ color: riskMedium, flexShrink: 0 }} />
      <span style={{ flex: 1 }}>
        <strong>Metrics under re-validation — figures may change.</strong>{' '}
        <a
          href="/methodology"
          style={{ color: 'var(--accent-blue)', textDecoration: 'underline' }}
        >
          See methodology
        </a>
      </span>
      <button
        onClick={dismiss}
        aria-label="Dismiss re-validation notice"
        title="Dismiss for this session"
        style={{
          background: 'none',
          border: 'none',
          cursor: 'pointer',
          color: 'var(--text-muted)',
          padding: '2px',
          display: 'flex',
          alignItems: 'center',
        }}
      >
        <X size={16} />
      </button>
    </div>
  );
}
