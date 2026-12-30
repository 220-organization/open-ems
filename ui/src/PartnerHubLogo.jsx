import { useCallback, useEffect, useRef, useState } from 'react';
import HubNewYear from './HubNewYear';
import {
  HUB_PARTNER_FLIP_MS,
  HUB_PARTNER_PROMOTIONS,
  readPinnedHubLogoIndexFromUrl,
  replaceUrlHubLogo,
} from './partnerPromotions';

const DOUBLE_CLICK_MS = 280;

export default function PartnerHubLogo({ t, flowEndsHere = false }) {
  const [index, setIndex] = useState(() => {
    const pinned = typeof window !== 'undefined' ? readPinnedHubLogoIndexFromUrl() : -1;
    return pinned >= 0 ? pinned : 0;
  });
  const [flipping, setFlipping] = useState(false);
  const [logoTick, setLogoTick] = useState(0);
  const clickTimerRef = useRef(null);

  const partner = HUB_PARTNER_PROMOTIONS[index] ?? HUB_PARTNER_PROMOTIONS[0];
  const hubLabel = partner.hubLabelText
    || (partner.hubLabelKey ? t(partner.hubLabelKey) : partner.name);
  const logoWide = Boolean(partner.logoWide);
  const logoDarkPad = Boolean(partner.logoDarkPad);
  const logoBare = Boolean(partner.logoBare);
  const logoWordmark = Boolean(partner.logoWordmark);

  const applyLogoFromUrl = useCallback(() => {
    const pinned = readPinnedHubLogoIndexFromUrl();
    setFlipping(false);
    setIndex(pinned >= 0 ? pinned : 0);
    setLogoTick(tick => tick + 1);
  }, []);

  useEffect(() => {
    if (!flipping) return undefined;
    const id = window.setInterval(() => {
      setIndex(i => (i + 1) % HUB_PARTNER_PROMOTIONS.length);
      setLogoTick(tick => tick + 1);
    }, HUB_PARTNER_FLIP_MS);
    return () => window.clearInterval(id);
  }, [flipping]);

  useEffect(() => {
    window.addEventListener('popstate', applyLogoFromUrl);
    return () => {
      window.removeEventListener('popstate', applyLogoFromUrl);
    };
  }, [applyLogoFromUrl]);

  useEffect(
    () => () => {
      if (clickTimerRef.current) window.clearTimeout(clickTimerRef.current);
    },
    [],
  );

  const openPartnerSite = useCallback(() => {
    window.open(partner.url, '_blank', 'noopener,noreferrer');
  }, [partner.url]);

  const handleClick = useCallback(() => {
    if (clickTimerRef.current) {
      window.clearTimeout(clickTimerRef.current);
      clickTimerRef.current = null;
      openPartnerSite();
      return;
    }
    if (flipping) {
      setFlipping(false);
      replaceUrlHubLogo(partner.id);
      clickTimerRef.current = window.setTimeout(() => {
        clickTimerRef.current = null;
      }, DOUBLE_CLICK_MS);
      return;
    }
    clickTimerRef.current = window.setTimeout(() => {
      clickTimerRef.current = null;
      setIndex(i => (i + 1) % HUB_PARTNER_PROMOTIONS.length);
      setLogoTick(tick => tick + 1);
      setFlipping(true);
      replaceUrlHubLogo(null);
    }, DOUBLE_CLICK_MS);
  }, [flipping, openPartnerSite, partner.id]);

  const handleKeyDown = useCallback(
    e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        handleClick();
      }
    },
    [handleClick],
  );

  const brandClass = flowEndsHere
    ? 'pf-hub-brand pf-hub-brand--flow-ends-here pf-hub-brand--partner-carousel'
    : 'pf-hub-brand pf-hub-brand--partner-carousel';
  const pausedClass =
    flipping || readPinnedHubLogoIndexFromUrl() < 0 ? '' : ' pf-hub-brand--partner-paused';

  return (
    <>
      <button
        type="button"
        className={`${brandClass}${pausedClass}`}
        onClick={handleClick}
        onKeyDown={handleKeyDown}
        aria-label={
          flipping
            ? t('hubPartnerCarouselAria', { name: partner.name })
            : t('hubPartnerPausedAria', { name: partner.name })
        }
        aria-live="polite"
      >
        <span
          className={`pf-hub-logo-stage${logoWide ? ' pf-hub-logo-stage--wide' : ''}${logoDarkPad ? ' pf-hub-logo-stage--dark' : ''}${logoBare ? ' pf-hub-logo-stage--bare' : ''}${logoWordmark ? ' pf-hub-logo-stage--wordmark' : ''}`}
          aria-hidden="true"
        >
          <img
            key={`${partner.id}-${logoTick}`}
            className={`pf-hub-logo${logoWide ? ' pf-hub-logo--wide' : ''}${flipping ? ' pf-hub-logo--flip-in' : ''}`}
            src={partner.logoSrc}
            alt=""
            width={logoWordmark ? 109 : logoWide ? 100 : 44}
            height={logoWordmark ? 59 : logoWide ? 50 : 44}
            loading="lazy"
            decoding="async"
            draggable={false}
          />
          {partner.id === 'vyrii' && <HubNewYear />}
        </span>
      </button>
      {partner.hideHubLabel ? null : <span className="pf-hub-label">{hubLabel}</span>}
    </>
  );
}
