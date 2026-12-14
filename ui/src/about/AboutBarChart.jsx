/** Minimal Apple-style SVG bar charts for /about offer section. */

function fmt(n, locale) {
  if (locale === "en") return String(n).replace(".", ".");
  return String(n).replace(".", ",");
}

export function AboutSavingsChart({ months, t, locale }) {
  const max = 90;
  const w = 640;
  const h = 220;
  const plotTop = 28;
  const plotBottom = 170;
  const plotH = plotBottom - plotTop;
  const n = months.length;
  const barW = 40;
  const usable = w - 80;
  const step = usable / n;

  return (
    <div className="about-chart">
      <div className="about-chart__head">
        <h3>{t("aboutChartSavingsTitle")}</h3>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={t("aboutChartSavingsTitle")}>
        {[0, 30, 60, 90].map((tick) => {
          const y = plotBottom - (tick / max) * plotH;
          return (
            <g key={tick}>
              <line x1="40" y1={y} x2={w - 14} y2={y} className="about-chart__grid" />
              <text x="34" y={y + 3} textAnchor="end" className="about-chart__axis">
                {tick}
              </text>
            </g>
          );
        })}
        {months.map((m, i) => {
          const x = 48 + i * step + (step - barW) / 2;
          const barH = (m.value / max) * plotH;
          const y = plotBottom - barH;
          return (
            <g key={m.labelKey}>
              <rect x={x} y={y} width={barW} height={barH} rx="6" className="about-chart__bar" />
              <text x={x + barW / 2} y={y - 8} textAnchor="middle" className="about-chart__value">
                {m.value}
              </text>
              <text x={x + barW / 2} y={plotBottom + 22} textAnchor="middle" className="about-chart__label">
                {t(m.labelKey)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function AboutTariffChart({ months, t, locale }) {
  const max = 16;
  const w = 640;
  const h = 240;
  const plotTop = 24;
  const plotBottom = 180;
  const plotH = plotBottom - plotTop;
  const n = months.length;
  const usable = w - 80;
  const step = usable / n;
  const barW = 26;

  return (
    <div className="about-chart">
      <div className="about-chart__head">
        <h3>{t("aboutChartTariffTitle")}</h3>
        <div className="about-chart__legend">
          <span>
            <i className="about-chart__swatch about-chart__swatch--now" />
            {t("aboutChartNow")}
          </span>
          <span>
            <i className="about-chart__swatch about-chart__swatch--bess" />
            {t("aboutChartBess")}
          </span>
        </div>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={t("aboutChartTariffTitle")}>
        {[0, 4, 8, 12, 16].map((tick) => {
          const y = plotBottom - (tick / max) * plotH;
          return (
            <g key={tick}>
              <line x1="36" y1={y} x2={w - 14} y2={y} className="about-chart__grid" />
              <text x="30" y={y + 3} textAnchor="end" className="about-chart__axis">
                {tick}
              </text>
            </g>
          );
        })}
        {months.map((m, i) => {
          const baseX = 44 + i * step + (step - barW * 2 - 6) / 2;
          const h0 = (m.now / max) * plotH;
          const y0 = plotBottom - h0;
          const h1 = (m.bess / max) * plotH;
          const y1 = plotBottom - h1;
          return (
            <g key={m.labelKey}>
              <rect x={baseX} y={y0} width={barW} height={h0} rx="4" className="about-chart__bar about-chart__bar--now" />
              <text x={baseX + barW / 2} y={y0 - 6} textAnchor="middle" className="about-chart__value about-chart__value--sm">
                {fmt(m.now, locale)}
              </text>
              <rect x={baseX + barW + 6} y={y1} width={barW} height={h1} rx="4" className="about-chart__bar" />
              <text
                x={baseX + barW + 6 + barW / 2}
                y={y1 - 6}
                textAnchor="middle"
                className="about-chart__value about-chart__value--sm"
              >
                {fmt(m.bess, locale)}
              </text>
              <text
                x={baseX + barW + 3}
                y={plotBottom + 22}
                textAnchor="middle"
                className="about-chart__label"
              >
                {t(m.labelKey)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
