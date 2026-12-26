"use client";

import React from 'react';
import styles from '@/components/Dashboard.module.css';

export default function SkipLink({ href = '#main-content', children = 'Skip to main content' }) {
  return (
    <a href={href} className={styles.skipLink}>
      {children}
    </a>
  );
}
