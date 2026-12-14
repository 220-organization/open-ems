/** Small inline icons for /about (SF Symbols style). */

export function IconBattery({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <rect x="2" y="7" width="18" height="10" rx="2" />
      <path d="M20 10h2v4h-2" />
      <path d="M6 10v4M9.5 10v4M13 10v4" />
    </svg>
  );
}

export function IconBolt({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M13 2 4 14h7l-1 8 9-12h-7l1-8z" strokeLinejoin="round" />
    </svg>
  );
}

export function IconSun({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function IconApi({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M8 12h8M7 8h10M7 16h10" strokeLinecap="round" />
      <rect x="3" y="5" width="18" height="14" rx="3" />
    </svg>
  );
}

export function IconPrice({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M4 19V5M4 19h16" strokeLinecap="round" />
      <path d="M7 15l3.5-4.5 3 2.5L18 7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function IconEv({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6">
      <rect x="3" y="8" width="14" height="9" rx="2" />
      <path d="M17 11h3l1 3v3h-4" strokeLinejoin="round" />
      <circle cx="7.5" cy="17.5" r="1.5" />
      <circle cx="15.5" cy="17.5" r="1.5" />
      <path d="M10 11 8 14h3l-1 3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function IconChevron({ className }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M9 6l6 6-6 6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function IconArrow({ className, direction = "left" }) {
  const flip = direction === "right" ? "scale(-1,1)" : undefined;
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" style={flip ? { transform: flip } : undefined}>
      <path d="M15 6 9 12l6 6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const MAP = {
  battery: IconBattery,
  bolt: IconBolt,
  sun: IconSun,
  api: IconApi,
  price: IconPrice,
  ev: IconEv,
};

export function AboutIcon({ name, className }) {
  const Cmp = MAP[name] || IconApi;
  return <Cmp className={className} />;
}
