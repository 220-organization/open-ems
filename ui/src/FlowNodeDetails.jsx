import { useEffect, useRef } from 'react';
import './flowNodeDetails.css';

function Reading({ value }) {
  // Keep the localized digits intact, including nonbreaking thousands separators.
  const parts = typeof value === 'string' && value.match(/^([\d.,\s]+)\s(\S+)$/u);
  if (!parts) {
    return <dd className={typeof value === 'number' ? undefined : 'pf-details__status'}>{value}</dd>;
  }
  return (
    <dd>
      {parts[1]} <span className="pf-details__unit">{parts[2]}</span>
    </dd>
  );
}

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
  actionLabel,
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
          <Reading value={power} />
        </div>
        {detail != null && detail !== '' && (
          <div title={detailTitle}>
            <dt>{detailLabel}</dt>
            <Reading value={detail} />
          </div>
        )}
      </dl>
      {children}
      {actionHref && (
        <a className="pf-details__action" href={actionHref} target="_blank" rel="noopener noreferrer">
          {actionLabel}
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
