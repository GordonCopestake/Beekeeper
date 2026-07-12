# Bee Hive Tracker rebuild specification and Codex prompt

## What the existing app is

Bee Hive Tracker is a small, self-hosted web app for recording inspections of multiple bee hives. It is intended to be opened from Safari on an iPhone or iPad, including from the Home Screen.

The current repository contains:

- a single-file HTML/CSS/JavaScript frontend;
- a Python standard-library HTTP server;
- SQLite storage in `data/beehive.db`;
- uploaded photos in `data/photos/`;
- a basic web manifest and service worker;
- an older, incomplete Google Apps Script backend that is no longer compatible with the frontend.

The useful product concept should be retained, but the current implementation should be treated as a behavioral reference rather than a codebase to refactor.

## Existing product behavior to preserve

### Hive list

- Show active hives as cards.
- Each card shows the hive name and inspection count.
- Add a hive by entering a required name.
- Open a hive to see its inspections.
- Archive/remove a hive after confirmation. Existing inspections remain stored.

### Hive detail and inspection history

- Show inspections newest first.
- Each history item initially shows its date and a compact observation/action summary.
- Expand an item to show observations, actions, notes, photos, edit, and delete controls.
- Open an inspection photo in a full-screen lightbox.
- Delete an inspection after confirmation.

### Add or edit an inspection

- Date, defaulting to today in the user's local timezone.
- Boolean observation choices:
  - eggs seen;
  - brood seen;
  - queen seen;
  - queen cells;
  - swarmed;
  - queenless.
- Multi-select actions:
  - added super;
  - removed super;
  - added queen excluder;
  - removed queen excluder;
  - swapped frames;
  - added frames.
- Free-text notes.
- Take or select multiple photos, preview them, and remove a selected photo before saving.
- Editing preserves existing photos, permits adding new photos, and should additionally permit removing individual existing photos.

## Problems found in the current implementation

These are requirements for the rebuild, not features to reproduce:

- Fetch helpers do not check HTTP status, so many server errors appear as successful saves.
- The frontend builds interactive content with `innerHTML` and inline event handlers. Escaping is incomplete in HTML attributes, making hive names capable of breaking markup or injecting script.
- Confirmation-dialog messages are inserted as HTML.
- The server accepts unrestricted request bodies and photo uploads, has no file-size limits, weak image validation, permissive CORS, no security headers, and no authentication.
- Uploaded files can become orphaned; deleting an inspection does not clean up photos.
- Actions and photo IDs are stored as comma-separated strings instead of normalized data.
- Boolean values are returned as the strings `"true"` and `"false"` rather than JSON booleans.
- Query parameters are parsed manually and are not URL-decoded.
- Updates do not verify hive ownership and accept weakly validated dates and fields.
- Hive removal is really archival, but the UI calls it deletion/removal and offers no restore path.
- The app performs extra full-list reads while editing and updating inspections.
- Loading, empty, validation, offline, and server-error states are inconsistent.
- Navigation is DOM swapping only: browser back/forward, reload, and deep links do not retain the current screen.
- The current service worker is cache-first for almost everything, can serve stale HTML indefinitely, does not cache API data for offline use, and gives no useful offline fallback.
- A service worker will not work when an iPhone accesses a plain HTTP LAN address; production/Home Screen PWA use requires HTTPS.
- The manifest has only one SVG data-URL icon and forces portrait orientation, which is unsuitable for iPad landscape use and unreliable for install icons.
- Safe-area insets are not handled. The sticky header and toast can collide with the iPhone notch, Dynamic Island, or Home indicator.
- `user-scalable=no` prevents user zoom and is an accessibility failure.
- Some controls are spans rather than semantic buttons, have weak keyboard/screen-reader support, and do not expose selected/expanded state.
- Several tap targets and icon-only controls lack robust accessible names and 44×44 pt sizing.
- Hover behavior is over-emphasized for a touch-first app.
- Today's date is derived with UTC (`toISOString`) and can be wrong near midnight in the UK or other local timezones.
- Large photos are read fully into memory as base64 and uploaded sequentially. Images are resized only by width, not by total pixel count/file size; errors are silently ignored. iPhone HEIC/orientation and Safari canvas failure cases are not handled.
- The lightbox has no focus management, Escape handling, dialog semantics, or previous/next photo navigation.
- There is no test suite, migration strategy, backup/export, observability, or documented production deployment.
- `backend.gs` represents an incompatible second backend: it lacks photos and edit/delete support and uses a different API shape. Remove it unless Google Sheets is deliberately chosen as the new data store.
- The server documentation says port 8080 while the code uses 8888.

