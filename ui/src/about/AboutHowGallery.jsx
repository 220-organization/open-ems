import { useRef } from "react";
import { HOW_CARDS } from "./aboutData";
import { AboutIcon, IconArrow } from "./AboutIcons";

export default function AboutHowGallery({ t }) {
  const scrollerRef = useRef(null);

  const scrollByCard = (dir) => {
    const el = scrollerRef.current;
    if (!el) return;
    const card = el.querySelector(".about-gallery__card");
    const width = card ? card.getBoundingClientRect().width + 16 : 280;
    el.scrollBy({ left: dir * width, behavior: "smooth" });
  };

  return (
    <section id="about-how" className="about-section about-section--light">
      <div className="about-wrap">
        <h2 className="about-h2">{t("aboutHowTitle")}</h2>
        <p className="about-lead">{t("aboutHowLead")}</p>
        <div className="about-gallery">
          <div className="about-gallery__track" ref={scrollerRef}>
            {HOW_CARDS.map((card) => (
              <article key={card.id} className="about-gallery__card">
                <div className="about-gallery__icon">
                  <AboutIcon name={card.icon} />
                </div>
                <h3>{t(card.titleKey)}</h3>
                <p>{t(card.textKey)}</p>
              </article>
            ))}
          </div>
          <div className="about-gallery__arrows">
            <button type="button" className="about-gallery__arrow" onClick={() => scrollByCard(-1)} aria-label="←">
              <IconArrow direction="left" />
            </button>
            <button type="button" className="about-gallery__arrow" onClick={() => scrollByCard(1)} aria-label="→">
              <IconArrow direction="right" />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
