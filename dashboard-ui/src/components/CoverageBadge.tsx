'use client';

import React from 'react';
import { CheckCircle2, AlertTriangle, HelpCircle } from 'lucide-react';

interface CoverageBadgeProps {
  coveragePct: number;
  listingsCount?: number;
  detailsCount?: number;
  showDetails?: boolean;
}

export default function CoverageBadge({
  coveragePct = 99.0,
  listingsCount,
  detailsCount,
  showDetails = true,
}: CoverageBadgeProps) {
  const isHigh = coveragePct >= 80.0;
  const isMedium = coveragePct >= 50.0 && coveragePct < 80.0;

  const statusConfig = isHigh
    ? {
        label: 'Gated & Complete',
        badgeColor: '#00E676',
        badgeBg: 'rgba(0, 230, 118, 0.15)',
        border: 'rgba(0, 230, 118, 0.3)',
        Icon: CheckCircle2,
      }
    : isMedium
    ? {
        label: 'Partial Coverage',
        badgeColor: '#FFCC00',
        badgeBg: 'rgba(255, 204, 0, 0.15)',
        border: 'rgba(255, 204, 0, 0.3)',
        Icon: AlertTriangle,
      }
    : {
        label: 'Low Coverage',
        badgeColor: '#FF5252',
        badgeBg: 'rgba(255, 82, 82, 0.15)',
        border: 'rgba(255, 82, 82, 0.3)',
        Icon: HelpCircle,
      };

  const { label, badgeColor, badgeBg, border, Icon } = statusConfig;

  return (
    <div
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '8px',
        padding: '6px 12px',
        borderRadius: '20px',
        background: badgeBg,
        border: `1px solid ${border}`,
        color: badgeColor,
        fontFamily: 'Inter, system-ui, sans-serif',
        fontSize: '0.8rem',
        fontWeight: 600,
        boxShadow: `0 2px 8px ${badgeBg}`,
      }}
    >
      <Icon size={14} style={{ flexShrink: 0 }} />
      <span>{label}</span>
      <span
        style={{
          background: 'rgba(0, 0, 0, 0.25)',
          padding: '2px 6px',
          borderRadius: '10px',
          fontSize: '0.75rem',
          marginLeft: '2px',
        }}
      >
        {coveragePct.toFixed(1)}%
      </span>

      {showDetails && listingsCount && detailsCount && (
        <span
          title={`Detail Records: ${detailsCount.toLocaleString()} / Listings: ${listingsCount.toLocaleString()}`}
          style={{
            fontSize: '0.7rem',
            color: '#94A3B8',
            fontWeight: 400,
            cursor: 'help',
            borderLeft: '1px solid rgba(255, 255, 255, 0.15)',
            paddingLeft: '6px',
            marginLeft: '2px',
          }}
        >
          ({detailsCount.toLocaleString()} / {listingsCount.toLocaleString()})
        </span>
      )}
    </div>
  );
}
