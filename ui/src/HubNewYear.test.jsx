import { isNewYearSeason } from './HubNewYear';

test.each([2026, 2027, 2028])('uses inclusive Kyiv dates across New Year %i', year => {
  const starts = Date.parse(`${year}-12-15T00:00:00+02:00`);
  const ends = Date.parse(`${year + 1}-01-16T00:00:00+02:00`);
  expect(isNewYearSeason(starts - 1)).toBe(false);
  expect(isNewYearSeason(starts)).toBe(true);
  expect(isNewYearSeason(Date.UTC(year + 1, 0, 1))).toBe(true);
  expect(isNewYearSeason(ends - 1)).toBe(true);
  expect(isNewYearSeason(ends)).toBe(false);
  expect(isNewYearSeason(Date.UTC(year, 6, 1))).toBe(false);
});
