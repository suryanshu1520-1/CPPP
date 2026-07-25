'use client';

import React, { useState } from 'react';
import { ShieldCheck, Filter, AlertTriangle, FileText, CheckCircle2 } from 'lucide-react';

export type SignalTier = 'tier1' | 'tier2' | 'tier3';

interface SignalTierCardProps {
  tier: SignalTier;
  entityName: string;
  orgId?: string;
  sampleCount?: number;
  coveragePct?: number;
}

export default function SignalTierCard({
  tier = 'tier2',
  entityName,
  orgId,
  sampleCount = 1250,
  coveragePct = 99.0,
}: SignalTierCardProps) {
  const [showRtiModal, setShowRtiModal] = useState(false);

  const tierMeta = {
    tier1: {
      label: 'Tier 1 — Raw & Unfiltered',
      color: '#FF6B6B',
      bgColor: 'rgba(255, 107, 107, 0.12)',
      borderColor: 'rgba(255, 107, 107, 0.3)',
      icon: AlertTriangle,
      desc: 'Raw scraped records without quality gates applied. May contain duplicates or uncorrected values.',
      canGenerateRti: false,
    },
    tier2: {
      label: 'Tier 2 — Filtered & Gated',
      color: '#FFCC00',
      bgColor: 'rgba(255, 204, 0, 0.12)',
      borderColor: 'rgba(255, 204, 0, 0.3)',
      icon: Filter,
      desc: 'Passed CANONICAL_SPEC v1.2 quality gates. Duplicates removed, values normalized, and outliers flagged.',
      canGenerateRti: false,
    },
    tier3: {
      label: 'Tier 3 — Audited & RTI-Ready',
      color: '#00E676',
      bgColor: 'rgba(0, 230, 118, 0.12)',
      borderColor: 'rgba(0, 230, 118, 0.35)',
      icon: ShieldCheck,
      desc: '100% verified against raw archives with >=99% portal reconciliation agreement. Qualified for legal RTI filing.',
      canGenerateRti: true,
    },
  };

  const meta = tierMeta[tier];
  const Icon = meta.icon;

  return (
    <div
      style={{
        borderRadius: '12px',
        padding: '20px',
        border: `1px solid ${meta.borderColor}`,
        background: `linear-gradient(135deg, ${meta.bgColor} 0%, rgba(20, 24, 33, 0.85) 100%)`,
        backdropFilter: 'blur(12px)',
        boxShadow: '0 8px 32px rgba(0, 0, 0, 0.37)',
        color: '#E2E8F0',
        fontFamily: 'Inter, system-ui, sans-serif',
        marginBottom: '20px',
        transition: 'transform 0.2s ease, box-shadow 0.2s ease',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div
            style={{
              padding: '8px',
              borderRadius: '8px',
              background: meta.bgColor,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Icon size={20} style={{ color: meta.color }} />
          </div>
          <div>
            <h4 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: meta.color }}>
              {meta.label}
            </h4>
            <span style={{ fontSize: '0.75rem', color: '#94A3B8' }}>
              {entityName} {orgId ? `(${orgId})` : ''}
            </span>
          </div>
        </div>

        <div
          style={{
            fontSize: '0.8rem',
            padding: '4px 10px',
            borderRadius: '20px',
            background: 'rgba(255, 255, 255, 0.06)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            color: '#CBD5E1',
          }}
        >
          Coverage: <strong>{coveragePct}%</strong>
        </div>
      </div>

      <p style={{ fontSize: '0.85rem', color: '#94A3B8', margin: '0 0 16px 0', lineHeight: 1.5 }}>
        {meta.desc}
      </p>

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: '12px', borderTop: '1px solid rgba(255, 255, 255, 0.08)' }}>
        <span style={{ fontSize: '0.75rem', color: '#64748B' }}>
          Sample size: <strong>{sampleCount.toLocaleString()}</strong> awards
        </span>

        {meta.canGenerateRti ? (
          <button
            onClick={() => setShowRtiModal(true)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              padding: '8px 16px',
              borderRadius: '6px',
              border: 'none',
              background: 'linear-gradient(135deg, #00E676 0%, #00B0FF 100%)',
              color: '#0F172A',
              fontWeight: 600,
              fontSize: '0.8rem',
              cursor: 'pointer',
              boxShadow: '0 4px 14px rgba(0, 230, 118, 0.3)',
              transition: 'all 0.2s ease',
            }}
          >
            <FileText size={14} /> Generate RTI Application
          </button>
        ) : (
          <span style={{ fontSize: '0.75rem', color: '#64748B', fontStyle: 'italic' }}>
            RTI generation requires Tier 3 verification
          </span>
        )}
      </div>

      {showRtiModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0, 0, 0, 0.75)',
            backdropFilter: 'blur(6px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 9999,
          }}
        >
          <div
            style={{
              background: '#1E293B',
              borderRadius: '12px',
              padding: '24px',
              maxWidth: '500px',
              width: '90%',
              border: '1px solid rgba(0, 230, 118, 0.3)',
              boxShadow: '0 20px 50px rgba(0, 0, 0, 0.5)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '16px' }}>
              <CheckCircle2 size={24} style={{ color: '#00E676' }} />
              <h3 style={{ margin: 0, color: '#F8FAFC', fontSize: '1.1rem' }}>RTI Template Generator</h3>
            </div>
            <p style={{ fontSize: '0.85rem', color: '#94A3B8', lineHeight: 1.5, marginBottom: '20px' }}>
              Target Public Authority: <strong>{entityName}</strong><br />
              Generated query under Sec 6(1) Right to Information Act 2005 for audited single-bid awards.
            </p>
            <textarea
              readOnly
              rows={6}
              value={`To,\nThe Public Information Officer (PIO)\n${entityName}\n\nSubject: Request for information under RTI Act 2005 regarding tender single-bid award allocations.\n\nPlease provide copies of bid opening registers, technical evaluation sheets, and approval notes for all single-bid contracts awarded under Org ID ${orgId || 'CENTRAL'}.`}
              style={{
                width: '100%',
                background: '#0F172A',
                border: '1px solid #334155',
                borderRadius: '6px',
                color: '#E2E8F0',
                padding: '10px',
                fontFamily: 'monospace',
                fontSize: '0.8rem',
                marginBottom: '20px',
              }}
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button
                onClick={() => setShowRtiModal(false)}
                style={{
                  padding: '8px 16px',
                  borderRadius: '6px',
                  border: '1px solid #475569',
                  background: 'transparent',
                  color: '#94A3B8',
                  cursor: 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Close
              </button>
              <button
                onClick={() => {
                  navigator.clipboard.writeText(`RTI Request for ${entityName}...`);
                  alert('RTI Template copied to clipboard!');
                  setShowRtiModal(false);
                }}
                style={{
                  padding: '8px 16px',
                  borderRadius: '6px',
                  border: 'none',
                  background: '#00E676',
                  color: '#0F172A',
                  fontWeight: 600,
                  cursor: 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Copy Application Text
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
