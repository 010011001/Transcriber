# Booking & actions — connecting your own workflow

Lets your assistant **check availability** and **book appointments** through a
workflow you already control (n8n, Make, Zapier, or your own server). No OAuth,
no extra vendor account, and it works with whatever calendar or CRM you've
already automated.

We send the request. Your workflow answers with a sentence. The assistant reads
that sentence back to the person.

---

## Setup

**Integration → Booking & actions**

1. Paste your webhook URL. Must be `https://` and reachable from the internet.
2. Optionally set a **signing secret** so your workflow can verify the call
   really came from us.
3. Tick which actions your workflow handles — the assistant is only *offered*
   the ones you enable.
4. **Connect webhook**, then **Send a test call**. That fires a real
   `check_availability` and shows you exactly what came back, failures included.

Until a webhook is connected, the assistant is never even told these actions
exist. It won't promise to check a calendar it can't reach.

---

## What we send

`POST` to your URL, `Content-Type: application/json`:

```json
{
  "event": "tool.call",
  "timestamp": 1785200000,
  "tool": "check_availability",
  "arguments": {
    "startDateTime": "2026-07-29T14:00:00+08:00",
    "durationMinutes": 30,
    "timeZone": "Asia/Manila",
    "service": "Check-up"
  },
  "conversation": {
    "channel": "chat",
    "surface": "widget",
    "timezone": "Asia/Manila"
  }
}
```

`tool` is either `check_availability` or `book_appointment` — branch on it.

**`book_appointment` arguments** add the person's details:

```json
{
  "startDateTime": "2026-07-29T14:00:00+08:00",
  "durationMinutes": 30,
  "timeZone": "Asia/Manila",
  "name": "Maria Santos",
  "email": "maria@example.com",
  "phone": "+63 917 000 0000",
  "service": "Check-up",
  "notes": "First visit"
}
```

Dates are always **absolute ISO 8601 with a timezone**. The assistant resolves
"tomorrow at 2" against the real clock before calling you, so you never receive
a relative phrase.

---

## What to send back

```json
{ "result": "FREE — Wednesday 29 July, 2:00–2:30 PM is available." }
```

**Return prose, not data.** This is the single thing that decides whether the
assistant sounds competent. The string you return *is* what it reasons from:

| You return | The assistant says |
|---|---|
| `"BUSY — 2 PM is taken. Nearest free: 3 PM, 4:30 PM"` | *"2 o'clock's taken I'm afraid — I could do 3, or half four?"* |
| `{"available": false}` | *"That time isn't available."* — then stalls |

Give it the alternatives and it offers them. Give it a boolean and you get a
dead end and a frustrated visitor.

**Other shapes we accept**, because workflows return all sorts of things:

- `{"message": "..."}`, `{"text": "..."}`, `{"output": "..."}`, `{"answer": "..."}`
- A bare string, or an n8n-style array like `[{"result": "..."}]`
- A plain-text body with no JSON at all

If we can't recognise any of it, we hand the raw JSON to the assistant rather
than failing — it can usually still answer from it.

### Suggested wording

Lead with a word the model can't misread, then the detail:

```
FREE — Wed 29 July, 2:00–2:30 PM is available.
BUSY — 2 PM is taken. Nearest free: 3 PM, 4:30 PM, Thu 9 AM.
OUTSIDE HOURS — we're open Mon–Fri 9–5 and Sat 9–1.
BOOKED — confirmed for Wed 29 July at 2 PM. A confirmation email is on its way.
```

---

## n8n, concretely

1. **Webhook** node (POST) → copy its production URL into SoundInked.
2. **Switch** node on `{{ $json.tool }}` → two branches.
3. **check_availability branch:** Google Calendar → *Get Many Events* between
   `{{ $json.arguments.startDateTime }}` and the end of that slot.
4. **Code / Set** node → build the sentence:
   ```js
   const busy = $input.all().length > 0;
   return [{ json: { result: busy
     ? "BUSY — that slot is taken. Try 3 PM or 4:30 PM."
     : "FREE — that slot is available." } }];
   ```
5. **book_appointment branch:** Google Calendar → *Create Event*, then return
   `{"result": "BOOKED — confirmed for ..."}`.
6. **Respond to Webhook** node at the end of each branch.