## Rebuild product specification

### Product goal

Create a dependable, low-friction hive inspection log for a single beekeeper or trusted household. It should feel native and fast in current Safari on iPhone and iPad, work well in portrait and landscape, tolerate poor connectivity, and preserve the existing SQLite data and photos.

### Primary user journeys

1. Open the app and immediately see all active hives, their most recent inspection date, and inspection count.
2. Add a hive without using a browser `prompt()`.
3. Open a hive, review its recent inspection history, and quickly start a new inspection.
4. Record observations, actions, notes, and camera/library photos in the apiary with minimal typing.
5. Save once, receive an unambiguous success state, and never create a duplicate due to retries or double taps.
6. Edit or delete an inspection, including adding/removing photos.
7. Archive a hive with clear consequences and restore it from an archived-hives view.
8. Continue filling a draft during a temporary connection loss and submit it when connectivity returns.

### Screens and interaction design

#### App shell

- Responsive single-column phone layout and a wider, centered or split-view-friendly iPad layout.
- Persistent top navigation with safe-area padding.
- Browser history and stable routes:
  - `/` — active hives;
  - `/hives/:hiveId` — hive detail/history;
  - `/hives/:hiveId/inspections/new` — new inspection;
  - `/hives/:hiveId/inspections/:inspectionId/edit` — edit inspection;
  - `/archived` — archived hives.
- Use text plus familiar icons where an icon alone could be ambiguous.
- Minimum 44×44 CSS-pixel touch targets, visible focus, sufficient contrast, Dynamic Type-friendly sizing, and no blocked pinch zoom.

#### Hives screen

- Page title, active hive count, and a prominent “Add hive” action.
- Hive cards show name, last inspection date (or “Not inspected”), and inspection count.
- Add/edit hive in an accessible sheet or dialog with inline validation.
- Archive is a secondary action with confirmation; do not put a destructive control in the card's primary tap path.
- Empty state explains the first action.

#### Hive detail

- Hive name and summary at the top.
- Prominent “New inspection” button.
- Inspection cards grouped or ordered newest first, showing date, key status chips, action count, photo count, and a short notes preview.
- Expand inline or navigate to an accessible detail view; browser back must work naturally.
- Provide loading skeleton, empty state, retry state, and offline state.

#### Inspection form

- Keep the form easy to use with gloves or one hand.
- Use semantic checkbox/toggle buttons with visible labels and `aria-pressed` or native checkbox state.
- Visually separate reassuring observations from warning conditions without relying on color alone.
- Prevent or warn about contradictory selections such as “queen seen” and “queenless”; do not silently rewrite user input.
- Date uses the device's local calendar date and accepts only a valid ISO local date.
- Autosave an unsent draft locally, scoped to hive and inspection. Restore it after reload/crash and clear it only after confirmed server save or explicit discard.
- Photo picker supports camera and photo library on iOS. Do not depend on `capture` as the only input path. Show upload/compression progress and per-photo errors.
- Respect EXIF orientation. Generate a bounded display image and thumbnail server-side; accept common iOS formats where the chosen image library supports them. If HEIC cannot be accepted, show a clear actionable error.
- Set documented limits (recommended defaults: 10 photos per inspection, 15 MB per original file) and enforce them client- and server-side.
- Disable duplicate submits while saving, use an idempotency key, and show success only after a valid 2xx response is parsed.
- On edit, show existing photos and allow each to be removed with confirmation or undo.
- Warn before navigating away with unsaved changes.

