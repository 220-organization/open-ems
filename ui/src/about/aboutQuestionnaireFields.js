/**
 * Client questionnaire for /about/questionnaire — fields mirror gridlab-questions.ai.studio,
 * branded for 220 EMS. Labels/options come from i18n keys.
 */

export const SES_STATUS_OPTIONS = [
  { value: "operating", labelKey: "aboutQSesOptOperating" },
  { value: "planned", labelKey: "aboutQSesOptPlanned" },
  { value: "none", labelKey: "aboutQSesOptNone" },
];

export const SMART_LOGGER_OPTIONS = [
  { value: "all", labelKey: "aboutQLoggerOptAll" },
  { value: "partial", labelKey: "aboutQLoggerOptPartial" },
  { value: "none", labelKey: "aboutQLoggerOptNone" },
];

export const BESS_STATUS_OPTIONS = [
  { value: "operating", labelKey: "aboutQBessOptOperating" },
  { value: "installing", labelKey: "aboutQBessOptInstalling" },
  { value: "planned", labelKey: "aboutQBessOptPlanned" },
  { value: "none", labelKey: "aboutQBessOptNone" },
];

export const YES_NO_OPTIONS = [
  { value: "yes", labelKey: "aboutQOptYes" },
  { value: "no", labelKey: "aboutQOptNo" },
];

export const MARKET_STATUS_OPTIONS = [
  { value: "consumer", labelKey: "aboutQMarketOptConsumer" },
  { value: "active_consumer", labelKey: "aboutQMarketOptActive" },
  { value: "producer", labelKey: "aboutQMarketOptProducer" },
  { value: "trader", labelKey: "aboutQMarketOptTrader" },
];

export const MARKET_SEGMENT_OPTIONS = [
  { value: "dam", labelKey: "aboutQSegDam" },
  { value: "idm", labelKey: "aboutQSegIdm" },
  { value: "balancing", labelKey: "aboutQSegBalancing" },
  { value: "ancillary", labelKey: "aboutQSegAncillary" },
  { value: "ppa", labelKey: "aboutQSegPpa" },
  { value: "none", labelKey: "aboutQSegNone" },
];

export const IMBALANCE_OPTIONS = [
  { value: "self", labelKey: "aboutQImbalanceOptSelf" },
  { value: "delegated", labelKey: "aboutQImbalanceOptDelegated" },
  { value: "unknown", labelKey: "aboutQImbalanceOptUnknown" },
];

export const EMS_GOAL_OPTIONS = [
  { value: "arbitrage", labelKey: "aboutQGoalArbitrage" },
  { value: "savings", labelKey: "aboutQGoalSavings" },
  { value: "imbalance", labelKey: "aboutQGoalImbalance" },
  { value: "backup", labelKey: "aboutQGoalBackup" },
  { value: "peak_shaving", labelKey: "aboutQGoalPeak" },
  { value: "ancillary", labelKey: "aboutQGoalAncillary" },
];

/** @typedef {'text'|'email'|'tel'|'number'|'select'|'textarea'|'radio'|'checkbox'} FieldType */

/**
 * @type {Array<{
 *   id: string,
 *   titleKey: string,
 *   leadKey: string,
 *   fields: Array<{
 *     id: string,
 *     type: FieldType,
 *     labelKey: string,
 *     required?: boolean,
 *     placeholderKey?: string,
 *     hintKey?: string,
 *     unitKey?: string,
 *     options?: Array<{ value: string, labelKey: string }>,
 *   }>
 * }>}
 */
