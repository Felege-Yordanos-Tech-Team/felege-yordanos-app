# Felege Yordanos Sunday School App

## About

Single consolidated app for Felege Yordanos Sunday School (Songbook, Attendance, Donations) with role-based access for 9 departments.

## Owner

Leykun Gizaw, Tech Team Lead at Felege Yordanos Sunday School.

## Tech Stack

| Layer      | Choice                                                             |
| ---------- | ------------------------------------------------------------------ |
| Monorepo   | Nx (v22)                                                           |
| App        | Next.js (App Router) — single app at `apps/web/`                   |
| Language   | TypeScript (strict)                                                |
| Styling    | Tailwind CSS + shadcn/ui                                           |
| Backend/DB | PostgreSQL 17 + Drizzle (`libs/db`)                                |
| Auth       | Better Auth (`apps/web/lib/auth.ts`), sessions in Postgres         |
| Files      | Cloudflare R2 in staging/production, local disk in development (`apps/web/lib/storage.ts`, `STORAGE_DRIVER`) |
| Mobile     | PWA (Progressive Web App via `@ducanh2912/next-pwa`)               |
| Hosting    | Own VPS with Kamal 2 behind Cloudflare. `dev` deploys to staging.felegeyordanos.org, `main` to app.felegeyordanos.org |
| GitHub     | github.com/Felege-Yordanos-Tech-Team/felege-yordanos-app (public)  |

## Project Structure

```
apps/web/              # Single Next.js app (PWA)
  app/
    (public)/          # No auth: songbook, login
    (member)/          # Any authenticated user
    (admin)/           # dept_head, admin, super_admin only
  proxy.ts             # Fast session-cookie check only (NOT the security boundary)
  lib/session.ts       # requireUser / requireRole / getCurrentUser (server)
  lib/permissions.ts   # ALL authorization rules
  lib/csv.ts           # CSV exports (UTF-8 BOM, formula-safe cells)
  lib/action-result.ts # ActionResult type for server actions
  lib/storage.ts       # file storage: R2 or local disk (receipts, song audio)
  lib/media.ts         # media types, size limits, keys, URLs (safe anywhere)
  lib/auth.ts          # Better Auth config; lib/auth-client.ts for the browser
libs/
  ui/                  # Shared UI components (BottomNav)
  db/                  # Drizzle schema, migrations, seed, server-only db client
```

## Role System (Four Tiers)

```
member        -> /(member)/ routes only
dept_head     -> /(member)/ + /(admin)/ — scoped to their department
admin         -> /(member)/ + /(admin)/ — sees all departments
super_admin   -> Unrestricted
```

Roles stored in `profiles` table (column: `role`). Department scoping via `department_id`.

Email verification (6-digit code, Better Auth Email OTP, page `/verify-email`): until `auth_users.email_verified` is true, `lib/session.ts` gives the user `role: 'member'` and `departmentId: null` (songbook + profile only; `assignedRole` is for UI text only). Use `requireVerifiedEmail()` / `requireLinkedMember()` / `hasMemberAccess()`.

## Key Architecture Decisions

