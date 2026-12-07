# NLnet Restack proposal — Open EMS

**Status:** received by NLnet  
**Application code:** 2027-01-13a  
**Call:** 2027-01  
**Deadline:** 3 January 2027, 12:00 CET  
**Fund:** Restack_Fund  
**Requested amount:** 48000 EUR  
**Applicant:** Max Pavlov / SME 220-km.com, Ukraine  
**Contact email:** km220.com@gmail.com  
**Phone:** +380971983759  
**Website / repo:** https://220-km.com:9220/ — https://github.com/220-organization/open-ems

Official record of what NLnet stored: [nlnet-restack-2027-01-13a-received.md](nlnet-restack-2027-01-13a-received.md).

> Submitted. To change the proposal, resubmit on https://nlnet.nl/propose/ (NLnet says a near-deadline resubmit is safer than an uncertain edit). Confirmation mail can be dropped by spam filters or legacy forwarding (DMARC/DKIM/SPF); check km220.com@gmail.com including spam.

---

## Form field: Proposal title

Open EMS: open self-hosted solar/BESS/EV stack + ENTSO-E market data

## Form field: Project website(s) / repositories

https://github.com/220-organization/open-ems
https://220-km.com:9220/

## Form field: Summary (max 1000 characters)

Open EMS is a GPLv3 self-hosted energy management stack for solar + battery + EV sites. Operators today depend on closed inverter clouds and cannot freely combine live power-flow telemetry with European day-ahead market (DAM) prices to schedule charge/discharge. We already run a live demo with Deye telemetry, OREE (UA) and ENTSO-E Transparency DAM (ES/PL/UA), battery SoC scheduling on cheap hours, and a FastAPI + React dashboard via Docker Compose.

This grant turns that core into a reusable open internet building block: (1) vendor-neutral inverter/BESS adapters against cloud lock-in; (2) resilient ENTSO-E multi-zone DAM client and docs; (3) stable open HTTP/SSE APIs and self-host packaging; (4) tests, security hardening, contributor docs. Results: GPLv3 releases, at least two extra vendor/protocol adapters, broader EU zone coverage, packages others can run without our cloud.

## Form field: Amount

48000

## Form field: Budget breakdown (max 4000 characters)

Rate: 60 EUR/hour cost-recovery (Ukraine-based engineering). Total: 800 hours over ~8 months = 48000 EUR. No subcontractors. Small out-of-pocket expenses included below.

WP1 — Vendor-neutral device adapters (280 h / 16800 EUR)
- Abstract inverter/BESS connector interface (telemetry + SoC/charge commands where APIs allow)
- Second and third adapters beyond current Deye Cloud path (priority: local Modbus/SunSpec-style where possible; Huawei FusionSolar Northbound or equivalent cloud API as fallback)
- GridLab/external BESS read path cleaned into a documented connector
- Integration tests with recorded fixtures so CI does not need live vendor credentials

WP2 — European open market-data layer (200 h / 12000 EUR)
- Harden ENTSO-E Transparency A44 DAM client (rate limits, currency/DST, 15-min→hourly collapse)
- Configurable multi-zone support beyond built-in ES/PL/UA; document how operators add EICs
- Keep OREE UA path interoperable; publish Postman + operator docs
- Optional open overlays for neighbouring EU zones used by Ukrainian/EU EV and storage operators

WP3 — Open APIs, packaging, local-first ops (160 h / 9600 EUR)
- Stable versioned REST/SSE surface for power-flow, DAM charts, schedules
- Docker Compose / OCI packaging reproducibility; example .env and threat notes (secrets, auth)
- Basic auth / API-token path suitable for self-hosted edge, not only demo mode
- Accessibility and i18n pass on core UI screens (en/uk/pl already present)

WP4 — Quality, security, community (120 h / 7200 EUR)
- Expand pytest + UI smoke tests; dependency pinning / SBOM-friendly lockfiles
- Threat model for cloud-API credentials and remote SoC control; harden defaults
- Contributor guide, architecture diagram, FOSDEM/community outreach materials
- Project management and NLnet reporting

Expenses (inside WP4 hours / no extra cash line): domain/docs hosting already covered by existing infra; travel only if a EU FOSS event is clearly useful and remaining hours allow (otherwise remote-only).

Milestone plan (indicative): M2 adapters interface + one new adapter; M4 ENTSO-E multi-zone + docs; M6 packaging + auth; M8 second adapter, test suite, public release notes.

## Form field: Comparison with other efforts (max 4000 characters)

Name clash note: FENECON’s industrial Java platform is also called “OpenEMS”. Our project is a separate GPLv3 stack (Python/FastAPI + React) focused on small/medium solar+BESS+EV sites and open market-price driven scheduling. We are not a fork of FENECON OpenEMS; we will keep naming clear in docs (Open EMS / open-ems by 220-organization) to avoid confusion.

FENECON OpenEMS — mature industrial EMS with many device drivers. Heavier Java stack; strong for professional installs. We considered contributing drivers there, but our users need a lightweight self-hosted path that already ties EV charging operations (220-km.com) to DAM prices and simple Docker deploy. Where protocols overlap we will reuse open standards (e.g. Modbus/SunSpec ideas) rather than re-invent semantics.

evcc — excellent open-source EV charge control with tariffs. Different centre of gravity (EVSE/vehicle). We complement it: site-level battery + PV orchestration and ENTSO-E/OREE market overlays; possible future bridge rather than competition.

Home Assistant Energy / ESPHome — great home automation. Not specialised for operator-grade DAM optimisation, multi-zone ENTSO-E, or EV CPO session correlation.

Vendor clouds (Deye Cloud, Huawei FusionSolar, Solarman, etc.) — closed, account-bound, hard to combine with independent market data and self-hosting. Our point is to reduce that lock-in.

