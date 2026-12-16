# First-release status — 15 November 2026, Africa/Lagos

## Completed locally

- Customer credit checkout: Manager/Admin only, full amount owed, active customer
  in the same branch, atomic stock deduction and immutable receipt snapshots.
- Partial Cash/POS repayments, complete customer balances, signed payment-entry
  reversals, concurrent overpayment protection, retry safety and printable receipts.
- Credit returns/voids: unpaid debt reduction first, actual refund of any paid
  portion, stock restoration only for resellable returns, preserved audit history.
- Credit revenue/collections separated in financial reports/CSV and daily counts.
  Later payments/refunds/reversals use their actual Lagos posting dates.
- Security headers, frontend content policy, production host allowlisting,
  connection timeout, public liveness and generic database readiness probes.
- Read-only release checker, two-worker loopback release launcher, HTTPS proxy
  example, staff guide and business acceptance walkthrough.
- Current-user daily backup task installed at 02:00 WAT. Actual task invocation
  succeeded (LastTaskResult 0), followed by a full isolated restore verification.
  Next scheduled run observed: 16 November 2026 at 02:00 WAT.

## Verification evidence

- Full backend suite: **165 tests passed**, including real PostgreSQL constraints,
  transaction rollbacks, parallel credit repayments, permissions and backup tests.
- Complete Chrome walkthrough passed credit checkout, repayments, payment reversal,
  debt/refund split, unchanged repayment-day revenue, existing operations and mobile
  layout. Focused credit/release tests were repeated after final receipt changes.
- Two-worker release launcher passed live read-only `/health/ready`, `/app/` and
  security-header checks on port 8001; its owned preview processes were then stopped.
  The existing development server was not replaced or stopped.
- Credit schema applied only after a verified pre-migration backup. Business
  inventory balances and record counts remained unchanged. No real sample credit
  sales, customers, repayments or refunds were created.
- Pre-migration archive: `FAS-backup-20261115T192825Z-e2d2be58e477467c90c220297ffb5e08`.
- Post-migration archive: `FAS-backup-20261115T192828Z-e1eae1cbe43d41e5aac96e1c7a298973`.
- Actual scheduled archive: `FAS-backup-20261115T192908Z-b68399895d1c48c39a76db682b1542c0`.
  These are in the ignored backups folder. All three were restore-verified on the
  disposable server. Restore-created databases were removed and that server stopped.
- Read-only release check: no blocking errors; warning that some active products
  need selling prices. No prices were guessed or changed.

## Requires owner/infrastructure choices

- Enter correct prices for unpriced products and confirm physical stock, branch
  assignments, opening cash and staff walkthrough sign-off.
- Identify any pre-existing customer debts and approve a separate opening-debt
  migration. Current credit accounting starts with newly recorded credit sales;
  it does not infer debts from historical paid receipts.
- Choose/provision an always-on host and domain for branch access. DNS, TLS,
  remote device connectivity and service startup on that host cannot be verified
  without that infrastructure. Caddy/Docker are not installed on this PC. The
  provided HTTPS proxy configuration is prepared, not deployed or executed.
- Choose private encrypted off-device backup storage and retention. Nothing is
  uploaded to an external account. Local archives are not encrypted by this tool.
- This PC's backup task needs it awake and this user signed in. That limitation
  remains until an always-on host/service-account schedule is provisioned.

This is a locally verified release candidate, not a claim that public deployment
or business acceptance has happened. See DEPLOYMENT.md and OPERATIONS_GUIDE.md.

## Cash workflow update

Staff cash requests and approval controls are removed. Cash ledger is available
only to Admins/Managers for direct confirmed entries. The backend denies staff
cash requests/direct entries. Legacy tables/history and finance calculations
remain intact; no migration or real cash entry was made. All 167 backend tests
and the complete browser suite passed after this change.

## Department and POS update

Inventory/catalogue now group Feeds, Veterinary medication, Poultry equipment
and Other products. The till offers category/product buttons, basket, fixed
desktop payment controls and optional barcode entry. The 170-test backend suite,
focused readiness/barcode tests and full desktop/mobile Chrome checks passed.
The barcode migration preserved product classifications, stock and prices.
Updated backup FAS-backup-20261115T213111Z-9225e5c424ae4ad784546f0ba7b1df89 passed
isolated restore verification. Physical scanner hardware was not tested; enter
actual product codes before using a keyboard-style scanner.

## 16 November layout repair

Fixed malformed Sales closing tags that detached later screens from main and
placed their left edges behind the fixed sidebar. Navigation now starts at the
new screen's heading; form widths, table containment and long barcode wrapping
are protected. Three frontend unit tests and 55 layout/viewport combinations
passed, with screenshots checked at the user's 150%-equivalent display size.
No business data or database schema was changed.

## 16 November: cash ledger removed; product management made prominent

