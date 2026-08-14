-- Migration 37: let a customer bring their OWN Facebook app.
--
-- App Review is only needed to message Pages you do NOT own. A customer's own
-- app messaging their own Page needs nothing — they are the admin of both — so
-- this route works today, with no business verification and no waiting.
--
-- EACH CONNECTION GETS ITS OWN WEBHOOK URL, and that is the whole design.
-- Sharing one endpoint across customers breaks two things that cannot be
-- worked around:
--
--   signatures  every app signs with ITS OWN secret, so a shared URL would
--               force us to parse the unverified body to guess which app sent
--               it and only then verify — authenticating after parsing, which
--               is the exact ordering to avoid
--   handshake   Meta's setup call presents THEIR verify token, so a shared URL
--               would have to accept any registered token, weakening it to
--               "any customer's token opens any customer's webhook"
--
-- With a slug in the path both become an indexed lookup done BEFORE the body
-- is touched.
--
-- The credentials themselves stay in user_connections, whose module docstring
-- promises decryption happens in one auditable place. Only the lookup key is
-- indexed here.

CREATE UNIQUE INDEX IF NOT EXISTS user_connections_webhook_slug_idx
    ON public.user_connections ((config ->> 'webhook_slug'))
    WHERE config ? 'webhook_slug';

COMMENT ON INDEX public.user_connections_webhook_slug_idx IS
    'Per-connection webhook path for bring-your-own Facebook apps. Unique so a '
    'slug can never resolve to two accounts; partial so rows without one (every '
    'other provider) cost nothing.';
