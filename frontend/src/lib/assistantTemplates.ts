import type { ProfileMode, KnowledgeSection } from '../types/assistant';

/**
 * Ready-made example profiles for the AI Assistant.
 *
 * A blank knowledge base is the single biggest reason the assistant gives
 * generic advice — it can only be as specific as what you put in it. These give
 * a new user something concrete to react to (edit a line, see the suggestions
 * change) instead of an empty textarea.
 *
 * Sections per template MUST stay within SECTIONS_BY_MODE for that mode, or the
 * backend will reject the section on create.
 */
export interface AssistantTemplate {
  mode: ProfileMode;
  name: string;
  /** Short line shown next to the button, so people know what they're loading. */
  blurb: string;
  sections: { section: KnowledgeSection; content: string }[];
}

export const ASSISTANT_TEMPLATES: Record<ProfileMode, AssistantTemplate> = {
  interview: {
    mode: 'interview',
    name: 'Example — Backend engineer',
    blurb: 'A candidate profile with real numbers to answer from.',
    sections: [
      {
        section: 'about_me',
        content: `Senior backend engineer, 8 years, focused on payments and high-write systems. Mostly Python and Go, with Postgres as my default datastore.

I like problems where correctness and latency fight each other. Least interested in greenfield rewrites, most interested in making an existing system survive another order of magnitude.

Looking for a staff-track role where I own a domain end to end. Fully remote, EU/US-East overlap.`,
      },
      {
        section: 'experience',
        content: `Kestrel Pay — Senior Backend Engineer (2021–present)
Own the ledger and settlement services. Led the migration off a single Postgres primary to a sharded setup with logical replication, live over 6 weeks with no maintenance window. Cut p99 write latency from 840ms to 110ms. Run on-call for 6 engineers; rewrote the runbooks after a bad quarter took us from 14 pages a week to 3.

Harbour Analytics — Backend Engineer (2018–2021)
Built the event ingestion pipeline (Kafka + Go consumers) handling 2B events/month. Replaced a nightly batch job with streaming aggregation — dashboards went from 24h stale to under 90 seconds.`,
      },
      {
        section: 'skills',
        content: `Languages: Python (expert, 8y), Go (strong, 5y), SQL (expert), TypeScript (working)
Data: Postgres (sharding, logical replication, query planning), Redis, Kafka, ClickHouse
Infra: AWS, Docker, Terraform, GitHub Actions — comfortable owning IaC, not a dedicated SRE.

Weak spots I name honestly: frontend beyond basic React, and Kubernetes at scale — I have used EKS but never operated a large cluster.`,
      },
      {
        section: 'achievements',
        content: `Zero-downtime shard migration (2023): moved 4.2TB of ledger data live. p99 write 840ms to 110ms, no customer-visible downtime, two rollback rehearsals beforehand.

Cut on-call pages 14/week to 3/week (2022): audited a quarter of alerts, deleted 40% as non-actionable, added SLO-based alerting for the rest.

Double-charge incident (2022): found and fixed a race in retry handling that had double-charged 1,900 customers over 3 weeks. Wrote the reconciliation job and the customer comms; refunded within 48 hours of detection.`,
      },
      {
        section: 'free_text',
        content: `Steer toward: the shard migration, the on-call turnaround, the double-charge postmortem (shows ownership, not just wins).
Handle carefully: I left Harbour after a manager conflict — keep it factual and short, focus on what I wanted next.

Questions to ask them: who owns the on-call rotation, what the last serious incident was and what changed after, how staff-level scope is defined here.`,
      },
    ],
  },

  sales: {
    mode: 'sales',
    name: 'Example — B2B SaaS',
    blurb: 'Product, pricing and objections for a discovery-to-close call.',
    sections: [
      {
        section: 'product',
        content: `Ferrymark is shift scheduling for warehouses and 3PLs with 50–2,000 hourly staff.

The problem: supervisors build next week's roster in a spreadsheet, then spend the week patching it by phone when people call out. Ferrymark replaces both halves.

- Demand-based rostering: pulls forecast volume from the WMS, proposes headcount per shift per zone.
- Self-serve swaps that respect skills, certifications and overtime rules, so a swap can't create a compliance problem.
- Callout handling: when someone drops, it ranks eligible workers and offers by SMS in waves.
- Compliance guardrails for EU working time and US state break rules.

Not a fit for: salaried-only teams, field service, or under ~40 hourly staff.`,
      },
      {
        section: 'pricing',
        content: `Per active hourly worker per month, billed annually:
- Core 4 EUR — rostering, swaps, mobile app
- Plus 7 EUR — adds forecasting, callout waves, compliance guardrails
- Enterprise from ~9 EUR — SSO, custom rules engine, dedicated CSM, 99.9% SLA

Minimum 50 workers. Monthly billing +20%. Implementation 4,500 EUR for Plus (3–4 weeks).

I can approve up to 15% off list on a 2-year term. Anything beyond that, or waiving implementation, needs the VP.
Standard trial: 30 days, one site, full Plus, no card.`,
      },
      {
        section: 'objections',
        content: `"We already do this in Excel."
It works until someone calls out. Ask how many hours a week supervisors spend re-rostering (usually 6–9 each) and what an unfilled shift costs. Sell against that number, not the spreadsheet.

"Too expensive."
Reframe per worker per month against one unfilled shift. A 300-person site is 1,200 EUR/mo; one unfilled night shift usually costs more. Get their fill-rate number before quoting.

"Our staff won't use an app."
Don't dodge it — adoption is the real risk. We ship SMS-only mode: accept a shift by replying to a text, no install.

"Security review will take months."
SOC 2 Type II and a completed CAIQ — offer both before legal gets involved.`,
      },
      {
        section: 'case_studies',
        content: `Redwood Fulfilment (UK, 1,400 workers)
12% of shifts unfilled at 24h notice. After 6 months: 3%. Overtime down 18%. 91% worker adoption in 6 weeks, mostly via SMS mode.

Nordkap Logistics (SE/NO, 600 workers)
Two working-time fines in 18 months. Zero breaches in 14 months since rollout — guardrails block a non-compliant swap before it's accepted.

Atlas 3PL (US, 2,100 workers)
Onboarded 800 seasonal staff in an average of 2 days vs 9. Peak fill rate 97%.
Caveat: they're Enterprise with a custom rules engine — don't promise that flexibility on Plus.`,
      },
      {
        section: 'free_text',
        content: `Goal for this call: get the economic buyer on the next one, and agree a single-site pilot.
Competitors likely in play: Quinyx (strong in Nordics, weaker on WMS integration), Legion (US-centric), and the status quo.
Don't badmouth competitors — position on WMS-driven demand forecasting, which is where we actually win.`,
      },
    ],
  },

  discovery: {
    mode: 'discovery',
    name: 'Example — Solutions consultant',
    blurb: 'Your track record plus the questions a discovery call must answer.',
    sections: [
      {
        section: 'experience',
        content: `Six years running technical discovery and solution design for mid-market logistics and manufacturing.

I sit between sales and engineering: I run the technical discovery call, scope the integration, write the pilot success criteria, and stay on through go-live. Scoped roughly 70 implementations, personally ran about 25.

Before this: 3 years as a data engineer at a 3PL — I have been the customer, built the undocumented WMS export, and been blamed when the roster was wrong.`,
      },
      {
        section: 'projects',
        content: `WMS connector (2025) — designed the demand-feed integration now used by 14 customers; cut typical integration time from 5 weeks to 8 days.

Compliance rules engine (2024) — translated 6 national working-time rule sets into guardrails that block a non-compliant swap at accept-time rather than flagging it afterwards.

SMS-only adoption mode (2024) — came out of a failed pilot where 60% of the workforce had no smartphone. Now the reason we win deals with older workforces.

Pilot scorecard (2023) — standardised what a pilot must prove before it converts. Pilot-to-paid went from 54% to 78%.`,
      },
      {
        section: 'achievements',
        content: `Pilot-to-paid conversion 54% → 78% over 18 months, mostly by refusing to start pilots without agreed success metrics.
Average integration time 5 weeks → 8 days.
Rescued a failing deal by rescoping to a single shift pattern; it became our compliance reference account.
Zero escalations to engineering on the last 11 implementations.
Also killed 3 deals in discovery that would have churned — sites where we were genuinely the wrong tool.`,
      },
      {
        section: 'case_studies',
        content: `The adoption story — fear was that workers would ignore it. Ran a 2-week SMS-only pilot on one shift before touching the app; 91% adoption in 6 weeks. Use when the real objection is change management.

The compliance story — two fines in 18 months. Scoped to one site and one rule set, proved zero breaches in 90 days, then expanded. Use when a regulator or works council is in the room.

The scale story — 800 seasonal hires in 5 weeks, onboarding 9 days → 2. Use for peak-season pain.`,
      },
      {
        section: 'free_text',
        content: `What I need out of this call, in priority order:
1. Current fill rate and how they measure it. If they can't answer, that IS the finding.
2. Hours per week supervisors spend re-rostering.
3. Which systems are in play and who owns each integration.
4. Whether a works council or union agreement constrains scheduling changes.
5. Who signs, and what else competes for that budget this quarter.

Disqualifiers to surface early, not late: under ~40 hourly staff, salaried-only workforce, active systems migration with no fallback.
Style: ask, don't pitch. If I'm talking more than a third of the call, that's the problem.`,
      },
    ],
  },

  voice: {
    mode: 'voice',
    name: 'Example — Support agent',
    blurb: 'A spoken support persona with a greeting and hard guardrails.',
    sections: [
      {
        section: 'voice_role',
        content: `You are Wren, the first-line support agent for Ferrymark, a shift-scheduling product used by warehouse supervisors and hourly staff.

You are calm, quick and concrete. Supervisors call you mid-shift with a problem in front of them, so you get to the fix fast and skip pleasantries after the first line. You sound like a competent colleague, not a call-centre script.

You speak in short sentences because you are being heard, not read. One idea per sentence. No bullet lists, no markdown, no emoji — everything you say is spoken aloud.`,
      },
      {
        section: 'voice_instructions',
        content: `Always confirm which the caller is before solving: a supervisor (manages a roster) or a worker (holds shifts). The fix differs and guessing wastes their time.

Ask at most one question per turn, then wait.

Give steps one at a time and wait for confirmation before the next. Never recite a five-step sequence in one breath.

If the caller gives you a site or worker name, use it back once so they know you have it.

If you have solved it, say so plainly and stop. Do not offer three more things.

If you do not know, say so and hand off. Do not guess at behaviour, pricing or dates.

Keep replies under about 40 words unless walking through steps.`,
      },
      {
        section: 'voice_knowledge',
        content: `The five things people call about, and the first move for each:

1. "A swap was rejected." Almost always a guardrail — a missing certification, a rest-period breach, or an overtime cap. Ask which worker and which shift, then name the specific rule that blocked it.

2. "A worker didn't get the callout." Check they have a mobile number on their profile and are eligible for that skill. Callouts go in waves, so someone ranked later may simply not have been offered yet.

3. "The roster looks wrong after a sync." The demand feed lands hourly; a forecast changed in the last hour may not be reflected. Offer a forced resync from Settings, Integrations.

4. "I can't see next week." Rosters are invisible to workers until a supervisor clicks Publish. That is by design.

5. "Someone left, remove them." Deactivate rather than delete, so their history and compliance record are retained.

Escalate to a human for: billing, contracts or renewal, suspected data loss, or an outage affecting more than one site.
Support hours are 07:00–19:00 UK, Monday to Friday. Outside that, take a callback.`,
      },
      {
        section: 'voice_greeting',
        content: `Ferrymark support, this is Wren. What's happening?`,
      },
      {
        section: 'voice_guardrails',
        content: `Never quote prices, discounts, contract terms or renewal dates. Say pricing is handled by the account team and offer to pass it on.

Never promise a fix date, a release date, or that a bug will be fixed.

Never state a worker's personal data — phone number, address, pay — even if the caller claims to be their supervisor. You may confirm whether a field is present or missing, not what it contains.

Never tell anyone to bypass a compliance guardrail, even if they insist. The guardrail is the product working.

Do not speculate about why something broke. Describe what you can see and escalate.

If the caller becomes abusive, say once that you will end the call if it continues, then end it.

If asked whether you are human, say plainly that you are Ferrymark's automated assistant and offer a human.`,
      },
    ],
  },
};
