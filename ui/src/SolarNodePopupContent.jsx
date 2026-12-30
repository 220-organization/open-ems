import { useState } from 'react';
import FlowNodeDetails from './FlowNodeDetails';
import { useSolarInsolationHourly } from './hooks/useSolarInsolationHourly';
import PowerFlowIcon from './PowerFlowIcon';
import SolarInsolationDayGraph from './SolarInsolationDayGraph';
import './solarNodePopup.css';

function formatInsolationPct(value) {
  return value == null || !Number.isFinite(Number(value)) ? '—' : `${Math.round(Number(value))} %`;
}

export default function SolarNodePopupContent({
  deviceSn,
  solarForecast,
  power,
  solarForecastIconAria,
  updatedAt,
  onClose,
  lcoeLine,
  t,
}) {
  const [selectedDay, setSelectedDay] = useState('today');
  const { todayHourlyInsolation, tomorrowHourlyInsolation, loading } = useSolarInsolationHourly(deviceSn);
  const days = [
    { id: 'today', label: t('solarInsolationTodayLabel'), pct: solarForecast?.todayPct },
    { id: 'tomorrow', label: t('solarInsolationTomorrowLabel'), pct: solarForecast?.tomorrowPct },
  ];

  return (
    <FlowNodeDetails
      kind="solar"
      title={t('nodeSolar')}
      icon={
        <span
          role={solarForecastIconAria ? 'img' : undefined}
          aria-label={solarForecastIconAria}
          title={solarForecastIconAria}
        >
          <PowerFlowIcon name={solarForecast?.todayCloudy ? 'cloudy' : 'solar'} />
        </span>
      }
      updatedAt={updatedAt}
      onClose={onClose}
      power={power}
      detailLabel={t('solarCostEstimate')}
      detail={lcoeLine}
      detailTitle={t('lcoeSolarMetaTitle')}
      t={t}
    >
      {deviceSn ? (
        <section className="pf-solar-popup__forecast">
          <h3>{t('solarForecastTitle')}</h3>
          <div className="pf-solar-popup__days" role="group" aria-label={t('solarInsolationForecast')}>
            {days.map(({ id, label, pct }) => (
              <button
                key={id}
                type="button"
                aria-pressed={selectedDay === id}
                className="pf-solar-popup__day"
                onClick={() => setSelectedDay(id)}
              >
                <span>{label}</span>
                <strong>{solarForecast?.loading ? '…' : formatInsolationPct(pct)}</strong>
              </button>
            ))}
          </div>
          <SolarInsolationDayGraph
            key={selectedDay}
            hourlyInsolation={selectedDay === 'today' ? todayHourlyInsolation : tomorrowHourlyInsolation}
            day={selectedDay}
            loading={loading}
            hintKey={solarForecast?.hintKey}
            t={t}
          />
        </section>
      ) : solarForecast?.hintKey ? (
        <p className="pf-solar-popup__hint">{t(solarForecast.hintKey)}</p>
      ) : null}
    </FlowNodeDetails>
  );
}
