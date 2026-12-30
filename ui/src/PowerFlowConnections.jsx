import {
  FLOW_DOT_MOTION_DUR,
  computeWideGeometry,
  flowMotionPath,
} from "./powerFlowEngine";

// The dashboard has three equal rows. Each track starts at the inside
// edge of a card and ends behind the hub. Its single middle vertex is
// the direction marker, so the arrow and moving dot always agree.
export const FLOW_COLUMN = 0.32;

function dashboardPath({ width, height }, side, row, inbound) {
  const x = (fraction) => width * (side === "left" ? fraction : 1 - fraction);
  const y = (fraction) => height * (0.5 + row * fraction);
  const card = [x(FLOW_COLUMN), y(1 / 3)];
  if (row === 0) {
    const hub = [x(0.5), y(0)];
    const middle = [x((FLOW_COLUMN + 0.4) / 2), y(0)];
    return inbound
      ? `M${card} L${middle} L${hub}`
      : `M${hub} L${middle} L${card}`;
  }
  const points = [
    card,
    [x(0.38), y(1 / 3)],
    [x(0.37), y(0.28)],
    [x(0.37), y(0.18)],
    [x(0.37), y(0.08)],
    [x(0.45), y(0.13)],
    [x(0.45), y(0)],
  ];
  const [start, a, b, middle, c, d, end] = inbound ? points : points.reverse();
  return `M${start} C${a} ${b} ${middle} C${c} ${d} ${end}`;
}

function MotionDot({ pathD, kiosk }) {
  return (
    <circle
      r={kiosk ? 5.8 : 3.5}
      fill="url(#pf-flow-dot-grad)"
      className="pf-flow-dot"
    >
      <animateMotion
        dur={FLOW_DOT_MOTION_DUR}
        repeatCount="indefinite"
        calcMode="spline"
        keyTimes="0;1"
        keySplines="0.45 0 0.55 1"
        path={pathD}
      />
      <animate
        attributeName="opacity"
        values="0.98;0.98;0"
        keyTimes="0;0.82;1"
        dur={FLOW_DOT_MOTION_DUR}
        repeatCount="indefinite"
      />
    </circle>
  );
}

export default function PowerFlowConnections({
  size,
  kiosk,
  solar,
  grid,
  selling,
  load,
  battery,
  charging,
  miner,
  ev,
}) {
  const geometry = kiosk
    ? computeWideGeometry(size.width, { kiosk: true })
    : null;
  function track(line, side, row, inbound = false) {
    if (!geometry) return dashboardPath(size, side, row, inbound);
    const { start, end } = geometry[line];
    return flowMotionPath(start.x, start.y, end.x, end.y);
  }

  const tracks = [
    { id: "solar", active: solar, path: track("solarLine", "left", -1, true) },
    {
      id: "grid",
      active: grid,
      path: track(
        selling ? "gridLineSelling" : "gridLine",
        "left",
        0,
        !selling,
      ),
    },
    { id: "load", active: load, path: track("loadLine", "left", 1) },
    {
      id: "ess",
      active: battery,
      path: track(
        charging ? "essLineCharging" : "essLine",
        "right",
        -1,
        !charging,
      ),
    },
    { id: "miner", active: miner, path: track("minerLine", "right", 0, true) },
    { id: "cons", active: ev, path: track("consumptionLine", "right", 1) },
  ];

  return (
    <svg
      id="pf-svg"
      className="pf-flow-svg"
      aria-hidden="true"
      viewBox={kiosk ? "0 0 400 400" : `0 0 ${size.width} ${size.height}`}
    >
      <defs>
        <radialGradient id="pf-flow-dot-grad" cx="40%" cy="40%" r="65%">
          <stop offset="0%" stopColor="#fdf4ff" />
          <stop offset="60%" stopColor="#e879f9" />
          <stop offset="100%" stopColor="#a855f7" />
        </radialGradient>
        <marker
          id="pf-direction"
          markerUnits="userSpaceOnUse"
          markerWidth="12"
          markerHeight="14"
          refX="5"
          refY="7"
          orient="auto"
        >
          <path d="M1 1L11 7L1 13Z" fill="var(--pf-line-active)" />
        </marker>
      </defs>
      {tracks.map(({ id, active, path }) => {
        if (active == null) return null;
        return (
          <g key={id}>
            <path
              id={`pf-line-${id}`}
              className="pf-line"
              data-active={active}
              d={path}
              markerMid={active && !kiosk ? "url(#pf-direction)" : undefined}
            />
            {active && (
              <g id={`pf-dot-${id}`}>
                <MotionDot pathD={path} kiosk={kiosk} />
              </g>
            )}
          </g>
        );
      })}
    </svg>
  );
}
