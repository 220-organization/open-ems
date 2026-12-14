import { useState } from "react";
import { ABOUT_STATIC, FAQ_ITEMS } from "./aboutData";

const KP_PDF_HREF = `${ABOUT_STATIC}/kp-bess-125-241.pdf`;

export default function AboutFaq({ t }) {
  const [openId, setOpenId] = useState(FAQ_ITEMS[0]?.id || null);

  return (
    <section id="about-faq" className="about-section about-section--white">
      <div className="about-wrap about-wrap--narrow">
        <h2 className="about-h2">{t("aboutFaqTitle")}</h2>
        <div className="about-faq">
          {FAQ_ITEMS.map((item) => {
            const open = openId === item.id;
            return (
              <div key={item.id} className={"about-faq__item" + (open ? " about-faq__item--open" : "")}>
                <button
                  type="button"
                  className="about-faq__q"
                  aria-expanded={open}
                  onClick={() => setOpenId(open ? null : item.id)}
                >
                  <span>{t(item.qKey)}</span>
                  <span className="about-faq__chevron" aria-hidden="true" />
                </button>
                {open ? (
                  <div className="about-faq__a">
                    {item.id === "install" ? (
                      <>
                        {t("aboutFaqInstallABefore")}
                        <a href={KP_PDF_HREF} target="_blank" rel="noopener noreferrer">
                          {t("aboutFaqInstallALink")}
                        </a>
                        {t("aboutFaqInstallAAfter")}
                      </>
                    ) : (
                      t(item.aKey)
                    )}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
