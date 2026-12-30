const shapes = {
  solar: (
    <>
      <circle cx="12" cy="12" r="4.5" />
      <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" />
    </>
  ),
  cloudy: (
    <path d="M5 15a5 5 0 1 1 8-6M9 2v1M2 5l1 1m13-1-1 1M1 11h1m7 10a3.5 3.5 0 0 1 0-7 5 5 0 0 1 9.8.8A3.1 3.1 0 0 1 19 21Z" />
  ),
  grid: <path d="M13.5 2 4 14h7.5L10.5 22 20 10h-7.5Z" />,
  load: <path d="M3 10 12 3l9 7v10H15v-7H9v7H3Z" />,
  battery: <path d="M2 6.5h17v11H2zM22 10v4M5.5 10v4M9 10v4m3.5-4v4" />,
  charging: (
    <path d="M6 6.5H2v11h5m8-11h4v11h-5m8-7.5v4M12 4l-5 9h6l-3 7 6-10h-6" />
  ),
  wind: (
    <>
      <circle cx="12" cy="9" r="1.4" />
      <path d="M12 9V3.2M12 9l5.2 3M12 9 6.8 12M12 10.4V21M8 21h8" />
    </>
  ),
  refresh: <path d="M20 5v5h-5m5 0a8 8 0 1 0-.8 5" />,
};

export default function PowerFlowIcon({ name }) {
  return (
    <svg
      className={`pf-symbol pf-symbol--${name}`}
      viewBox="0 0 24 24"
      width="1em"
      height="1em"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {shapes[name]}
    </svg>
  );
}