Cash ledger, including Admin/Manager entry and all old APIs, is removed. Archival
rows are retained solely to preserve historical reports. Customer Cash/POS sale,
repayment and refund workflows remain. Manage products is second in navigation;
Add/Edit forms come first, with additional Inventory shortcuts and row edit
buttons. The full 163-test suite and complete browser workflow passed. No business
data or database schema was changed. This supersedes earlier cash-entry features.


## Backend organization ? 17 November 2026, Africa/Lagos

Workflow routes and their request models now live in separate APIRouter modules,
following auth/accounts. main.py retains application infrastructure only. Shared
helpers avoid circular imports. API contract comparison passed, with only new
documentation tags; all 165 backend tests passed on disposable PostgreSQL.
No database migration is required. See [backend structure](BACKEND_STRUCTURE.md).

Browser smoke checks also passed for product creation, branch receiving, checkout,
transfers, credit, repayments, returns, reports, adjustments, retries and mobile layout.


## Neon sample staging ? 17 November 2026, Africa/Lagos

Created the empty named festy_staging database within the owner's selected Neon
project. Applied the tested schema/migration chain and sample records atomically:
three branches, three clearly labelled sample products, matching delivery history
and a staging Admin. Generated password is saved privately on the owner's PC;
no credentials or real business records are in Git. Private local pooled/direct
URLs now select festy_staging. Original backend/.env remains unchanged.

Render staging is now live; see the deployment verification below.
Production data migration has not occurred.


## Free Render staging live ? 17 November 2026, Africa/Lagos

https://festy-agric-staging.onrender.com/app/ is live. Render reports Free compute
in Frankfurt, automatic deploys off. Official CLI fallback was used after owner
browser authorization because this session exposed plugin skills but no MCP tools.
No paid services or Render database were created; the app uses Neon sample staging.

HTTPS, frontend assets, readiness, Admin login, sample branch/product/inventory
reads, unauthorized access rejection and logout passed. No stock/financial test
transactions were sent. Login details are in the owner's existing private local
staging-login.txt file. Verify owner workflows/devices at each branch before any
production migration. Cloud backups/restore validation remain a go-live requirement.


## Session refresh fix live ? 17 November 2026, Africa/Lagos

Staging commit 3d08080 now preserves tab login through refresh, validates the saved
session on startup, and clears it on logout or server rejection. Eight-hour expiry
is unchanged. Isolated browser regression checks and deployed Chrome login/refresh/
logout checks passed. Existing open pages need one refresh and sign-in to adopt it.


## Salesperson customer and credit access ? 17 November 2026, Africa/Lagos

The owner's updated rule allows Salespersons to create/edit contact details,
record credit sales and collect Cash/POS repayments within their assigned branch.
Balances remain transaction-derived. Customer activation, repayment reversals and
sale corrections stay Manager/Admin only. Server scope checks also cover saved
request replay after branch reassignment. No schema migration is required.

Validation: 178 backend tests, five targeted customer safeguard checks and browser
staff customer/credit/repayment workflows passed on disposable PostgreSQL. No online
business transactions were submitted during verification.


## Offline PWA (2026-11-18)

Prepared branch devices can view downloaded catalogue/stock/customers and save
Cash/POS/credit checkouts in IndexedDB. Serial reconnection uploads reuse existing
server UUID idempotency and checkout transactions. Provisional receipts and
reviewable conflicts stay visible; original capture time is retained in notes,
while reports use the server posting date. No schema migration or paid service
is added. See [OFFLINE_PWA.md](OFFLINE_PWA.md) for setup and limits.

Verified and deployed to the existing Free staging service on 2026-11-18, source
commit 9f575a7. Offline browser scenarios and the existing online smoke suite
passed using disposable PostgreSQL databases; all 60 page/viewport combinations
and three public-shell/markup tests passed. Public deployment checks confirmed
matching assets, database readiness and offline shell reload without signing in
or writing business data. Deployment metadata is in deployment/render-staging.json.


## Handheld Android POS (2026-11-30)

Deployed source 8cf5ae0 to the existing Free staging service. Branch selection now
precedes product search. Small screens use compact product rows, stacked basket
items, large quantity steps and quick payment buttons, plus basket/search shortcuts.
Discount, credit, permission, idempotency and offline-sync behavior remain intact.
The PWA shell is version 2 so prepared devices can load the update explicitly.

Validated 72 screen/viewport combinations (including 320px handheld), touch controls,
normal online workflows, offline Cash/POS/credit sales and recovery, and three
public-shell/markup tests. Test runners now create fresh temporary PostgreSQL
clusters instead of relying on an old temporary cluster. Public live checks verified
matching deployed assets, the PWA update and offline shell reload. No live business
transactions were created during validation.


## Camera barcode scan buttons (2026-11-30)

Deployed fca29bd to Free staging. Sales, stock receiving and product barcode fields
now offer Scan barcode with a native camera preview. Product captures require a
separate save; receiving captures select a product without adding stock. Camera
sessions stop after one decode, close/cancel, backgrounding or sign-out, including
late permission grants. Unsupported browsers and denied access show instructions.
Hardware scanner Enter does not auto-submit product edits. Shell cache version 3
includes the new local scanner script for offline availability.

