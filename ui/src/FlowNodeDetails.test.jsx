import { renderToStaticMarkup } from 'react-dom/server.node';
import FlowNodeDetails from './FlowNodeDetails';

function renderDetails(props) {
  const root = document.createElement('div');
  root.innerHTML = renderToStaticMarkup(<FlowNodeDetails t={key => key} {...props} />);
  return root;
}

test('keeps grouped digits and decimal commas together when styling units', () => {
  const root = renderDetails({ power: '155,00\u00a0кВт', detail: '1\u00a0234,56 грн/кВтг' });
  const units = root.querySelectorAll('.pf-details__unit');
  expect(units[0].textContent).toBe('кВт');
  expect(units[1].textContent).toBe('грн/кВтг');
  expect(units[1].parentNode.textContent).toBe('1\u00a0234,56 грн/кВтг');
});

test('allows the load reading to take the whole row and keeps the offline message intact', () => {
  const root = renderDetails({ kind: 'load', power: 'Поза мережею' });
  expect(root.querySelectorAll('dd')).toHaveLength(1);
  expect(root.querySelector('.pf-details__status').textContent).toBe('Поза мережею');
  expect(root.querySelector('a')).toBeNull();
});

test('keeps a zero session count visible and uses the selected action', () => {
  const root = renderDetails({ kind: 'ev', detail: 0, actionHref: '/station', actionLabel: 'Відкрити станцію' });
  expect(root.querySelectorAll('dd')[1].textContent).toBe('0');
  expect(root.querySelector('a').textContent).toBe('Відкрити станцію');
  expect(root.querySelector('a').getAttribute('href')).toBe('/station');
});
