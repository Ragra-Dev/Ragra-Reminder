# My ideas and where I left off

Read this first when resuming work. Update it at the end of every session.
Last updated: 2027-01-02

## Hosting decision (2026-12-12)
Oracle Cloud is NOT possible. Backend goes on **Azure**; a **Vercel** project (`vercel.json`, rewrites to Azure)
gives a short, easy-to-search link. Use the Vercel URL for `RAGRA_WEB_BASE_URL` and Google redirect URIs.
Steps: `docs/DEPLOY-AZURE.md`. (DEPLOY-ORACLE.md kept, not used.)
**LIVE (2026-12-12):** backend on an Azure VM at `ragra-reminder.swedencentral.cloudapp.azure.com` (folder
`~/Ragra-Reminder`, settings in `.env`, `RAGRA_DOMAIN` stays the Azure name). Public link: **https://ragraa.vercel.app**
(Vercel project `ragra`, deployed from a clean folder with only `vercel.json`, NOT from the repo, because Vercel
mistakes the repo for a FastAPI app). Google sign-in works on the Vercel address. SSH key was lost and replaced
with `%USERPROFILE%\.ssh\azure_ragra` (keep it safe).

## Live deploy (2026-12-12)
Azure VM now runs `005b397` (was `9c0838b`). Update: `ssh -i ~/.ssh/azure_ragra azureuser@<azure name>`, then in
`~/Ragra-Reminder`: `git pull --ff-only && docker compose build app && docker compose up -d app`.
Rollback: image `ragra-reminder-app:before-20261212-111400`, DB copy in `~/backups/`.
Phone notifications: VAPID keys added to the server `.env` on 2026-12-12 (previous copy `~/backups/env-20261212-173037`);
do not regenerate them, that would break existing subscriptions. Not yet tested on a real phone.
The live site 404 and undeployed items listed below are resolved.
Gemini: working on the live server since 2026-12-12 with a second key and `RAGRA_GEMINI_MODEL=gemini-3.5-flash-lite`
in the server `.env` (the first key got 403; the code default `gemini-2.5-flash` gets 404 for new accounts, so
`ragra/config.py` still needs its default updated).
Live now runs `b4635c2`: chat AI also sees overdue/missed work and announcements and answers study questions.
Privacy page now discloses Gemini (`efc7640`, live). Checked 2026-12-13: the key is on the FREE tier (quota errors name `free_tier`). Still open: enable billing or remove the key. The terms
(https://ai.google.dev/gemini-api/terms) say not to send personal data to unpaid services, require paid services for
EEA/UK/Swiss users, and require users to be 18+.

## Redesign tried and undone (2026-12-12)
A flatter redesign was tried; the original mockup-based UI is more comfortable, so it was undone. Keep the current
design. The rejected version is in `git stash` if ever wanted.

## Test run (2026-12-12)
Fixed (uncommitted, 970 tests pass): phone `/deadlines` warning box overflow, chat `overdue` missing MISSED
tasks, and tests with expiring dates.
Still open:
1. The daily brief (`/brief`) also shows OVERDUE (0) for MISSED tasks; decide whether it should list them.

## Where things stand (2026-11-08)
Everything below is committed and pushed to GitHub (2026-11-08).
- **Pages** (all share the blue sidebar / phone bottom bar look): Home (chat card + upcoming deadline +
  quick access), Chat, Tasks, Deadlines, Announcements, Missed, Notifications, Profile, Contact us.
- **Chat**: typing dots, then the answer is written live. On phones `/chat` opens full screen like
  WhatsApp and follows the keyboard (`visualViewport`). Unread badge counts only Ragra's alerts.
- **Deadlines**: grouped list with filters (All, groups, within 24 hours / 7 days / 1 week) and a red
  "due within 3 hours" warning. Tapping one opens one clean detail page (`/deadlines/{id}`; `/tasks/{id}`
  shows the same page). Sidebar highlights Deadlines for the first, nothing for the second.
- **Google Classroom permissions**: Ragra asks Google only for read-only Classroom scopes (Calendar is the
  one allowed extra). Profile has one merged Permissions list: green tick = allowed, red cross = tap to
  allow (opens Google's permission page), plus a Classroom information box (classes as teacher/student).
  If a coursework permission is refused for a teacher account the note says so.
- **WhatsApp / Telegram** are shown as "Under development" and disabled. Telegram code is kept (not deleted).
- **Contact us**: two team cards (Aoun Abbas yellow background, Hashim Amjid blue, round photos with email
  links) and a feedback form (type, stars, message). Feedback is saved in the `feedback` table (migration
  0034). The owner (`RAGRA_OWNER_EMAIL`) reads everything at `/contact/inbox`.

### Latest work (2026-11-08)
- **Feedback is emailed to both team members** after it is saved (`ragra/feedback_mail.py`, migration 0035).
  Uses Brevo (`RAGRA_BREVO_API_KEY` + `RAGRA_EMAIL_FROM`) or SMTP; `RAGRA_FEEDBACK_TO` overrides the
  recipients. The inbox shows "Sent to 2 of 2" or the reason it failed. Brevo itself works now.
- **Hosting move**: Railway's free trial ends after 7 days, so the plan is **Oracle Cloud Always Free**
  (AMD micro VM `VM.Standard.E2.1.Micro`, Ubuntu 22.04, Docker Compose + Caddy + a free DuckDNS name).
  Why: always on (reminder loop), real disk for the SQLite file, one process, outbound HTTPS. Render free
  sleeps and has no disk; Koyeb has no free plan; Fly is trial only. Full steps: `docs/DEPLOY-ORACLE.md`;
  daily backup script: `scripts/backup-db.sh`; settings template: `deploy.env.example`.
  Watch-outs: needs a card for sign-up, Oracle may reclaim an idle free VM (upgrade to Pay As You Go if
  warned), keep a private copy of `RAGRA_CREDENTIAL_KEY`, add the new redirect URIs in Google Cloud.

## The idea
Get live messages from Ragra when Google Classroom (GCR) has something new:
announcements, materials, quiz-related queries. It should work like WhatsApp:
a bot called "Ragra" sends a message and the phone gets a notification even
when the app is closed. I should also be able to ask questions back (quiz,
announcements) in the same chat.

Two ways I wanted:
1. A bot on WhatsApp (Meta Cloud API, one bot number).
2. A chat inside the Ragra app that delivers messages while the app is closed.

## Constraints
- Must be free of cost.
- Was deployed on Railway (HTTPS URL exists), but its free period is only 7 days, so moving to Oracle Cloud Always Free (see above).
- Telegram is blocked in Pakistan, so it is NOT usable for me. Don't build more on it.
- Student in Pakistan (FAST-NUCES).

## Direction chosen (2026-11-06)
Going with the **in-app chat bot** ("Ragra" in `/chat`) as the main path. WhatsApp and Telegram are secondary/optional.

## Branding (chosen 2026-11-06)
- Logo: the **"R" with a cyan checkmark and an orange dot**, white on a blue rounded tile (app icon). Final version = the image the user supplied on 2026-11-06; PNG sizes live in `ragra/web/static/icons/` (512, 192, 180 apple-touch, 32 favicon, 96 in-app). Tagline: "Never Miss What's Next."
- Web Push build was started (design reviewed: provider in `ragra/adapters/notify.py`, `push_subscriptions` migration 0034, service worker at `/sw.js`, manifest, `/account` enable button) but NO push code is written yet - icons are ready for it.
- Colors: #2563EB primary, #60A5FA secondary, #FBBF24 accent, #0F172A text, #F1F5FF background. Font: Plus Jakarta Sans.
- Done: logo in the top bar, landing page, and browser tab icon (`ragra/web/templates/_logo.html`).
- Still to do: use the Ragra Bot mascot as the chat avatar, load Plus Jakarta Sans, PNG app icons (192/512) for the PWA, monochrome notification icon.

## UI redesign (2026-11-06, uncommitted)
- Home page (`/`) is an exact copy of my two mockups (phone + desktop): greeting + robot,
  Ragra Bot chat card, Upcoming Deadline (nearest task, priority from due date), Quick Access.
  Template: `ragra/web/templates/home.html`. Robot, logo mark and bot avatar were cut from the
  mockup into `ragra/web/static/icons/` (robot.png, logo-mark.png, bot-avatar.png) - replace with
  the original artwork files when I have them for sharper edges.
- The old home page moved to `/overview` ("Stats" in the bottom bar). Nothing was deleted.
- All other pages share the look via `ragra/web/templates/_shell.html`: blue desktop sidebar
  scaled from the desktop mockup, phone header (logo, bell, avatar) and bottom bar
  (Home, Tasks, Stats, Profile).
- Chat unread badge counts only Ragra's alerts; the welcome message now also lands in the chat.
- "Categories" tile opens Announcements for now (no categories feature yet).
- Don't delete anything (including the Telegram code) - my rule.

## Decision so far
- Main channel: **Web Push + in-app chat (`/chat`)**. Free, works with the app closed.
  Android/Chrome works directly. iPhone only works after "Add to Home Screen".
- Optional extra: WhatsApp via Meta's free test number (personal use only,
  up to 5 verified numbers; free-form messages only within 24h of my last message
  to the bot, templates after that may cost money).
- Telegram: leave out (code is uncommitted in the working tree; harmless while
  `RAGRA_TELEGRAM_BOT_TOKEN` is blank).

## Already built (in the repo)
- Committed (74a15ed): WhatsApp Cloud API channel + signed webhook, chat assistant
  (`ragra/chat.py`, Gemini for free questions), announcement and material alerts.
- Since committed: `/chat` page (`ragra/web/templates/chat.html`, routes in
  `ragra/web/app.py`), chat messages tables (migrations 0031-0033), nags
  (`ragra/reminders/nags.py`), Telegram channel (`ragra/web/telegram.py`, migration 0030).
- The `/chat` page only updates while it is open (it polls `/chat/messages`).

## Next steps (start here)
1. Check Classroom sync + feedback email on the live link, then switch Railway off.
2. Test the feedback email on the live site (both inboxes + `/contact/inbox` says "Sent to 2 of 2").
3. Optional polish: real roles/taglines for the two team cards, a "Send test email" button for Brevo.
4. Ask: Android or iPhone? (decides the install step for push)
5. Build Web Push (the chat work from step 2 of the old list is already committed): PWA manifest, service worker, VAPID keys (private key in Railway
   variables), `push_subscriptions` table, a `WebPushProvider` using the existing
   notification provider interface, delete subscriptions on 404/410, a button on
   `/account` to enable notifications. Each new GCR item should create a chat message
   and a push notification, and tapping it opens `/chat`.
   (Do this after the Oracle move: the service worker needs the stable HTTPS address.)
6. Deploy and test on my real phone with the app closed.
7. Optional: switch on WhatsApp with the `RAGRA_WHATSAPP_*` variables.

## Open questions
- Android or iPhone?
- Keep or delete the Telegram code?
- Should quiz questions be answered by the Gemini assistant or only fixed commands?

## Blue design (2026-12-14)
Owner approved a sample (claude.ai artifact 1wPnpFStPSMCRwiGbga7xQ) and asked to apply it: solid blue sidebar with five
items (Home, Chat, Tasks, Deadlines, Profile), outline icons, clean rows, Home = ask box + next three deadlines.
Announcements and Overview are linked from Home, Missed from Deadlines. Theme lives in `ragra/web/templates/_calm.html`.
Replaces the earlier "keep the original mockup look" choice.
Deployed 2026-12-14: live runs `ec75c56`. Rollback image `ragra-reminder-app:before-20261213-190043`, DB copy
`~/Ragra-Reminder/backups/ragra-2026-12-13.db`. Signed-in pages not yet checked by eye on the live site.

## Richer home + usability (2026-12-14)
New Home (next-deadline card, counts, course circles, weekly progress, classes, announcements, quick add, setup steps),
Undo after Done, one-line add on Tasks, announcement course filter, flat chat and profile styling.
Not done from the sample: profile layout is restyled only, not regrouped. Ideas left: search, dark mode.

## Complete UI applied (2026-12-14)
Done list on Tasks, "More" group on Profile (sign out, missed, sent, contact), blue detail header, contact and sign-in restyle. Deployed.

## UI made to match the design exactly (2026-12-14)
User rule: nothing beyond the artifact design. Removed floating bot, top bars, 3-hour warning, setup card, quick add.
Other account settings (delete account, permissions, alert forms, clear chat) sit under Profile > All settings.

## Docs refresh (2026-12-17)
Added "Updates (2026-12-17)" sections to `ROADMAP.md` and `docs/PROJECT_STATUS.md` (973 tests pass). Not committed.
Install banner (`_install.html`) deployed: live runs `b38365b`. Rollback image `ragra-reminder-app:before-20261216-213608`. Next: try install and notifications on a real phone.
Deployed `91bb370` (sign-in page before Google, banner on first load). Rollback image `ragra-reminder-app:before-20261216-215113`. Still to try on a real phone.
Deployed `78c34a5`: Install steps on iPhone, bottom bar on chat, back button on phone pages (`_back.html`), app icon opens Home. Rollback image `ragra-reminder-app:before-20261216-221903`.

## Local run (2026-12-27)
Dashboard runs locally with `python -m ragra.cli serve` (Python 3.11). 1062 tests pass, 2 skipped, 1 fails: `tests/test_users_schema.py` still lacks the `classroom_filter_*` columns added in `e027bec`. PostgreSQL support is still uncommitted.

## New idea (2026-12-27): connect Student Flex (not built yet, details to confirm)
Someone suggested connecting Ragra to FAST Flex (flexstudent.nu.edu.pk):
- Notify when marks are added or changed: subject and type only (quiz, assignment, sessional, project, etc.).
- At semester end, notify when a subject's grade is listed.
- Never show the marks or the grade in Ragra, only that they were updated.
Open: how to read Flex (its sign-in has a captcha), and phone vs laptop.

Update (2026-12-27): I want a "Connect Flex" button like Google Classroom (read only). Ragra reads marks and
transcript, shows them in a new section (name not decided) with filters, checks every so often and notifies.
Notifications never include the values.
Checked: flexstudent.nu.edu.pk/Login uses a password plus Cloudflare Turnstile (tied to their site), sets an
`ASP.NET_SessionId` cookie, and has no Google-style permission screen. Next: test how long a sign-in lasts.

Update (2026-12-27): no laptop needed; alerts must reach the phone. When Flex signs out, notify the user to sign
in again. Proposed (waiting for my yes): small Android app only for Flex sign-in, which passes the session (not the
password) to the Ragra server; the server checks and sends the notifications. Untested: whether Flex accepts that
session from the server, and how long it lasts.

### Flex test app (2026-12-27)
Written: `android/flex-test/` (build with `build.sh`), `scripts/flex_session_test.py` (server-side session test),
Android-only download row on Profile (shows once `ragra/web/static/ragra-flex.apk` exists). NOT compiled yet: no
Java/Android SDK on this PC. Not committed or deployed.
Built 2026-12-27: tools in `E:\android-tools`, APK at `ragra/web/static/ragra-flex.apk` (gitignored, so copy it to the server
by hand when deploying). Signing key `%USERPROFILE%\.ragra-android\test.keystore`: keep it. Next: try on a real phone.

### Deployed (2026-12-27)
Live runs `113d5b1` (services app + app-secondary updated; worker untouched). APK copied to the server by hand, served at
`/static/ragra-flex.apk`. Rollback image `ragra-reminder-app:before-20261227-135636`, DB copy
`~/Ragra-Reminder/backups/ragra-20261227-135636.db`. Emulator test OK (sign-in page, captcha, signed-out alert).
Still to do: real sign-in on a phone, measure how long it lasts, then the server session test.
Later the same day: live runs `68d80d5` (Flex box now shows on every device). Rollback `before-20261227-165407`.

Decided (2026-12-27): marks and transcript show on the website (also in a phone browser); notifications only on the
phone, none needed on the website. Waiting for saved Flex pages (in `E:\flex-samples`, outside this public repo).

### Flex first version deployed (2026-12-27)
Live runs `bfcd90c`: Flex tab, app 1.0 (Link Ragra, sync, phone alerts). Rollback `ragra-reminder-app:before-20261227-175415`.
Parser built from the public Jugaadu-Flex-2 page structure, NOT yet checked against a real account. If marks do not
show, check `ragra/flex.py` first (server-only fix). `flex_accounts` is not yet in the uncommitted postgres_schema.sql.

## Repeated error alerts fix (2026-12-28)
User 5 got 122 HEALTH_ALERT pushes since 2026-12-24. Causes: calendar sync rewrote every event each run (Google rate limit), and one success re-armed the alert. Fix in `ragra/health.py` (max one a day, plain wording), `ragra/sync/calendar_sync.py` + migration 0041 (`body_hash`, skip unchanged events). Tested, committed and deployed 2026-12-28. Still open: one Classroom course returns 403 on every run; `body_hash` is not in the uncommitted postgres_schema.sql.

## Users page (2026-12-28)
Owner-only `/users` (404 for others; linked from Profile and Contact): total users, visited today/7/30 days, last visit. `ragra/visits.py`, `ragra/web/users_routes.py`, migration 0042 (`user_visits`: one row per person per campus day, no page names). Privacy page updated. `user_visits` is not in the uncommitted postgres_schema.sql.

## Old design flashing on slow connections (2026-12-28)
Cause: `_calm.html` (current design) waited for Google Fonts while the older layers were already drawn. Now fonts load without blocking, the page stays hidden until `_calm.html` is in, the old bottom bar markup is gone, and HTML is sent `private, no-store`. Test: `tests/test_page_design.py`. Unused templates still in the repo: `task_detail.html`, `_chat_widget.html`.

## Faster page loads (2026-12-28)
Measured: server 35-75 ms per signed-in page; the wait is the trip user -> Vercel (Singapore) -> Azure (Sweden), with pages sent uncompressed (106-123 KB, Announcements 750 KB). Now gzipped by the app, and chat-poll.js is built into the page. `/welcome` before the change: about 0.90-0.97 s in total. Next step if still slow: show fewer announcements per page, or a server nearer to Pakistan.

## Classroom decides what is done; old work hidden (2026-12-28)
Each sync reads the student's own submissions (`ragra/sync/submissions.py`): TURNED_IN/RETURNED = done and reminders cancelled, taken back = open again. Classroom work shows "Check submission" (`POST /tasks/{id}/check`) instead of "Mark as done"; the manual button returns only when Classroom cannot be read. Missed work already past its deadline when first seen, and news posted more than 7 days before, are hidden (`?all=1` shows them; nothing deleted) and get no new calendar events. Work with no due date is not hidden. Not yet proven against a real Classroom account.

## One-button Connect Flex (deployed 2026-12-31)
A friend got confused by two installs plus a code. Now the Flex tab has one **Connect Flex** button (Android) that opens
the app through an `intent://` link carrying the one-time code; the app shows the Ragra account to confirm, the user signs in
to Flex, and the app closes back to Ragra. No code to type (`/flex/pair` is gone, `/flex/connect` and `/flex/app/account` are new).
iPhone: the tab only says connecting needs an Android phone. The iPhone Shortcut idea was dropped as too confusing.
App 1.1 (versionCode 3) built at `ragra/web/static/ragra-flex.apk`. People already linked on 1.0 keep syncing, but need 1.1 to connect again.
Live runs `e0359c3`. Rollback image `ragra-reminder-app:before-20261230-213110`, DB copy `~/Ragra-Reminder/backups/ragra-20261230-213110.db`,
old APK `~/backups/ragra-flex-1.0.apk` on the server. Hold the app's headline for the log.
Tested on the emulator with a pretend Flex. Still to do: a real phone with Chrome, and a real Flex account.

## Phone bottom bar and Contact page (deployed 2026-12-31)
Bottom bar is five equal places: Tasks, Deadlines, Home (raised, centre), Profile, Menu. Chat moved into Menu, with the unread
count on both. Contact us now uses the shared list-page look (`_ui.html`) instead of its own.
Rollback image `ragra-reminder-app:before-20261230-213916`, DB copy `~/Ragra-Reminder/backups/ragra-20261230-213916.db`.

## Menu in the middle, better touch (deployed 2026-12-31)
Bar order is now Home, Tasks, Menu (raised, centre), Deadlines, Profile. On touch screens buttons react when pressed and are at
least 44px to touch (rules at the end of `_calm.html`).

## Profile rebuilt, clean-up (deployed 2026-12-31)
Profile is now four short groups (Google, Alerts, My classes, More); each row says its state and opens on tap. Hermes shows only to
the owner or someone already using it. Phone pages: back button sits inside the blue header. Flex, Users and the inbox got the same header.
Home "Overdue" now also counts overdue work not yet moved to Missed. Removed `task_detail.html`, `_chat_widget.html` and unused CSS
(checked pixel by pixel). Left alone, nobody links to them: `/overview` and the old pictures in `static/icons` (robot, ragra-bot,
bot-avatar, logo-mark, logo-96, two team photos).
Rollback image `ragra-reminder-app:before-20261230-221038`, DB copy `~/Ragra-Reminder/backups/ragra-20261230-221038.db`.

## Sign out in Profile (2026-12-31, deployed)
Profile shows Sign out instead of Delete account. Every Sign out button asks "Are you sure?" first (`#ask-out` in `_shell.html`).
Account deletion still works at `/account/delete`, linked from Privacy and Help because the privacy policy promises it.

## Disconnect for Classroom and Calendar (2026-12-31, deployed)
Live as commit `08230b4`, together with Sign out. Rollback image `ragra-reminder-app:before-20261231-060033`, database copy `backups/ragra-20261231-060033.db` on the server.
In Profile a connected service shows Disconnect (asks first), then Connect. "Reconnect" is only for a broken connection.
It removes Ragra's saved access for that one service (`POST /account/google/disconnect/{service}`); saved work and Google Calendar events stay.
It does not remove the permission inside the Google account: both services share it, so removing it could stop the other one.
Decided NOT to do: hide Calendar, an "Add to Google Calendar" button, or text explaining Google's warning.

Next deploy `70bf231` (three sections below): rollback image `ragra-reminder-app:before-20261231-172302`, DB copy `backups/ragra-20261231-172302.db` on the server.
When a deploy adds a migration, open one page on one app copy first: two first requests at once gave a single 500 this time.

## Device-aware install, iPhone notifications, device counts (2026-12-31, live as `70bf231`)
Install steps (`_install.html`) show only for the device in hand, including iPad, Mac Safari, Firefox and pages opened inside Instagram/Facebook.
Profile > Phone notifications: iPhone/iPad not yet on the Home Screen says to add it first, with a "Show how" button.
Owner's Users page: people per device type, last 30 days. Table `user_devices` (migration 0043) keeps type and last day only; privacy page says so. Most iPads count as Mac.
Not real-phone tested yet. The PostgreSQL schema file has no `user_visits` or `user_devices` table.
Ideas waiting: "Which university?" choice to hide Flex outside FAST; Google verification before advertising (unverified apps get 100 new users in total).

## Email reminders taken off the site (2026-12-31, live as `70bf231`)
Nobody had them on (0 of 10). Removed from Profile, welcome, privacy and terms. The sending code and saved addresses stay, so it can come back.
Feedback from Contact us still reaches us by email. Finding on live: only 1 of 10 people has phone notifications on, 3 of 10 have no working Classroom.
Next idea: 3-step setup on Home (connect Classroom, turn on phone alerts, get a test alert). The new product name is being chosen by a friend.

## One Android app (2026-12-31, website part live as `70bf231`, app 2.0 published as `15d4e5a`)
`android/flex-test` is becoming the single Ragra app, version 2.0: `MainActivity` (icon) shows the website full screen through Chrome
(Trusted Web Activity), `FlexActivity` is the old Flex sign-in. Same id `pk.ragra.flex` and same key, so it updates the old Ragra Flex app.
Full screen on the live site needs `/.well-known/assetlinks.json` (new route in `app.py`) deployed BEFORE the app is given out.
The site knows it is inside the app (`in-app` class, set in `_install.html` from the first referrer), so the Flex page hides its install steps there.
Emulator: AVD `ragraphone` in `E:\android-tools\avd` (Android 14 with Chrome), run with `-gpu swiftshader_indirect`; Chrome needs
`--disable-features=EnableDrDc,Vulkan` there or pages stay blank (emulator only). Pictures: `android/test-pictures/` (not in git).
Steps: 1 install and open, 2 full screen, 3 moving around, 4 back button, 5 Connect Flex with a pretend Flex (all done on the emulator), 6 notifications and 7 no internet built and tested without the emulator (user asked not to open it). Back closes the open menu (`CloseWatcher` in `_shell.html`, needs a recent Chrome; the emulator's Chrome 113 needs `--enable-blink-features=CloseWatcher`). Then a real phone, then switch Install on Android.
Alerts in the app use Google's androidbrowserhelper 2.5.0 (`DelegationService`), so they carry Ragra's name and icon. NOT yet seen on a real phone.
`sw.js` shows `static/offline.html` when a page cannot load; pages themselves are never stored.
Real app: `android/flex-test/build/ragra.apk` (`build.sh`; `--publish` copies it over `static/ragra-flex.apk`).
Order: deploy the website part (assetlinks, sw.js) -> try the app on a real phone -> publish the app, change the Flex page wording to "Ragra app"
and bump `?v=`, point Install on Android to it -> Play Store.
Published before the real-phone test because the user asked. Install on Android phones now downloads the app (`_install.html`), other devices are unchanged.
Rollback image `ragra-reminder-app:before-20261231-173049`, DB copy `backups/ragra-20261231-173049.db`, old app `~/backups/ragra-flex-1.1.apk` on the server.
A phone that has 2.0 cannot go back to 1.1, so fix problems with a higher versionCode (next is 5). Still to prove on a real phone: full screen, alerts, Google sign-in, real Flex.
Blocked-alerts message corrected for the app: live as `c4584ac`. Rollback image `ragra-reminder-app:before-20261231-174547`, DB copy `backups/ragra-20261231-174547.db`. First real phone: signed in, no address bar, alerts said Blocked (cause not yet known; may be the old Chrome shortcut).

App 2.1 (versionCode 5) with the Allow button (`AlertsActivity`, `ragraflex://alerts`): live and published as `23a566c`. Older apps get an Update button (`/account?app=old`). Next versionCode is 6; bump `?v=5` in account, flex and _install too.
Rollback image `ragra-reminder-app:before-20261231-180531`, DB copy `backups/ragra-20261231-180531.db`, old app `~/backups/ragra-2.0.apk` on the server. The Android part has not run on a phone yet.

App 2.2 (versionCode 6): 2.1's Allow did nothing because Chrome only uses the app's alert permission when the app also handles
`https://ragraa.vercel.app` links (`autoVerify` filter in the manifest). Emulator check on the live site: permission now granted inside the app,
alerts and a real push come from `pk.ragra.flex`, tapping one opens in the app, Ragra links from other apps open in the app, Google sign-in stays in it.
Pushes reached the idle emulator late; the server sends them without `Urgency: high` (idea: add it). Next versionCode is 7; bump `?v=6` too.
Live and published as `ca9761b`. Rollback image `ragra-reminder-app:before-20261231-183333`, DB copy `backups/ragra-20261231-183333.db`, old app `~/backups/ragra-2.1.apk` on the server.

Alerts sent with `Urgency: high` (`ragra/adapters/notify.py`): live as `5830ebb`, worker restarted too (it had run 3-day-old code; restart it on deploys that change reminders or alerts). Rollback images `ragra-reminder-app:before-20261231-184345` and `ragra-reminder-app:worker-before-20261231-184345`, DB copy `backups/ragra-20261231-184345.db`.
Classroom 403 on one class each for users 13 and 14: they are TEACHERS (likely TAs) there, and the student-only assignments permission is refused for a taught class. Sync now skips assignments for taught classes without an error (taught list fetched only after a 403). Announcements and materials still sync. Fixed locally 2027-01-01, not yet committed or deployed.

Opening animation (`_opening.html`, live as `b27d075`) uses the original big-R logo `ragra-glass-r.png` (user rejected a redrawn logo). App 2.3 (versionCode 7, `b107d4d`): opening screen = rounded logo tile on blue, Android 12+ via `values-v31`. Old app `~/backups/ragra-2.2.apk`, rollback image `ragra-reminder-app:before-20261231-200534`. Next versionCode 8; bump `?v=7`. Not yet seen on a real phone.

## Opening screen finished, update banner, app 2.4 (2027-01-01)
Five commits on `main` after 2.3, all pushed to GitHub on 2027-01-01 (with these notes, `b8e8994`).
**Website part deployed 2027-01-01**: live runs `d5b1096` (the pull was `b107d4d..d5b1096`, so live had been five
commits behind). Rollback image `ragra-reminder-app:before-20270101-185452`, DB copy
`backups/ragra-20270101-185452.db`. `app` and `app-secondary` both recreated; caddy and the worker left alone,
as these commits add no migration and do not touch reminders or alerts. Checked after: the `asApp` gate is gone,
the first-frame fix is in, and the update banner's markup (`update-bar`, `data-ragra-update`, `ragra-outdated`)
is on the page. App 2.4 followed on 2027-01-02
(see "Where to pick up").
- `5fbe26c` — the opening animation was being cut off; it now waits for the first painted frame and plays in full.
- `67b2613` — **app 2.4 (versionCode 8)**: no white flash between the Android opening screen and the site.
  `MainActivity` holds the splash until the page is ready; `res/xml/filepaths.xml` added.
- `56f2289` — a phone running an older app now gets an **Update** banner (`_update.html`, route in `app.py`).
  The APK link version is no longer typed by hand: `flex_app_version()` reads `static/ragra-flex.version`, which
  `build.sh --publish` writes from the manifest, so `?v=` in account/flex/_install/_update updates itself. Only
  `AndroidManifest.xml` needs the bump now (next versionCode is 9). Both the APK and the `.version` file are
  gitignored, so copy **both** to the server by hand: with only the APK the server reports 0 and offers nobody
  an update.
- `f586ede` — one opening screen instead of two: the Android splash and the web animation no longer both play
  (`splash_twa.xml`, `values-v31/styles.xml`; the xxxhdpi splash PNG is gone).
- `ac046c2` — the same opening animation now plays on the website too (`_opening.html`, once per visit via
  `sessionStorage`, skipped under `prefers-reduced-motion`). Test in `tests/test_web_dashboard.py`.
- `ffb3b18` — the Classroom 403 fix for taught classes (noted as uncommitted above) **is committed**.

### Emulator test of 2.4 (2027-01-01, all ten checks passed)
Built here with the throwaway key and run on AVD `ragraphone` (Android 14, Chrome 113).
Passed: build (versionCode 8, 107 KB), install, full screen with no address bar, **no white flash**
(checked frame by frame at 10 fps: the app's blue runs straight into the page's blue), **the logo appears
once, not twice**, the whole opening animation (tile, logo rising, name, tagline, fade into Home), the
Update banner, menu + Back (closes only the menu, stays in the app), moving between pages with the banner
staying dismissed, and the "No internet" page.

How, because it matters for the next test: the live site is older than `5fbe26c`, so **testing the animation
against live shows the old cut-off one** - my first recording died after 0.8 s with the logo half risen, which
is the website's age, not a fault in 2.4. So the animation and the banner were tested against a local server
running the new code, with a test build pointing at it
(`RAGRA_URL=http://10.0.2.2:9008 ./build.sh`, which `build.sh` refuses to publish), and a pretend
`static/ragra-flex.version` of 9 so the installed 8 counted as old. The "No internet" page needs the opposite,
a real https address, because a service worker will not register on plain http.
Use `adb shell screenrecord` plus an ffmpeg `tile=` sheet, never repeated screencaps.
**Do not run `adb shell pm clear com.android.chrome` on this AVD** - it killed the emulator (which also died
once on its own).

This is why the website must be deployed before the app is published: 2.4 on the old site gives a truncated
animation and no update banner.

### Deploying from the Azure portal, without the SSH key (2027-01-01)
The SSH key is not on this Windows PC, so this deploy went through **portal.azure.com > the `ragra` VM
(resource group `ragra-rg`) > Operations > Run command > RunShellScript**, which needs no key. Three things
that are not obvious and cost a run each:
- **The database is not a file in the repo.** It lives in the Docker volume `ragra-reminder_ragra-data`, mounted
  at `/data` in the container. `cp data/ragra.db` fails; `set -e` stopped the first attempt before it changed
  anything.
- **Back it up with SQLite, not `cp`.** `/data/ragra.db` has `-wal` and `-shm` beside it, so a file copy can be
  torn. Use `docker exec ragra-reminder-app-1 python -c "import sqlite3; s=sqlite3.connect('/data/ragra.db');
  d=sqlite3.connect('/data/_snap.db'); s.backup(d); d.close(); s.close()"`, then `docker cp` it into `backups/`.
- **Run command runs as root, and git refuses the repo as root** ("dubious ownership"). Wrap the git and compose
  half in `runuser -l azureuser -c '...'`.
Restart **both** `app` and `app-secondary`; they share the image. The worker runs its own image and is left alone
unless reminders or alerts changed.

### First real-phone check (2027-01-02)
The opening animation **plays correctly in a phone browser on a real Android** - the first thing here confirmed
off the emulator. Still unproven on a real phone: everything that needs app 2.4 (no white flash, one opening
screen), the update banner (needs the `.version` file on the server), alerts, Google sign-in and a real Flex
account. Note that on app 2.3 plus the new site the logo appears twice; that is expected until 2.4 ships.

### Worker restarted onto the new image (2027-01-01)
The worker had stayed on yesterday's image (`6d014fd9`, built 31 Dec 19:32) while app and app-secondary moved to
today's (`72af9cc4`), so it was still running old code - including missing `ffb3b18`, the Classroom 403 fix for
taught classes. `docker compose up -d worker` put it on the same image; rollback tag
`ragra-reminder-app:worker-before-20270101-191147`.

**The Classroom 403 fix is confirmed live.** The first cycle after the restart covered users 2, 3, 4, 7, 8, 9, 11,
12, 13, 14 and 15, so the two accounts that hit it were really included. Both synced clean:
`[user 13] Classroom sync: 11 course(s)` and the same for user 14, and a grep of the whole log for
`403|permission|forbidden|error|traceback` came back empty. Taught classes are now skipped for assignments
instead of erroring.

Seen in passing, neither chased: Calendar reports `skipped` 376 (user 13) and 249 (user 14) with `unchanged` 0,
which looks like migration 0041's `body_hash` working but suggests the two counters may be labelled confusingly
in `calendar_sync.py`; and each of the two has one "Repeat alerts: 1 posted in the app (waiting for Received)".
All services share `image: ragra-reminder-app:latest` in docker-compose.yml, but a container keeps the image it
was created with: **a rebuild does not move a service you do not name in `docker compose up -d`.** The worker also
has `stop_grace_period: 2m`, so its restart can be slow.

### Handoff to the other laptop (2027-01-02)
Work continues on the **other laptop**, which holds both the APK signing key and the Azure SSH key.
**`git pull --ff-only` there first** - it is behind; this PC pushed everything up to this note.

What is already done: the website is deployed and live (`d5b1096`), the opening animation is confirmed on a
real phone browser, and app 2.4 passed all ten emulator checks here.

**Steps 1 to 3 were done on the laptop on 2027-01-02**; only step 4, the real-phone check, is left.

What is left, in order:
1. Check the key is the real one before anything else:
   `keytool -list -v -keystore %USERPROFILE%\.ragra-android\test.keystore -storepass android | findstr SHA256`
   It must read `CD:49:AC:96:13:58:A0:CF:15:F9:63:76:66:31:CF:48:2C:1E:00:33:82:4C:DF:D9:1D:69:7F:11:D1:8C:41:E4`.
   If it reads `4B:8F:F0:AE:...` that is a throwaway and the real key is elsewhere - do not publish.
2. `cd android/flex-test && JAVA_HOME=<jdk17> ANDROID_HOME=<sdk> ./build.sh --publish`
   (the build needs Windows-style paths, e.g. `C:/...`, or javac cannot find android.jar).
3. Copy **both** `ragra/web/static/ragra-flex.apk` **and** `ragra-flex.version` to
   `/home/azureuser/Ragra-Reminder/ragra/web/static/` on the VM. With only the APK the server reports version 0
   and no phone is offered the update.
4. Then check on a real phone: no white flash, one opening screen, the Update banner on a phone still on 2.3,
   alerts, Google sign-in, a real Flex account.

The signing key is the **only copy** and it is not on the server (searched the whole VM: no keystore anywhere),
and it cannot be recovered from a published APK. If it is lost, nobody with Ragra installed can ever be updated.
Worth a second copy somewhere safe.

### Where to pick up
1. **App 2.4 is live since 2027-01-02** (versionCode 8, built and signed on the laptop). The public download matches the
   signed file and `ragra-flex.version` returns 8, so older apps are offered the update. Left to do: update a real
   phone from 2.3 and check it (step 4 of the handoff above).
   Both files are in the server's repo folder and were copied into the running `app` and `app-secondary` with
   `docker compose cp` (no restart). The image was then rebuilt from `d5b1096` and
   **now holds 2.4 too**, so recreating containers is safe. The running ones, worker included, are still on the previous
   image (same code); `docker compose up -d app app-secondary worker` moves them when convenient.
   Previous image, with 2.3 inside: `ragra-reminder-app:before-20270101-191705`.
   Backup of 2.3 on the server: `~/backups/ragra-flex-2.3.apk`.
2. Still never proved on a real phone: full screen, alerts, Google sign-in, real Flex, the opening screen.
3. Run `build.sh --publish` only on the **laptop**: its `%USERPROFILE%\.ragra-android\test.keystore` is the real key
   (`CD:49:AC:96:...:41:E4`, matched to the live `/.well-known/assetlinks.json` on 2027-01-02). The other Windows PC has
   only a throwaway key (`4B:8F:F0:AE:...`), so never publish from there. On the laptop, build with
   `JAVA_HOME=E:/android-tools/jdk-17.0.21.1+2` and `ANDROID_HOME=E:/android-tools/sdk`.
4. Older open items unchanged: Postgres port, Gemini free tier + `ragra/config.py` default model, whether the
   daily brief should list MISSED tasks, the 3-step setup card on Home, "Which university?" to hide Flex
   outside FAST, Google verification before advertising.
