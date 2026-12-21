import { EV_TILES } from "./aboutData";
import { AboutIcon } from "./AboutIcons";

const B2B_BILLING_HREF = "https://220-km.com/b2b";

export default function AboutEvBento({ t }) {
  return (
    <section id="about-ev" className="about-section about-section--black">
      <div className="about-wrap">
        <h2 className="about-h2 about-h2--on-dark">{t("aboutEvTitle")}</h2>
        <p className="about-lead about-lead--on-dark">{t("aboutEvLead")}</p>
        <div className="about-bento">
          <figure className="about-bento__media">
            <img
              className="about-bento__image"
              src={`${process.env.PUBLIC_URL || ""}/static/about/ev-charger-battery.png`}
              alt={t("aboutEvImageAlt")}
              width={560}
              height={420}
              loading="lazy"
            />
            <img className="about-bento__logo" src={`${process.env.PUBLIC_URL || ""}/static/220-km-wordmark.svg`} alt="" aria-hidden="true" />
            <img className="about-bento__battery-logo" src={`${process.env.PUBLIC_URL || ""}/static/220-ems-wordmark.svg`} alt="" aria-hidden="true" />
          </figure>
          <div className="about-bento__tiles">
            {EV_TILES.map((tile) => (
              <article key={tile.id} className="about-bento__tile">
                <AboutIcon name={tile.icon} className="about-bento__icon" />
                <h3>{t(tile.titleKey)}</h3>
                <p>{t(tile.textKey)}</p>
              </article>
            ))}
          </div>
        </div>
        <aside
          className="about-ev-discount"
          aria-label={t("aboutEvDiscountAria")}
        >
          <div className="about-ev-discount__copy">
            <p className="about-ev-discount__badge">
              {t("aboutEvDiscountBadge")}
            </p>
            <p className="about-ev-discount__text">
              {t("aboutEvDiscountText")}
            </p>
          </div>
          <a
            className="about-btn about-btn--pill about-ev-discount__cta"
            href={B2B_BILLING_HREF}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("aboutEvDiscountCta")}
          </a>
        </aside>
      </div>
    </section>
  );
}
