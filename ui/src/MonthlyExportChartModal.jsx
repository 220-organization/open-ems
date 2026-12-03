import { useEffect, useId, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useTheme } from "./useTheme";
import { useMinWidth } from "./useMinWidth";

/** Same breakpoint as monthly retail tariff chart. */
const MONTHLY_EXPORT_CHART_WIDE_MIN_PX = 721;

function formatMonthXLabel(monthLabel, bcp47) {
  const raw = String(monthLabel || "").trim();
  const m = /^(\d{4})-(\d{2})$/.exec(raw);
  if (!m) return raw;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  if (!Number.isFinite(y) || mo < 1 || mo > 12) return raw;
  try {
    const short = new Intl.DateTimeFormat(bcp47, {
      month: "short",
      timeZone: "UTC",
    }).format(new Date(Date.UTC(y, mo - 1, 15, 12, 0, 0)));
    return short.length ? short.charAt(0).toUpperCase() + short.slice(1) : raw;
  } catch {
    return raw;
  }
}

function formatNum(value, bcp47, fractionDigits) {
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  try {
    return new Intl.NumberFormat(bcp47, {
      minimumFractionDigits: fractionDigits,
      maximumFractionDigits: fractionDigits,
    }).format(n);
  } catch {
    return n.toFixed(fractionDigits);
  }
}

function buildChartRows(bars, bcp47) {
  return (bars || []).map((b, i) => {
    const kwh =
      typeof b.exportKwh === "number" ? b.exportKwh : Number(b.exportKwh);
    const uah =
      typeof b.exportRevenueUah === "number"
        ? b.exportRevenueUah
        : Number(b.exportRevenueUah);
    const exportKwh = Number.isFinite(kwh) ? kwh : 0;
    const exportRevenueUah = Number.isFinite(uah) ? uah : 0;
    return {
      barKey: `${b.monthLabel}-${i}`,
      xLabel: formatMonthXLabel(b.monthLabel, bcp47),
      monthLabel: b.monthLabel,
      exportKwh,
      exportRevenueUah,
      kwhTop: formatNum(exportKwh, bcp47, exportKwh >= 100 ? 0 : 1),
      uahTop: formatNum(
        exportRevenueUah,
        bcp47,
        exportRevenueUah >= 100 ? 0 : 1,
      ),
      partialMonth: Boolean(b.partialMonth),
    };
  });
}

function rowFromLabelProps(rows, index, payload) {
  if (index != null && rows?.[index]) return rows[index];
  const key = payload?.barKey;
  if (!key || !Array.isArray(rows)) return null;
  return rows.find((r) => r.barKey === key) || null;
}

function BarValueLabel({
  x,
  y,
  width,
  height,
  index,
  payload,
  rows,
  textKey,
  fill,
  rowLayout,
}) {
  const row = rowFromLabelProps(rows, index, payload);
  const text = row?.[textKey];
  if (row == null || x == null || y == null || !text) return null;
  if (!rowLayout) {
    if (width == null) return null;
    const cx = Number(x) + Number(width) / 2;
    return (
      <g className="pf-monthly-rates-bar-label">
        <text
          x={cx}
          y={Number(y) - 6}
          textAnchor="middle"
          fill={fill}
          fontSize={11}
          fontWeight={700}
        >
          {text}
        </text>
      </g>
    );
  }
  if (height == null) return null;
  const cy = Number(y) + Number(height) / 2;
  return (
    <g className="pf-monthly-rates-bar-label">
      <text
        x={Number(x) + Number(width || 0) + 8}
        y={cy}
        dominantBaseline="middle"
        textAnchor="start"
        fill={fill}
        fontSize={11}
        fontWeight={700}
      >
        {text}
      </text>
    </g>
  );
}

/**
 * Monthly grid export: two bars per month (kWh + DAM revenue UAH), tariff-chart layout.
 */
