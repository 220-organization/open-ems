/** SPA route ids for 220 EMS UI (pathname-based, no react-router). */
export const OPEN_EMS_ROUTES = {
  power: "/",
  landing: "/about",
  questionnaire: "/about/questionnaire",
  evTv: "/ev-tv",
  evSound: "/ev-sound",
  marketplace: "/marketplace",
  admin: "/admin",
  orderBess: "/order-bess",
  buyHomeCharger: "/buy-home-charger",
  buyCommercialCharger: "/buy-commercial-charger",
  rdnConsultation: "/rdn-consultation",
};

const LEGACY_POWER_PATH = "/power-flow";
const LEGACY_DAM_PATH = "/dam-chart";
const RDN_AMOUNT_PATH = /^\/rdn-consultation\/(\d+)$/;

/** `/rdn-consultation` and `/rdn-consultation/9700` are the same page. */
export function isRdnConsultationPath(pathname) {
  const p = (pathname || "/").replace(/\/$/, "") || "/";
  return p === OPEN_EMS_ROUTES.rdnConsultation || RDN_AMOUNT_PATH.test(p);
}

/** Integer UAH from `/rdn-consultation/{amount}`, or null when the path has none. */
export function rdnConsultationAmountFromPath(pathname) {
  const p = (pathname || "/").replace(/\/$/, "") || "/";
  const match = p.match(RDN_AMOUNT_PATH);
  if (!match) return null;
  const amount = Number.parseInt(match[1], 10);
  return Number.isFinite(amount) ? amount : null;
}

export function rdnConsultationPathForAmount(amount) {
  return `${OPEN_EMS_ROUTES.rdnConsultation}/${amount}`;
}

/** Redirect legacy `/dam-chart` bookmarks to demo (`/`), keeping query string for chart state. */
export function redirectLegacyDamChartPath() {
  try {
    const p = (window.location.pathname || "/").replace(/\/$/, "") || "/";
    if (p !== LEGACY_DAM_PATH) return false;
    const u = new URL(window.location.href);
    u.pathname = OPEN_EMS_ROUTES.power;
    window.history.replaceState({}, "", u);
    return true;
  } catch {
    return false;
  }
}

export function normalizeOpenEmsPathname(pathname) {
  const p = (pathname || "/").replace(/\/$/, "") || "/";
  if (p === OPEN_EMS_ROUTES.questionnaire) return OPEN_EMS_ROUTES.questionnaire;
  if (p === OPEN_EMS_ROUTES.landing) return OPEN_EMS_ROUTES.landing;
  if (p === OPEN_EMS_ROUTES.evTv) return OPEN_EMS_ROUTES.evTv;
  if (p === OPEN_EMS_ROUTES.evSound) return OPEN_EMS_ROUTES.evSound;
  if (p === OPEN_EMS_ROUTES.marketplace) return OPEN_EMS_ROUTES.marketplace;
  if (p === OPEN_EMS_ROUTES.admin) return OPEN_EMS_ROUTES.admin;
  if (p === OPEN_EMS_ROUTES.orderBess) return OPEN_EMS_ROUTES.orderBess;
  if (p === OPEN_EMS_ROUTES.buyHomeCharger)
    return OPEN_EMS_ROUTES.buyHomeCharger;
  if (p === OPEN_EMS_ROUTES.buyCommercialCharger)
    return OPEN_EMS_ROUTES.buyCommercialCharger;
  if (isRdnConsultationPath(p)) return OPEN_EMS_ROUTES.rdnConsultation;
  if (
    p === OPEN_EMS_ROUTES.power ||
    p === LEGACY_POWER_PATH ||
    p === LEGACY_DAM_PATH
  ) {
    return OPEN_EMS_ROUTES.power;
  }
  return OPEN_EMS_ROUTES.power;
}

export function resolveOpenEmsPage(pathname) {
  const path = normalizeOpenEmsPathname(pathname);
  if (path === OPEN_EMS_ROUTES.questionnaire) return "questionnaire";
  if (path === OPEN_EMS_ROUTES.landing) return "landing";
  if (path === OPEN_EMS_ROUTES.evTv) return "evTv";
  if (path === OPEN_EMS_ROUTES.evSound) return "evSound";
  if (path === OPEN_EMS_ROUTES.marketplace) return "marketplace";
  if (path === OPEN_EMS_ROUTES.admin) return "admin";
  if (path === OPEN_EMS_ROUTES.orderBess) return "orderBess";
  if (path === OPEN_EMS_ROUTES.buyHomeCharger) return "buyHomeCharger";
  if (path === OPEN_EMS_ROUTES.buyCommercialCharger)
    return "buyCommercialCharger";
  if (path === OPEN_EMS_ROUTES.rdnConsultation) return "rdnConsultation";
  return "power";
}