> Set the Webhook node's response mode to **"Using Respond to Webhook node"**.
> On the default setting n8n replies instantly with its own acknowledgement and
> your sentence never reaches us.

---

## Verifying the call came from us

If you set a signing secret, every request carries:

```
X-SoundInked-Signature: sha256=<hex>
```

HMAC-SHA256 over the **exact raw body bytes** — hash before any JSON parsing or
re-serialising, or it won't match.

```js
const crypto = require('crypto');
const expected = 'sha256=' + crypto
  .createHmac('sha256', SIGNING_SECRET)
  .update(rawBody)
  .digest('hex');
// compare with timingSafeEqual
```

---

## Behaviour worth knowing

**Six-second timeout, no retry.** Someone is waiting in real time, so a slow
workflow becomes *"I couldn't check just now — can I take your details?"*
rather than a hung conversation. Keep the branch fast; don't send email inside
it.

**Every failure is still speakable.** Unreachable, HTTP 500, empty response, an
action you unticked — all become a polite fallback that offers to take contact
details. The assistant never shows an error or goes silent.

**It checks before it books.** `book_appointment`'s instructions forbid booking
a slot it hasn't just verified, and forbid booking before the person has
confirmed the day, the time and their name. Your workflow should still treat a
booking as untrusted input and re-check for conflicts.

**Two rounds maximum per turn.** Check then book, or check then answer. After
that the assistant must reply in words, so a confused model can't loop.

**Your endpoint sees no visitor identity.** `conversation` carries the channel,
surface and timezone — never a name, email or IP unless the person volunteered
it and the assistant passed it in `book_appointment`.

---

## When it isn't working

**"I can't check that directly"** — no webhook connected, or you unticked that
action. Check Integration → Booking & actions.

**"I couldn't check right now"** — we reached your workflow and it failed. The
connection card shows the last error; **Send a test call** shows the raw reply.

**The assistant ignores the answer** — you probably returned data instead of
prose. `{"available": true}` is technically accepted but gives it nothing to
say. Return a sentence.

**Times are wrong** — check the `timeZone` in `arguments`, and that your
calendar node isn't silently converting to UTC.

---

## Worked example: checking a real Google Calendar via n8n

Conflict detection is the easy half — Google's API is good at "is something
already here". The rules *around* it are what you add.

**Google Calendar node → Get Many Events**

- **After:** `{{ $json.arguments.startDateTime }}`
- **Before:** `{{ new Date(new Date($json.arguments.startDateTime).getTime() + ($json.arguments.durationMinutes || 30) * 60000).toISOString() }}`
- **Options → Single Events: ON** ← see the gotcha below

**Code node** — the conflict check is one line; the rest is the policy Google
has no idea about:

```js
const args   = $('Webhook').first().json.arguments;
const events = $input.all().filter(e => e.json.id);   // empty = nothing booked
const start  = new Date(args.startDateTime);

const OPEN = 9, CLOSE = 17;
const day = start.getDay();            // 0 = Sunday
const hour = start.getHours();

if (day === 0)
  return [{ json: { result: "CLOSED — we're closed Sundays. Offer Mon-Sat." } }];

if (hour < OPEN || hour >= CLOSE)
  return [{ json: { result: `OUTSIDE HOURS — we're open ${OPEN}:00-${CLOSE}:00. Offer a time in that range.` } }];

if (start < new Date(Date.now() + 2 * 3600e3))
  return [{ json: { result: "TOO SOON — we need 2 hours' notice. Offer something later." } }];

if (events.length)
  return [{ json: { result: "BUSY — that slot is taken. Offer 3 PM or 4:30 PM instead." } }];

return [{ json: { result: "FREE — that slot is available." } }];
```

Then **Respond to Webhook**.

### Two things that will bite you

**Turn on "Single Events."** Without it Google returns a recurring event as one
master entry instead of expanding each occurrence — so a weekly "Staff meeting,
Tuesdays 2pm" won't appear when you query next Tuesday, and the assistant will
confidently book straight over it. Fails silently, and only on recurring blocks.

**`durationMinutes` is optional**, hence the `|| 30`. Without a fallback you get
an `Invalid Date`, an empty result set, and a slot that reads as free.

### Why this is most of what a direct Google integration would give you

Reaching Google is the easy part. The hours, buffers and lead time above are
yours to write either way — which is why Cal.com, where all of that is already
solved, is usually the better trade.