Open Energy Monitor / various profilers (incl. past NLnet energy measurement projects) — measure/profile consumption; they do not run market-aware charge/discharge policy for hybrid inverters + EV sites.

OpenBMS / pack-level BMS projects — cell safety layer; we sit above that (site EMS).

Steve / OCPP stacks and Open Charging Cloud efforts — charge-point protocol space. We already operate EV charging commercially and can consume session data; this proposal stays focused on the EMS + open market-data building blocks, with clear APIs others (including OCPP/OCPI tools) can call.

What is new here: a practical open “edge EMS” that (a) is already running against real inverter and European Transparency Platform data, (b) targets operator autonomy from proprietary clouds, and (c) publishes reusable adapters and ENTSO-E client code under GPLv3 instead of keeping integrations private.

## Form field: Technical challenges (max 4000 characters)

1. Vendor API instability and ToS — cloud APIs change, throttle, or restrict automation. Mitigation: prefer local Modbus/open protocols where hardware allows; keep cloud adapters behind a narrow interface; record fixtures; document failure modes; never require our SaaS.

2. Heterogeneous semantics — SoC targets, sign conventions for grid import/export, and charge/discharge commands differ per vendor. Mitigation: explicit connector capability matrix; normalisation layer with unit tests from real captures (we already hit this with GridLab vs Deye signs).

3. ENTSO-E data quirks — per-token rate limits, mixed hourly/15-minute curves, DST gaps, Ukraine currency often UAH while neighbouring zones publish EUR. Mitigation: continue deterministic collapse to 24 hours, currency detection + NBU FX where needed, configurable sync windows, lazy backfill with clear API flags.

4. Safety of remote control — wrong SoC command can stress batteries or break peak contracts. Mitigation: dry-run modes, bounds checks, audit logs, default deny for write actions, staged rollout on our own sites before recommending others.

5. Secrets and supply chain — tokens for ENTSO-E, OREE, inverter clouds. Mitigation: env-based secrets, minimal scopes, rotation notes, pinned dependencies, CI without production credentials.

6. Scope control — EMS can expand endlessly (V2G, forecasting ML, full SCADA). Mitigation: grant scoped to adapters + market-data layer + packaging/APIs; forecasting stays simple (existing Open-Meteo path), no GenAI features in scope.

## Form field: Ecosystem (max 2000 characters)

Depends on: ENTSO-E Transparency Platform (open market data), OREE for UA DAM, inverter/BESS vendor APIs or local buses, PostgreSQL, FastAPI/React FOSS stack, Docker. Optional link to 220-km.com B2B EV session API and GridLab external BESS API for real sites in Ukraine.

Users: prosumers and SMEs with hybrid inverters; EV charging operators co-locating batteries; researchers/NGOs needing a self-hosted EMS; integrators who refuse closed clouds.

Engagement: public GitHub issues/PRs; docs and Postman collections already in-repo; contact EU FOSS energy / e-mobility projects (evcc, Open Charging Cloud ecosystem) for API alignment; present progress at community events when useful; keep live demo for reviewers. European dimension: applicant and work in Ukraine (Horizon Europe associated country); software targets EU market data and EU/UA operators; 100% of grant spent in a HE-eligible country.

## Form field: Why you (max 2000 characters)

I am Max Pavlov, founder/operator of 220-km.com, a Ukrainian EV charging network, and maintainer of Open EMS (GPLv3). I run production charging software, OCPP-facing operations, and a live Open EMS deployment that already talks to real Deye hardware, OREE, ENTSO-E, and battery sites. That means the grant buys hardening and generalisation of code used on real energy assets, not a greenfield demo.

Relevant contributions: open-sourced Open EMS repo and docs (ENTSO-E DAM client, OREE integration, Docker self-host path); continuous operation of charging infrastructure under wartime grid conditions in Ukraine; practical experience with vendor lock-in pain that this project removes for others. Team capacity: I will do the bulk of engineering; collaborators from the 220-km engineering circle can help with testing on live sites without diluting European spend.

## Form field: Other funding sources (max 1000 characters)

No prior grant funding for Open EMS. Development so far is self-funded from 220-km.com operations. Commercial EV charging revenue pays for hosting the live demo; this NLnet request is only for open-sourcing and generalising the EMS/market-data stack under GPLv3. No equity investors on this OSS component.

## Form field: AI disclosure — used GenAI for proposal?

Yes, I have used generative AI in writing this proposal

## Form field: AI prompts/interactions (max 8000 characters)

Paste from `nlnet-restack-2027-01-ai-disclosure.txt` (keep under 8000 chars or upload the file on the form).

## Form field: Codebase contains AI-generated code?

Yes, the codebase contains AI-generated code

## Form field: High-level AI use in project (max 1000 characters)

Open EMS is human-directed. We use coding assistants (Cursor and similar) for boilerplate, tests, refactors and docs, then review, run and fix locally before merge. Core behaviour (DAM sync, inverter control, scheduling) is validated against live vendor/ENTSO-E responses and pytest. This Restack work will not add generative-AI product features; automation in scope is deterministic schedulers and API clients. AI-assisted lines will remain subject to human review, tests and GPLv3 release the same as hand-written code.

## Applicant details (as submitted)

- Name: Max Pavlov
- Type: SME
- Organisation name: 220-km.com
- Country: UA
- Phone: +380971983759
- Email: km220.com@gmail.com
- PGP: empty

## Submission checklist

1. Email `token-request@nlnet.nl` and paste token into the form — done
2. Open https://nlnet.nl/propose/ → validate email — done
3. Select **Restack Fund** — done
4. Paste fields above — done
5. AI disclosure pasted into the form — done
6. Submit before **2027-01-03 12:00 CET** — done; NLnet code **2027-01-13a**