export const QUESTIONNAIRE_SECTIONS = [
  {
    id: "contact",
    titleKey: "aboutQSectionContact",
    leadKey: "aboutQSectionContactLead",
    fields: [
      {
        id: "company",
        type: "text",
        labelKey: "aboutQCompany",
        required: true,
        placeholderKey: "aboutQCompanyPh",
      },
      {
        id: "contactName",
        type: "text",
        labelKey: "aboutQContactName",
        required: true,
        placeholderKey: "aboutQContactNamePh",
      },
      {
        id: "role",
        type: "text",
        labelKey: "aboutQRole",
        required: true,
        placeholderKey: "aboutQRolePh",
      },
      {
        id: "email",
        type: "email",
        labelKey: "aboutQEmail",
        required: true,
        placeholderKey: "aboutQEmailPh",
      },
      {
        id: "phone",
        type: "tel",
        labelKey: "aboutQPhone",
        required: true,
        placeholderKey: "aboutQPhonePh",
      },
    ],
  },
  {
    id: "tech",
    titleKey: "aboutQSectionTech",
    leadKey: "aboutQSectionTechLead",
    fields: [
      {
        id: "siteAddress",
        type: "text",
        labelKey: "aboutQSiteAddress",
        placeholderKey: "aboutQSiteAddressPh",
      },
      {
        id: "connectedKw",
        type: "number",
        labelKey: "aboutQConnectedKw",
        placeholderKey: "aboutQConnectedKwPh",
        unitKey: "aboutQUnitKw",
      },
      {
        id: "sesStatus",
        type: "select",
        labelKey: "aboutQSesStatus",
        options: SES_STATUS_OPTIONS,
      },
      {
        id: "sesPanelsKw",
        type: "number",
        labelKey: "aboutQSesPanelsKw",
        placeholderKey: "aboutQNum200Ph",
        unitKey: "aboutQUnitKw",
      },
      {
        id: "sesInvertersKw",
        type: "number",
        labelKey: "aboutQSesInvertersKw",
        placeholderKey: "aboutQNum150Ph",
        unitKey: "aboutQUnitKw",
      },
      {
        id: "sesInverterModels",
        type: "text",
        labelKey: "aboutQSesInverterModels",
        placeholderKey: "aboutQSesInverterModelsPh",
      },
      {
        id: "sesInverterCount",
        type: "text",
        labelKey: "aboutQSesInverterCount",
        placeholderKey: "aboutQSesInverterCountPh",
      },
      {
        id: "smartLogger",
        type: "select",
        labelKey: "aboutQSmartLogger",
        options: SMART_LOGGER_OPTIONS,
      },
      {
        id: "smartLoggerModel",
        type: "text",
        labelKey: "aboutQSmartLoggerModel",
        placeholderKey: "aboutQSmartLoggerModelPh",
      },
      {
        id: "bessModel",
        type: "text",
        labelKey: "aboutQBessModel",
        placeholderKey: "aboutQBessModelPh",
      },
      {
        id: "bessCount",
        type: "text",
        labelKey: "aboutQBessCount",
        placeholderKey: "aboutQBessCountPh",
      },
      {
        id: "bessStatus",
        type: "select",
        labelKey: "aboutQBessStatus",
        options: BESS_STATUS_OPTIONS,
      },
      {
        id: "bessPowerKw",
        type: "number",
        labelKey: "aboutQBessPowerKw",
        placeholderKey: "aboutQNum100Ph",
        unitKey: "aboutQUnitKw",
      },
      {
        id: "bessCapacityKwh",
        type: "number",
        labelKey: "aboutQBessCapacityKwh",
        placeholderKey: "aboutQNum200Ph",
        unitKey: "aboutQUnitKwh",
      },
      {
        id: "otherGeneration",
        type: "textarea",
        labelKey: "aboutQOtherGeneration",
        hintKey: "aboutQOtherGenerationHint",
        placeholderKey: "aboutQOtherGenerationPh",
      },
      {
        id: "meters",
        type: "textarea",
        labelKey: "aboutQMeters",
        placeholderKey: "aboutQMetersPh",
      },
      {
        id: "hasLoad",
        type: "select",
        labelKey: "aboutQHasLoad",
        options: YES_NO_OPTIONS,
      },
      {
        id: "monthlyLoadKwh",
        type: "number",
        labelKey: "aboutQMonthlyLoad",
        placeholderKey: "aboutQNum25000Ph",
        unitKey: "aboutQUnitKwh",
      },
    ],
  },
  {
    id: "market",
    titleKey: "aboutQSectionMarket",
    leadKey: "aboutQSectionMarketLead",
    fields: [
      {
        id: "marketStatus",
        type: "radio",
        labelKey: "aboutQMarketStatus",
        options: MARKET_STATUS_OPTIONS,
      },
      {
        id: "marketSegments",
        type: "checkbox",
        labelKey: "aboutQMarketSegments",
        options: MARKET_SEGMENT_OPTIONS,
      },
      {
        id: "imbalanceParty",
        type: "radio",
        labelKey: "aboutQImbalanceParty",
        options: IMBALANCE_OPTIONS,
      },
      {
        id: "hasDispatcher",
        type: "radio",
        labelKey: "aboutQHasDispatcher",
        options: YES_NO_OPTIONS,
      },
    ],
  },
  {
    id: "goals",
    titleKey: "aboutQSectionGoals",
    leadKey: "aboutQSectionGoalsLead",
    fields: [
      {
        id: "emsGoals",
        type: "checkbox",
        labelKey: "aboutQEmsGoals",
        options: EMS_GOAL_OPTIONS,
      },
      {
        id: "existingScada",
        type: "textarea",
        labelKey: "aboutQExistingScada",
        placeholderKey: "aboutQExistingScadaPh",
      },
    ],
  },
  {
    id: "scheme",
    titleKey: "aboutQSectionScheme",
    leadKey: "aboutQSectionSchemeLead",
    fields: [
      {
        id: "schemeNote",
        type: "textarea",
        labelKey: "aboutQSchemeNote",
        placeholderKey: "aboutQSchemeNotePh",
        hintKey: "aboutQSchemeHint",
      },
    ],
  },
];
