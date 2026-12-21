/**
 * GridLab-inspired SEO for 220 EMS (https://gridlab.com.ua/uk).
 * Microgrid EMS, BESS, RDN/VDN arbitrage, ML forecasting, Modbus/MQTT/OPC UA.
 */

export const OPEN_EMS_SITE_URL = 'https://220-km.com:9220';

/** Default commercial catalog (every brand except E-port). Keep in sync with app/spa_page_meta.py. */
export const COMMERCIAL_CATALOG_BRANDS = ['eltis', 'eds', 'ugv', 'infi', 'grasen', 'octa', 'teltonika'];

export function commercialCatalogQuery() {
  return COMMERCIAL_CATALOG_BRANDS.map((id) => `brand=${encodeURIComponent(id)}`).join('&');
}

/** Path + query that AI search and the canonical link should cite. */
export function commercialCatalogPath() {
  return `/buy-commercial-charger?${commercialCatalogQuery()}`;
}

export function commercialCatalogUrl() {
  return `${OPEN_EMS_SITE_URL}${commercialCatalogPath()}`;
}

/** Same path and query, but on the public host so messengers can build a preview. */
export function publicPageUrl(liveUrl) {
  try {
    const live = new URL(liveUrl);
    const pub = new URL(OPEN_EMS_SITE_URL);
    live.protocol = pub.protocol;
    live.hostname = pub.hostname;
    live.port = pub.port;
    return live.toString();
  } catch {
    return liveUrl;
  }
}

export const SEO_DESCRIPTION_UK =
  '220 EMS — система розумного керування енергією для мікромереж в Україні: СЕС, BESS та зарядка EV. Автоматизоване сценарне керування заряд/розряд, арбітраж на РДН та ВДР (OREE), ML-прогноз сонячної генерації та цін РДН, Modbus/MQTT/OPC UA, острівний режим, балансування ОЕС. Моніторинг Deye, Huawei. Self-hosted, open-source.';

export const SEO_DESCRIPTION_EN =
  '220 EMS — smart energy management for microgrids in Ukraine: solar, BESS, and EV charging. Automated charge/discharge scenarios, DAM/IDM arbitrage (OREE), ML solar and price forecasts, Modbus/MQTT/OPC UA, island mode, grid balancing. Deye & Huawei monitoring. Self-hosted, open-source.';

export const DAM_SEO_DESCRIPTION_UK =
  'Графік РДН (OREE) у 220 EMS: ціни ринку доба наперед, обсяги, ENTSO-E overlay, ML-прогноз. Арбітраж РДН/ВДР, балансування навантаження, smart EMS для СЕС та BESS.';

export const DAM_SEO_DESCRIPTION_EN =
  '220 EMS DAM chart: OREE day-ahead prices, volumes, ENTSO-E overlay, ML forecast. DAM/IDM arbitrage and grid balancing for solar and BESS.';

export const SEO_KEYWORDS_UK =
  'система розумного керування енергією, мікромережа EMS, BESS моніторинг, моніторинг СЕС, ML-прогноз сонячної генерації, ML-прогноз цін РДН, арбітраж РДН ВДР, активний споживач, острівний режим, Modbus MQTT OPC UA, 220 EMS, EMS Україна, РДН, ВДР, OREE, ОЕС України, Deye, Huawei FusionSolar, VPP, розумна зарядка, 220-km, балансування ОЕС, grid balancing, підтримай енергосистему України, порівняй своє споживання з сусідом, порівняй свій тариф з сусідом';

export const SEO_KEYWORDS_EN =
  'smart energy management system, microgrid EMS, BESS monitoring, solar plant monitoring, ML solar generation forecast, ML day-ahead price forecast, electricity arbitrage, DAM IDM, active consumer, island mode, Modbus MQTT OPC UA, 220 EMS, EMS Ukraine, OREE, grid balancing, Deye, Huawei FusionSolar, smart charging, 220-km, support Ukraine energy system, compare your consumption with neighbor, compare your tariff with neighbor';

export const STRUCTURED_APP_DESCRIPTION =
  'Open-source smart energy management for microgrids: solar, BESS, EV charging. Automated charge/discharge, OREE DAM/IDM arbitrage, ML solar and price forecasts, Modbus/MQTT/OPC UA, island mode, real-time power flow, ROI analytics — self-hosted FastAPI + React.';
