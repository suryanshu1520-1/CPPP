"use client";

import React from 'react';
import styles from '@/components/Dashboard.module.css';

export default function DepartmentCardButton({
  department,
  contracts,
  formattedValue,
  iriScore,
  onSelect,
}) {
  const displayName =
    department.length > 28 ? `${department.substring(0, 26)}...` : department;

  return (
    <button
      type="button"
      className={styles.deptItem}
      onClick={onSelect}
      title={department}
    >
      <span className={styles.deptItemInfo}>
        <span className={styles.deptItemName}>{displayName}</span>
        <span className={styles.deptItemMeta}>
          Contracts: {contracts.toLocaleString()}
        </span>
      </span>
      <span className={styles.deptItemStats}>
        <span className={`${styles.deptItemValue} numeric`}>
          {formattedValue}
        </span>
        <span className={styles.deptItemIri}>IRI: {iriScore}</span>
      </span>
    </button>
  );
}
