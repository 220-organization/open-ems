/** Numbers for /about — offer example and solar EV case. Keep in sync with KP. */

export const ABOUT_STATIC = `${process.env.PUBLIC_URL || ""}/static/about`;

export const HERO_STATS = [
  { id: "payback", value: 23.7, suffixKey: "aboutHeroStatPaybackSuffix", labelKey: "aboutHeroStatPayback" },
  { id: "roi", value: 50.6, suffixKey: "aboutHeroStatRoiSuffix", labelKey: "aboutHeroStatRoi" },
  { id: "bill", value: -38, suffixKey: "aboutHeroStatBillSuffix", labelKey: "aboutHeroStatBill" },
];

export const HOW_CARDS = [
  { id: "cheap", titleKey: "aboutHowCheapTitle", textKey: "aboutHowCheapText", icon: "battery" },
  { id: "peak", titleKey: "aboutHowPeakTitle", textKey: "aboutHowPeakText", icon: "bolt" },
  { id: "solar", titleKey: "aboutHowSolarTitle", textKey: "aboutHowSolarText", icon: "sun" },
  { id: "hardware", titleKey: "aboutHowHardwareTitle", textKey: "aboutHowHardwareText", icon: "api" },
];

export const ROI_STEPS = [
  { n: 1, titleKey: "aboutRoiStep1Title", textKey: "aboutRoiStep1Text" },
  { n: 2, titleKey: "aboutRoiStep2Title", textKey: "aboutRoiStep2Text" },
  { n: 3, titleKey: "aboutRoiStep3Title", textKey: "aboutRoiStep3Text" },
  { n: 4, titleKey: "aboutRoiStep4Title", textKey: "aboutRoiStep4Text" },
  { n: 5, titleKey: "aboutRoiStep5Title", textKey: "aboutRoiStep5Text" },
];

export const OFFER_RESULTS = [
  { id: "window", valueKey: "aboutOfferResultWindowValue", labelKey: "aboutOfferResultWindow" },
  { id: "year", valueKey: "aboutOfferResultYearValue", labelKey: "aboutOfferResultYear" },
  { id: "tariff", valueKey: "aboutOfferResultTariffValue", labelKey: "aboutOfferResultTariff" },
  { id: "payback", valueKey: "aboutOfferResultPaybackValue", labelKey: "aboutOfferResultPayback" },
];

export const KITS = [
  {
    id: "deye-biom",
    image: "kit-deye-biom",
    nameKey: "aboutKitDeyeName",
    subKey: "aboutKitDeyeSub",
    power: "80",
    energy: "241",
    price: "29 140",
    payback: "18,3",
    recommended: false,
    href: "/order-bess?biz=cash&preset=custom&brand=deye&inv=SUN-80K-SG02HP3-EU-EM6&bat=BAHV-314512-LFP&kwh=241.2",
  },
  {
    id: "cabinet",
    image: "kit-cabinet",
    nameKey: "aboutKitCabinetName",
    subKey: "aboutKitCabinetSub",
    power: "125",
    energy: "241",
    price: "35 900",
    payback: "22,2",
    recommended: true,
    href: "/order-bess?biz=cash&preset=ubetter-125-241",
  },
  {
    id: "sigenergy",
    image: "kit-sigenergy",
    nameKey: "aboutKitSigenName",
    subKey: "aboutKitSigenSub",
    power: "125",
    energy: "252",
    price: "42 608",
    payback: "25,7",
    recommended: false,
    href: "/order-bess?biz=cash&preset=sigen-biz-max",
  },
];

/** Monthly savings in тис. грн (Cher–Lys*). */
export const SAVINGS_MONTHS = [
  { labelKey: "aboutMonthJun", value: 64 },
  { labelKey: "aboutMonthJul", value: 70 },
  { labelKey: "aboutMonthAug", value: 80 },
  { labelKey: "aboutMonthSep", value: 68 },
  { labelKey: "aboutMonthOct", value: 65 },
  { labelKey: "aboutMonthNov", value: 54 },
];

/** Tariff грн/кВт·год: now vs with BESS. */
export const TARIFF_MONTHS = [
  { labelKey: "aboutMonthJun", now: 8.56, bess: 5.06 },
  { labelKey: "aboutMonthJul", now: 8.13, bess: 5.34 },
  { labelKey: "aboutMonthAug", now: 10.11, bess: 6.54 },
  { labelKey: "aboutMonthSep", now: 8.73, bess: 4.27 },
  { labelKey: "aboutMonthOct", now: 8.85, bess: 5.43 },
  { labelKey: "aboutMonthNov", now: 14.41, bess: 9.82 },
];

export const EV_TILES = [
  { id: "sun", titleKey: "aboutEvSunTitle", textKey: "aboutEvSunText", icon: "sun" },
  { id: "soc", titleKey: "aboutEvSocTitle", textKey: "aboutEvSocText", icon: "battery" },
  { id: "dam", titleKey: "aboutEvDamTitle", textKey: "aboutEvDamText", icon: "price" },
  { id: "tariff", titleKey: "aboutEvTariffTitle", textKey: "aboutEvTariffText", icon: "ev" },
];

export const CASE_ROWS = [
  {
    monthKey: "aboutCaseJuly",
    kwh: "3 809",
    paid: "27 153",
  },
  {
    monthKey: "aboutCaseAugust",
    kwh: "8 762",
    paid: "62 634",
  },
];

export const MODULES = [
  { id: "solar", titleKey: "aboutModuleSolarTitle", textKey: "aboutModuleSolarText" },
  { id: "active", titleKey: "aboutModuleActiveTitle", textKey: "aboutModuleActiveText" },
  { id: "arb", titleKey: "aboutModuleArbTitle", textKey: "aboutModuleArbText" },
  { id: "micro", titleKey: "aboutModuleMicroTitle", textKey: "aboutModuleMicroText" },
];

export const FAQ_ITEMS = [
  { id: "data", qKey: "aboutFaqDataQ", aKey: "aboutFaqDataA" },
  { id: "nosolar", qKey: "aboutFaqNoSolarQ", aKey: "aboutFaqNoSolarA" },
  { id: "prices", qKey: "aboutFaqPricesQ", aKey: "aboutFaqPricesA" },
  { id: "inverter", qKey: "aboutFaqInverterQ", aKey: "aboutFaqInverterA" },
  { id: "install", qKey: "aboutFaqInstallQ" },
];

export function aboutImg(base) {
  return {
    src: `${ABOUT_STATIC}/${base}.jpg`,
    srcSet: `${ABOUT_STATIC}/${base}-640.jpg 640w, ${ABOUT_STATIC}/${base}.jpg 1280w`,
  };
}
