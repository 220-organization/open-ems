import { useEffect, useRef, useState } from "react";
import { aboutImg, HERO_STATS } from "./aboutData";
import { IconChevron } from "./AboutIcons";

function useCountUp(target, enabled) {
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (!enabled) {
      setValue(target);
      return undefined;
    }
    const reduce =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (reduce) {
      setValue(target);
      return undefined;
    }
    let frame = 0;
    const start = performance.now();
    const duration = 900;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - p) ** 3;
      setValue(target * eased);
      if (p < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, enabled]);
  return value;
}

function HeroStat({ stat, t, locale, visible }) {
  const raw = useCountUp(stat.value, visible);
  const abs = Math.abs(raw);
  const decimals = Number.isInteger(stat.value) ? 0 : 1;
  const formatted =
    locale === "en"
      ? abs.toFixed(decimals)
      : abs.toFixed(decimals).replace(".", ",");
  const sign = stat.value < 0 ? "−" : "";
  return (
    <article className="about-stat">
      <b>
        {sign}
        {formatted}
        <span className="about-stat__suffix">{t(stat.suffixKey)}</span>
      </b>
      <span>{t(stat.labelKey)}</span>
    </article>
  );
}

export default function AboutHero({ t, locale }) {
  const img = aboutImg("hero-cabinet");
  const ref = useRef(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return undefined;
    }
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          obs.disconnect();
        }
      },
      { threshold: 0.2 },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  return (
    <section id="about-hero" className="about-section about-section--black about-hero" ref={ref}>
      <div className="about-wrap about-hero__wrap">
        <h1 className="about-hero__title">{t("aboutHeroTitle")}</h1>
        <p className="about-hero__sub">{t("aboutHeroSub")}</p>
        <div className="about-hero__cta">
          <a className="about-btn about-btn--pill" href="#about-form">
            {t("aboutHeroCtaPrimary")}
          </a>
          <a className="about-btn about-btn--link" href="/">
            {t("aboutHeroCtaDemo")}
            <IconChevron className="about-btn__chevron" />
          </a>
        </div>
        <figure className="about-hero__figure">
          <img
            className="about-hero__cabinet"
            src={img.src}
            srcSet={img.srcSet}
            sizes="(max-width: 720px) 100vw, 720px"
            alt={t("aboutHeroImageAlt")}
            width={720}
            height={900}
            loading="eager"
          />
          <img
            className="about-hero__cabinet-logo"
            src={`${process.env.PUBLIC_URL || ""}/static/220-ems-wordmark.svg`}
            alt=""
            aria-hidden="true"
          />
        </figure>
        <div className="about-hero__stats">
          {HERO_STATS.map((stat) => (
            <HeroStat key={stat.id} stat={stat} t={t} locale={locale} visible={visible} />
          ))}
        </div>
      </div>
    </section>
  );
}