- Single app with route groups: `/(public)/`, `/(member)/`, `/(admin)/`
- 9 departments, each with dept_head(s) scoped by `department_id`
- Programs & Events dept gets cross-department read on events/attendance
- Budget & Asset Management dept owns donation verification
- Payment MVP: manual bank transfer + receipt upload (no Chapa/Telebirr API — requires business license)
- Notice board (`/notices`, `/admin/notices`): admins post for everyone or any department, dept heads for their own; all linked members see all notices (department filter); expired notices are hidden from members, shown to staff. Type, optional summary and image; unread tracking in `notice_reads` (a notice is read once it is shown in the big card or phone carousel). New/edit in a dialog (`components/notices/notice-form-dialog.tsx`). Rules: `canPostNotice`, `canEditNotice`, `canViewNotices`; reads in `lib/notice-queries.ts`
- Event close (`closeEvent` / `reopenEvent` in `app/(admin)/admin/attendance/actions.ts`): each check-in stores `checked_in_at` (server time of the first P/L) and `method` (`qr`, `quick_id`, `list`). Closing marks every active member without a row absent (`method = 'auto_close'`) and shows the summary (`lib/event-summary.ts`, unit tests via `pnpm test`); lateness comes from the time vs the start, not the P/L tap. Rules: `canCloseEvent` (dept heads after the start, admins any time), `canReopenEvent` (admins; removes only auto absents), `canViewEventSummary`
- Pre-members (ቅድመ አባል, issue #125): people learning at the school without an SSU ID. Own table `pre_members` (never rows in `members`, which mirrors the register). ID `FYP-<Ethiopian year>-<4 digits>` given on approval (`lib/pre-member-ids.ts`, counter row locked in the approval transaction). No new role: `CurrentUser.preMemberRecordId` (active records only) and `access` (`guest` / `pre_member` / `member` / `staff`); rules `hasPreMemberAccess`, `canManagePreMembers` (admins only). Pre-members get the songbook, events and notices for their audience, their attendance and profile (`requireMemberOrPreMember`); everything else stays refused on the server (`hasMemberAccess` is false for them). Accounts link through `/claim` ("I am a ቅድመ አባል", `member_link_requests.pre_member_id`). Admin pages `/admin/pre-members` (tabs incl. "Ready to promote", `/new`, `/[id]`, `/[id]/promote`, `/sessions`)
- Claim suggestion (#139): a verified account whose email equals the email of exactly one active, unlinked pre-member record (and has no link or open request) is offered that FYP ID on the dashboard and `/claim`. Only a hint: the request still goes through `requestPreMemberLink` and an admin approves (no automatic linking; `/join` emails are not verified). Only the FYP ID goes to the client. `/admin/member-links` shows "Email matches the record" / "Different email" on pre-member requests. Rule in `lib/pre-member-match.ts` (unit tested), loaded by `lib/pre-member-match-queries.ts`
- Pre-member intake: self-registration at public `/join?s=<token>` from a registration session QR (`registration_sessions`, opened and closed by admins, full-screen QR with live count at `/admin/pre-members/sessions/[id]`). All five fields required, Cloudflare Turnstile (`lib/turnstile.ts`; `TURNSTILE_SITE_KEY` / `TURNSTILE_SECRET_KEY`, test keys in development, refused in production without keys) and rate limits per IP and per session stored in Postgres (`rate_limits`, `lib/rate-limit.ts`). Never reveals whether an email or phone is known. Approval emails the ID and QR (`lib/pre-member-emails.ts`)
- Promotion (`promotePreMember` / `undoPromotion`): one transaction sets `promoted`, `promoted_member_id`, `promoted_at`, `promoted_by`, links the pre-member's account to the member row (blocked when that row is linked to another account; `promotion_linked_account` remembers it so undo removes only that link). Attendance stays on the pre-member record
- Audience: `events.audience` and `notices.audience` = `members` (default) / `pre_members` / `everyone`. Members see `members` + `everyone`, pre-members `pre_members` + `everyone`, staff all (`visibleAudiences`, `canViewEvent`, `canViewNotice`). Who is expected at an event (check-in list, close): `lib/expected-people.ts` only (rule in `lib/audience.ts`, unit tested). The list of an event is `eventPeople` (`lib/event-people.ts`, unit tested): open = expected plus anyone with a row (tagged "Now a member" / "Withdrawn" / "Inactive"; list marks only, scans refuse them, the close skips them), closed = its attendance rows only (the summary never changes after the close); attendance rows have exactly one of `member_id` / `pre_member_id`, keyed on the client as `m:<id>` / `p:<id>`. Scanner and Quick ID classify codes with `lib/scan-code.ts`
- Per-person attendance (#126): `/admin/people` (members and pre-members, one aggregate SQL in `lib/people-queries.ts`, filters/sort in the URL via `lib/people-list.ts`, CSV at `/api/people/export`) and `/admin/people/m/[id]` / `/admin/people/p/[id]` (a promoted pre-member's `p/` redirects to the member). Rules in `lib/person-attendance.ts` (unit tested): closed event = expected only with a row; open events up to today are "not marked" when expected now, never counted; a promoted person is one timeline (member rows + the pre-member record's rows as the "before membership" section; an event with rows on both counts once, a tie keeps the pre-member row; the people search also finds members by their former FYP code); lateness via `attendedStatus` from `lib/event-summary.ts`. The list SQL must give the same numbers as the pure module. `/attendance` shows the same totals and timeline for the user's own records without method / marked by (stripped on the server). Ethiopian month presets: `lib/ethiopian-periods.ts`. Rules: `canViewPeople` (admins, Programs & Events staff), `canViewPersonAttendance` (plus oneself); department heads' community later (#127)
- Pre-member history: `pre_member_history` is append-only (a trigger refuses UPDATE/DELETE); every change goes through `logPreMember` (`lib/pre-member-queries.ts`) with the actor and server time
- SMS notices and event reminders (#141, `lib/sms/`, `/admin/messages`): provider SMSHub (one recipient per request, the whole text in one request up to 10 SMS parts, joined on the phone and charged per part; it appends the signature itself; 60 requests/min, no idempotency key). Who sends: `canSendMessages` (super admins; department heads with `profiles.can_send_messages`, granted on `/admin/users`, cleared when the role changes); `canViewBroadcast` / `canCancelBroadcast` (super admins all, others their own); `canSetEventReminder` (`canEditEvent` + `canSendMessages`, others read-only). One message per recipient (#150, no `(i/n)` numbering): `composeSms` in `lib/sms/split.ts` (pure, unit tested, used by preview, actions and worker) counts SMS parts including the signature `"\n\n- " + SMS_SIGNATURE`: any non-GSM character = 70 in one SMS, else 67 per part; GSM-7 = 160, else 153 per part (extension characters count 2); at most `MAX_PARTS` = 10 (670 / 1530 characters), above that refused in the form and the action with the characters to remove. Line breaks stay as typed (#153): `normalizeSmsText` only turns `\r\n` / `\r` into `\n`, collapses spaces inside a line and trims the whole text; a line break is one character; the worker logs (counts only) when the provider's `final_text` has a different number of line breaks. Credits = parts × 1 Ethio Telecom, × 2 Safaricom (`estimateCredits`); stored credits are the provider's `credits_used`. `message_broadcasts.parts` holds the one message, `sms_parts` the parts per person; broadcasts from before #150 with several numbered parts finish (and show) as they were, a scheduled one is rebuilt as one message from `text` when it fires or is edited. Recipients = expected people of the audience (`lib/expected-people.ts`) via `lib/sms/message-audience.ts`: child members (`Regular_Youth`, ህጻናት መደበኛ, `SMS_EXCLUDED_MEMBER_TYPES`) never get SMS (skip reason `child_member`, checked first; no type = adult; pre-members unaffected; they stay on check-in lists), opted out (`sms_opt_out` on members / pre_members, profile switch), no or invalid phone, one recipient per number; frozen into `message_recipients` + `message_deliveries` on confirm. Scheduling (#143, rules in `lib/sms/schedule.ts`, unit tested): reminders have `event_reminders.send_time` (default 09:00, form step 5 min); compose has Now / Later (2 minutes to 60 days ahead, Africa/Addis_Ababa with the Ethiopian clock). A past or too-soon time is refused on save, live in the form and in the action ("This time has already passed. Choose a later time."); never stored as `missed`. A Later broadcast is `scheduled` with `scheduled_at` and **no recipients** (worked out by the worker when it goes out, then `queued`); Edit (`updateScheduledBroadcast`, `canEditBroadcast`, status `scheduled` only, page `/admin/messages/[id]/edit` reuses the compose form) and Cancel until then; counts against the 5-per-hour limit; balance checked when it goes out (pause + email to the sender). Editing an event with a scheduled reminder recomputes `due_at` (same days and time); a reminder that no longer works refuses the save for `canSetEventReminder`, is cancelled for other editors. Worker `lib/sms/worker.ts`, started from `instrumentation.ts` (`SMS_WORKER=off` disables): fires due reminders (`event_reminders`, `send_time` EAT `days_before` days before, more than 12 h late = `missed`, never late; closing the event cancels, editing moves it) and due scheduled broadcasts (more than 12 h late = broadcast status `missed`), checks queued broadcasts with the provider (and the balance), then sends one message at a time (`FOR UPDATE SKIP LOCKED`, `sending` committed before the HTTP call, for old numbered broadcasts part n+1 only after part n was accepted, ~1.1 s apart and at most 9 per 10 s across processes via `rate_limits`). Recovery at startup and every 3 minutes: deliveries `sending` for more than 2 minutes → `unknown`, never resent (younger ones may be in flight in the other process during a deploy). Retry once on 429/502/503/timeouts; account or text errors (incl. `message_too_long`, `signature_too_long`) pause the broadcast (Resume on the detail page; reminders email the setter on `insufficient_credits`). Rules in `lib/sms/worker-rules.ts`, provider errors in `lib/sms/smshub.ts`. `SMS_TRANSPORT`: `console` (default, logs masked number + length only), `smshub_test` (staging: `/api/test`, nothing sent or charged), `smshub` (production); `SMSHUB_API_KEY` may be empty (app starts, "SMS is not configured"). Phone numbers are never logged, put in errors or URLs, and are masked in the UI (`maskPhone`). Rate limits: 5 broadcasts and 5 test sends per hour per user. Telegram is a disabled placeholder
- SMS to selected people (#147): fifth compose audience `selected`. Picker on `/admin/messages/new` (and edit) searches active members and pre-members on the server (`searchPeopleForSms`, a server action so the text is never in a URL; `canSendMessages`, 60 per minute, at least 2 characters, at most 20 results, masked numbers only; name, father's name, member ID or FYP code; filters kind and member type). Up to 200 people (`MAX_SELECTED`). Rules in `lib/sms/selected-people.ts` and `selectable` in `lib/sms/message-audience.ts` (unit tested): inactive, child member, opted out, no or invalid phone cannot be ticked, and the actions refuse such ids (`checkTargets`), never skip them silently. The chosen people are stored in `message_broadcast_targets` (one of `member_id` / `pre_member_id`); `loadSelection('selected', null, targets)` runs them through `selectRecipients`, so recipients + skipped = chosen. Now: targets and recipients written together. Later: only the targets until it goes out; the worker reads them in the locked transaction and checks each again (new skip reason `inactive`). Editing replaces the targets in the same transaction as the update. History and detail show "Selected people (N)"; the detail page of a scheduled one lists the chosen people
- Messages page (#156, `/admin/messages`): six tiles (balance via `readBalance`, 3 s timeout, dash without one; sent, people reached, credits used and failed follow the period and sender filters; scheduled broadcasts + scheduled reminders do not), a red strip when the balance does not cover the next 7 days of scheduled work (estimate = today's recipients x SMS parts, at most the 20 earliest items, `createEstimator`), status chips, sender (super admins), Ethiopian month period and search in the URL, server-side pages of 10/25/50. Rules in `lib/sms/message-list.ts` (unit tested: URL state, chips, period bounds, page maths, `creditOutlook`), SQL in `lib/sms/message-list-queries.ts` (one page query with lateral totals, one count, one summary). A message belongs to the period of `coalesce(scheduled_at, created_at)`; scheduled ones are always listed, first. Scope: super admins all, others `created_by` = themselves (reminders: `set_by`)
- Dept heads delegate by requesting admin/super_admin to grant `dept_head` role

## Library Imports

- DB (new, server only): `import { db, songs } from '@felege-yordanos/db/server'`
- Current user (server only): `import { requireUser, requireRole, getCurrentUser } from '@/lib/session'`
- Auth in client components: `import { authClient } from '@/lib/auth-client'`
- DB schema/types (safe anywhere): `import type { Role } from '@felege-yordanos/db/schema'`
- UI components: `import { BottomNav } from '@felege-yordanos/ui'`
- Permissions: `import { canManageSongs, ... } from '@/lib/permissions'`
- Server action results: `import { ok, fail, NOT_ALLOWED, type ActionResult } from '@/lib/action-result'`

## Package Manager

pnpm (v10). Workspace packages use `workspace:*` protocol for inter-lib deps.

## Commands

```bash
pnpm install              # Install all dependencies
pnpm db:setup             # Start local Postgres (Docker), migrate, seed
pnpm db:generate          # Create a migration after changing libs/db/src/schema
pnpm db:studio            # Browse the local database
pnpm test                 # Unit tests (node:test via tsx, apps/web/lib/**/*.test.ts)
pnpm check                # Lint + typecheck + tests + build (same as CI); run before every push
pnpm docker:app           # Run the production Docker image locally (http://localhost:3100)
npx nx serve web          # Start dev server
npx nx build web          # Production build
npx nx lint web           # Lint
npx nx graph              # View project dependency graph
```

## Environment Variables

See `.env.example` (copy to `.env.local` at the repo root): `DATABASE_URL`, `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, optional `UPLOAD_DIR`, email: `EMAIL_TRANSPORT`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM`. Turnstile for `/join`: `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` (empty locally: Cloudflare test keys; GitHub environment secrets of the same names in `staging` and `production`). SMS: `SMS_TRANSPORT` (`console` locally, `smshub_test` staging, `smshub` production), `SMSHUB_API_KEY` (GitHub environment secret, may be empty), `SMS_SIGNATURE` (`FYSS`), `SMS_WORKER=off` to keep the worker from starting.

Google sign-in (optional locally): `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (OAuth client `felege-web`, Google Cloud project `felege-yordanos-511106`; GitHub environment secrets of the same names in `staging` and `production`). Without both, `googleEnabled` in `lib/auth.ts` is false and the "Continue with Google" button is hidden. A Google sign-in joins an existing account with the same email only when that account's email is verified (otherwise `/login?error=account_not_linked`). Google emails count as verified, so no code step.

Email (`lib/email.ts`, templates in `lib/email-templates.ts`, Amharic in `lib/i18n/dict/email.ts`): `EMAIL_TRANSPORT=console` (default in development) prints emails in the terminal running the app; `smtp` sends them. Staging and production send through Brevo (SMTP relay, sender `no-reply@felegeyordanos.org`; GitHub environment secrets `BREVO_SMTP_LOGIN`, `BREVO_SMTP_KEY`). Emails are bilingual (Amharic first) with an HTML and a plain-text part. Test locally with Mailpit: see `.env.example`.
Seeded test logins (password `password123`): member@, songs.head@ (dept 6), budget.head@ (dept 9), events.head@ (dept 3), admin@, superadmin@ — all `@felege.test`.

## File Storage

- `lib/storage.ts`, driver from `STORAGE_DRIVER`: `local` (default; files under `UPLOAD_DIR`, media under `UPLOAD_DIR/media`) or `s3` (Cloudflare R2 with `aws4fetch`; needs `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_UPLOADS_BUCKET`, `R2_MEDIA_BUCKET`, checked at startup by `instrumentation.ts`)
- Two stores. `uploads`: private files (receipts at `receipts/<user id>/<file>`), streamed through `app/api/receipts` after `canViewReceipt`, never a bucket URL. `media`: song audio (`audio/<uuid>.<ext>`) and notice images (`notices/<uuid>.<ext>`); `app/api/media` checks `canViewMedia`, then redirects to a 1-hour signed R2 link (local: streams from disk with Range). Never put personal files in `media` (it may get a public CDN domain later)
- Buckets per environment: `felege-<env>-uploads`, `felege-<env>-media` (account `0326e8f0de2b1237ae40a2279667047e`, all private). CORS (PUT from the app origin) only on the media buckets. One R2 API token per environment; GitHub environment secrets `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`
- Song audio (max 30 MB) goes from the browser straight to R2: `requestAudioUpload` returns a 5-minute signed PUT link (local: `/api/media-upload`), saving the song checks the file (HEAD). Replacing or deleting deletes the old file
- The PWA service worker never caches `/api/*` or R2 (`next.config.js`)
- Receipts uploaded before R2 are copied with `node scripts/copy-uploads-to-r2.mjs` in the app container (idempotent, prints counts only)

## Docker Image

- `apps/web/Dockerfile`, built from the repo root, base `node:22-slim`. Next.js `output: 'standalone'` with `outputFileTracingRoot` at the repo root
- Two targets, same result: `app` (default, self-contained: installs and builds inside Docker; used by `pnpm docker:app`) and `prebuilt` (CI: packages the output of `pnpm build`, no second install or build)
- Image layout comes from one script for both targets: `apps/web/scripts/assemble-image.sh <out-dir>`
- Runtime: `node apps/web/server.js` as user `node`, port 3000, uploads in `/data/uploads` (volume). Health check: `GET /up` (app + database)
- Migrations in the image: `node db/scripts/migrate.mjs` (bundled from `libs/db/scripts/migrate.mjs`, no drizzle-kit). Run before starting a new version
- New source folders or files at the top of `apps/web` must be added to `outputFileTracingExcludes` in `next.config.js`, or they end up in the image
- CI (job "Lint, typecheck, migrations, build") builds the image after `pnpm build`, runs migrations + a smoke test (health, login page, sign-in), and publishes `ghcr.io/felege-yordanos-tech-team/felege-yordanos-app:<sha>` plus `:dev` or `:main` after merges into `dev` or `main`

## Deployment (Kamal)

- Config: `config/deploy.yml` (shared) + `config/deploy.<destination>.yml` for `staging` and `production`. Secrets mapping: `.kamal/secrets.<destination>` (only references env vars; never real values). No server IP or secret in the repo
- Every push to `dev` runs CI job "Deploy to staging", every push to `main` runs "Deploy to production": `kamal deploy -d <destination> --skip-push --version <sha>` (first run: `kamal setup`). Secrets come from the GitHub environment of the same name (`staging` only for `dev`, `production` only for `main`)
- Containers per destination: `felege-web-<destination>` (app, waits for the database, runs migrations, then starts the server) and `felege-db-<destination>` (Postgres 17 accessory, no published port, volume `felege-<destination>-pgdata`). Uploads: volume `felege-<destination>-uploads`. Both destinations run on the same server
- Cloudflare proxies `staging.felegeyordanos.org` and `app.felegeyordanos.org` (SSL mode Full (strict)); kamal-proxy serves the Cloudflare origin certificate (`*.felegeyordanos.org`)
- Reference data that the code depends on (departments, member types) is added by migrations, not by the seed
- Members come from the Sunday School register: `libs/db/scripts/members-from-register.py` (real data in production only; `--fake N` for staging). Member IDs end in four or five digits (`SSU/01/03/05/0719` is id 719), stored as the register writes them. `--skip-ids A-B,...` leaves ids out, `--regular-ids FILE` gives those ids the type `Regular` whatever the register says; stderr prints counts only. The SQL is one transaction, piped straight into psql (no file), and stops when an incoming id exists with a different `member_id`. The export and the generated SQL contain personal data and never go into the repo
- Server setup (users, firewall, Docker, database backups) lives in the private repo `felege-yordanos-infra`

## Design System, Language and Theme

- Target look: the Felege Yordanos Claude Design project (ask the tech team lead for access). Match it on phone (< md) and desktop (md+). Do not commit design exports, screenshots or prototype code to the repo
- Colors: Tailwind tokens only (`brand`, `gold`, `parchment`, `ink`, `cream`, `status-*`), defined as CSS variables in `app/global.css` for light and dark. Never hardcode hex colors in classNames
- Fonts (#164): two text typefaces plus mono. Amharic everywhere = Noto Sans Ethiopic (`font-ethiopic`, `font-ethiopic-sans` are the same stack; headings 600, body line height about 1.7), English = Inter (`font-display` for headings, numbers and labels, `font-body` for text), `font-mono` = JetBrains Mono (IDs, codes, times, table counters). Every stack falls back to the other text font, so Amharic inside `font-display` renders in Noto Sans Ethiopic and Latin inside `font-ethiopic` in Inter. Headings in Inter are 600 with slight negative tracking at large sizes; no italic labels. Numbers in `font-display` keep `tabular-nums lining-nums` (#57, PR #117). Fonts are bundled with @fontsource (`app/layout.tsx`; Noto Sans Ethiopic only its Ethiopic subset)
- Building blocks: `components/ds` (Card, Eyebrow, Chip, PageHead, SectionHeader, StatusPill)
- Language: Amharic by default, English toggle (cookie `fy-lang`). `?lang=en` or `?lang=am` on any URL sets it too (`proxy.ts`; used for Google's reviewers: `/privacy?lang=en`). Write English in code and translate it: server `const t = await getT()` (`@/lib/i18n/server`), client `const t = useT()` (`@/lib/i18n/client`). Add Amharic to `lib/i18n/dict/<area>.ts`. Headings use `SectionHeader` / `PageHead` (current language big, other language as eyebrow). Dates and numbers via `Intl` with `intlLocale(locale)`
- Theme: light/dark via next-themes (`class` on `<html>`); tokens switch automatically
- Safe areas (#161): the viewport is `viewportFit: 'cover'`, so every edge that touches the screen pads itself with `env(safe-area-inset-*)`: `body` takes left/right, the phone header and public pages the top, fixed full-screen overlays all four. Phone tab bar: fully rounded pill, 20 px + inset from the sides, `--bottom-nav-gap` = `max(16px, inset-bottom)` below, `--bottom-nav-height` 56 px (`app/global.css`); `AppShell` pads `<main>` with the same variables

## How Features Are Built

- Pages are async server components: `requireUser()`, permission check from `lib/permissions.ts`, then read with Drizzle
- Mutations are server actions in an `actions.ts` next to the page: `requireUser()` -> zod validation -> permission check on rows re-loaded from the DB -> write -> `revalidatePath` -> return `ok()` / `fail()`
- Never trust ids, roles or user ids sent from the client
- Client components keep UI only; they call server actions and show `res.error` in a toast
- Reference implementation: songbook (`app/(member)/songbook`, `app/(admin)/admin/songs`)

## Rules

- Database schema lives in `libs/db/src/schema/` (Drizzle). Change it there, then run `pnpm db:generate` to create a migration. Never edit applied migration files
- Supabase has been removed. Do NOT add Supabase or any other hosted backend SDK
- Every page and server action must enforce the matching rule in `lib/permissions.ts`. Add new rules there, not inline
- Team workflow is in CONTRIBUTING.md: branch from `dev`, PR into `dev`, CI (.github/workflows/ci.yml) must pass
- Only maintainers merge `dev` into `main` (production), after testing on staging
- Never import `@felege-yordanos/db/server` from a `'use client'` file
- Do NOT install React Native or Expo — this is a PWA
- Do NOT create multiple apps — there is one app: `apps/web/`
- Do NOT use `pages/` router — App Router only
- Do NOT use Turborepo — this is Nx

## Terms

| Term        | Meaning                                 |
| ----------- | --------------------------------------- |
| SS          | Sunday School                           |
| PWA         | Progressive Web App                     |
| dept_head   | Role for department leaders + delegates |
| admin       | Role for tech team members (~8 people)  |
| super_admin | Full control (Leykun)                   |

<!-- nx configuration start-->
<!-- Leave the start & end comments to automatically receive updates. -->

## General Guidelines for working with Nx

- For navigating/exploring the workspace, invoke the `nx-workspace` skill first - it has patterns for querying projects, targets, and dependencies
- When running tasks (for example build, lint, test, e2e, etc.), always prefer running the task through `nx` (i.e. `nx run`, `nx run-many`, `nx affected`) instead of using the underlying tooling directly
- Prefix nx commands with the workspace's package manager (e.g., `pnpm nx build`, `npm exec nx test`) - avoids using globally installed CLI
- You have access to the Nx MCP server and its tools, use them to help the user
- For Nx plugin best practices, check `node_modules/@nx/<plugin>/PLUGIN.md`. Not all plugins have this file - proceed without it if unavailable.
- NEVER guess CLI flags - always check nx_docs or `--help` first when unsure

## Scaffolding & Generators

- For scaffolding tasks (creating apps, libs, project structure, setup), ALWAYS invoke the `nx-generate` skill FIRST before exploring or calling MCP tools

## When to use nx_docs

- USE for: advanced config options, unfamiliar flags, migration guides, plugin configuration, edge cases
- DON'T USE for: basic generator syntax (`nx g @nx/react:app`), standard commands, things you already know
- The `nx-generate` skill handles generator discovery internally - don't call nx_docs just to look up generator syntax

<!-- nx configuration end-->
