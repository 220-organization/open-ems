import { useState } from "react";
import "./commercial-charger.css";

const BENEFIT_KEYS = [
  "Ocpp",
  "Dlm",
  "Warranty",
  "Manager",
  "Bess",
  "Install",
  "Cert",
  "Service",
];

const TRUST_KEYS = ["Ce", "Ocpp", "Ukraine", "Brands"];

const PARTNER_WHO_KEYS = ["Installers", "Dealers", "Developers", "Fleets"];

const PARTNER_TERM_KEYS = ["Prices", "Support", "Region"];

const FAQ_KEYS = [
  "Price",
  "Grid",
  "Dual",
  "Payout",
  "InstallTime",
  "NoSite",
  "LeadTime",
  "Ocpp",
  "Sla",
];

const BILLING_POINT_KEYS = ["Qr", "Rdn", "Reports"];

/** Same sales line as the B2B landing (098 220 44 11). */
const SALES_PHONE_TEL = "+380982204411";

const LOCATIONS_PATH = "/marketplace";

const GUIDE_ITEMS = [
  { id: "Stay", brands: ["octa", "teltonika"], power: "" },
  { id: "Visit", brands: [], power: "" },
  { id: "Stop", brands: [], power: "40plus" },
  { id: "Hub", brands: [], power: "160plus" },
];

const TURNKEY_KEYS = ["Audit", "Project", "Supply", "Billing", "Service"];

/** Same targets as the public /b2b SLA block. `value` means the locale has a time. */
const SLA_TIERS = [
  {
    id: "Basic",
    features: [
      { id: "Intake", value: true },
      { id: "Response", value: true },
      { id: "Diagnosis", value: true },
      { id: "Onsite", value: true },
      { id: "Repair", value: true },
    ],
  },
  {
    id: "Business",
    recommended: true,
    features: [
      { id: "Response", value: true },
      { id: "Diagnosis", value: true },
      { id: "Onsite", value: true },
      { id: "Resolution", value: true },
      { id: "Parts", value: false },
      { id: "Monitoring", value: false },
    ],
  },
  {
    id: "Premium",
    features: [
      { id: "Response", value: true },
      { id: "Diagnosis", value: true },
      { id: "Onsite", value: true },
      { id: "Parts", value: false },
      { id: "Monitoring", value: true },
      { id: "Engineer", value: false },
      { id: "Restoration", value: false },
    ],
  },
];

const SLA_METRIC_KEYS = ["Response", "Diagnosis", "Onsite", "Resolution"];

/**
 * Marketing hero for the commercial DC charger catalog (Ampera-style structure, 220-km brand).
 */
export function CommercialHero({ t, onBrowseCatalog, onRequestQuote }) {
  return (
    <header className="cc-hero">
      <p className="cc-hero__eyebrow">{t("commercialLandingEyebrow")}</p>
      <h1 className="cc-hero__title">{t("commercialChargerPageTitle")}</h1>
      <p className="cc-hero__sub">{t("commercialChargerPageSubtitle")}</p>
      <ul
        className="cc-hero__stats"
        aria-label={t("commercialLandingStatsAria")}
      >
        <li>
          <strong>{t("commercialLandingStatPowerValue")}</strong>
          <span>{t("commercialLandingStatPowerLabel")}</span>
        </li>
        <li>
          <strong>{t("commercialLandingStatWarrantyValue")}</strong>
          <span>{t("commercialLandingStatWarrantyLabel")}</span>
        </li>
        <li>
          <strong>{t("commercialLandingStatOcppValue")}</strong>
          <span>{t("commercialLandingStatOcppLabel")}</span>
        </li>
        <li>
          <strong>{t("commercialLandingStatBrandsValue")}</strong>
          <span>{t("commercialLandingStatBrandsLabel")}</span>
        </li>
      </ul>
      <div className="cc-hero__actions">
        <button
          type="button"
          className="cc-btn cc-btn--primary"
          onClick={onBrowseCatalog}
        >
          {t("commercialLandingCtaBrowse")}
        </button>
        <button
          type="button"
          className="cc-btn cc-btn--ghost"
          onClick={onRequestQuote}
        >
          {t("commercialLandingCtaQuote")}
        </button>
      </div>
    </header>
  );
}

/**
 * Venue guide from the commercial catalog: dwell time → what to install.
 * A card applies brand/power filters and scrolls to the product grid.
 */