#### Feedback and dialogs

- Use accessible modal/dialog primitives with focus trapping, focus restoration, Escape dismissal where appropriate, and background scroll locking.
- Toasts/status messages use an ARIA live region, stay above the bottom safe area, and do not contain the only explanation of a failure.
- Errors should say what failed and offer retry without losing form data.

### Data model

Use SQLite with migrations and foreign keys enabled.

`hives`

- `id`: UUID text primary key;
- `name`: required trimmed text, sensible maximum such as 100 characters;
- `created_at`: UTC timestamp;
- `updated_at`: UTC timestamp;
- `archived_at`: nullable UTC timestamp.

`inspections`

- `id`: UUID text primary key;
- `hive_id`: required foreign key to hives;
- `inspection_date`: ISO date;
- six observation boolean columns, or a documented normalized observation model;
- `notes`: text with a documented maximum;
- `created_at` and `updated_at`: UTC timestamps;
- optional `version`: integer for optimistic concurrency.

`inspection_actions`

- `inspection_id`: foreign key with cascade delete;
- `action_code`: constrained stable code, not display text;
- composite primary key on inspection and action.

`photos`

- `id`: UUID primary key;
- `inspection_id`: foreign key with cascade delete;
- safe server-generated storage names for original/display/thumbnail variants;
- MIME type, byte size, width, height, creation timestamp, and optional original filename;
- display order.

Never trust a client-provided file path. Keep user-visible labels separate from stored enum codes.

### Existing-data migration

- Back up `data/beehive.db` before migration.
- Migrate in place or into a new database through versioned, transactional migrations.
- Preserve all hive and inspection UUIDs, timestamps, notes, observation values, actions, and photo relationships.
- Convert comma-separated action labels to stable action codes.
- Convert comma-separated photo filenames into photo rows and verify each referenced file exists.
- Report missing and orphaned photo files without aborting the whole migration; never delete them automatically.
- Convert `active = 0` to a non-null `archived_at` using the best available timestamp and document any inference.
- Include a dry-run migration command and automated migration tests using a fixture copied from the old schema.

### HTTP API

Use consistent JSON and correct HTTP semantics. One suitable shape is:

- `GET /api/hives?status=active|archived|all`
- `POST /api/hives`
- `GET /api/hives/:id`
- `PATCH /api/hives/:id`
- `POST /api/hives/:id/archive`
- `POST /api/hives/:id/restore`
- `GET /api/hives/:id/inspections`
- `POST /api/hives/:id/inspections`
- `GET /api/inspections/:id`
- `PATCH /api/inspections/:id`
- `DELETE /api/inspections/:id`
- `POST /api/inspections/:id/photos` using `multipart/form-data`, not base64 JSON
- `DELETE /api/photos/:id`
- `GET /api/photos/:id/thumbnail` and `/display`, or equivalent stable URLs
- `GET /api/health`

Requirements:

- JSON booleans must be actual booleans.
- Validate and bound every string, enum, date, body, and file.
- Return a consistent error object containing a stable code, human-readable message, and optional field errors.
- Return 201 for creation, 204 where no response body is needed, 400/422 for validation, 404 for missing resources, 409 for conflicts, 413 for oversized uploads, and 415 for unsupported media.
- Verify parent/child ownership on every nested operation.
- Use transactions for inspection/photo mutations.
- Add request timeouts and graceful handling of disconnects.
- Same-origin deployment is preferred. Do not enable wildcard CORS by default.
- Add appropriate CSP, `X-Content-Type-Options`, referrer policy, frame restrictions, and cache headers. Render user content as text, never as HTML.
- If the service can be reached beyond a trusted private network, authentication is mandatory. At minimum document the trust boundary; preferably implement a simple secure single-user login with hashed credentials, secure `HttpOnly`/`SameSite` cookies, CSRF protection, rate limiting, and HTTPS-only production cookies.

