import { aboutImg, KITS, OFFER_RESULTS, SAVINGS_MONTHS, TARIFF_MONTHS } from "./aboutData";
import { AboutSavingsChart, AboutTariffChart } from "./AboutBarChart";

export default function AboutOfferExample({ t, locale }) {
  return (
    <section id="about-offer" className="about-section about-section--light">
      <div className="about-wrap">
        <h2 className="about-h2">{t("aboutOfferTitle")}</h2>
        <p className="about-lead">{t("aboutOfferLead")}</p>

        <div className="about-offer-grid">
          <article className="about-card">
            <h3>{t("aboutOfferWasTitle")}</h3>
            <p>{t("aboutOfferWasText")}</p>
          </article>
          <article className="about-card">
            <h3>{t("aboutOfferSolutionTitle")}</h3>
            <p>{t("aboutOfferSolutionText")}</p>
          </article>
          <article className="about-card">
            <h3>{t("aboutOfferPriceTitle")}</h3>
            <p>{t("aboutOfferPriceText")}</p>
          </article>
        </div>

        <div className="about-offer-results">
          {OFFER_RESULTS.map((item) => (
            <article key={item.id} className="about-offer-results__item">
              <b>{t(item.valueKey)}</b>
              <span>{t(item.labelKey)}</span>
            </article>
          ))}
        </div>

        <h3 className="about-h3">{t("aboutKitsTitle")}</h3>
        <p className="about-lead about-lead--tight">{t("aboutKitsLead")}</p>
        <div className="about-kits">
          {KITS.map((kit) => {
            const img = aboutImg(kit.image);
            return (
              <a
                key={kit.id}
                className={"about-kit" + (kit.recommended ? " about-kit--recommended" : "")}
                href={kit.href}
              >
                {kit.recommended ? (
                  <span className="about-kit__badge">{t("aboutKitRecommended")}</span>
                ) : null}
                <div className={`about-kit__media about-kit__media--${kit.id}`}>
                <img
                  src={img.src}
                  srcSet={img.srcSet}
                  sizes="(max-width: 720px) 80vw, 280px"
                  alt=""
                  width={280}
                  height={280}
                  loading="lazy"
                />
                <img className="about-kit__logo" src={`${process.env.PUBLIC_URL || ""}/static/220-ems-wordmark.svg`} alt="" aria-hidden="true" />
                </div>
                <h4>{t(kit.nameKey)}</h4>
                <p className="about-kit__sub">{t(kit.subKey)}</p>
                <dl className="about-kit__rows">
                  <div>
                    <dt>{t("aboutKitPower")}</dt>
                    <dd>
                      {kit.power} {t("aboutKitKw")}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("aboutKitEnergy")}</dt>
                    <dd>
                      {kit.energy} {t("aboutKitKwh")}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("aboutKitPrice")}</dt>
                    <dd>
                      {kit.price} {t("aboutKitUsd")}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("aboutKitPayback")}</dt>
                    <dd>
                      {kit.payback} {t("aboutKitMonths")}
                    </dd>
                  </div>
                </dl>
              </a>
            );
          })}
        </div>

        <h3 className="about-h3">{t("aboutChartsTitle")}</h3>
        <p className="about-lead about-lead--tight">{t("aboutChartsLead")}</p>
        <div className="about-charts">
          <AboutSavingsChart months={SAVINGS_MONTHS} t={t} locale={locale} />
          <AboutTariffChart months={TARIFF_MONTHS} t={t} locale={locale} />
        </div>
      </div>
    </section>
  );
}
