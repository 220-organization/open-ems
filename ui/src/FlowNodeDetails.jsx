import { useEffect, useRef } from 'react';
import './flowNodeDetails.css';

export default function FlowNodeDetails({
  kind,
  icon,
  title,
  updatedAt,
  powerLabel,
  power,
  detailLabel,
  detail,
  detailTitle,
  actionHref,
  onClose,
  t,
  children,
}) {
  const closeRef = useRef(null);

  useEffect(() => {
    const trigger = document.activeElement;
    closeRef.current?.focus({ preventScroll: true });
    return () => trigger?.focus({ preventScroll: true });
  }, []);

  return (
    <div className={`pf-details pf-details--${kind}`}>
      <header className="pf-details__header">
        <div className="pf-details__icon">{icon}</div>
        <div>
          <h2>{title}</h2>
          {updatedAt}
        </div>
        <button
          ref={closeRef}
          type="button"
          className="pf-details__close"
          onClick={onClose}
          aria-label={t('sharePageModalClose')}
        >
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
            <path d="M5 5l10 10M15 5 5 15" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
        </button>
      </header>
      <dl className="pf-details__metrics">
        <div>
          <dt>{powerLabel || t('flowPowerNow')}</dt>
          <dd>{power}</dd>
        </div>
        {detail != null && detail !== '' && (
          <div title={detailTitle}>
            <dt>{detailLabel}</dt>
            <dd>{detail}</dd>
          </div>
        )}
      </dl>
      {children}
      {actionHref && (
        <a className="pf-details__action" href={actionHref} target="_blank" rel="noopener noreferrer">
          {t('flowOpenEvStation')}
          <svg width="19" height="19" viewBox="0 0 20 20" fill="none" aria-hidden="true">
            <path
              d="M5 15 15 5M5 5h10v10"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </a>
      )}
    </div>
  );
}
