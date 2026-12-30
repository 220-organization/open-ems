import { useEffect, useState } from 'react';
import { kyivClockFromUnix } from './commandChartMarkers';
import './hubNewYear.css';

const HOUR_MS = 60 * 60 * 1000;

export function isNewYearSeason(now = Date.now()) {
  const monthDay = kyivClockFromUnix(now / 1000).iso.slice(5);
  return monthDay >= '12-15' || monthDay <= '01-15';
}

export default function HubNewYear() {
  const [visible, setVisible] = useState(isNewYearSeason);

  useEffect(() => {
    // Keep a continuously running display in sync at midnight in Kyiv.
    let timer;
    const sync = () => {
      window.clearTimeout(timer);
      setVisible(isNewYearSeason());
      timer = window.setTimeout(sync, HOUR_MS - (Date.now() % HOUR_MS));
    };
    sync();
    document.addEventListener('visibilitychange', sync);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', sync);
    };
  }, []);

  if (!visible) return null;
  return (
    <svg className="pf-hub-new-year" viewBox="0 0 109 59" aria-hidden="true" focusable="false">
      <g transform="rotate(-16 23 5)">
        <path fill="#de1250" d="M7 3C10-11 9-15 0-13 13-27 30-22 39 3Z" />
        <path
          fill="#ff435f"
          d="M0-13C10-28 29-20 35 1L12 3C16-5 15-12 21-14 14-14 11-8 9-5 10-12 5-15 0-13Z"
        />
        <g fill="#fff" stroke="#c6d6f1" strokeWidth="1.25">
          <circle cx="0" cy="-12" r="6" />
          <path d="M5 4Q4 0 9-1 22-4 38-1C44 0 43 9 37 8 23 6 10 9 9 9Q5 9 5 4Z" />
        </g>
      </g>
      <g fill="currentColor">
        <path d="M60-21Q61-14 68-13 61-12 60-5 59-12 52-13 59-14 60-21ZM19 40Q20 46 26 47 20 48 19 54 18 48 12 47 18 46 19 40Z" />
        <circle cx="43" cy="-9" r="2" />
        <circle cx="73" cy="-3" r="1.8" />
      </g>
      <g
        transform="translate(92 49)"
        fill="none"
        stroke="var(--pf-ice)"
        strokeWidth="2"
        strokeLinecap="round"
      >
        {[0, 60, 120].map(angle => (
          <path key={angle} transform={`rotate(${angle})`} d="M0-9V9M-3-7l3 3 3-3M-3 7l3-3 3 3" />
        ))}
      </g>
    </svg>
  );
}