### PWA, offline, and iOS Safari requirements

- Target the current and previous major Safari/iOS/iPadOS versions available at build time; document the exact tested versions.
- Support iPhone portrait and landscape and iPad portrait and landscape, including standalone Home Screen mode.
- Use `viewport-fit=cover` and `env(safe-area-inset-*)` while retaining user zoom.
- Use `100dvh` with a tested fallback; handle the Safari collapsing toolbar and on-screen keyboard without hiding focused fields or actions.
- Do not force portrait orientation.
- Provide real PNG app icons at required Apple/PWA sizes, an Apple touch icon, manifest icons including maskable icons, theme/background colors, and standalone metadata.
- Serve production over HTTPS. Document a LAN development option and a production reverse-proxy/TLS setup.
- Service worker updates must not strand users on stale app code. Version caches, remove old caches, navigate network-first with an offline shell fallback, and surface an “Update available” action.
- Cache only safe static/photo responses deliberately; do not claim full offline saving unless an IndexedDB mutation queue with conflict/retry behavior is implemented and tested.
- Required offline scope for v1: the app shell and current local draft remain usable, previously loaded content may be shown as clearly stale, and save waits/retries without losing the draft. Full background sync is optional because iOS support is constrained.
- Avoid browser features without Safari support unless guarded by feature detection and a working fallback.
- Test camera/library selection, multiple selection, orientation, large images, reload during draft, standalone mode, keyboard display, safe areas, reduced motion, and VoiceOver.

### Visual direction

- Calm, practical, warm apiary aesthetic rather than emoji-heavy novelty UI.
- Honey/gold may remain the accent, paired with neutral surfaces and dark readable text that meets WCAG AA.
- Use a small consistent icon set; do not use emoji as the only status indicator because rendering varies across Apple OS versions.
- Prefer restrained cards, clear hierarchy, generous spacing, and large field controls suitable for outdoor use.
- Respect light/dark appearance if it can be done without weakening status contrast; otherwise ship a polished light theme first.
- Respect `prefers-reduced-motion`.

### Reliability, backup, and operations

- Provide a documented one-command development start and a production deployment example.
- Configuration comes from environment variables, with an example environment file containing no secrets.
- Store database and uploads under a configurable persistent data directory.
- Add structured request/error logging without logging photo data, notes, cookies, or credentials.
- Graceful shutdown and startup migrations.
- Provide a backup command that consistently copies the SQLite database and photos, plus restore instructions. Use SQLite's backup mechanism or checkpoint WAL safely rather than blindly copying an active WAL database.
- Provide an export to a human-readable format such as CSV/JSON; photo files remain referenced by stable IDs.

### Testing and acceptance criteria

Automate at least:

- unit tests for validation, local-date handling, action mapping, photo validation, and migration;
- API integration tests for all happy paths, invalid input, not found, ownership checks, archive/restore, photo removal, and duplicate/idempotent submissions;
- frontend component/behavior tests for form state, contradictory observation warning, drafts, retries, and error rendering;
- end-to-end tests for add hive → add inspection with photo → edit → remove photo → delete inspection → archive/restore hive;
- accessibility checks with no serious automated violations;
- tests at phone and tablet viewport sizes using WebKit in the browser test suite.

Manual acceptance on physical Apple devices:

- Current iPhone Safari and Home Screen standalone mode.
- Current iPad Safari in portrait and landscape and, where supported, split view.
- Add-to-Home-Screen icon and launch appearance are correct.
- No content is obscured by safe areas, browser chrome, software keyboard, or Home indicator.
- Pinch zoom works; all main actions are usable with VoiceOver and external keyboard.
- Camera and photo-library flows work, including a large portrait image.
- A connection loss during inspection entry does not lose the draft or falsely report success.
- Existing database records and photos are still accessible after migration.

## Ready-to-paste Codex implementation prompt