export default function MonthlyExportChartModal({
  open,
  onClose,
  fetchUrl,
  bcp47,
  t,
  isDark,
}) {
  const { resolvedIsDark } = useTheme(isDark);
  const [status, setStatus] = useState("idle");
  const [rows, setRows] = useState([]);

  useEffect(() => {
    if (!open) {
      setStatus("idle");
      setRows([]);
      return undefined;
    }
    let cancelled = false;
    (async () => {
      setStatus("loading");
      setRows([]);
      try {
        const r = await fetch(fetchUrl, { cache: "no-store" });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (!r.ok || !data.ok) {
          setStatus("error");
          return;
        }
        const bars = (Array.isArray(data.bars) ? data.bars : []).filter((b) => {
          const kwh = Number(b.exportKwh);
          const uah = Number(b.exportRevenueUah);
          return (
            (Number.isFinite(kwh) && kwh > 1e-9) ||
            (Number.isFinite(uah) && uah > 1e-9)
          );
        });
        setRows(buildChartRows(bars, bcp47));
        setStatus("ready");
      } catch {
        if (!cancelled) setStatus("error");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, fetchUrl, bcp47]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const kwhGradId = useId().replace(/:/g, "_");
  const uahGradId = useId().replace(/:/g, "_");
  const wideLayout = useMinWidth(MONTHLY_EXPORT_CHART_WIDE_MIN_PX);
  const chartWidth = useMemo(
    () => Math.max(560, rows.length * 140),
    [rows.length],
  );
  const palette = useMemo(
    () =>
      resolvedIsDark
        ? {
            kwhTop: "#c100b9",
            kwhBottom: "#6e00d4",
            uahTop: "#4ade80",
            uahBottom: "#16a34a",
            grid: "#3d3d3d",
            axisTick: "#a0a0a0",
            axisLabel: "#fafafa",
            barStroke: "rgba(255, 255, 255, 0.14)",
          }
        : {
            kwhTop: "#ff4da9",
            kwhBottom: "#8b31ff",
            uahTop: "#22c55e",
            uahBottom: "#15803d",
            grid: "rgba(120, 85, 145, 0.28)",
            axisTick: "#6b587b",
            axisLabel: "#4b2f63",
            barStroke: "rgba(193, 0, 185, 0.16)",
          },
    [resolvedIsDark],
  );

  if (!open || typeof document === "undefined") return null;

  const rowLayout = !wideLayout;
  const chartHeight = rowLayout ? rows.length * 92 + 88 : 480;
  const axisTick = { fill: palette.axisTick, fontSize: 12, fontWeight: 600 };
  const title = t("powerFlowMonthlyExportChartTitle");

  const node = (
    <div
      className="pf-messenger-scrim pf-messenger-scrim--220km"
      role="presentation"
      onClick={onClose}
    >
      <div
        className={`pf-messenger-dialog pf-peak-hourly-chart-dialog pf-monthly-rates-chart-dialog${
          rowLayout ? "" : " pf-monthly-rates-chart-dialog--wide"
        }`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-monthly-export-chart-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pf-peak-hourly-chart-panel pf-monthly-rates-chart-panel">
          <div className="pf-peak-hourly-chart-head pf-monthly-rates-chart-head">
            <div className="pf-monthly-rates-chart-head-text">
              <h2
                id="pf-monthly-export-chart-title"
                className="pf-peak-hourly-chart-title pf-monthly-rates-chart-title"
              >
                {title}
              </h2>
            </div>
            <button
              type="button"
              className="pf-peak-hourly-chart-close pf-monthly-rates-chart-close"
              onClick={onClose}
              aria-label={t("powerFlowMonthlyExportChartCloseAria")}
            >
              {t("powerFlowPeakHourlyChartClose")}
            </button>
          </div>
          {status === "loading" ? (
            <p className="pf-peak-hourly-chart-status pf-monthly-rates-chart-status">
              {t("powerFlowPeakHourlyChartLoading")}
            </p>
          ) : null}
          {status === "error" ? (
            <p className="pf-peak-hourly-chart-status pf-peak-hourly-chart-status--error pf-monthly-rates-chart-status">
              {t("powerFlowMonthlyExportChartError")}
            </p>
          ) : null}
          {status === "ready" && rows.length === 0 ? (
            <p className="pf-peak-hourly-chart-status pf-monthly-rates-chart-status">
              {t("powerFlowMonthlyExportChartEmpty")}
            </p>
          ) : null}
          {status === "ready" && rows.length > 0 ? (
            <div
              className={`pf-peak-hourly-chart-scroll pf-monthly-rates-chart-scroll${
                rowLayout ? " pf-monthly-rates-chart-scroll--rows" : ""
              }`}
            >
              <div
                className={`pf-peak-hourly-chart-inner pf-monthly-rates-chart-inner${
                  rowLayout ? " pf-monthly-rates-chart-inner--rows" : ""
                }`}
                style={rowLayout ? undefined : { minWidth: chartWidth }}
              >
                <ResponsiveContainer width="100%" height={chartHeight}>
                  <BarChart
                    data={rows}
                    layout={rowLayout ? "vertical" : "horizontal"}
                    barCategoryGap={rowLayout ? "18%" : "10%"}
                    barGap={rowLayout ? 6 : 12}
                    margin={
                      rowLayout
                        ? { top: 8, right: 88, left: 4, bottom: 36 }
                        : { top: 36, right: 56, left: 8, bottom: 36 }
                    }
                  >
                    <defs>
                      <linearGradient
                        id={kwhGradId}
                        x1="0"
                        y1="0"
                        x2={rowLayout ? 1 : 0}
                        y2={rowLayout ? 0 : 1}
                      >
                        <stop
                          offset="0%"
                          stopColor={
                            rowLayout ? palette.kwhBottom : palette.kwhTop
                          }
                        />
                        <stop
                          offset="100%"
                          stopColor={
                            rowLayout ? palette.kwhTop : palette.kwhBottom
                          }
                        />
                      </linearGradient>
                      <linearGradient
                        id={uahGradId}
                        x1="0"
                        y1="0"
                        x2={rowLayout ? 1 : 0}
                        y2={rowLayout ? 0 : 1}
                      >
                        <stop
                          offset="0%"
                          stopColor={
                            rowLayout ? palette.uahBottom : palette.uahTop
                          }
                        />
                        <stop
                          offset="100%"
                          stopColor={
                            rowLayout ? palette.uahTop : palette.uahBottom
                          }
                        />
                      </linearGradient>
                    </defs>
                    <CartesianGrid
                      stroke={palette.grid}
                      strokeDasharray="3 3"
                      vertical={rowLayout}
                      horizontal
                    />
                    {rowLayout ? (
                      <>
                        <XAxis
                          xAxisId="kwh"
                          type="number"
                          domain={[0, "auto"]}
                          tick={axisTick}
                          tickFormatter={(v) => {
                            const n = Number(v);
                            return Number.isFinite(n)
                              ? n >= 100
                                ? String(Math.round(n))
                                : n.toFixed(1)
                              : String(v);
                          }}
                        />
                        <XAxis
                          xAxisId="uah"
                          type="number"
                          orientation="top"
                          domain={[0, "auto"]}
                          tick={axisTick}
                          tickFormatter={(v) => {
                            const n = Number(v);
                            return Number.isFinite(n)
                              ? n >= 100
                                ? String(Math.round(n))
                                : n.toFixed(1)
                              : String(v);
                          }}
                        />
                        <YAxis
                          type="category"
                          dataKey="xLabel"
                          width={72}
                          interval={0}
                          tick={axisTick}
                        />
                      </>
                    ) : (
                      <>
                        <XAxis dataKey="xLabel" interval={0} tick={axisTick} />
                        <YAxis
                          yAxisId="kwh"
                          domain={[0, "auto"]}
                          width={52}
                          tick={axisTick}
                          tickFormatter={(v) => {
                            const n = Number(v);
                            return Number.isFinite(n)
                              ? n >= 100
                                ? String(Math.round(n))
                                : n.toFixed(1)
                              : String(v);
                          }}
                          label={{
                            value: t("powerFlowPeakHourlyChartYAxis"),
                            angle: -90,
                            position: "insideLeft",
                            fill: palette.axisLabel,
                            fontSize: 13,
                            fontWeight: 700,
                          }}
                        />
                        <YAxis
                          yAxisId="uah"
                          orientation="right"
                          domain={[0, "auto"]}
                          width={52}
                          tick={axisTick}
                          tickFormatter={(v) => {
                            const n = Number(v);
                            return Number.isFinite(n)
                              ? n >= 100
                                ? String(Math.round(n))
                                : n.toFixed(1)
                              : String(v);
                          }}
                          label={{
                            value: t("powerFlowPeakHourlyChartYAxisUah"),
                            angle: 90,
                            position: "insideRight",
                            fill: palette.axisLabel,
                            fontSize: 13,
                            fontWeight: 700,
                          }}
                        />
                      </>
                    )}
                    <Legend
                      verticalAlign="bottom"
                      wrapperStyle={{
                        fontSize: 13,
                        fontWeight: 600,
                        paddingTop: 4,
                      }}
                      formatter={(value) =>
                        value === "exportKwh"
                          ? t("powerFlowMonthlyExportChartLegendKwh")
                          : t("powerFlowMonthlyExportChartLegendUah")
                      }
                    />
                    <Tooltip
                      wrapperStyle={{ outline: "none" }}
                      contentStyle={{
                        background: "transparent",
                        border: "none",
                        boxShadow: "none",
                        padding: 0,
                      }}
                      content={({ active, payload: tipPayload }) => {
                        if (!active || !tipPayload?.length) return null;
                        const p = tipPayload[0].payload;
                        const kwhStr = formatNum(p.exportKwh, bcp47, 2) || "—";
                        const uahStr =
                          formatNum(p.exportRevenueUah, bcp47, 2) || "—";
                        return (
                          <div className="pf-peak-hourly-chart-tooltip">
                            <div className="pf-peak-hourly-chart-tooltip__line">
                              {p.xLabel}
                            </div>
                            <div className="pf-peak-hourly-chart-tooltip__line">
                              {t("powerFlowMonthlyExportChartTooltipKwh")}:{" "}
                              {kwhStr} {t("powerFlowPeakHourlyChartYAxis")}
                            </div>
                            <div className="pf-peak-hourly-chart-tooltip__line">
                              {t("powerFlowMonthlyExportChartTooltipUah")}:{" "}
                              {uahStr} {t("roiValueUahUnit")}
                            </div>
                            {p.partialMonth ? (
                              <div className="pf-peak-hourly-chart-tooltip__line">
                                {t("powerFlowMonthlyRatesChartTooltipMtd")}
                              </div>
                            ) : null}
                          </div>
                        );
                      }}
                    />
                    <Bar
                      name="exportKwh"
                      dataKey="exportKwh"
                      yAxisId={rowLayout ? undefined : "kwh"}
                      xAxisId={rowLayout ? "kwh" : undefined}
                      fill={`url(#${kwhGradId})`}
                      radius={rowLayout ? [0, 10, 10, 0] : [12, 12, 0, 0]}
                      barSize={rowLayout ? 12 : undefined}
                      maxBarSize={rowLayout ? 14 : 56}
                      stroke={palette.barStroke}
                      strokeWidth={0.5}
                      isAnimationActive={false}
                    >
                      <LabelList
                        content={(props) => (
                          <BarValueLabel
                            {...props}
                            rows={rows}
                            textKey="kwhTop"
                            fill={palette.axisLabel}
                            rowLayout={rowLayout}
                          />
                        )}
                      />
                    </Bar>
                    <Bar
                      name="exportRevenueUah"
                      dataKey="exportRevenueUah"
                      yAxisId={rowLayout ? undefined : "uah"}
                      xAxisId={rowLayout ? "uah" : undefined}
                      fill={`url(#${uahGradId})`}
                      radius={rowLayout ? [0, 10, 10, 0] : [12, 12, 0, 0]}
                      barSize={rowLayout ? 12 : undefined}
                      maxBarSize={rowLayout ? 14 : 56}
                      stroke={palette.barStroke}
                      strokeWidth={0.5}
                      isAnimationActive={false}
                    >
                      <LabelList
                        content={(props) => (
                          <BarValueLabel
                            {...props}
                            rows={rows}
                            textKey="uahTop"
                            fill={palette.axisLabel}
                            rowLayout={rowLayout}
                          />
                        )}
                      />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );

  return createPortal(node, document.body);
}
