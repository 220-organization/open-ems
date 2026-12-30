import { renderToStaticMarkup } from 'react-dom/server.node';
import SolarInsolationDayGraph from './SolarInsolationDayGraph';

function renderGraph(hours, props) {
  const root = document.createElement('div');
  root.innerHTML = renderToStaticMarkup(
    <SolarInsolationDayGraph t={key => key} hourlyInsolation={{ hours }} {...props} />,
  );
  return root;
}

test('marks the current station hour, including zero, and keeps missing hours on the scale', () => {
  const graph = renderGraph([
    { hour: 0, levelPct: 0, isCurrent: true },
    { hour: 12, levelPct: 100 },
  ]);
  const slider = graph.querySelector('input');
  expect(slider.value).toBe('0');
  expect(slider.getAttribute('aria-valuetext')).toBe('00:00 · 0 %');
  expect(graph.querySelector('[data-selected="false"]').style.gridColumn).toBe('13');
  expect(graph.querySelector('.solar-insolation-day-graph__axis').textContent).toBe(
    '00:0006:0012:0018:0023:00',
  );
});

test('selects the peak for tomorrow when there is no current hour', () => {
  const graph = renderGraph(
    [
      { hour: 11, levelPct: 47 },
      { hour: 13, levelPct: 94 },
    ],
    { day: 'tomorrow' },
  );
  const slider = graph.querySelector('input');
  expect(slider.getAttribute('aria-valuetext')).toBe('13:00 · 94 %');
  expect(slider.getAttribute('aria-label')).toBe('solarInsolationTomorrowGraphAria');
});

test('distinguishes loading from unavailable forecasts without showing invented values', () => {
  expect(renderGraph([], { loading: true }).textContent).toBe('damLoading');
  expect(renderGraph([]).textContent).toBe('solarInsolationUnavailable');
  expect(renderGraph([], { hintKey: 'solarInsolationNoCoords' }).textContent).toBe('solarInsolationNoCoords');
});