export function CommercialStationGuide({ t, onApply }) {
  return (
    <section className="cc-section cc-guide" aria-labelledby="cc-guide-title">
      <h2 id="cc-guide-title" className="cc-section__title">
        {t("commercialLandingGuideTitle")}
      </h2>
      <div className="cc-guide__grid">
        {GUIDE_ITEMS.map((item) => (
          <button
            key={item.id}
            type="button"
            className="cc-guide__card"
            onClick={() =>
              onApply?.({
                brands: item.brands,
                power: item.power,
              })
            }
          >
            <span className="cc-guide__place">
              {t(`commercialLandingGuide${item.id}Place`)}
            </span>
            <span className="cc-guide__meta">
              <span className="cc-guide__label">
                {t("commercialLandingGuideDwellLabel")}
              </span>
              <span>{t(`commercialLandingGuide${item.id}Dwell`)}</span>
            </span>
            <span className="cc-guide__meta">
              <span className="cc-guide__label">
                {t("commercialLandingGuidePickLabel")}
              </span>
              <span className="cc-guide__pick">
                {t(`commercialLandingGuide${item.id}Pick`)}
              </span>
            </span>
          </button>
        ))}
      </div>
      <p className="cc-section__lead">{t("commercialLandingGuideHint")}</p>
    </section>
  );
}

function FaqItem({ t, faqKey, open, onToggle }) {
  const panelId = `cc-faq-${faqKey}`;
  const btnId = `cc-faq-btn-${faqKey}`;
  return (
    <div className={`cc-faq__item${open ? " cc-faq__item--open" : ""}`}>
      <h3 className="cc-faq__q">
        <button
          type="button"
          id={btnId}
          aria-expanded={open}
          aria-controls={panelId}
          onClick={onToggle}
        >
          {t(`commercialLandingFaq${faqKey}Q`)}
        </button>
      </h3>
      <div
        id={panelId}
        role="region"
        aria-labelledby={btnId}
        hidden={!open}
        className="cc-faq__a"
      >
        <p>{t(`commercialLandingFaq${faqKey}A`)}</p>
      </div>
    </div>
  );
}

/**
 * Why / billing / partners / FAQ / final CTA blocks below the product grid.
 */
