"use client";

import React from 'react';
import { X } from 'lucide-react';
import styles from '@/components/Dashboard.module.css';

export default function FilterChipButton({
  label,
  ariaLabel,
  variant = 'info',
  onRemove,
}) {
  const variantClass =
    variant === 'red'
      ? styles.badgeRed
      : variant === 'amber'
        ? styles.badgeAmber
        : variant === 'green'
          ? styles.badgeGreen
          : styles.badgeInfo;

  return (
    <button
      type="button"
      className={`${styles.badge} ${variantClass} ${styles.filterChipBtn}`}
      aria-label={ariaLabel}
      onClick={onRemove}
    >
      <span>{label}</span>
      <X size={10} aria-hidden="true" className={styles.filterChipIcon} />
    </button>
  );
}
