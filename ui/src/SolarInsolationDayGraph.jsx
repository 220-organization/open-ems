import { useState } from 'react';
import './solarInsolationDayGraph.css';

const TICKS = [0, 6, 12, 18, 23];
const timeLabel = hour => `${String(hour).padStart(2, '0')}:00`;

export default function SolarInsolationDayGraph({ hourlyInsolation, day, loading, hintKey, t }) {
  const [selectedHour, setSelectedHour] = useState(null);
  const hours = hourlyInsolation?.hours ?? [];
  if (!hours.length) {
    return (
      <div className="solar-insolation-day-graph__empty" role="status">
        {loading ? t('damLoading') : t(hintKey || 'solarInsolationUnavailable')}
      </div>
    );
  }

  // Keep the 24-hour scale even for partial days. Use station-local time from the API.
  const peak = hours.reduce((best, item) => (item.levelPct > best.levelPct ? item : best));
  const hour = selectedHour ?? hours.find(item => item.isCurrent)?.hour ?? peak.hour;
  const level = hours.find(item => item.hour === hour)?.levelPct;
  const reading = `${timeLabel(hour)} · ${level == null ? '—' : `${level} %`}`;
  const ariaLabel = t(
    day === 'tomorrow' ? 'solarInsolationTomorrowGraphAria' : 'solarInsolationDayGraphAria',
  );

  return (
    <div className="solar-insolation-day-graph" aria-busy={loading}>
      <div className="solar-insolation-day-graph__plot" style={{ '--hour': hour }}>
        <div className="solar-insolation-day-graph__bars" aria-hidden="true">
          {hours.map(item => (
            <span
              key={item.hour}
              className="solar-insolation-day-graph__bar"
              data-selected={item.hour === hour}
              data-current={item.isCurrent}
              style={{ gridColumn: item.hour + 1, height: `${item.levelPct}%` }}
            />
          ))}
        </div>
        <span className="solar-insolation-day-graph__reading" aria-hidden="true">
          {reading}
        </span>
        <input
          type="range"
          min="0"
          max="23"
          value={hour}
          aria-label={ariaLabel}
          aria-valuetext={reading}
          onChange={event => setSelectedHour(event.target.valueAsNumber)}
        />
      </div>
      <div className="solar-insolation-day-graph__axis" aria-hidden="true">
        {TICKS.map(tick => (
          <span key={tick} style={{ gridColumn: tick + 1 }}>
            {timeLabel(tick)}
          </span>
        ))}
      </div>
    </div>
  );
}
