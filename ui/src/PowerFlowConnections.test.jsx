import { renderToStaticMarkup } from "react-dom/server.node";
import PowerFlowConnections from "./PowerFlowConnections";

function renderGraph(overrides = {}) {
  const root = document.createElement("div");
  root.innerHTML = renderToStaticMarkup(
    <PowerFlowConnections
      size={{ width: 360, height: 420 }}
      solar
      grid
      battery
      load
      miner={false}
      ev
      {...overrides}
    />,
  );
  return root;
}

function endpoints(graph, id) {
  const path = graph.querySelector(`#pf-line-${id}`).getAttribute("d");
  const points = path.match(/[\d.]+,[\d.]+/g);
  return [points[0], points[points.length - 1]];
}

it("reverses grid and battery paths on export and charging only", () => {
  const supply = renderGraph();
  const reverse = renderGraph({ selling: true, charging: true });
  for (const id of ["grid", "ess"]) {
    expect(endpoints(supply, id)).toEqual(endpoints(reverse, id).reverse());
  }
  for (const id of ["solar", "load", "cons"]) {
    expect(endpoints(supply, id)).toEqual(endpoints(reverse, id));
  }
  const [grid, hub] = endpoints(supply, "grid");
  expect(parseFloat(grid)).toBeLessThan(parseFloat(hub));
  const [battery, target] = endpoints(supply, "ess");
  expect(parseFloat(battery)).toBeGreaterThan(parseFloat(target));
});

it("uses the same track for the arrow and moving dot, and leaves idle tracks plain", () => {
  const graph = renderGraph();
  const arrows = graph.querySelectorAll(".pf-line[marker-mid]");
  expect(arrows).toHaveLength(5);
  for (const line of arrows) {
    const motion = line.parentNode.querySelector("animateMotion");
    expect(motion.getAttribute("path")).toBe(line.getAttribute("d"));
  }
  expect(graph.querySelector("#pf-line-miner").hasAttribute("marker-mid")).toBe(
    false,
  );
  expect(graph.querySelector("#pf-dot-miner")).toBeNull();
  const inbound = renderGraph({ miner: true });
  const [wind, hub] = endpoints(inbound, "miner");
  expect(parseFloat(wind)).toBeGreaterThan(parseFloat(hub));
  expect(inbound.querySelector("#pf-line-miner").hasAttribute("marker-mid")).toBe(
    true,
  );
  expect(
    renderGraph({ miner: null }).querySelector("#pf-line-miner"),
  ).toBeNull();
});

it("keeps the kiosk on its square geometry", () => {
  const graph = renderGraph({ kiosk: true });
  expect(graph.querySelector("svg").getAttribute("viewBox")).toBe(
    "0 0 400 400",
  );
  expect(graph.querySelectorAll(".pf-line[marker-mid]")).toHaveLength(0);
  expect(graph.querySelectorAll("animateMotion")).toHaveLength(5);
});
