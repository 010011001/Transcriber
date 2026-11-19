# Legal and privacy policy alignment

Revised 2026-11-15 for the retirement of conversational Voice AI and deployment
of text-only Chat Assistant and the reusable Knowledge Library.

November 19 package update: Terms now explain Starter/Creator private-chat
allowances and shared-credit billing. Privacy covers the new billing/usage
records and their owner-scoped data export. Those two pages are dated November
19; Cookies and Recording Consent retain November 15. See [package rules](PRICING_ACCESS.md).

## Findings and changes

- Terms and Privacy already named Reymark Fallorina as the individual operator
  and specified Philippine governing law. These existing identity/jurisdiction
  details are retained; no company, address or new jurisdiction was invented.
- Terms now cover text chat, library uploads, enabled-source disclosure,
  published assistant notices, connected actions, provider accounts and limits.
  Speech transcription, Live Coach and both translators remain supported.
  Historical Voice AI transcripts remain under transcript deletion controls.
  Existing prices, credit rates and tier rules were checked against billing
  configuration and left unchanged; Pro access wording now includes in-app and
  website chat, alongside the API.
- Privacy previously described EC2 in Sydney, said data never resided on the
  operator's equipment, and described a separate residential download proxy.
  These are obsolete. Current processing uses operator-managed equipment,
  Supabase, Redis, temporary media and R2, including encrypted database backups.
- Privacy now describes library text, search chunks, staged replacements,
  assistant links, chat history and relevant content sent to OpenAI. Raw file
  binaries for knowledge uploads are not retained. Transcription media has a
  separate temporary-file lifecycle; failed jobs can leave residual copies.
  The policy permits temporary upload working storage instead of promising
  RAM-only handling (multipart upload frameworks may spool to disk).
- Unsupported immediate provider deletion, unconditional no-training claims,
  a fixed 30-day log lifetime and a universal seven-year payment-record legal
  requirement were removed. The Codex account is operator-managed and currently
  on a personal ChatGPT subscription. The app cannot verify its training opt-out.
  Provider retention/training rules depend on product and account controls.
- Disabling knowledge affects future retrieval for that assistant. Deleting a
  source removes active text/chunks/links across assistants, but not prior saved
  replies. Deleting an assistant leaves reusable library documents in the account.
  Account deletion cascades library records. Caches, backups and external copies
  need separate handling; no instant universal erasure is promised.
- Cookie Policy now covers browser preferences, the widget's in-memory signed
  session token, conditional Cloudflare security cookies and actual expiry
  behavior. The incorrect `__cf_buid` name and fixed one-year durations were
  removed. Cloudflare Web Analytics is distinguished from security cookies.
- Recording Consent now separates text chat/document uploads from speech
  capture, explains acknowledgement versus participant consent, removes the
  oversimplified US state list and adds qualified, linked official guidance.
  The false UAE claim that there was no specific statute and the claim that a
  notice eliminates all legal risk were removed. Philippine RA 4200 is included.
- The Live Transcription acknowledgement now asks the user to confirm required
  notices/permissions. The endpoint still logs only the account holder's
  acknowledgement, best effort; logging failure does not block session start.
  The documents describe this implementation without promising an all-entry-point
  consent gate. No recording permissions are implied by accepting the terms.
- Help, Contact, How It Works and legal-page search descriptions now match these
  controls. Public footer includes a dated policy-update notice. All four legal
  pages show November 15, 2026. Existing legal aliases and signup links remain.

## Data export correction

`GET /auth/me/export` previously omitted the new Knowledge Library. It now includes
`knowledge_documents` (including pending replacement text) and
`assistant_document_links`, filtered by the authenticated owner. Worker tokens,
checksums and duplicate search indexes are excluded. Export table reads paginate
in deterministic order beyond a single Supabase response. Failed sections are
marked rather than silently represented as empty, including profile knowledge.

No schema migration, pricing change, AI-account setting change, customer email or
forced terms-acceptance reset is part of this revision. The public update notice
is used instead of sending email without an instruction to do so.

## Operational details still requiring operator confirmation

- Confirm the existing legal operator/jurisdiction details and a publishable
  business/contact address. No address is inferred from a device location.
- Confirm and document the actual processing countries/regions for the managed
  host and each provider; no fixed data-residency region is promised.
- Verify OpenAI personal-account model-improvement controls and AssemblyAI/Groq
  retention/training settings before making stronger privacy commitments. API
  or enterprise defaults must not be attributed to a personal subscription.
- Establish applicable financial-record retention and international-transfer
  safeguards for the actual operation. A notice alone does not establish these.
- Backups use seven weekday slots, replaced on successful runs; failed runs and
  manual recovery snapshots can retain older copies. Support must handle residual
  deletion requests and reapply deletions before a restored backup returns to use.

These copy updates do not certify legal compliance or verify the unresolved
account settings. The public policy explains the known limits.

## Primary sources checked on 2026-11-15

- [OpenAI data controls](https://help.openai.com/en/articles/7730893)
- [Groq data handling](https://console.groq.com/docs/your-data)
- [AssemblyAI data retention and model training](https://www.assemblyai.com/docs/data-retention-and-model-training)
- [Cloudflare cookies](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/cloudflare-cookies/)
- [Cloudflare Web Analytics](https://developers.cloudflare.com/web-analytics/about/)
- [18 U.S.C. § 2511](https://uscode.house.gov/us/usc/t18/s2511/)
- [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng/)
- [ICO lawful basis](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/a-guide-to-lawful-basis/)
- [Canada OPC customer telephone calls](https://www.priv.gc.ca/en/privacy-topics/surveillance/02_05_d_14/)
- [OAIC surveillance guidance](https://www.oaic.gov.au/privacy/your-privacy-rights/surveillance-and-monitoring/security-cameras)
- [UAE cybercrimes legislation, Article 44](https://uaelegislation.gov.ae/en/legislations/1526/download)
- [Philippines RA 4200](https://elibrary.judiciary.gov.ph/thebookshelf/showdocs/2/4442)

## Verification

- 67 focused export/auth/cookie unit tests passed. Export coverage includes 501
  documents/links, pending text, cross-owner isolation, internal-token omission
  and an explicit failed-section marker.
- 20 browser checks passed: public legal routes/aliases, provider/disclosure
  text, mobile overflow, and existing chat/library/CV/tier flows.
- Production frontend build passed. Existing bundle-size advisory remains.

- Deployed the built assets while preserving old hashed assets and atomically
  replacing the index. Prepared a private rollback copy of the prior index and
  auth source outside the repository. Restarted only the API for the export fix;
  no live speech or chat sessions were active. API health recovered successfully.
- Four production browser checks passed against `https://soundinked.com`, covering
  all six legal routes/aliases, update dates, policy text, links and mobile layout.
- Read-only live Supabase export probe for a random nonexistent owner returned
  all 12 sections empty without errors, verifying schema and pagination-query
  compatibility without reading customer content or creating records.
- Anonymous export returns 401 both at the application origin and through a
  real browser calling `https://api.soundinked.com/auth/me/export` (JSON response).
  The frontend uses this API hostname; frontend-host SPA fallback responses are
  not API export responses. No customer data, privacy settings or billing changed.