Simulated camera/decoder interaction tests, offline recovery tests, 72 responsive
layout cases and three public-shell tests passed. Live checks confirmed matching
assets, PWA upgrade and offline shell reload without camera use or business writes.
Physical barcode decoding still needs a real-label test on the actual POS browser;
this does not add a vendor-specific laser-scanner or printer SDK integration.


## Barcode recognition fallback (2026-11-30)

Deployed c368224 with locally bundled ZXing 0.23.0 (Apache-2.0 license and checksum
included), independent of native BarcodeDetector. Actual photographic EAN-13
fixtures and rotated labels decode successfully. Automated photo-frame scans also
succeed when native detection returns nothing or stalls. Tests cover empty frames,
continuous-focus requests, camera switching, torch controls, cancellation and late
permission cleanup. A delayed dialog-close event no longer closes a new camera.
The native decoder has a short timeout so it cannot block the bundled fallback.

The scanner offers supported camera/light controls and gives tips after ten seconds
without a result. Shell version 4 caches the decoder for offline use. Offline
sales/recovery and public-shell tests passed; the physical DT2 still needs a real
camera/label test. No live business transactions were created during testing.

The first reported-live rollout served old assets; a clean-cache redeploy was
required. Deployment dep-dc6r7iutlv9c7380rg5g was verified against source hashes,
PWA update and offline shell loading. Deployment metadata points to that verified
clean deployment, not the earlier mismatched rollout.


## App-wide handheld navigation (2026-11-30)

Deployed 2522790 with a clean build. Screens up to 720px use persistent Sales,
Stock, Customers and Menu shortcuts and a searchable All tasks dialog. The dialog
reuses existing navigation permissions/offline rules, closes when selecting a task,
and supports Close/backdrop dismissal. Desktop navigation remains intact.

Forms stack in one column; touch controls and compact headers apply throughout.
Business tables become labelled record cards without dropping fields or actions.
The basket shortcut stays above the bottom navigation. Login is compact on small
screens. No backend rules, database schema or business records changed.

Validated 72 page/viewport combinations, actual handheld menu/filter navigation,
existing online workflow/permission checks, offline menu restrictions and offline
sales recovery, plus three shell/markup checks. Public deployment verification
confirmed matching HTML/CSS/scripts, PWA upgrade and offline shell reload.


## Customer credit and overdue payments (2026-12-16)

Deployed source commit 9d9d342efe23fe3130ce44c8b750fbec384666a5 with a clean
build: dep-dchfcnbl550s73f5uqsg. Customer credit now starts with name/phone
search, shows full customer balances and all unpaid invoices, and opens the
repayment form after Repay is chosen. Payment history is collapsible.

New credit sales ask for a due date. Managers/Admins can add/change dates on
unpaid invoices with version checks and an audit trail. Branch-scoped in-app
alerts use Lagos dates and actual remaining debts. Alerts require the signed-in
online app; there is no SMS/email or closed-app notification delivery. Existing
invoices need a Manager to set a date before they can become overdue.

183 backend checks passed, including concurrent payments and invoices beyond
the history page. Fresh browser workflow checks, offline sale/replay tests, three
markup/static tests and 72 layout/viewport checks passed. The additive migration
was validated on a separate Neon branch and then applied to festy_staging,
without changing existing inventory, invoices or repayments. No business
transactions were used for live testing.

Public live verification confirmed readiness and matching deployed text assets
(normalizing UTF-8 BOM/line endings). An isolated Chrome session verified the
new controls, the 11-file festy-shell-6 cache and offline public-shell reload.
Auto-deploy remains disabled and the service remains on the Free plan.


## Supermarket-style receipts (2026-12-16)

Deployed source cf3f1b7f5d8d4680bfc4b71970e06e59a918224f with a clean build:
dep-dchfoj6q1p3s73alavp0. Receipts now use monochrome business branding, the
owner-confirmed address/phone numbers, cashier, Lagos timestamp, itemized prices,
totals and a confirmed-reference barcode. Both 58 mm and 80 mm rolls are supported;
the device remembers its paper preference. Credit, repayment, correction and
provisional-sale details remain intact. No database or transaction rules changed.

Receipt-specific browser checks passed both widths, real barcode decoding,
CSP-compatible SVG colors, print PDFs, bulk amounts, escaping and financial
receipt variants. Online workflow, offline/PWA replay and three static/markup
checks also passed. Sample PDFs in docs/receipt-samples are marked SAMPLE and
use synthetic data. A physical POS test print remains necessary to confirm its
unknown paper size and printer driver.

Live public verification confirmed readiness, matching text assets including
the vendored barcode generator, business contact text, SVG presentation colors,
and 12-file festy-shell-7 caching plus offline public-shell reload. No live sale,
stock or payment requests were submitted. Service remains Free; auto-deploy is off.