export function CommercialMarketingSections({
  t,
  onRequestQuote,
  onPartnerRequest,
}) {
  const [openFaq, setOpenFaq] = useState(FAQ_KEYS[0]);
  const openPartner = onPartnerRequest || onRequestQuote;

  return (
    <div className="cc-marketing">
      <section className="cc-section" aria-labelledby="cc-turnkey-title">
        <h2 id="cc-turnkey-title" className="cc-section__title">
          {t("commercialLandingTurnkeyTitle")}
        </h2>
        <ul className="cc-turnkey">
          {TURNKEY_KEYS.map((key) => (
            <li key={key} className="cc-turnkey__item">
              <span className="cc-turnkey__mark" aria-hidden="true" />
              <span>{t(`commercialLandingTurnkey${key}`)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section
        className="cc-section cc-locations"
        aria-labelledby="cc-locations-title"
      >
        <h2 id="cc-locations-title" className="cc-section__title">
          {t("commercialLandingLocationsTitle")}{" "}
          <span className="cc-locations__accent">
            {t("commercialLandingLocationsAccent")}
          </span>
        </h2>
        <p className="cc-section__lead">{t("commercialLandingLocationsLead")}</p>
        <div className="cc-hero__actions">
          <a className="cc-btn cc-btn--primary" href={LOCATIONS_PATH}>
            {t("commercialLandingLocationsCta")}
          </a>
          <button
            type="button"
            className="cc-btn cc-btn--ghost"
            onClick={openPartner}
          >
            {t("commercialLandingLocationsOther")}
          </button>
        </div>
      </section>

      <section className="cc-section" aria-labelledby="cc-why-title">
        <h2 id="cc-why-title" className="cc-section__title">
          {t("commercialLandingWhyTitle")}
        </h2>
        <p className="cc-section__lead">{t("commercialLandingWhyLead")}</p>
        <div className="cc-benefit-grid">
          {BENEFIT_KEYS.map((key) => (
            <article key={key} className="cc-benefit">
              <h3 className="cc-benefit__title">
                {t(`commercialLandingBenefit${key}Title`)}
              </h3>
              <p className="cc-benefit__text">
                {t(`commercialLandingBenefit${key}Text`)}
              </p>
            </article>
          ))}
        </div>
        <ul className="cc-trust" aria-label={t("commercialLandingTrustAria")}>
          {TRUST_KEYS.map((key) => (
            <li key={key}>{t(`commercialLandingTrust${key}`)}</li>
          ))}
        </ul>
      </section>

      <section className="cc-section cc-sla" id="cc-sla" aria-labelledby="cc-sla-title">
        <p className="cc-sla__eyebrow">{t("commercialLandingSlaEyebrow")}</p>
        <h2 id="cc-sla-title" className="cc-section__title">
          {t("commercialLandingSlaTitle")}
        </h2>
        <p className="cc-section__lead">{t("commercialLandingSlaLead")}</p>
        <div className="cc-sla__grid">
          {SLA_TIERS.map((tier) => (
            <article
              key={tier.id}
              id={`cc-sla-${tier.id.toLowerCase()}`}
              className={
                tier.recommended
                  ? "cc-sla__card cc-sla__card--recommended"
                  : "cc-sla__card"
              }
            >
              {tier.recommended ? (
                <p className="cc-sla__badge">{t("commercialLandingSlaRecommended")}</p>
              ) : null}
              <p className="cc-sla__code">{t(`commercialLandingSla${tier.id}Code`)}</p>
              <h3 className="cc-sla__name">{t(`commercialLandingSla${tier.id}Name`)}</h3>
              <p className="cc-sla__audience">
                {t(`commercialLandingSla${tier.id}Audience`)}
              </p>
              <ul className="cc-sla__features">
                {tier.features.map((feature) => (
                  <li key={feature.id}>
                    <span className="cc-sla__mark" aria-hidden="true" />
                    <span>
                      {t(`commercialLandingSla${tier.id}${feature.id}Label`)}
                      {feature.value ? (
                        <>
                          {" — "}
                          <strong>
                            {t(`commercialLandingSla${tier.id}${feature.id}Value`)}
                          </strong>
                        </>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
        <p className="cc-sla__note" role="note">
          {t("commercialLandingSlaDisclaimer")}
        </p>
        <h3 className="cc-sla__sub">{t("commercialLandingSlaMetricsTitle")}</h3>
        <ul className="cc-sla__metrics">
          {SLA_METRIC_KEYS.map((key) => (
            <li key={key}>
              <strong>{t(`commercialLandingSlaMetric${key}Name`)}</strong>
              <span>{t(`commercialLandingSlaMetric${key}Text`)}</span>
            </li>
          ))}
        </ul>
        <button
          type="button"
          className="cc-btn cc-btn--primary"
          onClick={onRequestQuote}
        >
          {t("commercialLandingSlaCta")}
        </button>
      </section>

      <section
        className="cc-section cc-billing"
        aria-labelledby="cc-billing-title"
      >
        <h2 id="cc-billing-title" className="cc-section__title">
          {t("commercialLandingBillingTitle")}
        </h2>
        <p className="cc-section__lead">{t("commercialLandingBillingLead")}</p>
        <ul className="cc-billing__points">
          {BILLING_POINT_KEYS.map((key) => (
            <li key={key}>
              <strong>{t(`commercialLandingBilling${key}Title`)}</strong>
              <span>{t(`commercialLandingBilling${key}Text`)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="cc-section" aria-labelledby="cc-partner-title">
        <h2 id="cc-partner-title" className="cc-section__title">
          {t("commercialLandingPartnerTitle")}
        </h2>
        <p className="cc-section__lead">{t("commercialLandingPartnerLead")}</p>
        <div className="cc-partner-cols">
          <div>
            <h3 className="cc-partner__h">
              {t("commercialLandingPartnerWhoTitle")}
            </h3>
            <ul className="cc-list">
              {PARTNER_WHO_KEYS.map((key) => (
                <li key={key}>{t(`commercialLandingPartnerWho${key}`)}</li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="cc-partner__h">
              {t("commercialLandingPartnerTermsTitle")}
            </h3>
            <ul className="cc-list">
              {PARTNER_TERM_KEYS.map((key) => (
                <li key={key}>{t(`commercialLandingPartnerTerm${key}`)}</li>
              ))}
            </ul>
          </div>
        </div>
        <button
          type="button"
          className="cc-btn cc-btn--primary"
          onClick={openPartner}
        >
          {t("commercialLandingPartnerCta")}
        </button>
      </section>

      <section
        className="cc-section cc-final-cta"
        aria-labelledby="cc-final-title"
      >
        <h2 id="cc-final-title" className="cc-section__title">
          {t("commercialLandingFinalTitle")}
        </h2>
        <p className="cc-section__lead">{t("commercialLandingFinalLead")}</p>
        <div className="cc-hero__actions">
          <button
            type="button"
            className="cc-btn cc-btn--primary"
            onClick={onRequestQuote}
          >
            {t("commercialLandingCtaCalculate")}
          </button>
          <a
            className="cc-btn cc-btn--ghost"
            href={`tel:${SALES_PHONE_TEL}`}
            aria-label={t("commercialLandingSalesPhoneAria")}
          >
            {t("commercialLandingSalesPhone")}
          </a>
        </div>
      </section>

      <section className="cc-section" aria-labelledby="cc-faq-title">
        <h2 id="cc-faq-title" className="cc-section__title">
          {t("commercialLandingFaqTitle")}
        </h2>
        <div className="cc-faq">
          {FAQ_KEYS.map((key) => (
            <FaqItem
              key={key}
              t={t}
              faqKey={key}
              open={openFaq === key}
              onToggle={() => setOpenFaq(openFaq === key ? "" : key)}
            />
          ))}
        </div>
      </section>
    </div>
  );
}

/** FAQ entries for FAQPage JSON-LD (same keys as the accordion). */
export function commercialLandingFaqJsonLd(t) {
  return FAQ_KEYS.map((key) => ({
    "@type": "Question",
    name: t(`commercialLandingFaq${key}Q`),
    acceptedAnswer: {
      "@type": "Answer",
      text: t(`commercialLandingFaq${key}A`),
    },
  }));
}
