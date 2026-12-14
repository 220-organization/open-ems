import { IconChevron } from "./AboutIcons";

const LINKS = [
  { href: "#about-roi", labelKey: "aboutNavRoi" },
  { href: "#about-offer", labelKey: "aboutNavOffer" },
  { href: "#about-ev", labelKey: "aboutNavEv" },
  { href: "#about-case", labelKey: "aboutNavCase" },
];

export default function AboutLocalNav({ t }) {
  return (
    <nav className="about-local-nav" aria-label={t("aboutNavRoi")}>
      <div className="about-local-nav__inner">
        <a className="about-local-nav__brand" href="#about-hero">
          220 EMS
        </a>
        <div className="about-local-nav__links">
          {LINKS.map((item) => (
            <a key={item.href} href={item.href}>
              {t(item.labelKey)}
            </a>
          ))}
        </div>
        <a className="about-btn about-btn--pill about-btn--sm" href="#about-form">
          {t("aboutNavCta")}
          <IconChevron className="about-btn__chevron" />
        </a>
      </div>
    </nav>
  );
}