```text
Rebuild the Bee Hive Tracker in this repository as a production-quality, self-hosted, mobile-first web app. First inspect every existing source file and the SQLite schema/data. Treat the old app as a behavioral reference only; do not preserve its single-file architecture or unsafe patterns.

Read REBUILD_SPEC.md in full and implement it. The product is a hive inspection log for a single beekeeper/trusted household, used primarily in Safari on iPhone and iPad and optionally installed to the Home Screen. Preserve and migrate the existing SQLite data and files under data/photos.

Choose a modest, maintainable stack that runs well on the existing Python host. Prefer a typed or well-validated Python API, SQLite with versioned migrations, and a small responsive frontend rather than a large infrastructure footprint. You may choose the exact libraries, but explain the choice in the README and lock dependencies. Use same-origin HTTP APIs and multipart photo uploads. Do not retain the incompatible Google Apps Script backend.

Implement the work end to end:

1. Create a clean application structure with separate frontend, backend, migrations, and tests.
2. Implement active/archived hives with add, rename, archive, and restore.
3. Implement inspection history plus create, view, edit, and delete. Preserve the six current observations and six current actions. Use actual booleans and stable action codes.
4. Implement inspection photos with safe multipart upload, server-side validation and resize/thumbnail generation, accessible gallery/lightbox, adding and removing photos during edit, limits, and cleanup that cannot delete arbitrary paths.
5. Add transactional migration from the existing schema, including comma-separated actions/photos. Provide dry-run, backup, missing/orphan report, and tests. Never modify or delete the user's only copy without a verified backup.
6. Build a polished touch-first UI following the screen, accessibility, error-state, and visual requirements in the spec. Use semantic controls and safe text rendering; no inline event handlers, browser prompt(), or unsanitized innerHTML.
7. Use stable routes and browser navigation. Correctly handle local dates without UTC rollover.
8. Autosave inspection drafts locally and preserve them across reload, navigation mistakes, and connection loss. Prevent duplicate saves and false success. Do not promise unsupported iOS background sync.
9. Build a real iOS-compatible PWA: safe-area layout, portrait/landscape responsiveness, standalone mode, PNG icons, controlled service-worker updates, deliberate caching, offline shell/draft behavior, HTTPS production documentation, and no disabled zoom.
10. Add consistent API validation/errors, ownership checks, upload/body limits, security headers, safe cache policy, and a documented security/trust model. Do not ship wildcard CORS.
11. Add backup/restore and export commands, structured privacy-safe logging, configurable persistent data paths, graceful startup/shutdown, and clear development/production instructions.
12. Add unit, API integration, frontend behavior, migration, accessibility, and WebKit end-to-end tests. Cover phone and tablet viewports.

Work incrementally. Before changing data, make and verify a backup. Keep a short implementation plan and update it as work proceeds. Run formatting, static checks, all automated tests, the migration dry-run, and the production build. Render or screenshot key pages at representative iPhone and iPad portrait/landscape viewports and inspect them for overflow, obscured controls, awkward spacing, and accessibility problems. Fix issues found rather than merely listing them.

Do not stop at scaffolding or a design proposal. Deliver the working rebuild, migrated-data path, tests, assets, and documentation. If a product choice is genuinely ambiguous, choose the simplest option consistent with REBUILD_SPEC.md and record the assumption in the README; ask only when the choice would risk data loss or materially change the trust/authentication boundary.
```

## Decisions to confirm before production

The implementation prompt can proceed with conservative defaults, but these choices should be confirmed before exposing the app outside a private network:

- Is this strictly a single-user/private-LAN app, or must it support accounts and remote internet access?
- Where will it run, and how will HTTPS and persistent backups be provided?
- Is limited offline draft support enough, or is true queued offline creation/editing required?
- Should inspection fields expand to include colony temperament, stores, disease/pest checks, treatments, weather, box/frame counts, and follow-up reminders, or should v1 retain only the current fields?

