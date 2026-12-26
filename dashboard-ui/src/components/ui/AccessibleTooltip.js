"use client";

import React, { useState, useId, useRef, useEffect, useCallback } from 'react';
import { HelpCircle } from 'lucide-react';
import styles from '@/components/Dashboard.module.css';

export default function AccessibleTooltip({
  title,
  text,
  label,
  iconSize = 14,
  className = '',
}) {
  const [isOpen, setIsOpen] = useState(false);
  const tooltipId = useId();
  const containerRef = useRef(null);
  const closeTimerRef = useRef(null);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const openTooltip = useCallback(() => {
    clearCloseTimer();
    setIsOpen(true);
  }, [clearCloseTimer]);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = setTimeout(() => {
      setIsOpen(false);
    }, 100);
  }, [clearCloseTimer]);

  const closeImmediately = useCallback(() => {
    clearCloseTimer();
    setIsOpen(false);
  }, [clearCloseTimer]);

  useEffect(() => {
    return () => clearCloseTimer();
  }, [clearCloseTimer]);

  useEffect(() => {
    if (!isOpen) return undefined;

    const handleGlobalKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        closeImmediately();
      }
    };

    document.addEventListener('keydown', handleGlobalKeyDown);
    return () => {
      document.removeEventListener('keydown', handleGlobalKeyDown);
    };
  }, [isOpen, closeImmediately]);

  const handleBlur = (event) => {
    if (!containerRef.current?.contains(event.relatedTarget)) {
      closeImmediately();
    }
  };

  const handleKeyDown = (event) => {
    if (event.key === 'Escape' && isOpen) {
      event.preventDefault();
      event.stopPropagation();
      closeImmediately();
    }
  };

  return (
    <span
      ref={containerRef}
      className={`${styles.tooltipContainer} ${className}`.trim()}
      onMouseEnter={openTooltip}
      onMouseLeave={scheduleClose}
      onBlur={handleBlur}
      onKeyDown={handleKeyDown}
    >
      <button
        type="button"
        className={styles.tooltipTriggerBtn}
        aria-label={label || `More information about ${title}`}
        aria-describedby={isOpen ? tooltipId : undefined}
        onFocus={openTooltip}
        onClick={() => setIsOpen((prev) => !prev)}
      >
        <HelpCircle size={iconSize} aria-hidden="true" />
      </button>
      {isOpen && (
        <span
          id={tooltipId}
          role="tooltip"
          className={styles.tooltipPopoverActive}
          onMouseEnter={openTooltip}
          onMouseLeave={scheduleClose}
        >
          <span className={styles.tooltipTitle}>{title}</span>
          <span className={styles.tooltipText}>{text}</span>
        </span>
      )}
    </span>
  );
}
