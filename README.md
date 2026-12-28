# AssetWorks Facilities: Free-Only Cloud Agent + Marketing Review Demo

**Python 3.10+**, standard library only. No local LLM installation required.

A scheduled agent drafts a complete daily marketing newsletter option from official AssetWorks sources: blog articles, case studies, Learning Center resources, AssetWorld sessions, ACE training, YouTube videos and Office Hours, upcoming events, and one product spotlight. That gives the team 7 drafts a week to pick from. A static editorial dashboard lets a reviewer edit, approve, request revisions, and schedule each draft. It also lets the team tick highlights from several drafts and build one combined weekly issue. Nothing is sent to customers.

## How it works

1. **GitHub Actions** runs `agent.py --live` once a day at 12:00 UTC (7:00 AM Eastern) and on manual start. That gives the team 1 draft a day, and 7 a week, to choose from. To make more drafts in a day, start a run by hand with the `count` input (1 to 3 drafts per run), or change the cron in `newsletter.yml`.
2. The agent reads these official sources:
   - https://www.goassetworks.com/blog (pages 1 to 3, up to 18 articles, newest first) for blog posts.
   - https://www.goassetworks.com/success-stories and https://www.goassetworks.com/case-studies for case studies (USC, University of Florida, ReADY Request, Caltech, Appalachian State).
   - https://www.goassetworks.com/blog/tag/... for Learning Center content types: case studies, infographics, webinars, ebooks, videos, and templates.
   - https://fac.goassetworks.com/assetworld and https://fac.goassetworks.com/assetworld-breakouts for AssetWorld 2027 sessions (18 sessions). AssetWorld also appears in upcoming events.
   - https://fac.goassetworks.com/ace and https://fac.goassetworks.com/ace-faq for ACE training tracks and FAQ answers (including pricing).
   - The official AssetWorks YouTube channel (https://www.youtube.com/@AssetWorks) and its Office Hours playlist. Only Facilities and higher education videos pass the filter; Fleet and Parks videos are skipped.
   - https://www.goassetworks.com/events for upcoming events (the Past Events section is ignored) plus AssetWorld.
   - https://www.goassetworks.com/our-products for products with official descriptions and links (about 30 products).
3. The free models choose 2-3 stories from any story source, 0-3 upcoming events, and one product spotlight, and write the subject, preheader, intro, story summaries, and spotlight text. Each story keeps its source label (Blog, Case study, Learning Center, AssetWorld, ACE training, or YouTube) on the desk.
4. **No new posts?** The agent still builds the full newsletter. It fills the stories with recent items from the archive across all sources (marked "From the archive"), keeps the upcoming events section, and rotates in a product spotlight that was not featured recently.
5. `publish.py` adds the draft to `docs/data/drafts.json`, records used article URLs in `state/seen.json`, recent products in `state/spotlights.json`, and writes the run result to `docs/data/status.json`.
6. The workflow commits those data files. **GitHub Pages** serves the static dashboard from `docs/`.
7. A reviewer opens the Pages URL, can edit the draft, approve, request revisions, or schedule it. Review decisions and edits are saved in that browser only.

Every draft also has a fixed call-to-action block. The **Let's talk** button opens the form at https://www.goassetworks.com/contact-us. It shows the official phone number, sales email, support email, and office address from that page. The block is not written by the model.

## Pipeline and content cache

Each run follows six steps, shown in the desk progress panel:

1. **Research:** each source checks its listing pages for new material, all at the same time. Only new URLs get a detail page fetch. Known items are read from the cache. Older blog listing pages are skipped when page 1 has no new links. A warm run makes 14 listing fetches and 0 detail fetches (about 1 to 2 seconds).
2. **Compile:** the agent builds the working set from the cache: blog posts in `state/candidates.json`, other sources in `state/sources.json`, events in `state/events.json`, products in `state/products.json`, plus recent drafts and reviewer feedback.
3. **Write:** the free model picks items from the cache and writes the draft JSON in two model calls: the first call has tools on and asks for the candidate list, events, and products with short excerpts and product descriptions; the second call has tools off and carries those results as text, so a free model cannot loop. The prompt is kept small (8 candidates, 6 products, last 3 drafts) so two calls fit under Groq's 8,000 tokens-per-minute free limit.
4. **Edit and template:** the app validates the copy and renders it into the email template (`output/newsletter.html`).
5. **Check uniqueness:** the story set, story mix, topic overlap, and spotlight are checked against earlier drafts and recent spotlights. A failed check asks the model to fix its reply in one call.
6. **Publish for review:** `publish.py` checks links and numbers, then adds the draft to the desk in **Ready for review**.

The cache grows over time, up to a cap per source, so an item stays available after it leaves the listing page. If the blog is down, the agent uses the saved article list. If another source fails, the agent uses the saved copy or skips that source and keeps building from the rest. If the events or products pages fail, it uses their last saved copies or a built-in list of eight official products. If all model routes fail, the agent fails closed and records `failed`. No draft is published on failure.

## Build one combined weekly issue from the drafts

The daily drafts collect in **Ready for review**. To build one combined draft from the best items of the week:

1. On any draft in **Ready for review**, tick **Include in weekly issue** on the highlights you want (up to 5), and optionally tick **Include this spotlight** and **Include these events**. A spotlight or events section can come from any draft. Ticks stay in this browser.
2. The **Weekly issue builder** box shows your picks and counts. Add optional notes for the AI, for example a theme.
3. Select **Build combined draft**. The AI keeps exactly the picked stories and their official links, writes a new subject, preheader, and intro, and rewrites the story copy so the issue reads as one newsletter. The result is a new draft (`compiled-...`) at the top of **Ready for review** for normal approval. Your picks are cleared after it succeeds.
4. **Local demo server:** `server.py` calls `compile.py` directly (`POST /api/compile`). You need `GROQ_API_KEY` or `OPENROUTER_API_KEY`.
5. **Public site:** sign in to the desk API (see "Host the desk API for the public site"). **Build combined draft** starts the **Compile weekly newsletter** workflow (`compile.yml`) on GitHub with your picks. The workflow runs `compile.py` with the repository model secrets, commits the new draft, and the page shows it when it is ready. It takes about 1 to 2 minutes.
6. **Run it by hand or from the command line:** run **Actions → Compile weekly newsletter → Run workflow** and paste `selections` JSON, or run `python compile.py --selections-file picks.json --notes "optional notes"`. The selections format is a JSON list of groups: `[{"draft_id": "agent-...", "stories": ["https://www.goassetworks.com/blog/..."], "spotlight": false, "events": false}]`.

`compile.py` fails closed on a bad model reply or when all model routes fail. It keeps the official URLs, the picked story order, the selected events, and the selected product. It does not change `state/seen.json`.

## Edit, revise, and ask the agent to rewrite

- **Reorder stories:** On any draft card with two or more stories, drag a story by its handle (the dotted grip at the right of the heading) and drop it above or below another story. The arrow buttons move a story up or down without dragging. The new order is saved in this browser, shows a **Reordered by reviewer** tag, and applies to the card, the email preview, **Send**, and the order of highlights picked for a combined draft. Select **Reset order** on the card to return to the agent order.

- **Edit before approve:** On a draft in **Ready for review**, select **Edit draft**. Change the subject, preheader, intro, or any story heading and summary. Select **Save changes**. The edits show in the card and in the email preview. **Undo edits** restores the agent text. Upcoming events and the product spotlight are official data; use reviewer notes to ask the agent to rewrite the spotlight.
- **Request revisions:** Write notes, then select **Request revisions**. Notes are required. The draft stays in review with a **Revisions requested** badge.
- **Discard a draft:** Select **Discard draft** inside an open card, or **Discard** on the card header, for a draft in review, approved, scheduled, or failed to send. Confirm the prompt. A discarded draft is not approved and is not sent, and any scheduled send is cancelled. The draft moves to **Discarded drafts** at the bottom of the page. Select **Restore to review** on the discarded card (or inside the open card) to move it back to Ready for review. Use **Discard all approved** in the **Approved & scheduled** header to discard every approved draft at once. Restore still works one draft at a time.
- **Let the agent revise (local demo server):** Run `python server.py` (not a plain static server), open the page, and select **Let the agent revise now**. The agent reads your notes and the source articles, rewrites the draft, and the card shows version 2 with the notes and a short list of changes. Keys come from the environment or from a `.env` file in the project root (`GROQ_API_KEY`, `OPENROUTER_API_KEY`).
- **Let the agent revise (GitHub Pages):** The public page cannot call a model. Select **Copy draft ID and notes**, then run **Actions → Revise newsletter draft → Run workflow** and paste the draft ID and notes. The workflow runs `revise.py`, commits the revised draft, and the page shows it after the next Pages build.
- **Revise from the command line:** `python revise.py --draft <draft id> --notes "<reviewer notes>"` (or `--notes-file notes.txt`).

`revise.py` keeps the same story IDs, official URLs, and events. It can rewrite the product spotlight text but keeps the same product. It reads source excerpts from the content cache first, then fetches the official page if the item is not saved. It retries once when the reply is not valid JSON. It fails closed when all model routes fail, and it does not change `state/seen.json`. The revision agent is separate: it runs only from `revise.py` and `revise.yml`, with its own concurrency group and shorter model limits, and it never creates or replaces drafts.

## Run the agent now

- **Local demo server:** Select **Run agent now** in the Agent status tile. `server.py` runs `agent.py --live` and `publish.py`, then the page shows the new draft. You need `GROQ_API_KEY` or `OPENROUTER_API_KEY` in `.env` or the environment.
- **GitHub Pages:** The public page has no server and cannot run the model. The status tile says to sign in to run the agent manually. When you sign in and select **Run agent now**, the desk API starts the workflow on GitHub and the new draft appears after the workflow commits and Pages updates.
- **Each run gives a new option:** before drafting, the agent reads the existing drafts and asks the model to pick a different set of articles and a product that was not featured recently. If the reply repeats the same story set or a recent product, the agent retries up to 3 times, then fails closed. `publish.py` also skips a draft when its story set already exists. Run the agent 5 times in one day and you get 5 different drafts.

## Send a preview email

The desk can send a rendered draft to one or more email addresses for a demo. Each address gets its own copy. The limit is 20 addresses per send. Sending uses [Brevo](https://www.brevo.com/) (free plan: 300 emails a day) through its email API.

1. Create a free Brevo account and verify a sender address under **Settings → Senders & IPs → Senders**. Without a verified sender, the API rejects the send. With no verified domain, use your own email address as the sender.
2. Create an API key under **Settings → SMTP & API → API Keys**.
3. Set `BREVO_API_KEY`. `EMAIL_FROM` (the verified sender) is optional: when it is missing, `send.py` uses the first active verified sender from the Brevo account. `EMAIL_FROM_NAME` is optional and defaults to AssetWorks Facilities. Put them in `.env` for the local server, or in **Settings → Secrets and variables → Actions** for GitHub Pages. The send workflow also has an optional sender input.
4. If Brevo IP restriction is on under **Settings → Security → Authorised IPs**, turn it off or add the sender IP. GitHub Actions runners use a different IP address on each run, so a fixed list blocks the workflow with an "unrecognised IP address" error.
5. Select **Approve** on a draft card, then **Send**, type the addresses, and select **Send now**. The email uses the shared reviewer edits and story order for that draft. On GitHub Pages without the desk API, select **Copy draft ID and addresses**, then run **Actions → Send newsletter preview → Run workflow**.
6. From the command line: `python send.py --draft <draft id> --to "a@example.com, b@example.com"`. The send is recorded in the run history.

No customer list is used. This is a demo sender for reviewers.

## Count link clicks (free, self-hosted)

Every link in a sent email points to `https://assetworks-newsletter-demo.vercel.app/api/click?d=<draft id>&u=<encoded page URL>`. The desk API counts the click, saves it in `docs/data/clicks.json` through the GitHub Contents API, and redirects to the official page. The desk card for a sent draft shows the total clicks and each link with its count. The next agent run reads the top clicked links and uses them as a hint for topic choice.

- **No extra service or key:** The counter uses the same Vercel `GITHUB_TOKEN` (Contents read and write) as shared desk state.
- **Change the counter URL:** Set `TRACK_BASE_URL` (no trailing slash) in the sender environment. The default is `https://assetworks-newsletter-demo.vercel.app`. For local sends through `server.py`, set `TRACK_BASE_URL=http://127.0.0.1:8780`.
- **Safe redirects:** The endpoint redirects only to a link in that draft or an official AssetWorks link. It rejects other URLs with HTTP 400.
- **What the numbers mean:** Each request to the link adds one click. Repeat clicks count again. Email security scanners can request links, so treat small numbers with care. There is no open pixel, no cookie, and no per-person profile: the file stores only draft IDs, link URLs, labels, counts, and times.
- **Public file:** `docs/data/clicks.json` is in the public repo. It has no email addresses.
- **If saving fails:** The endpoint still redirects to the allowed page. The click is not counted.

## Upgrade notes: privacy, subscribers, tests, and deliverability

- **Private store:** By default shared reviewer state lives in `state/desk.json` in the public repo. To move it to a private GitHub repo, create a private repo (for example `StrattonSS/newsletter-private`), give the Vercel token **Contents: Read and write** on it, and set `PRIVATE_REPO` (for example `StrattonSS/newsletter-private`), `PRIVATE_GITHUB_TOKEN`, and optional `PRIVATE_REF` (default `main`) in Vercel. Vercel sends due scheduled drafts itself with the tokens it already has. Add the same repo and token as GitHub Actions variables/secrets (`PRIVATE_REPO` variable, `PRIVATE_GITHUB_TOKEN` secret) only if you want the backup scheduler to read the same private state. The private repo stores `desk.json` and `subscribers.json`. If these are not set, the desk keeps using the public `state/desk.json` and the subscriber list is off with a setup message.
- **Subscribers:** With the private store set, add, import, or remove addresses in the **Subscribers** panel. **Import CSV** reads a `.csv` file and adds every valid email address in it. The file can have one address per line or a column of addresses, with or without a header row. Other columns are ignored. Addresses already on the list are skipped. The list holds up to 200 addresses, and the file limit is 500 KB. **Send to subscribers** on a draft sends to that list (up to 200 per send, Brevo free plan allows 300 emails a day). **Send to subscribers** in the Schedule panel schedules a send to the same list. Subscriber emails are stored only in the private repo.
- **Unsubscribe and legal footer:** Every email now has an unsubscribe link and the AssetWorks mailing address. The link token is the SHA-256 hash of the email, so the address never appears in the URL. `/api/unsubscribe?t=...` stores only that hash in `state/suppressions.json` and shows a confirmation page. Sends skip unsubscribed addresses. No secret is needed for unsubscribe links.
- **Click report:** The desk shows a **Click report** at the bottom of the page. It shows total clicks and opens, then one block per sent email, newest first. Each block shows the email subject and the links that were clicked, with the click count for each link. **Hide test clicks** hides draft IDs that start with `test-`. Sent cards also show opens and link clicks.
- **Open pixel:** Emails include a small open pixel from `/api/open?d=...` that adds one open per request. Set `TRACK_OPENS=0` in the sender environment to leave it out. Privacy tools and Apple Mail can distort open counts.
- **Agent signal:** `agent.py` now counts only links with at least 2 clicks, gives more weight to recent issues (older clicks fade over 60 days), and reports top links and top sources to the model.
- **Events source health:** A working events page with no future events now shows **Live, 0 items** with the note "No upcoming events found" instead of **Failed**.
- **Deliverability check:** Run `python deliverability.py --domain your-domain.com` (add `--dkim-selector <selector>` from Brevo) to check SPF, DMARC, and DKIM through free DNS over HTTPS. The email check list also tests for an unsubscribe link, a mailing address, and common spam words. Register the domain in Brevo and add the DNS records before a real customer send.
- **Live click check:** After a Vercel deploy, run `python verify_click_flow.py`. It sends one test click (draft ID `test-verify`) and checks the redirect, the bad-link rejection, and the open pixel. Hide test clicks in the report hides that entry.

## Share edits and schedule sends

Sign in to the desk API (see below) to turn on team saves and real scheduled sends. The public page and automatic updates (new drafts, sent emails) stay open to anyone. Only manual actions need an account.

- **Shared state:** Edits, story order, approvals, review notes, schedules, and recipients are saved in `state/desk.json` in the GitHub repo through the GitHub Contents API. Every connected reviewer reads the same state. The page refreshes shared state every 15 seconds, so a change saved by one reviewer appears for the others.
- **Edits and order apply to sends:** **Send now** and the scheduled sender load the draft from the repo and apply the shared edits and story order before rendering the email. Browser-only changes in an unconnected page do not apply to a send.
- **Send or schedule a draft:** Select **Approve** on a draft, then select **Send** or **Schedule**. **Send** opens an email address field with **Send now** and **Send to subscribers** buttons; it sends the email at once. **Schedule** opens a send date field (your local time) and an optional email address field with **Schedule** and **Send to subscribers** buttons. The scheduled email goes out at 9:00 AM your local time on the chosen date. That time is saved in UTC. The card shows the recipients and the date and time. Picking today works only while 9:00 AM is still ahead; pick a later date after that. **Send to subscribers** copies the current subscriber list (up to 200) when you click. Up to 200 addresses per send.
- **Automatic sender:** The Vercel desk API sends due scheduled drafts itself, with its own `BREVO_API_KEY` and GitHub tokens. It checks when a signed-in desk page reads shared state (the page polls every 15 seconds), when a decision is saved, or when an external cron tick calls the API (see below). For each due draft it writes a short `send_claim` lock in the decision, sends one email per recipient through Brevo with the shared edits and order, and marks the card **Sent** (with the time and count) or **Send failed** (with the error). A failed send shows **Retry scheduled send** and **Cancel schedule**. It does not resend a draft already marked Sent. Vercel sends up to 25 recipients per scheduled draft (`VERCEL_SEND_MAX_RECIPIENTS`, 1 to 200); a larger list stays due for the Actions backup. `.github/workflows/scheduler.yml` runs `python scheduler.py` as the backup sender: it runs on its 5-minute GitHub schedule, takes the same `send_claim` lock before sending, skips drafts with a fresh lock (15 minutes), and does nothing when no draft is due. This means a bad or missing `PRIVATE_GITHUB_TOKEN` in GitHub Actions only affects the backup, not the normal Vercel sends.
- **Scheduler history:** Each scheduled send or failure adds a run history entry with mode `SCHEDULED EMAIL`, and updates `last_send` in `docs/data/status.json`.
- **Local server:** The same shared state lives in `state/desk.json` on disk. When `BREVO_API_KEY` is set, `server.py` also checks for due drafts every 20 seconds. Run `python scheduler.py --local` to check once by hand.
- **No page open needed (GitHub Actions tick):** `.github/workflows/tick.yml` runs every 5 minutes and calls `GET https://assetworks-newsletter-demo.vercel.app/api/desk?action=tick` with no secrets or page open. The tick endpoint needs no key: it only sends drafts that a signed-in reviewer already approved, scheduled, and that are due now. When a draft is due, Vercel sends it with its own Brevo key and tokens; if a draft stays due (for example, more than `VERCEL_SEND_MAX_RECIPIENTS` recipients), the API starts the `Send scheduled newsletters` backup workflow. When nothing is due, the call does nothing. GitHub can delay `schedule` runs on free public repositories, so a send can start a few minutes late. Run **Actions → Tick scheduled sender → Run workflow** to check by hand.
- **Backup for the daily agent run:** the same tick also guards the daily automatic draft. From 14:00 UTC (two hours after the 12:00 UTC cron), the tick starts `newsletter.yml` when two things are true: today (UTC) has no draft with `run_source: scheduled`, and no run of `newsletter.yml` is active or has started since 14:00 UTC. The tick sends `run_source=scheduled` to the workflow, so the backup draft shows as **Automatic run** in the desk, like a normal scheduled run. The cron, the 12:00 UTC time, and the manual `count` input do not change. The tick reply adds an `agent_backup` block with `checked`, `started`, and `reason`. Set `AGENT_BACKUP_HOUR_UTC` in Vercel to change the hour (0 to 23, default 14), or set it to `off` to turn the backup off. The backup needs the same `GITHUB_TOKEN` Actions and Contents write permission as **Run agent now**. Because the guard checks GitHub runs, it starts at most one backup run a day, but two ticks that arrive at the same second can both start one.
- **Exact timing with cron-job.org (optional):** For a 1-minute tick, make a free cron job at cron-job.org that calls the same URL every minute (or every 5 minutes) with method GET. Setup steps:
  1. Sign up at https://console.cron-job.org/signup.
  2. Create a cronjob. Title: `AssetWorks scheduled sender`. URL: `https://assetworks-newsletter-demo.vercel.app/api/desk?action=tick`. Schedule: every minute (or every 5 minutes). Method: GET.
  3. Select **Test run**. The reply is `{"ok": true, "due": false, "sent": [], "started": false}` when nothing is due. When a draft was due and Vercel sent it, `sent` lists the result and `started` is `false`. `started: true` means the Actions backup workflow was started.
  You can add `&key=<your TICK_KEY>` if `TICK_KEY` is set in Vercel; a wrong key gets HTTP 403. An empty key always works.
- **Send timing:** Vercel sends a due draft on the next tick (every 5 minutes from GitHub Actions, or every minute with cron-job.org) or the next 15-second page poll. The Actions backup workflow (`scheduler.py`) can lag: GitHub can delay or skip `schedule` runs on free public repositories for hours.

**Troubleshooting scheduled sends and team saves:** If the desk says it could not save a change or schedule with HTTP 404 or 403, the `GITHUB_TOKEN` in Vercel has no write permission. Edit the token (or make a new fine-grained token) for this repository with **Contents: Read and write** and **Actions: Read and write**, update `GITHUB_TOKEN` in Vercel, and redeploy. Without Contents write, schedules stay only in the browser and never reach the scheduler. Vercel now sends due scheduled drafts itself, so the Actions `PRIVATE_GITHUB_TOKEN` is needed only for the backup sender. If a schedule is saved but sends late, add the cron-job.org tick or keep the desk page open near the send time; the Actions tick and the Actions backup workflow can lag because GitHub can delay or skip `schedule` runs on free public repositories. If a scheduled send fails with "EMAIL_FROM is missing, and the Brevo sender list could not be read (HTTP 403)", add `EMAIL_FROM` and check `BREVO_API_KEY` in Vercel (and in **Settings → Secrets and variables → Actions** for the backup sender), then select **Retry scheduled send** on the card (retry sends right away because the time is already due).

**Demo limits for production:** The repo is public, so `state/desk.json` (including scheduled recipient addresses) is visible on GitHub even though the desk API needs a signed-in account. Use reviewer or test addresses only in this demo. Before a real pilot, move state to a private store (for example Vercel KV or Upstash Redis), use a verified sending domain, and add legal footer and unsubscribe controls. A crash right after Brevo accepts an email and before the GitHub state write can cause a resend on the next check; retries write through the API to reduce this risk.

## Run the demo site locally

    python agent.py --demo
    python publish.py
    python server.py

Open http://127.0.0.1:8780 (set `PORT` to change the port). `server.py` also offers the live **Let the agent revise now** button. To view only the static site without revisions, use `python -m http.server 8000 --directory docs`. `--demo` uses a fixed offline sample and needs no keys. It does not call the blog or a model.

## Run the agent locally

Get keys from https://console.groq.com/keys, https://openrouter.ai/settings/keys, https://aistudio.google.com/apikey (Gemini free tier), and https://dash.cloudflare.com/profile/api-tokens (Cloudflare API token with Workers AI permission; also copy your Account ID from the Cloudflare dashboard). Set them in PowerShell for the current window (do not paste them into code or commit them):

    $env:GROQ_API_KEY = 'your-groq-key'
    $env:OPENROUTER_API_KEY = 'your-openrouter-key'
    $env:GEMINI_API_KEY = 'your-gemini-key'
    $env:CLOUDFLARE_ACCOUNT_ID = 'your-cloudflare-account-id'
    $env:CLOUDFLARE_API_TOKEN = 'your-cloudflare-api-token'
    python agent.py --live

You need at least one route. The agent tries Groq first, then OpenRouter free, then Gemini free, then Cloudflare Workers AI free. Missing keys are skipped.

## Host the desk API for the public site

GitHub Pages serves files only. To make shared saves, scheduled sends, **Run agent now**, **Send**, **Schedule**, and **Build combined draft** work on the public site, deploy the small API in `api/desk.py` on Vercel. The API holds the secrets and requires an account login. The browser holds the API URL, account name, and a signed session token; it does not store the password.

1. Create a Vercel account and import this repository as a project. Use the **Other** framework preset; there is no build step. `api/desk.py` becomes `/api/desk`.
2. Add these environment variables in Vercel for **Production**:
   - `DESK_USERNAME`: the account username reviewers type in the desk.
   - `DESK_PASSWORD`: the account password. For a safer setup, use `DESK_PASSWORD_HASH` instead: run `python desk_auth.py hash "your-password"` and paste the printed hash into `DESK_PASSWORD_HASH` (leave `DESK_PASSWORD` out).
   - `SESSION_SECRET`: a long random string that signs login tokens. It is required: login fails closed without it. Changing it signs everyone out.
   - `SESSION_TTL_HOURS` (optional): how long a sign-in lasts, default 12.
   - `DESK_USERS` (optional): a JSON map of several accounts, for example `{"alex":"pbkdf2_sha256$...","sam":"pbkdf2_sha256$..."}`. Each value can be a password hash or plain text password. This adds to the single account and does not replace it.
   - `GITHUB_TOKEN`: a GitHub fine-grained token for this repository with **Actions: Read and write** (starts workflows) and **Contents: Read and write** (reads drafts and saves `state/desk.json`). Both are required for team saves, scheduling, and sends.
   - `TICK_KEY` (optional): a long random string for `GET /api/desk?action=tick`. If set, a wrong `key=` value gets HTTP 403. An empty key or no `key=` still works, so the GitHub Actions tick and cron-job.org need no key.
       - `BREVO_API_KEY`, `EMAIL_FROM` (verified sender), `EMAIL_FROM_NAME` (optional): used by **Send now** and the Vercel scheduled sender.
    - `VERCEL_SEND_MAX_RECIPIENTS` (optional, default 25): the most addresses Vercel sends for one scheduled draft. Larger lists are left for the Actions backup sender.
   - `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (optional; the Vercel API only starts workflows and does not call a model).
3. Redeploy after you change environment variables.
4. Open https://strattonss.github.io/assetworks-newsletter-demo/. In **Live actions**, type your username and password, then select **Sign in**. The API URL is pre-filled with `https://assetworks-newsletter-demo.vercel.app`. To use a different Vercel project, select **Use a different API URL** and type its URL. The browser saves the session token and account name. **Run agent now** starts the `newsletter.yml` workflow and waits for the new draft. **Send** and **Schedule** send the draft with the shared edits and story order through Brevo. Edits, approvals, and schedules save for the whole team. **Sign out** clears the token from the browser.

**Demo account for showing the desk:** The built-in demo account is off by default. It turns on only when `ALLOW_DEMO_LOGIN=1` is set, no real account (`DESK_USERNAME`, `DESK_PASSWORD_HASH`, `DESK_PASSWORD`, or `DESK_USERS`) is set, and `SESSION_SECRET` is set. Use it for local testing only. For the live site, set a real account in Vercel.

The API checks the signed session token on every action except public health, login, the read-only public state used by the signed-out desk page, and the tick endpoint. Tokens expire after `SESSION_TTL_HOURS` (default 12), and changing the account password or `SESSION_SECRET` ends old sessions. It allows browser calls only from the GitHub Pages site, the Vercel site (including its preview URLs), and local test pages (set `DESK_ORIGIN` to allow one more origin). The send endpoint and scheduled sender accept only official AssetWorks links and up to 200 recipients. Without a token, the page shows the same draft status as the signed-in page (review, approved or scheduled, sent, discarded) and the recently sent emails, but not the recipient email addresses; it cannot run the agent, save edits, compile, schedule, or send. The local `server.py` page stays on `127.0.0.1` and does not need a login.

## Set up the scheduled demo

1. Push this repository to GitHub.
2. Add repository secrets: **Settings → Secrets and variables → Actions → New repository secret**.
   - `GROQ_API_KEY`
   - `OPENROUTER_API_KEY`
   - `GEMINI_API_KEY`: free-tier key from Google AI Studio (backup 2).
   - `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`: Cloudflare account ID and a token with Workers AI permission (backup 3). Use the Workers Free plan; over 10,000 Neurons a day, requests fail on the Free plan.
   - `BREVO_API_KEY`: the same Brevo API key you use in Vercel. Scheduled sends need it in GitHub Actions.
   - `EMAIL_FROM`: a verified Brevo sender email. Set it so the sender does not need to read the Brevo sender list.
   - `EMAIL_FROM_NAME` (optional): sender display name.
3. Enable Pages: **Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `main`, folder `/docs` → Save**.
4. Check Actions write access: **Settings → Actions → General → Workflow permissions → Read and write permissions**. The workflow needs this to commit new drafts.
5. Start a run by hand: **Actions → Newsletter agent → Run workflow**. Later runs start once a day at 12:00 UTC.
6. Open `https://<your-user>.github.io/<your-repo>/`.

GitHub can start scheduled runs a few minutes after the cron time. That is normal.

## Quality and review controls

- **Link and claim check before publish:** `publish.py` checks each story and spotlight link before it adds a draft. A broken official link fails the run closed and records an alert. It also flags number claims in the copy that do not appear in the source excerpt, so the reviewer can check them. Set `LINK_CHECK=off` to skip the link check.
- **Inbox and accessibility check:** `send.check_email` checks subject length, all-caps subjects, preview text, intro, story count, official links, `lang`, `h1`, image alt text, link text, and the plain-text version. The preview modal on the desk shows these checks, plus the link and claim results, before a reviewer sends.
- **Source health and failure alerts:** each live run records per-source status (live, saved copy, failed) in `docs/data/status.json`. The desk shows a Source health panel and an alert banner with the error and a link to the failed GitHub run. Failed runs now pass the error text to `publish.py --failed`.
- **Event dates and freshness:** `agent.events()` drops events whose end date is before today. Items get `days_old` and `fresh` (30 days or newer) flags, and the desk shows the age next to the publish date.
- **Story mix and near-duplicate guard:** when another source has unseen items, the agent rejects a draft with all stories from one source. It also rejects an unseen story whose title is too close to a story in a recent draft, and retries with a hint.
- **Reviewer and engagement feedback loop:** reviewers can mark a draft **Good pick** or **Not useful** with an optional note. Sent issues show automatic link click counts from the self-hosted counter. The next agent run reads reviewer feedback, the last five manual snapshots (if any), and the top clicked links, then steers toward what worked.
- **Steering note:** signed-in reviewers can type an optional steering note next to **Run agent now**. It goes to the agent as context and is stored in the run report. It does not change the safety rules.
- **One-click AI revision:** signed-in reviewers can select **Let the agent revise now** on the public desk. The API starts `revise.yml` and the page polls for the revised draft.
- **Two-person approval and edit history:** decisions now store an approvals list and a history list. Set `REQUIRED_APPROVALS=2` (or `3`) in Vercel or the local environment to require that many distinct signed-in reviewers before a draft can be scheduled. The default is 1 so the single demo account still works. Each card shows its approval count and a collapsible edit history.
- **Safety test pack:** `python -m unittest test_safety.py` covers prompt-injection attempts (injected URLs, unknown IDs, event objects, injected reviewer notes) and model swaps (Groq 429 failover to the free models, fallback to Gemini and Cloudflare, all routes failing closed, malformed replies, and the call budget).

## Agentic design

The model chooses when to call `get_candidates` and `get_article`, which items to feature from the blog, case studies, Learning Center, AssetWorld, ACE training, and YouTube sources, which events and product to include, and how to draft and order the stories. The app validates source IDs and official URLs (AssetWorks pages, the AssetWorks YouTube channel, and official case study PDFs), renders newsletter HTML, and logs both tool calls and provider events in `output/editorial_report.json`.

## Automatic failover

- **Primary:** GroqCloud `openai/gpt-oss-120b` (`GROQ_API_KEY`).
- **Fallback 1:** Google Gemini free tier `gemini-3.8-flash` (`GEMINI_API_KEY`). Uses the OpenAI-compatible endpoint at `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`. Free tier, no card. Set `GEMINI_MODEL` only to another free-tier Gemini model. Gemini needs its `thought_signature` back on replayed tool calls, so the gateway keeps `extra_content.google.thought_signature` and sends it to Gemini on later turns. For a tool call with no signature (made by another provider), it sends Google's documented placeholder `skip_thought_signature_validator`. Other providers never receive this extra field.
- **Fallback 2:** Cloudflare Workers AI free allowance `@cf/openai/gpt-oss-120b` (`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`). Uses `https://api.cloudflare.com/client/v4/accounts/<account id>/ai/v1/chat/completions`. Workers Free gives 10,000 Neurons a day. Set `CLOUDFLARE_MODEL` only to another free Workers AI model.
- **Fallback 3:** OpenRouter pinned free instruct models (`OPENROUTER_API_KEY`): `recursive/flint-v1.1:free`, `particle-ai/particle-1:free`, `google/gemma-4-31b-it:free`, `nvidia/nemotron-3.5-lightning:free`, `z-ai/glm-5.3:free`. The gateway tries them in order and skips any ID that is not `:free` or that has `reasoning` in its name. Set `OPENROUTER_MODELS` to a comma-separated list of other free IDs to change the order. The old `openrouter/free` router is not used by default because it can pick reasoning models that use all output tokens.
- On an error, missing key, timeout, rate limit, truncated reply, empty reply, invalid response, or service failure, the gateway tries the next route for that model call. The route that answers becomes the active route for the rest of the run, so a busy free tier does not slow every call. Missing keys are skipped.
- On HTTP 429, or a Groq HTTP 413 that mentions tokens per minute (TPM), with a short per-minute wait, the gateway reads `Retry-After` or reset text such as `try again in 19s`, waits, and retries the same route up to 4 times for that call. A Groq 413 TPM reply with no wait time uses a 30-second wait. A 413 for a single request that is truly too large is not waited for; it fails over at once. The wait is capped at 60 seconds in the newsletter workflow (`RATE_LIMIT_MAX_WAIT`, 0 to 120), the number of waits per call is 3 there (`RATE_LIMIT_MAX_WAITS`, 0 to 10), and total wait per run is capped at 180 seconds (`RATE_LIMIT_MAX_TOTAL_WAIT`, 0 to 300). If the wait is longer than either cap, or the retry fails, it fails over to the next route. Daily limits such as OpenRouter's `free-models-per-day` and Cloudflare's used-up daily free allocation are not waited for; the gateway moves on at once and the provider goes into a 12-hour cooldown. A Groq HTTP 400 `tool_use_failed` (a reasoning model writes a tool call while tools are off, such as `container.exec`) is a bad generation, not a dead route: the gateway retries the same route up to 3 times before it fails over. Each retry adds a short reminder ("No tools are available. Do not call any tool.") so the retry is not an identical request.
- Each model call caps output at 4096 tokens by default (`MAX_OUTPUT_TOKENS`, 256 to 8192); the newsletter workflow uses 3072 because Groq counts prompt + max_tokens against its 8,000 tokens-per-minute free limit. A reply that hits the limit fails over to the next model or route.
- Each HTTP model call has a total deadline of 45 seconds by default (`MODEL_HTTP_TIMEOUT`, 15 to 120). Slow replies are cut off and fail over. A whole agent run stops trying routes after 600 seconds (`MODEL_RUN_BUDGET`, 0 to 900; the newsletter workflow uses 540) so GitHub Actions can record a failure before its 15-minute job timeout. Route waits, failures, and successes print one short line to the Actions log.
- The agent loop allows 10 turns by default (`MAX_AGENT_TURNS`; the newsletter workflow uses 8). After 6 tool calls, or near the end of the loop, it turns off tools and asks for the final JSON. The first turn returns a short list of up to 8 candidates (unseen and fresh items first) with a 150-character excerpt each, plus 6 products (not recently featured first) with 110-character descriptions. After that turn, tools are off for the rest of the draft: 2 model calls. If the reply has no spotlight (or sends only a product name), the draft fills the spotlight from the first product not featured recently, using its saved name and description.
- **Provider health memory:** with `MODEL_HEALTH_FILE=state/provider_health.json` (set in the newsletter, revise, and compile workflows), the gateway saves the last result per provider. A provider that fails moves to the back of the ring for a cooldown: 12 hours after a daily limit, 10 minutes after a rate limit, and 15 minutes after a timeout or error. A healthy provider clears its cooldown on success. A missing key does not start a cooldown. The newsletter workflow sets `MODEL_ROTATE=0`, so every run starts on Groq, the most reliable free route.
- **Repair retry:** when a draft fails validation or the duplicate check, the agent sends the model its own rejected reply plus the fix hint as a plain-text message with tools off. This costs one model call instead of a full tool loop. A fresh tool loop runs only if the first attempt could not return a reply at all.
- **Several drafts in one run:** set the workflow `count` input (1 to 3) or run `python agent.py --live --count 2` (or set `DRAFT_COUNT`). The run gathers the official content once, then drafts each option against the drafts from this run too, so story sets and spotlights stay different. `publish.py` adds every new draft to the desk. The model call cap and time budget scale with the count.
- With `MODEL_ROTATE=1`, the gateway starts from a different free provider in each UTC 3-hour block: Groq, Gemini, Cloudflare, then OpenRouter. The newsletter workflow sets `MODEL_ROTATE=0` because Gemini and OpenRouter often time out or return 503, and Cloudflare's daily free allowance is small. On each model call, if the active route fails, the gateway tries the other three routes in a ring, so a route that failed or was skipped earlier in the run still gets one more chance before the run fails closed. If the model still does not return JSON, the error is treated as retryable and the run gets a new try with a hint.
- If every route fails, the agent **fails closed** without publishing a newsletter. The gateway limits total model calls to 32 (configurable with `MAX_MODEL_CALLS`).
- `provider_trace` logs each attempted provider, returned model ID, errors, and usage metadata. The OpenRouter model used is recorded for each call.
- To guarantee zero **model API charges**, keep Groq on its free plan, use the pinned OpenRouter free models, use Gemini free-tier models, and keep Cloudflare on the Workers Free plan. Do not add paid model IDs, paid plans, or paid fallbacks. Free tiers can share prompts with the provider; do not send confidential data.

## Limitations

This is a prototype demo. The call-to-action contact details are copied from https://www.goassetworks.com/contact-us; update them in `agent.py` (`CONTACT`) when AssetWorks changes them. The events section uses the events listed on the official events page above "Past Events"; the agent drops events whose parsed end date is before today, but keep checking dates before approval because unparsed dates are kept. Event links can go to partner sites such as APPA. Without the desk API, the dashboard is a static page: review decisions, edits, story order, and schedules stay in the visitor's browser (localStorage) and scheduling does not send. With the API connected, shared state lives in `state/desk.json` in the public repo: reviewer edits and approvals are shared, and scheduled drafts send through Brevo when a due draft triggers the sender (the GitHub Actions tick calls the API every 5 minutes with no page open, so due sends start without the page; add a cron-job.org job for 1-minute timing; GitHub's own schedule can run late). On GitHub Pages, **Let the agent revise now** works when you are signed in to the desk API and `GITHUB_TOKEN` can start workflows; without sign-in the page shows the manual workflow steps. The local `server.py` demo calls the model directly. **Send**, **Schedule**, **Run agent now**, **Build combined draft**, and shared saves need the Vercel desk API; without it the page shows the manual workflow steps. The combined draft workflow needs `GROQ_API_KEY` or `OPENROUTER_API_KEY` in GitHub Actions secrets, and the Vercel token needs Actions read and write to start it (plus Contents read and write for shared state). Edits are saved in the shared state and applied to sends; they are not written back to `docs/data/drafts.json`. Scheduled sends go to the reviewer addresses entered in the schedule form; do not use customer addresses in this demo. The repo is public, so test addresses and draft edits in `state/desk.json` are visible on GitHub; move state to a private store before a real pilot. The agent uses HTML extraction from the official blog; production should use a CMS API/feed. Free hosted API capacity is not guaranteed and may change. API keys must be protected. Review generated claims before approval.
