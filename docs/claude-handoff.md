Dec 12 (c): Render "exceeded its memory limit" (512 MB) and restarted. Measured locally with real ESPN data:
- The Kova background rebuild (170 players + 30 teams) peaks at only 133 MB, and player pages are ~0.1 MB each.
- The heavy part was the season top-up (league.build, run after games finish, which the 5-minute league refresh now reaches often on game nights). _team_schedules held all ~1,231 raw ESPN schedule events (60 team requests, 12 at a time) before trimming them: about +80 MB per top-up. A 12-game top-up peaked at +109 MB.
- Fixes: each team's schedule is reduced to game rows as it arrives (6 at a time), summaries are fetched 4 at a time (BUILD_WORKERS) and dropped once read, Kova's background pool runs one rebuild at a time with 3 game-log fetches (was 2 and 8), there's no league refresh while one is queued or the heavy job runs, and gc runs after the heavy job. The Dockerfile sets MALLOC_ARENA_MAX=2 (glibc per-thread heaps).
- Result: a 12-game top-up peaks at +20 MB (was +109) and the schedule step at +15 MB (was ~+80), same 1,231 games.
- Repeated top-ups don't climb (no leak).
- After that deploy, the first league request took 11.8 s: at startup the background league rebuild held the per-name build lock, and kova_data.stamped waited on it even though KV had a saved copy. stamped now reads the saved copy before taking the lock and only builds (under the lock) when nothing is saved. Test: test_saved_copy_is_served_while_a_rebuild_holds_the_lock.
- Not measured: PrizePicks' feed size (blocked from the cloud container) and PropScout's own daily jobs, which share the process. If Render warns again, check its Metrics tab for the time of day.

Dec 12 (b): Kova's with / without filters. backend/sports/wnba/context.game_notes_many adds `played` and `sat` per game: every teammate's ESPN id, using the same roster spans as the "out" list. A player before he joined or after he left is in neither list, and someone listed with no minutes counts as sat. kova_data._game_rows sends them as `teamPlayed` / `teamSat`; the player cache key moved to player-base-v4. Only this season's stored games carry them, so last season's games don't match a with/without filter. Kova's depth chart uses them (santos4yu/kova). tests/test_wnba_context.py covers joined-midseason and no-minutes cases. Also Dec 12: the 5-minute league refresh is confirmed live (02:19 -> 02:25 by itself).

Dec 12: Kova answers come from saved copies, kept current in the background (kova_data.py). The goal: Trends and the other heavy answers load at once, like the old site, with fresh lines.
- Stale-while-revalidate: `stamped()` / `kept()` serve any saved copy (memory, else KV under `kova:v1:*`, kept 2 days, copies over 64 KB zlib-compressed with a `z:` prefix) at once and rebuild it in the background once past its KEEP time. A request waits on a build only when nothing is saved anywhere (first ever visit to that answer).
- `start_background()` (dev_server.py starts it when PROPSCOUT_CRONS=1, i.e. on Render; KOVA_BACKGROUND=1/0 overrides) runs one thread: PrizePicks every 60 s (`poll_lines`, forced past the feed's 2-minute copy), and the heavy rebuild (`refresh_heavy`: league, Trends base, starters vs all 30 teams, the base of every player with a line) every 6 hours and within ~10 minutes of new ESPN finals (at most every 30 min). A saved Trends base from before a restart counts, so a deploy doesn't redo it all.
- Trends is split: `build_trend_base` (heavy: each player's last-10 values by stat + profile) and `merge_trends` (cheap: today's standard lines, hit rates at the current line, started/removed lines dropped). Players new on the board start a background base rebuild (at most every 10 min). The merged Trends are saved every few minutes when lines change (`trends-live-v1`), served while a new server has no lines yet. Player pages are a saved base (`player-base-v3:<id>`) plus his current lines. The Kova 0-100 score is worked out on Kova's side (src/lib/model.js) from the matchup only; nothing here scores or depends on the line except hit rates.
- Every answer has `updatedAt` (also the X-Kova-Updated-At header); Trends and players add `linesAt` (last PrizePicks read) and `statsUpdatedAt`. If PrizePicks can't be read for 20 minutes, its lines aren't shown (empty Trends, no lines on players), never invented.
- Measured locally (ESPN live; PrizePicks is blocked from the cloud container, so a local test file stood in for its feed): cold builds league 13.5-15.8 s, a player 11.5 s; saved copies 1-8 ms. A line change showed in Trends after 28 s, a removed line was gone after 54 s (one poll each). Full background rebuild: 37-38 answers in 44 s locally (much slower on Render's 0.1 CPU; it pauses 0.5 s between answers).
- Kova Worker (santos4yu/kova src/worker.js): Trends' FRESH is 15 s, so lines show within about a minute; player pages are FRESH 120 s (+ stale-while-revalidate), so their lines can lag ~2-3 minutes. To make those 1 minute: `FRESH = { league: 60, trends: 15, player: 45, starters: 300 }`. UPSTREAM_TIMEOUT (28 s) can stay.
- Also: the admin PIN no longer appears in v2/board/admin_auth.py's comment (it is still in git history; changing ADMIN_PIN in Render's settings retires it).

Dec 10: Kova league games now include ESPN's matchup projection and DraftKings spreads with prices from ESPN's public game summaries.

Dec 10: Docker explicitly enables PrizePicks line capture. Kova's read-only line-archive-status resource reports the stored NBA line count by archive date.

Dec 9: Kova's exact-position defense uses NBA.com confirmed starting slots matched to all ten ESPN box-score starters. Counts and averages are per opposing starter by opening position. The committed 2027 archive is a backfill from the official NBA daily lineup feed. Later dates refresh via the same feed. The audit matched 324 of 342 season games and ranked all 30 teams in all five slots. Season ranks require 10 verified games per team. Recent ranks use the team's actual last 10 or 5 games with at least 3 or 2 verified games per team respectively. All 30 teams are required. Historical comparisons use pregame season defense snapshots.

Dec 9: Five-position Kova defense uses dated ESPN assignments and completed box scores. Ambiguous games are excluded per slot, ranks require ten covered games and 25 teams, and historical snapshots exclude the target day.

Dec 9: Kova depth-chart endpoint. Added resource=depth&team=NBA_ABBR,
using the existing ESPN depth parser against its current public site feed.
Preserves all five positions and ESPN depth order/names; validates NBA
team codes, maps Kova aliases, caches 15 minutes. Missing/invalid charts
fail honestly instead of inferring starters. Returns source/fetchedAt.
15 Kova API tests and 13 existing depth tests pass; npm build passes.
Public CLE/MIA fetches and frontend preview with those real responses
verified team tabs, five slots, highlighting, scrolling and opening a
player. Companion frontend labels ESPN listed depth, not confirmed starters.

Dec 9: Kova Trends coverage fix. Live feed had checked 18 of 168 players,
missing Harden/Mitchell despite Research scores. Pending history jobs now
continue in one shared executor across requests, using full-game logs
without period/dunk enrichment. Partial results expire after 15 seconds
instead of 15 minutes; complete results retain normal caching. Versioned
trend cache key. Return every qualifying prop instead of a 60-row hit-rate
cutoff, with complete/players/asked coverage. Score/model unchanged.
13 Kova API tests and frontend build pass. Full unittest suite ran 1,291
tests with 1 failure/17 errors: missing local numpy/tzdata and existing
slip-reader/live-service failures. These are outside this change. Companion
Kova frontend refreshes partial scans and shows coverage; both PRs deploy.

# Handoff for the next Claude session

Dec 8: Similarity snapshots include opponent paceRank (#1 fastest) and
defenseRanks (#1 allows most), including actual combo totals. Frontend
matches within five places of the upcoming opponent. Ties share ranks,
minimum-five-game rule and historical date cutoff remain. Rank cache keys
and league/player response versions rotated. Ten API tests and build pass.

Dec 8: Kova similarity data. Chronological current-season index takes
snapshots before each date, minimum five prior team games. Pace uses box
possessions normalized to 48 minutes with both team minutes. Defense uses
dated G/F/C labels, actual combo sums and per-position totals per game.
Missing position labels exclude defense samples. Player games gain pregame
pace and opponent defense; league gains similarityTeams current targets.
Versioned response keys avoid older cached schemas. Nine Kova API tests
pass, including no target-game leakage, overtime and missing positions.

Dec 8: Upcoming matchup fix. PrizePicks lists Dec 10 games while Dec 9 has no NBA games. Kova only fetched two scoreboard dates / 36 hours, so those props lacked matchups. Now reads four dates and retains games within 72 hours. New league cache key avoids old stored responses. Regression covers an empty tomorrow. Review PR required.

Dec 8 validation: build and six Kova API tests pass. Full Python suite ran 1,330 tests with two slip-reader OCR fallback failures. Data PR #51 remains draft with these failures disclosed. Explicit Opportunity.jsx import resolves Windows build selection. Frontend companion is Kova PR #3. Phone card selection checked at 390px using test leader assignments with real roster data. Live leader output awaits Render deployment.

Dec 8: Kova league responses include teamLeaders derived from current-season stored box scores. Rank current roster members by their team totals for points and assists, retaining ties.

Last updated 2026-12-08 (Kova's data endpoint, /api/kova, for the new site santos4yu/kova. Before that, 2026-11-11: the game page redesigned for computers around the Matchup card; no second win chance on phones. Before that, a Matchup tab on every game, after PickFinder's moneyline card. Before that, live NBA games after midnight Eastern stay in the games list. Before that, the moneyline Generator's NBA + NFL parlays: a leg from each league, a league with no games that day bringing its next ones. Before that, the Game Predictor on a laptop: the games list and the picked game side by side, the game in two columns. Before that, the admin's record in History: every moneyline the model picks, kept and settled on its own, the season so far replayed; the prop generator's plays and the Props tab's top picks. Before that, the NBA prop generator reads each pick's game in full and makes the call: who's out and back with his splits, minutes, the game line, blowout chances, pace, defense, rest; plays and passes. Before that, Game Predictor live games: a game on its own clock, then the feed, live props, our pick live, swings, stretches, alerts and live games first in the list; before that, Game Predictor: each game its own page with tabs, the pick full screen; picks only when saved, Kalshi-style markets, swipe up to save, live charts; redesigned as one full page with a day-by-day moneyline generator; best picks and parlay builder; v2 live: two predictions, warnings, EV, daily snapshots; the Game Predictor: NBA and NFL winners, final scores, edges and a settled history, a new section that starts off; before that the News card, the parlay builder and slip fixes, and Defense vs position). Read this, then CLAUDE.md's rules, before starting.

## Working with the owner

- Explain things in plain words, one step at a time, with the exact taps.
  The owner gets lost easily and usually works from a phone.
- The site is PropScout. Give it its own look. RotoBot and Props Edge
  screenshots are only references for what to show: never copy their
  wording, branding or layout one to one.
- No text on the site that looks AI-made, admin-only or like debug output.
  No "PP" labels and no PickFinder branding.
- No explanatory footnotes (Oct 24, the owner: "remove all these things
  like this" about a grey "Green: among the most... Red: among the
  fewest..." note). All `nd-foot` notes on the NBA/NFL player pages and
  the Finder's matchup card, the Props list's long how-it-works line and
  the track record's note are gone. Explain in labels, the Why panels and
  the read texts instead; don't add fine print under cards.
- Look: colorful but balanced and compact. No uneven layouts or gaps, no
  grey box inside a text field, nothing that looks "AI/futuristic".
- Free data only. The owner won't pay for another API.
- Secrets: never paste a key in chat, a commit or a `VITE_*` variable.
  Server keys live only in Vercel / Supabase env vars, and the anon key is
  never used for storage. Never repeat the cron timer secret or the NBA
  phone-relay link (it works like a password). Don't show the owner's email
  on the site. An Odds API key is rotated in the provider's dashboard and
  updated only in Vercel's env vars.
- New sections start switched off; the owner turns them on in Admin.
- Soccer stays off until the owner enables it in Admin.
- No Unders in the Parlay Builder or the assistant. The removed "line
  check" must not come back.
- The Finder keeps its features and data. The NBA matchup feature is its
  own page off the Props tab, not part of the Finder. Its look is the
  owner's to change (Oct 27 phone cards, Oct 30 computer board).

## How to work in this repo

- Another Claude session may also push to `main`: `git fetch origin main`
  before starting and before pushing.
- Tests: `node --test tests/*.test.mjs` and
  `PYTHONPATH=tests python3 -m unittest discover -s tests -p "test_*.py"`.
  Build: `npx vite build`.
- Browser checks: `npx vite preview --port 5182`, then Playwright
  (Chromium at /opt/pw-browsers) with every `/api/...` call answered from
  made-up data. The live site, ESPN and NBA.com can't be reached from the
  cloud container.
- Global `.unified-finder button{border:0;color:inherit}` beats plain
  button selectors; the NBA page scopes everything under `.nba-mp`.
- The page body has `overflow-x:hidden`, so `position:sticky` doesn't
  stick. Use fixed positioning (see the pinned bar in NbaMatchupPage.jsx).
- Deploy result: `gh api repos/santos4yu/private-research/commits/<sha>/status`.
- Open apps update themselves (Oct 22): every build bakes its id into the
  bundle and writes `/version.json` (`vite.config.js`); `src/app-update.js`
  checks it when the app comes back to the front (reloads at once) and every
  5 minutes (reloads after 3 untouched), at most once a release per 10
  minutes. Scores are worked out on the phone, so without this a phone kept
  old scores until the app was fully closed. Phones on a build from before
  this need one full close and reopen to pick it up.

### Dec 8: /api/kova, the data for the new Kova site

The owner is building a new site, Kova (repo santos4yu/kova, pages on
Cloudflare). Its numbers come from this server on Render: Kova's Worker
forwards its /api/* here, so Kova reads `/api/kova` from its own address.

- `kova_data.py` (routed as /api/kova by dev_server.py; kept out of api/
  so tests/test_function_budget.py's 12-handler budget holds). Read-only,
  no member login, CORS open (`*`), `Cross-Origin-Resource-Policy:
  cross-origin` for that path only. Resources:
  - `league`: teams, every rostered player (ESPN roster directory), today's
    and tomorrow's games with ESPN's injury reports and prices
    (matchup.matchup: moneyline and the no-vig chance), rest days,
    records, defense vs position (G/F/C, szn / l10 / l5, rank 1 = allows
    the fewest), team ranks (points, rebounds, assists, 3-point %, pace),
    zone defense and the league's zones and pace. Kept 10 minutes.
  - `player&id=<espn id>`: his last two seasons of games (_nba_gamelog) with
    usage, teammates and opponents out (context.game_notes), shot zones,
    and his PrizePicks lines tonight (standard, goblins, demons) with the
    standard line's moves (line_moves.player_moves). Kept 10 minutes.
  - `starters&team=X`: every starter who faced X this season by G/F/C, with
    his standard PrizePicks line that night from line_archive. 30 minutes.
  - `trends`: tonight's standard lines (points, rebounds, assists, threes,
    PRA) that his last 10 cleared 6+ times. 15 minutes; histories it can't
    read within 25 s are left for the next build.
  Everything is kept in memory and in KV under `kova:v1:*`.
- Team codes go out in Kova's spelling (GSW, NYK, SAS, NOP, UTA, WAS).
- Found while building it, not changed: context._totals counts each 3-point
  (and field-goal / free-throw) attempt twice (`tpa`, `fga`, `fta` are in
  STAT_KEYS and added again), so team_stats' `tpPct` and `fgPct` come out
  about half the real number (BOS 18.2% instead of 36.4%). Kova works its
  own out (kova_data._three_point_pct). Fixing _totals changes numbers the
  old pages show, so it's the owner's call.
- dev_server.py now registers each handler module in sys.modules (as
  api_<name>), so kova_data.py reuses api/wnba.py's loaded copy and caches.
- Tests: tests/test_kova_api.py (PrizePicks tiers and moves, trends, the
  3-point %, team codes, bad requests).
- Limits: the line history (line_moves, line_archive) started fresh with the
  new Upstash database, so old nights have no saved lines and moves begin
  from when the timer started checking. NBA.com tracking (rebound chances,
  potential assists per game) still only comes through the phone relay.

### Nov 24 (a): moving to Render's free plan

The owner, after Vercel's block: "its because i didnt pay ... i dont want to
pay its 60$ we need to find a better host that we can fully do this free".
They turned down Oracle Cloud Free (too much setup) and first Render (it
sleeps after 15 minutes with no visits), then took Render once it was clear
the line-check timer keeps it awake.

- `dev_server.py` is now the whole site on one server: the built pages
  (served from dist/ with `directory=`, the working folder stays the
  project as on Vercel), every api/*.py on its handler (OPTIONS too),
  vercel.json's rewrites (/api/auth/*, /api/whop/webhook, /api/nfl/*,
  /results, page addresses to the app), no folder listings, one .env /
  .env.local beside it read first. With PROPSCOUT_CRONS=1 it runs
  vercel.json's 24 daily jobs on its own clock (UTC hour and minute, sent to
  itself with CRON_SECRET as a Bearer token). tests/test_dev_server.py.
- `Dockerfile` (node 22 build stage, python 3.12 slim runtime, PORT from the
  host, PROPSCOUT_CRONS=1), `.dockerignore` (every .env left out),
  `render.yaml` (one free web service, Docker, virginia, autoDeploy from
  main, every setting `sync: false` so Render asks for the values).
- The owner's steps: Render sign-up with GitHub, New → Blueprint on this
  repository, paste the settings from Vercel, cron-job.org's timer every 5
  minutes (it keeps the service awake), aceprops.xyz's DNS to Render.
- The GitHub "NBA prop snapshot" workflow stays off: the free machine is
  small (0.1 CPU, 512 MB); turn it back on lighter once the site is steady.
- Render builds on every push to main (free build minutes are limited);
  CLAUDE.md's one push per finished change still holds.

### Nov 23 (a): Vercel paused the free account (402 Payment required)

The owner: "my website is down now all of them on vercel i dont want to pay
what should i do". The site has answered `402 Payment required` since about
11:40 UTC Nov 19 (first failed GitHub run that day; the depth sync logged
"site: HTTP 402 Payment required"): Vercel paused the Hobby account for going
over its free usage, which takes every project on the account down. The last
deploy (d5a29ce) had succeeded, so it isn't a build. The pause came about 19
hours after Phase 0 went live (more work on every timer run, 14 graded runs a
day from GitHub). vercel.com can't be reached from the cloud container.

To keep usage inside the free plan once it is resumed:
- `api/v2-admin.py` moves-tick: a five-minute gate (`moves-tick:gate`, SET NX
  EX 290): the first call claims it and does the full check, every other call
  until it expires answers at once with `skipped`. The outside timer is at
  cron-job.org (the admin panel says every 5 minutes; it was being called
  every minute or two). Storage down: the check runs as before. CS2 warm
  budget 45 s → 20 s (12 players), NBA period backfill deadline 20 s → 12 s.
- GitHub Actions "NBA prop snapshot" (Phase 0 graded runs) is disabled
  (`gh workflow disable nba-prop-snapshot.yml`); every run had failed on the
  402 anyway. Turn it back on (`gh workflow enable`) only with a lighter
  schedule once the owner knows the usage numbers.
- For the owner: on Vercel, the Usage page shows which allowance went over;
  paused projects don't come back by themselves, each has a Resume on its
  page (or Vercel support unpauses a Hobby account on request); the free plan
  is never charged.

### Nov 19 (b): the phone player page redone, the chart restyled, the list's top reachable

The owner, with phone screenshots of Nov 19 (a): "Why cant I scroll up the
top isn't reachable the actual inside of the finder looks the same and I
hate the way the trend bars look I love the outside the like the props but
the actual reaearch part is ugllyyy". The list stays as it is.

- The list's top: finder-mobile.css had replaced the bar's padding, which
  carried `--site-status-inset` (the status bar and iOS's blur band), so on
  the home-screen app the title and search sat under that band, out of
  reach. The bar's padding-top is `calc(var(--site-status-inset) + 8px)`
  again.
- Player page (`src/finder-mobile-player.css`, rewritten): new order on
  phones: stats as small two-line tiles (stat over line, the picked one
  ringed orange) above the panel; in the panel the prop, then the chart
  first, then the windows as tiles under it (window, record, rate, colored;
  the picked one ringed orange), Average left / Median right, then the
  line's controls and the filters under a hairline.
- The chart on phones: no number scale (`.gl-grid` hidden), rounded bars
  with a slight two-tone fill, each game's number in a small dark bubble, a
  faint green wash above the line and red under it (the line marker's
  `::after`, sized from its own `--line-offset` and `--gl-track-height`),
  the opponent's logo and the day under each bar when there are 12 games or
  fewer (`data-logo`), the next game a dashed outline. No app.js change.

### Nov 19 (a): the Finder on a phone, compact and clean (owner: "simple and clean professional")

The owner asked for a redesign of everything in the Finder on phones
("surprise me"). A first try (big hit-rate numbers, ten-game bars on every
card, pill tabs, a big read-out block) was rejected before it shipped: "I
hate it I want nice compact not something that's just to much I like simple
and clean professional", with three other apps' player pages as examples
(density and layout only; never their colors, branding or words). What
shipped is the compact version. Phones only; the computer is unchanged.

- List (`UnifiedFinder.jsx` PhoneCard, new `src/finder-mobile.css`, loaded
  last; finder-kit.css's old phone card block is gone): the card is photo
  with team badge, name and position, the line with up to three apps'
  prices, the game and time, the add button; then one strip under a
  hairline of L5 / L10 / L15 / H2H / SZN / DEF, label over value, the
  sorted column's label in white. Top: framed square buttons, a full-width
  search field (no search icon to open first; placeholder "Search players"
  on phones), apps filter and refresh beside it, the other filters one row
  of slim chips (orange when set), the sorts as words with an orange
  underline (sticky). Empty state and page switcher restyled; the old 11px
  sideways overflow is gone.
- Player page (new `src/finder-mobile-player.css`, loaded last from
  `FinderPlayerLayout.jsx`): same order as before (stats, the line, the
  line's controls, filters, windows, chart, average/median). Stats as plain
  words with their line, the picked one white over an orange line; the
  controls all 36px on raised fills (Analyze neutral, not orange); the
  windows one slim row (window over its rate, hairlines between, the picked
  one raised, no "HR" or average); the chart taller (210px track); Average
  and Median on one line. Under it every card is as wide as the chart's
  panel and the research tabs are plain words like the stats (no icon tiles).

### Nov 18 (n): the Finder player page's top (owner: "i hate how this area looks")

The owner sent the top of the Finder player page on a computer (the
Finder's sport row, the player header, the stat tabs).

- The player header (`FinderPlayerBanner.jsx` v2, `player-kit.css` "the top
  of the page"): no card. The blurred team-logo glow behind him (muddy brown
  on Charcoal) and the faint big logo are gone; the photo is bigger (68px,
  50px on a phone) with his team's logo in a small badge on its corner
  (`.fp2-face` / `.fp2-badge`), the position a small tag, then the game and
  the time. Back and account buttons are framed panel squares.
- The stat tabs over the chart (computer): plain tabs on one hairline, an
  orange (accent) line under the picked one; no box of pills. The phone's
  underline is the accent too.
- The Finder's sport row (computer, `finder-kit.css`): one framed bar with
  the picked sport raised in it; the "/" after "Finder" is hidden; the Pick
  Builder and saved buttons match its height. Same on the board.

### Nov 18 (m): Charcoal, the site's new colors (owner: "we shouldnt have the old black on some menus or parts")

The owner asked for a color rework that reaches everything, saw twelve
palettes (scratchpad mock-ups, not in the repo) and picked **10 · Charcoal**:
dark grey, not black, orange buttons.

- Why some parts were "old black": tint.css (Nov 18 (d)) set the kit's
  surfaces to ink blues (`#121723`, `#181f2d`...). Those aren't greys, so
  build/look-surfaces.mjs left them fixed, while every older sheet's greys
  followed the page color. Kit pages were navy, the rest black.
- Now one color runs everything: `DEFAULT_BASE` in src/site-look.js is
  `#17181b` (Charcoal, the first swatch in Settings → Background; Graphite,
  nearly the same, is gone; Black stays a pick) and site-look.css's `--ls`
  default is the same. tint.css sets the kit names to plain greys written
  against the native `#0A0A0A` page, so look-surfaces turns them into steps
  above whatever page color is on (Charcoal, or a member's own pick).
- A paint test (scratchpad `paint.mjs` / `paint2.mjs`: the site tinted a
  loud purple, every element's background checked) found nothing left on
  its own black or navy on 17 pages and 12 menus/sheets on phone, and the
  main pages, player pages and slip on desktop. Two navy bits in
  nba-scout.css (the side-head pill, the minutes bars' default) are greys now.
- Orange buttons: the default accent (`DEFAULT_ACCENT` `#ff7a33`,
  src/brand-colors.js) is `--theme-accent` everywhere it was white. Solid
  white buttons now use the accent: the top bar's Slip, the Finder's picked
  sort chip and added (+) state, the phone bar's count badge, Pick Builder
  Export, the Props page's Add, Game Predictor's Done, Research's "Open
  research", the Analyze tag. Text on the accent is dark when white would
  read under 3:1 (`accentTextColor` in app.js). Switch knobs and the White
  swatch stay white on purpose.
- One-time move for saved colors (`onCharcoal`, src/brand-colors.js): a
  theme saved before Charcoal still on the old defaults (white accent,
  plain black page) shows the new ones; any color picked (Navy, a gradient,
  a brightness, an accent of their own) stays. Saves since carry
  `charcoal: true` and are kept as saved, so Black and white can be picked
  again. The early script in index.html skips an old plain-black look the
  same way, so there's no black flash. site_controls.py now keeps the
  admin's `mono` and `charcoal` marks on the site-wide theme (it dropped
  `mono` before).
- index.html theme-color, the boot screen, manifest colors and the iPhone
  home-screen launch images (public/splash, recolored from #0E0E0E) are
  Charcoal; manifest `?v=9`, splash `?v=5`.
- Tests: tests/brand-colors.test.mjs (the move), site-look.test.mjs (the
  default and swatches), test_site_access.py (the kept marks).

### Nov 18 (l): review of three Codex commits pushed to main (owner: "check it all and do any fixes")

- a1b5c81 (snapshot capture and reporting): kept. It fixed real bugs:
  - The job imports React through shared modules: the workflow now runs
    `npm ci --omit=dev` (my first manual run had failed on it).
  - Storage batches stay under the RPC's limits, and run plus latest
    grades are written together under an owner-checked lock.
  - Coverage counts were added, plus ESPN event IDs for void vs missing
    results, and a refusal to print the report in a public repo's logs.
  - Its note says "keep local pending approval", but it was pushed and
    is live.
- de491a8 (no fallback to a player's latest G/F/C for depth-chart ties):
  kept. It avoids later information in past games.
- 4c35411 made PG/SG/SF/PF/C every NBA member's default and removed the
  dvp5 switch, against the owner's standing rule (admin-only until they
  approve). Fixed:
  - The switch is back: `_five` is "game-position" only when
    `research_allowed(headers, "dvp5")`.
  - Codex's projected-spot mode is kept behind it, with the box score's
    G/F/C beside the spots (`groups`) for the admin.
  - Members see G/F/C exactly as before.
  - To make it public, the owner switches dvp5 on (Settings → Research).
- First successful live job run (manual, 21:22 UTC):
  - 3,162 lines listed, 3,161 graded (838 standard, both sides) and kept.
  - DraftKings prices were empty that run.
  - The site capped a run at 3,000 lines, so 161 were dropped. Fixed:
    MAX_ROWS is now 8,000, and any overflow counts as rejected.
  - Storage: about 210 KB per night's `last` and about 100 KB per full
    run copy. Run copies are now kept 3 days (was 10); the trail holds
    16 points.
- No scheduled run had fired by 21:20 UTC (only manual runs). Watch the
  :17 and :47 runs.
- First live evaluation (sealed report decrypted in the session, 21:31 UTC),
  "list" record Oct 24 – Nov 17:
  - 9,707 standard lines, after 2,574 duplicates removed, 678 void and
    111 pushes.
  - The side our grade favored won 50.6% (95% 49.1–52.0) of 9,109; the
    player average's side won 51.8%. The difference is within noise.
  - Overs went 48.4%; the grade favored the Over on 43.7%.
  - Demons: 6,334 lines hit 34.1% against a mean chance of 34.0%.
  - The Over/Under tables didn't print: `say()` took one argument. Fixed.
- Line churn: 21k events over 12k PrizePicks ids in one day, because
  PrizePicks reposts lines under new ids and hides/reshows Demons. Fixed:
  - Lines are now tracked by player|stat|kind|start minute (plus the
    number for Goblins/Demons).
  - Take-downs are watched for standard lines only.
  - `lstate` is kept 3 days.
- The 10-minute report check had written nothing all day; its status
  entry was missing. It now records `status.tick` when it begins and logs
  `tick-failed` with the error, so a silent failure shows on the dashboard.


- The repository is now public (it was private at ~16:20 UTC). The owner
  was told; it isn't ours to change. GitHub Actions minutes are free for
  public repos.

### Nov 18 (k): Model Check capture audit

- At the audit, GitHub listed one failed manual snapshot run and no scheduled runs. The runner imports React through shared site modules, but the workflow omitted dependency installation. Install from the lockfile before running.
- The storage RPC rejects unsupported commands and batches above 128 commands. The snapshot store now uses supported commands and batches first-seen line metadata into a hash write. Existing list entries still read in timestamp order.
- Snapshot runs report eligible standard lines, both-sided grades, tier counts and DraftKings coverage. ESPN report fetch times are archived per team. New snapshots carry the ESPN event ID so evaluation can separate confirmed DNPs from missing results. The dashboard shows coverage and nightly accuracy.
- Keep all changes local pending deployment approval. Production workflow logs and live capture coverage still need verification after release.

### Nov 18 (j): Phase 0, pregame records and the model check (admin only)

- The owner approved Phase 0 only: record reliable pregame data and measure
  the production model. No projection, grade, confidence score or
  recommendation changed. Phase 1 waits for the owner's review of the results.
- `prop_snapshots.py` (KV `krazy:propsnap:v1:nba:*`, by US game day):
  - lines: every NBA PrizePicks line (standard, Goblin, Demon) as events
    only when it appears, moves or is taken down before its game. Hooked
    into `line_moves.observe_prizepicks`; no extra PrizePicks calls.
  - reports: on the moves-tick timer every 10 minutes (claim key). Covers
    each upcoming game's ESPN injury report from `matchup.matchup` (already
    cached 10 min), projected starters (newest depth chart before tip,
    `depth.py`) and confirmed starters if ESPN lists them before tip
    (`matchup._starters`, new). Versions are written only on change, with
    ESPN's read time.
  - runs: the GitHub job's grades (`accept_run`). `run:{day}:{id}` holds
    the full rows plus inputs for 10 days; `last:{day}` holds each line's
    newest pregame grade with a trail of changes (270 days).
  - health: stale or missing reports, failed or missing runs, the job's own
    problems, and code-version mismatch. `watch_runs` logs a missing run
    when a game is within 150 minutes and the last run is over 80 minutes old.
- `tools/prop-snapshot/run.mjs`, run by `.github/workflows/nba-prop-snapshot.yml`:
  - Schedule: 14 runs a day, 16:17 to 03:17 UTC.
  - It imports the site's own modules (`loadLines`, `pickLines`,
    `propGrades`, `gradeLeg` Over and Under, `spreadScores`,
    `bookChance`, `lineupRole`), fetches the same endpoints a member's
    Props tab does, and posts every line.
  - The model version is a hash of the imported modules' source plus the
    calibration version.
  - Its only credential is the OIDC token for that workflow
    (`snapshot_runner.py`). That token opens NBA reads in api/wnba.py, the
    NBA finder-history in api/board.py and the learning action in
    api/prediction.py, read-only and never WNBA. It cannot post props-log.
  - Modes: dispatch `mode=report` prints the recording and the evaluation;
    `mode=dry` grades without posting.
- `prop_eval.py`: the evaluation (rules in its docstring).
  - Two records: "job" (from Nov 19) and "list" (`props_record`, Oct 30
    onward; there, the Under is 1 - Over).
  - Lines: one per player-night-stat-kind; DNP void, pushes out; Over and
    Under scored apart.
  - Baselines, all from earlier nights only: coin, line only, player
    average (logistic fit), and DraftKings where it priced the line.
  - Uncertainty: the bootstrap resamples whole player-games, and also
    whole nights for the headline differences.
- Admin endpoint `GET /api/v2-admin?action=nba-prop-eval&days=30[&part=][&fresh=1]`:
  admin session or the job's token. The evaluation is cached 20 minutes.
- Dashboard: on the NBA Props tab, a "Model check" fold
  (`src/ModelCheck.jsx`, lazy chunk), shown only when `useIsAdmin`.
- Data terms (unresolved, flagged to the owner):
  - PrizePicks: we use its partner API, already polled by the site.
  - ESPN: Disney's terms bar automated access without permission, and the
    site already depends on ESPN.
  - Odds: DraftKings' public feed.
  - Phase 0 adds no new PrizePicks calls and essentially no new ESPN
    calls. It only keeps what the site already reads.

### Nov 18 (i): NBA prop model audit and plan (nothing built yet)

- The owner: keep PG/SG/SF/PF/C admin-only as reference data; don't touch
  pick grades or confidence scores. Next focus: a genuinely better NBA
  prop model. They asked for an audit and a plan first, no coding.
- The audit, the weaknesses and the plan are in `docs/nba-prop-model-plan.md`.
  In short:
  - The line already beats a player-average projection: 50.6% right side,
    and a log loss of 0.6965 against 0.6931 for a coin flip.
  - Overs hit 47.1%.
  - The biggest gaps are measuring production properly, minutes, and the
    injury logic. Injury reports aren't archived.
- Next step if the owner approves: Phase 0.
  - Archive injury reports and stamp the record rows.
  - Add an admin report scoring production with log loss, Brier and
    calibration.
  - One push. Grades unchanged.
- Production grading stays untouched until a shadow model passes the
  promotion gate in that file and the owner approves.

### Nov 18 (h): PG / SG / SF / PF / C Defense vs position (admin-only until switched on)

The owner, after the live test: build the complete five-position system,
G / F / C unchanged, fully automatic, never guessed, flagged when
incomplete, tested against G / F / C on historical games before going public.

- `backend/sports/wnba/depth.py`: the dated store, one gzip record a season
  (`krazy_data:nba:v1:depth:{season}`, ~27KB for the season so far): every
  chart once by hash, each team's every read as [Unix minute, hash]. A game
  uses its team's newest chart read 15+ minutes before tip
  (TIP_MARGIN_MINUTES), never a later one; older than 72 hours
  (STALE_MINUTES) = no chart. `place`: highest listing; a tie settled only
  by ESPN's G / F / C for him in that game (league.extract_game now keeps
  each side's labels as `g`; older games use his latest); else unplaced.
- Feeding it, all automatic: Vercel cron `?action=nba-depth-sync` at 06:10
  and 20:10 UTC (`_vercel_cron`, the site's usual cron rule; once in 20
  minutes on headers alone) reads ESPN live; the scheduled workflow
  `.github/workflows/nba-depth-sync.yml` (22:40 UTC) reads SportsDataverse's
  Parquet on GitHub's machines and POSTs `action=nba-depth-import` with
  GitHub's signed token for that workflow (every hash re-checked, unknown
  teams / pre-season / future reads refused). Its first run brings the
  season's history. No commits, no deploys.
- `context.py`: spots keyed PG, SG, SF, PF, DC (the depth chart's C, so the
  box score's C keeps its key). `season_dvp(payload, depth_index)` adds them
  on a separate path (`place_games`, `dated_spot_games`); G / F / C are
  byte-for-byte the same (tested on the real season). `spot_coverage`:
  per team / spot / window, placed vs unsure minutes (a tie including the
  spot, no chart, stale); flagged at FLAG_SHARE 10%. `position_log` lists
  each game's unplaced players for a spot.
- The switch: site_controls RESEARCH_SECTIONS `dvp5` (starts off; Settings,
  Research). `research_allowed` is enforced in api/wnba.py: the dvp answer
  gets `_five` set server-side (part of the kept answer's key), so members
  can't ask for the spots while it's off. Admins see them.
- The card (WNBAFinderContext DefenseVsPosition): Position menu grouped
  "Box score" (G, F, C) / "Depth chart" (PG ... C, shown "C · depth chart"
  when picked; FinderDropdown takes data-group / data-display); under the
  menus, when the charts were read, % of minutes placed and an amber
  "Incomplete: L10, L5" chip; an amber dot on those window headers; the
  game list says "N min unplaced (names)".
- `dvp_backtest.py` (test workflow, part=backtest): walks the season day by
  day, each defense's allowance per player at a position from earlier games
  only (shrunk by 10 games), on the same player-games for both systems.
  Local run on SportsDataverse's copy of the box scores (2,092 player-games
  x 8 stats): mean absolute error average-only 3.680, G / F / C 3.685,
  spots 3.694 -- neither beat his own average, the spots no better than
  G / F / C. The live run adds the Props tab's recorded lines.
- The line test (the owner's ten points): the Props tab's recorded
  standard lines (kept only before games start), one bet per player-market-
  night (the middle line when it moved; collapsed snapshots counted), DNP =
  void, a result on the line = push, a projection on the line = no call
  (the prop leaves for all four models, so all are scored on the same
  props); a player's minutes are never used to pick props (only known
  after). Per market (pts, reb, ast, tpm, pra, pr, pa, ra -- RA has no
  recorded lines -- stl, blk): calls right with Wilson 95% intervals,
  McNemar pairs, accuracy by the projection's distance from the line (bands
  fixed in advance: <5%, 5-10%, 10-20%, 20%+), and `value_beyond`: a
  logistic fit of over on the average's gap to the line plus the matchup's
  push (coefficient, SE, p), and the same fitted on the first half of the
  days and scored on the second (log loss). Pick grading is untouched.
- Diagnostics: the test workflow's part=depth (store status, placement,
  flagged cells) and part=backtest.
- Live (Nov 18, 15:45 UTC, deploy 8d1bba9): the sync workflow imported
  2,099 SportsDataverse reads (Sep 8 - Nov 17, 30 teams, 278 charts, 0
  refused). Our DB (4,707 player-games): 94.8% of minutes listed, 2.7%
  label, 2.5% tie (unplaced), 0.03% not on chart; flagged team-spots: 20 /
  150 season, 24 / 150 L5 (most: OKC PF 18%, OKC SF 18%, MEM PF 16%).
  Backtest on our DB and the Props tab's lines (Oct 30 - Nov 17): audit 0
  leaks (28 days, 420 charts); 5,777 standard props (1,180 player-nights);
  over rate 47.1%; calls right: average 50.55%, G/F/C 50.77%, five 50.91%,
  combined 50.53% (each +/- ~1.3; five vs G/F/C p 0.81); no market and no
  gap band shows a consistent edge; matchup terms add nothing beyond the
  average and the line (logistic p 0.80 / 0.12 / 0.39; out of sample log
  loss unchanged at 0.6965). Box scores: MAE 3.082 / 3.089 / 3.098 / 3.084.
  Conclusion: five spots stay admin-only reference, out of pick grading.

### Nov 18 (g): private test of ESPN's live NBA depth charts (five positions)

The owner wants Defense vs position in PG / SG / SF / PF / C as well as
G / F / C, from real dated positions only (never guessed, never a later
chart for an earlier game), fully automatic. ESPN's box scores only say
G / F / C. Research so far (no feature built):
- SportsDataverse's `espn_nba_depthcharts` release (depthcharts_2027.parquet,
  CC BY 4.0 label; the data is ESPN's) is one snapshot a day of every
  team's ESPN depth chart since Sep 8 (missed Oct 5), ESPN athlete ids,
  depth ranks. Against SportsDataverse's copy of the 2026-27 box scores:
  99.8% of player-games / 99.95% of minutes on the team's chart from the
  day before. Rule: highest listing = spot; a tie there broken only by
  ESPN's G / F / C label; a tie left (~2.6% of minutes) or no chart =
  unplaced. 74% of player-games are players listed at 2+ spots, so the
  one-spot rule matters (no double counting).
- Parquet can't be read on Vercel cheaply (any reader adds ~170MB to
  functions already ~355MB installed); GitHub's runners can read it.
- This step (the owner approved only the connectivity test):
  `backend/sports/wnba/depth_probe.py` asks ESPN's live charts for all 30
  teams (site API, core API if not), checks the five spots and sets them
  against our stored season; `api/v2-admin.py ?action=nba-depth-test`
  (part=run / status / games) answers only Vercel's cron (CRON_SECRET),
  an admin session, or the `.github/workflows/nba-depth-test.yml`
  workflow via GitHub's signed OIDC token (`github_oidc.py`: this repo,
  main, that workflow file, audience aceprops-nba-depth-test; no stored
  secret). A daily cron (06:10 UTC) runs it so the kept run log shows the
  schedule works without deploys. The workflow (run by hand) prints the
  live results, sets SportsDataverse's dated charts against OUR box
  scores, compares its newest snapshot with ESPN live, and sizes a
  change-only history. Nothing on the site reads any of it yet.
- The 06:10 UTC cron never showed up in the test's run log (only the
  workflow's runs). The test took CRON_SECRET's bearer only; the site's
  working crons (predictor-cron, cron-scan) take the bearer when the secret
  is set, else Vercel's cron headers. `_vercel_cron` (api/v2-admin.py) now
  does the same, and every call that says it is Vercel's cron is noted
  (accepted or not, whether a secret / bearer was there, never values) in
  the test's status (`cronCalls`). A header-only call runs at most once in
  20 minutes. Moved to 16:30 UTC to confirm the same day.
- Confirmed (the owner pressed Run on the job in Vercel, 15:41 UTC): the
  call was accepted and ran (30 teams). cronCalls showed secret_set false,
  bearer false, agent vercel-cron/1.0: CRON_SECRET is NOT set in
  production, which is why the strict first version turned the 06:10 call
  away. With no secret, every cron on the site is reachable with Vercel's
  cron headers (the site's existing rule); the depth jobs hold such calls
  to one in 20 minutes. Setting CRON_SECRET in Vercel would close that for
  all of them (the handlers already check it when set).

### Nov 18 (f): three fixes the owner sent with screenshots

- Finder table on computers "cut off": it sat in a box as tall as the
  window with its own scrollbar (`.finder-scroll` max-height), which ran
  under the bottom of the screen and hid the page buttons. Now the whole
  table shows and the page scrolls (`finder-kit.css`, min-width 761px). The
  titles scroll with the rows: the page scrolls on `body` (html and body
  have overflow set site-wide), so a sticky header can't pin to the window
  without changing that everywhere.
- The top bar's Slip panel: each pick card stretched to fill the panel
  (big empty gaps inside the cards). The cards keep their own height, the
  panel is as tall as what's in it (up to the window, then it scrolls),
  Export sits right under the picks. Kit colors, flat Over (green) / Under
  (red) / Export (white), "Pick Builder 2 of 6" in sentence case. End of
  `pick-builder.css`.
- The player page's window cells (L5, L10 ...): words centered, and
  "HR 100%" no longer runs past the cell's edge (less side padding). End
  of `player-kit.css`.

### Nov 18 (e): the Opportunity card (the owner: "i hate how this looks")

The Matchup tab's Opportunity card (`src/sports/wnba/Opportunity.jsx`,
`opportunity.css`) redone in the kit: same numbers, new look.

- His numbers are one strip of stats split by hairlines (flex, so an odd
  tile stretches instead of leaving an empty slot), big number with its
  unit beside it (the unit drops to its own line when it doesn't fit), and
  the note's facts on separate lines with "Last 10" / "Projected tonight"
  as a small label and its number.
- Section headings in sentence case, quiet grey (no small uppercase).
- Tonight's game rows: label and value on one line, the note under the
  label, the rank tag under the value (on a phone, under the note).
  Tags in the kit's soft green / red.
- The footnote under the card (how usage is worked out, "NBA tracking is
  from stats.nba.com") is gone: no footnotes under cards.
- Bigger type on computers, like the rest of the player page.

### Nov 18 (d): tint, bigger type, glance cards (the owner: "everything looks the same")

The owner saw the Finder player page and said "everything looks the same".
Asked what to change, they picked: bigger text and spacing, a new color
tint, new layouts.

- `src/tint.css` (after kit.css in main.jsx): an ink-blue tint site-wide.
  The kit names (`--k-*`) become ink blues (`#0b0e14` ground, `#121723`
  panels, `#181f2d`, `#212a3b`, cool hairlines) and so do the older sheets'
  names for the same surfaces: `--ace-*`, `--theme-bg/panel/border` (the
  member's or admin's own tint from Settings still mixes in on top; the
  base it mixes into is ink now), the Finder's `--f-*`, `--fb-*`, `--fba-*`,
  `--fc-*`, `--fp-*`, the player page's `--fp2-*` and the chart panel's
  `--te-*`. Pages with hard-coded greys stay grey until they're redone.
  (Replaced by Charcoal, Nov 18 (m): tint.css is plain greys now.)
- Bigger text and spacing on computers (min-width 1051px) on the Finder
  player page: name 26px, stat tabs, window cells, filters, research tabs,
  card titles and text, tables; wider gaps. In `player-kit.css`.
- New cards: `Glance` in `FinderPlayerLayout.jsx`, above the research tabs
  (on phones after the chart): **Matchup** (the opposing defense's rank in
  this stat against his position group as a toughest-to-easiest slider,
  "Nth most of N", tagged Tough / Average / Easy) and **The game** (his
  team's win chance as a bar). Both come from the line's own row
  (`defense`, `defenseTeams`, `defensePosition`, `winChance`); a card with
  no data is left out.
- Supporting stats bars are flat slate like the main chart's.

### Nov 18 (c): redesign step 3, the Finder player page

- `src/player-kit.css` (imported last in FinderPlayerLayout.jsx): the
  page's `--fp2-*` colors point at the kit (flat panels, no sheen or drop
  shadows), and the research tabs (`.fp2-tabs-research`) are one joined bar
  with the picked tab raised inside it, on phones and computers (the owner
  disliked the tabs "separated 1by1" as tiles). On a phone the bar scrolls
  sideways and the next tab peeks in. The chart itself is unchanged (the
  owner: the chart page "is fine normal").
- The chart (the owner, with OddsIQ's: "this kind of looks the same it
  doesnt look like the odds iq look"): flat solid bars (green `#22c55e`
  over the line, red `#ef4444` under, no gradient, glow or two-tone cut),
  the result above each bar in its color, gridlines with numbers at an
  even step (app.js `renderGameLogChart` adds `.gl-grid`; hidden outside
  `.fp2` by kit.css), the opponent as text under each bar (logos and dates
  hidden on this page; a tap on a bar still opens the game), a thin dashed
  line, window cells side by side, the stats as underline tabs, a faint
  banner tint. All in `player-kit.css`.
- Next: Props, then Games, the slip tools and the rest.

### Nov 18 (b): redesign step 2, the Finder list

- Phones: each prop is a card (`PhoneCard` in `UnifiedFinder.jsx`, the
  owner's "card C"): photo and team, name, More/Less line and stat, the
  game; the best price (DraftKings first, else the first app with a price
  on the pick's side); the stat's defense rank (tinted for the pick), the
  other apps' prices, a + that opens the same More/Less chooser as the
  computer's star (`onPick`); then L5 / L10 / L15 / H2H / SZN with the
  record under each. Tapping the card opens the player page as before.
  Sort buttons (`PhoneSorts`) sit above the cards and use the same
  `onSort`. `usePhone()` (max-width 760px) picks cards or the table.
- Computer: the same table; its hit-rate cells now read like the phone
  strip (colored top edge, soft wash, number in green/red) and the Finder's
  own logo is hidden (the top bar has it).
- Styles: `src/finder-kit.css` (imported last in UnifiedFinder.jsx). The
  phone table rules in `finder-phone.css` are gone. Underdog's dark logo
  gets a white plate everywhere.
- The welcome tour targets both the table and the cards.
- Next: the Finder player page (chart page as is; research tabs in one
  icon bar, still to be agreed with the owner).

### Nov 18 (a): redesign step 1, the frame (top bar, phone bar, menu)

The owner approved the whole-site mockups (Finder list = "card C", the
chart page as it is) and said "let's do this new change now". Built page by
page; this is the frame.

- `src/kit.css` (imported last in main.jsx): the font is Geist everywhere
  (`--font-sans` / `--font-display`, loaded with the other Google Fonts in
  index.html) and the redesign's color names (`--k-bg`, `--k-panel`,
  `--k-raised`, `--k-high`, `--k-line`, `--k-text/muted/faint`,
  `--k-hit*`, `--k-miss*`). The `--theme-*` colors are left alone (the
  settings panel's appearance options use them).
- Computer: `src/TopBar.jsx` + `src/topbar.css` replace the side rail
  (`VortexSidebar.jsx` and `vortex-sidebar.css` are deleted). Logo, the
  admin's dock sections (the same as the phone bar: `dockTabs(siteDockTabs())`
  minus My Slip), "More" with every other allowed section in groups
  (Discover / Build / More / Admin), the settings gear and account (they
  press the page's hidden `#settings-btn` / `.site-account-trigger`, as
  the rail did), and a white Slip button that opens the Pick Builder in a
  panel on the right. `window.vortexRailBuilder` is still the hook
  (pick-builder-client.js). The bar is in the page flow, not fixed.
- Phone: `MobileNavigation.jsx` is a full-width bar with each section's name
  under its icon (no sliding pill); styles in `mobile-app.css`.
  `--app-bottom` is 62px + the safe area. The More drawer's menu
  (`SideMenu.jsx`, `side-menu.css`) is tiles, three to a row, in groups.
- Next: the Finder (card C on phones, the table on computers), then its
  player page, Props, Games, the slip tools and the rest
  (mockups: scratchpad `mock/w01..w19`, `wc1/wc2`; not committed).

### Nov 17 (c): the redesign's look is picked (not built yet)

The owner: the site "feels and looks cheap ... it doesn't feel or look like
an app", and "i only want to redo the look not the actual data or
functions". After several rounds of mockups they picked a **research-tool
style** ("That's the App Style I like", then "Ayeee I actually like this
let's work and perfect it page by page I'll let you know when am not
busy"). Wait for them to say they're free, then build one page at a time
with them.

- Approved screens: `docs/design/research-style/` (computer player page,
  computer Finder board, phone player page, phone Finder board). The
  players, numbers and the jersey-number circles are placeholders: the
  real pages keep our data and real headshots.
- Where it came from: OddsIQ's player page, seen on a TikTok stream. Use
  the layout idea only (dense, one dark color, the chart as the star,
  everything about a player on one screen). Never their teal colors,
  name or wording.
- Rejected on the way, so don't offer them again: three versions that only
  changed colors; versions "designed with pure shapes" (flat circles and
  boxes, no logos or icons); a dark betting app with a floating dock and a
  light navy app (liked, but the research style won).
- Tokens: background `#0a0a0c`; panels `#111114` / `#17171b` / `#1f1f24`;
  1px inside hairline `rgba(255,255,255,.065)` (no white highlight
  lines); text `#ededef` / `#9b9ca3` / `#64656c`; hit `#22c55e` (bars
  `#2bd468`→`#1a9f4b`, text `#4ade80`); miss `#ef4444` (bars
  `#f25555`→`#c23030`, text `#f87171`); main button white with black
  text. Font Geist (`@fontsource/geist-sans`), tabular numbers, 13px base
  on a computer. Panels 16px radius; text tabs with a white underline;
  segmented controls; hit-rate cells tinted green/red by percent.
- Computer: a 54px top bar (logo, Finder / Props / Games / Cheat sheets /
  Tools, search with ⌘K, bell, white Slip button). Player page in two
  columns: stat tabs, the line with DraftKings' price and fair chance,
  L5 / L10 / L20 / 2026 / H2H boxes, filters, a red/green bar chart with
  opponent logos and a hover card, then game log and depth chart; the
  right column has DraftKings, line moves, the matchup (guards / forwards
  / centers with a toughest-to-easiest slider) and the game (win chance,
  spread, total).
- Phone: a full-width tab bar with labels (Finder, Props, Games, Slip,
  More); the same parts stacked; a white full-width add button.
- Plan: the app frame first (top bar, tab bar), then the Finder (board and
  player page), Props, Games, the Parlay Builder, the Slip Analyzer, the
  rest. Delete each page's old CSS as it's rebuilt: the ~60 layered
  stylesheets (`gloss.css`, `finish.css`, `app-feel.css`...) are why
  pages don't match. Data and functions stay as they are.
- Check before drawing them for real: the mockup's hover card shows "line
  that night", and the matchup card shows pace and the last guard vs that
  team. Leave out anything we don't have.
- Lesson from this stretch: when the owner asks a question ("can I trust
  the data"), answer it; don't change code unasked.

### Nov 17 (b): app feel, stage 1 (one header, no landing-page heroes, tactile taps)

- The owner: the site "feels and looks cheap ... it doesn't feel or look
  like an app it's just a flimsy website".
  - Asked what's off, they picked all of: pages don't match, waiting and
    jumping, stiff to use, too busy, plus "bland and cheap" buttons.
  - Pages: all of them. The feel they want: PickFinder's (the feel, never
    its look or branding).
- Stage 1 is `src/app-feel.css` (imported last in main.jsx, after
  finish.css):
  - Touch: no tap highlight; `touch-action: manipulation`; controls never
    select as text. On touch screens, buttons, tabs and role=button dip
    to `scale: .97` while pressed (the `scale` property, so a control's own
    transform stays).
  - Text smoothed (antialiased, optimizeLegibility).
  - Page titles in one face and weight (Inter 700, -.025em, #f4f4f5): Cheat
    Sheets, Slip Analyzer, Parlay Builder, Moneylines, Game Predictor,
    Finder. On a phone they're 28px with a 14px muted line under them.
  - The shared phone bar (`.kp-brand-copy`) shows only the page's name, as
    big as the others (no PropScout wordmark). The Props list's own "NBA
    Matchups" heading is hidden on a phone.
  - The small spaced-out capitals in cheat-sheets.css, slip-analyzer.css,
    smart-slip.css, moneylines.css and my-bets.css are sentence case
    (the selector list was collected from those files' uppercase rules).
    The Finder's sport picker says "All sports".
  - Slip Analyzer on a phone: the page itself, not a full-screen card with
    an empty example space (example hidden; the `.slip-analyzer::before`
    glow is gone everywhere).
  - Parlay Builder's first step on a phone: its line, the sports and Let's
    go, without the drawn slip or "Build your parlay" under the title. The
    "PrizePicks ready" badge is hidden on a phone.
- Markup: SlipStage.jsx / SlipAnalyzer.jsx headers are "Slip Analyzer"
  with one line (no "Grade any slip in seconds." or caps tag). The Parlay
  Builder has no icon tile. Moneylines' title is "Moneylines" (no "Grade the
  matchup.").
- Next stages offered to the owner:
  - 2: one button, segmented-control, chip and card style across pages, and
    skeletons instead of spinners or blank space while loading.
  - 3: page by page declutter (Finder, Props, Game Predictor, Slip tools).

### Nov 17 (a): DraftKings' price in the Parlay Builder and Slip Analyzer (NBA)

- The owner: "make the parlay generator and slip analyzer better and more
  efficient for nba". Asked what to improve, they picked smarter picks
  (DraftKings' over % on every NBA leg).
- Both tools grade a leg with smart-slip.js `assessLeg`, which already
  weighs a sportsbook price most (two-sided price: 50% book, 40% the model,
  10% hit rates). No book reached an NBA line there, so NBA legs leaned
  on hit rates.
- `book-props.js` `withDraftKings(rows, players)`, called in finder-pool.js
  `loadLines` for the NBA (so the builder, the Slip Analyzer and the
  assistant all get it):
  - DraftKings' line at PrizePicks' number: its prices join the line's
    `apps` (key draftkings).
  - At another number: its chance moved to PrizePicks' line becomes the
    line's `bookLine` (`{line, over, books: ['DraftKings']}`), weighed
    like a one-sided price.
  - Goblins and Demons only take it at their own number; quarter and half
    lines don't take it.
- The leg's reasons say "sportsbooks 60% · DraftKings −160" (or "their line
  33.5").
- A coin-flip record with DraftKings at 60% is now offered. With DraftKings
  under 47% on the Over, a leg is never offered (`backed`), as with any
  book.
- slip-check.js `relined` (a slip's leg at a number the board doesn't
  have) now drops the board's `bookLine` too, which was read for the
  board's number. It used to keep it, for every sport. For the NBA it reads
  DraftKings again at the slip's number (`books` option for tests).

### Nov 14 (b): the Props tab polished (list and player page)

- The owner, with the NBA list and Kuminga's page on a phone: "nicer more
  polished 4k design and layout nicer colors less ai looking and cleaner
  design and inside the page make it clean and simple to use".
- Both sheets end with a "Polish (Nov 14)" block (nba-matchups.css,
  sports/wnba/nba-scout.css).
  - Neutral greys with no blue cast: background #09090b, cards
    #121316 / #131416, text #f4f4f5 / #a1a1aa / #71717a.
  - Green #34d399, red #f87171, amber #fbbf24.
  - No glow on the scores (gloss.css's text-shadow is off in the list).
- List:
  - The matchup number sits on a tile tinted by its band, everywhere.
  - On a phone (the table's container under 640px) each prop is a soft
    card. Row 1 is the name; row 2 is "More 2.5 3PM · vs HOU" (the time
    is on the games strip); row 3 is his last 10 and DraftKings' chance.
    The tile and the + sit on the right. No rank badge, and no Why arrow
    on a phone.
  - Markup: `.nm-sub` wrappers (`nm-sub-line`, `nm-sub-rates`) are
    `display: contents` on a computer, so the table's columns are as
    before; `.nm-time` is hidden on a phone.
  - Soft spots and Track record are two pills in one row that scrolls.
- Page:
  - One card radius (20) and padding (16-18).
  - Quieter titles, switches and chips that are words with the picked one
    on a soft pill.
  - Averages drop "per game".
  - His games: no stat note in the corner (the chips say it); the hit
    rate with "over 2.5 · last 10 games" under it; calmer bars without
    shadow; the line's dashes lighter.

### Nov 14 (a): the Props tab's "vs his position" reads this season

- The owner: Donovan Mitchell 36 PRA, our Why said the Heat allowed guards
  about the 4th most, PickFinder 18th most: "can I trust it".
- Cause: early in a season `league-context` blends all of last season's
  games in (api/wnba.py, until teams average 15 this season). The Props
  tab's position read (nba-matchup-score.js `positionRead`, `dvpEach`) was
  about 7 parts last season to 1 part this, while PickFinder, the matchup
  page's season switch and the Finder's Defense column read this season.
  The box scores themselves were checked against real scoreboards on
  Oct 30.
- Now `positionTables`: once the opponent has played 5 games this season
  (FRESH_GAMES), the read uses `league.thisSeason.dvpEach` and says "this
  season". Before that the blend stands and says "last season included".
- Still different from other apps by design:
  - ours is a guard at a time (each guard's line averaged, RotoBot's way,
    which backtested better than the position's total);
  - G / F / C as ESPN lists them, while PickFinder splits PG / SG / SF /
    PF / C;
  - 12 games is a small sample either way.
- The "Game predictor check" workflow prints every defense against guards
  (points and PRA, per guard and added up, with ranks) to compare by hand.
- And the track record says how much to lean on it: every matchup band
  went over about 42%.

### Nov 13 (b): press and hold a pick to share it, just the moneylines

- The owner shares plays with their community: "I don't want them to see a
  model or anything related or value or nothing just the moneylines make it
  nice and copyable image ... minimalistic without adding extra buttons make
  it so when I hold down on it it pops up a download or copy button".
- The picture (`src/game-share.js` `drawMoneyline`): without an amount it
  is the title ("3-Pick Parlay" with the total odds on the right, or
  "Moneyline"), then each leg: the game and time, logo, team, "Moneyline"
  under it on a parlay, and the price.
  - No chance, no units, no glow, no site name.
  - A saved bet (an amount, the bet screen's share) keeps its money rows.
  - `cardText` gives `odds` null for a straight pick and `money` [] without
    an amount.
- Press and hold (`src/HoldShare.jsx`):
  - `useHold` fires after 450 ms (a finger that moves 10 px is scrolling).
    A right-click on a computer opens it too, and the phone's own long-press
    menu is kept away (`.gp-holdable`: no callout, no text selection).
  - `HoldSheet` shows the picture, made as the sheet opens (`pictureOf`),
    with Copy (`copyPicture`, the clipboard) and Download (`savePicture`).
    Download on a phone is the share sheet, whose Save Image puts it in
    Photos; on a computer it's a file. The picture itself can be
    long-pressed on a phone too.
- In the Generator: the top pick, every row under it and each parlay card.
  The parlay cards' and top pick's Share buttons are gone. A line under the
  parlays says "Press and hold a pick or parlay to copy or save it as a
  picture."

### Nov 13 (a): a player out, read with how his team does without him

- The owner: "out Luka but he's been out for the whole season or for 6
  games don't just call them a risky moneyline because he's out look at how
  they are performing without him and with him are they holding their own
  or are they barely surviving or are they struggling?"
- Already true before this: a player out all season isn't one of the team's
  regulars, so nothing came off. A player out for some games came off at
  his value × `reflect`, his share of the last 30 games he played.
- New in `predictor_nba.py`:
  - `team_states` keeps each team's season `log` (opponent, home, margin)
    and each regular's `played` flags.
  - `split_of`: his team's record and margin with him and without him,
    since his first game for it. `adjusted` reads each margin against the
    opponent's net rating and the floor (home edge off).
  - `verdict` returns:
    - holding: no more than 2 worse without him, or still +4 without him;
    - struggling: more than 6 worse and below 0 without him;
    - surviving: anything in between;
    - out all season: holding at +1.5 or better, surviving down to -3,
      struggling below that.
    - It needs 3 games without him (`SPLIT_FEWEST`).
  - `blended_value`: his worth in points is the model's number pulled
    toward what the team has actually lost without him. The pull is
    games without ÷ (games without + 12) (`SPLIT_K`), and the worth never
    goes below 0. Tonight's cost is still worth × reflect.
    - Not backtested: the pull is deliberately gentle (6 games without him
      moves a third of the way).
- Out all season: `last_regulars` lists last season's players with 20+
  games at 20+ minutes (`_nba_last_regulars`, KV
  `krazy_data:predictor:v2:nba-last-regulars:{season}`). One of them on
  tonight's report with no games for his team gets `seasonOut`, the
  team's whole season as "without him", impact 0.
- Shown:
  - Why → "Injuries that matter" lists him under his status: "Holding
    their own" (green), "Barely surviving" (gold) or "Struggling" (red),
    then "3-3 without him (+0.4 a game) · 5-2 with him (+4.1)". A player
    out all season shows "No change" where the points would be.
    `keyInjuries` shows a player out with a verdict even when his cost
    tonight is under a point.
  - The write-up adds a sentence per player (`_split_line`).
  - The NFL is unchanged: a starting QB out is read through who starts.

### Nov 12 (h): DraftKings' chance on the Props tab (hit rate)

- The owner, with the Props tab's track record open: "I want better props
  higher hit rate".
  - The record read 90+ went over 42%, 75-89 40%, 60-74 40%, 40-59 42% and
    under 40 42% (about 7,700 props over 10 nights).
  - So the matchup score has no edge over PrizePicks' lines, which already
    price the matchup. About 42% is just how often overs go over.
- New signal: DraftKings' own over/under on the same player and stat.
  - `book_props.py` reads DraftKings' public NBA feed: the league's
    player-prop categories (fallback ids 1215-1218, 583, 1219), then each
    category's O/U subcategories.
  - It keeps a player's main line per stat (the one priced nearest even)
    and takes the book's cut out (`fair`).
  - Cached 5 minutes in memory and in KV (`krazy_data:book-props:v1:nba`).
    The API is `api/wnba.py` `resource=book-props`. A dead feed gives empty
    players, so nothing new shows on the site.
- `src/book-props.js` `bookChance(row, players)`: DraftKings' chance at
  PrizePicks' line.
  - When the lines differ, it slides the chance along a normal curve with
    spread `SPREAD[stat]` × √line.
  - Over on a whole-number line means one more than it.
- Props list (`MatchupList.jsx`):
  - With prices in, a DraftKings column sits before Matchup ("DK 58%" on a
    phone; on a computer, the % with DraftKings' price or line under it),
    green at 56%+ and red under 46%.
  - DraftKings is the default sort (Sort: DraftKings / Matchup / Last 10).
  - Why and the preview start with a sentence on DraftKings' line and
    prices.
- Track record: the report sends `book` (kept as the 6th item;
  props_record.py `BOOK_BANDS` 60%+ / 55-59 / 50-54 / under 50). The record
  returns `books`, and the panel leads with a DraftKings table once a band
  has 20 props.
  - Watch whether 55%+ really goes over 55%+ of the time.
  - PrizePicks needs about 54-58% a pick, depending on the slip.
- Not checked against the real feed yet: this container can't reach
  DraftKings.
  - The owner approved a "Private-research" environment with
    sportsbook-nash.draftkings.com allowed, for future sessions (this one
    couldn't move to it).
  - The "Game predictor check" workflow has a step that prints the feed's
    categories and what `book_props.read()` finds. Run it after a deploy;
    if DraftKings' shape differs, fix `parse`, `_player_categories` and
    `read`.

### Nov 12 (g): parlays as bet slips, only on our side

- The owner, with the Generator's "Parlays paying 2x or more" on a phone:
  "I don't like how the parlays are I hate it". The old rows were a big
  payout, a meter, a value number and chips. They had a red −18% parlay with
  DAL +184 in it, a side our model gave 28%.
- Each parlay is now a bet-slip card (`ParlaySlip` in GamePredictor.jsx,
  `.gp-slip*` in game-predictor.css). It shows "2-pick parlay", plus a
  "Most likely" / "Best value" tag on the first card, and Share as an icon.
  The legs are stacked: the logo, the team, where and when, the price, and
  our chance "to win". Along the bottom are Pays (2.08x +108), To hit and
  Value.
  - Cards sit three across on a laptop and stack on a phone.
  - A narrow card tightens up through a container query, so times aren't
    cut off.
  - The first card has the soft accent glow.
- The prop generator's "Best slips tonight" uses the same cards, with the
  player's face, "Over 6.5 AST · @ MIA" and the chance to hit.
- `parlays()` (game-predictor-core.js) now only uses sides our model is on:
  - Most likely: each game's pick.
  - Best value: sides with an edge over the market (over .005) and a
    positive return, an underdog included.
  - When nothing fits, the note says so (and points value to Most likely).
- "1 game left out: no moneyline yet, or data to check" is admin only now.

### Nov 12 (f): the record by date (Game Predictor → History)

- The owner: "organize these and add dates and use a date chart to show
  the props and record for that day whether it's for nfl or nba or both"
  (with PickFinder's month calendar as the layout reference).
- `src/GameRecord.jsx` now has, under Moneylines / Props:
  - an NBA / NFL / Both switch. Both merges the two sports' moneylines, and
    each pick says its league;
  - a date button that opens a month calendar (`DatePick`). Days we have
    picks for show a dot: green for a winning day, red for a losing one,
    gray for an even or unfinished day. The calendar also has All dates and
    Today, and with a day picked there are ‹ › arrows for the day before or
    after;
  - All dates: the overall headline, then the picks grouped by day (Today,
    Yesterday, "Tue, Nov 10"), each day with its record and units; 5 days
    show, then "Show N more dates";
  - one day: that day's record, units and every pick.
- Props: the prop generator stays NBA only (NFL says there's no generator).
  The Props tab top picks follow the league switch and the day.
- Server: `game_record.read(..., day=)` returns every item of that day.
  The usual read is capped at 60, so old days need their own read.
  `slip_ledger.generator_day(day)` does the same for the generator, and
  `board_record` adds `daily` (the hits and misses per day, by sport).
  `api/prediction.py` takes `day=YYYY-MM-DD` (regex-checked) on
  game-record and game-prop-record.
- Helpers in `src/game-record-core.js`: `monthGrid`, `dayTallies`, `dayTone`,
  `byDay`, `longDay`; tested in tests/game-record.test.mjs and
  tests/test_site_record.py.
- Still admin / Admin badge only, as before (`record={full}`). A public
  record page was offered to the owner for selling Pro; there's no answer yet.

### Nov 12 (e): the finish on the other pages

- "also add the finish on other pages": went through Props, Cheat Sheets,
  Research, My Bets, Parlay, Slip Analyzer and Slip to PrizePicks with a
  probe for bright lines (borders and inset shadows over .16 white). They
  were already in the glossy look; what still read as "white lines" is
  gone via `src/finish.css` (imported last in main.jsx, after gloss.css):
  - gloss.css's `--gloss-edge` (.2 lit top border on every glossed card)
    is .07 and `--gloss-sheen` loses its 1px light line — site-wide;
  - the Cheat Sheet cards' white 4px edge down the left (`.lb-hub-card`
    inset shadow) is off;
  - My Bets' picked segment (Day/Week/Month, Chart/Calendar, Win/Loss) is
    filled instead of ringed in white;
  - primary buttons (`.mb-primary`, `.ss-next`, `.ace-primary`,
    `.main-menu-primary`, `.sa-upload-main`) lose the white top highlight;
  - Research's player cards and icon boxes and the Slip Analyzer's tags and
    step icons have faint outlines.
- The site-wide gloss is still there (sheen, shadow); only its white edges
  and highlights went, as the owner asked for the Finder.

### Nov 12 (d): free additions — NBA alerts, ruled out, Spread filter, kept answers

- The owner: "I want things that can be added for free and also add the
  finish on other pages". Free ones first:
- Saved-pick alerts (pick_alerts.py): the NBA and college football were
  missing from `SPORTS`, so a saved NBA pick never heard of a line move
  even though NBA lines were checked. Added. New: **ruled out** —
  `injury_tick()` from the timer (api/v2-admin.py, every 15 min at most,
  `INJURY_AT_KEY`) reads ESPN's NBA injury report (one free request) and
  tells each member whose saved NBA pick's player is listed Out, once a
  day per player (`OUT_KEY`, kept 3 days). Tests: test_pick_alerts
  `RuledOutTests` (run them with the project's requirements in a venv; the
  container's system `cryptography` panics).
- Spread filter (app.js, More filters on the chart): "Game result" — Any,
  Won, Lost, Won by 10+, Lost by 10+ (`GL_SPREAD`, `gameOutcome` reads the
  game's W/L and score), counted on the filter button, cleared by Reset and
  on a new player; hidden when no game has a result.
- Kept research answers (api/wnba.py `_kept_context`): matchup,
  league-context, player-context, game-notes, scout and dvp answers are kept
  in KV a few minutes (`ANSWER_SECONDS`, matchup 4 min, others 10-15;
  `answer_key` = league + resource + every argument in order; only 200s
  under 900 KB). `_send` hands the answer back while one is being kept
  (`handler._capture`). Test: test_nba_scout `KeptAnswerTests`.

### Nov 12 (c): the last of the Finder's finish

- The owner: "now give it the polish look to the whole finder". Went
  through every research tab on a computer and a phone; what was left
  plain is now done (finder-player-app.css, end of file):
  - one quiet white accent for every research tab inside the player page
    (`--research-accent` was pink / yellow / orange / green per tab: icons,
    Prop averages bars, the current row's tint); no left edge on the
    current row;
  - the shot chart: the board's colors (BAND_COLORS red, orange, amber,
    lime, teal-green) under a shade deepening toward the top
    (`#wnba-court-shade`), white court lines, glass zone labels, rounded;
  - the Injuries team switch (`.mlb-context-switch`) is a segmented control
    like the depth chart's;
  - calm empty states (`.mlb-context-note.is-quiet`) where a member would
    have seen a bare line; the Win predictor no longer shows its error text
    to members (it goes through `Failed`, admins still see why);
  - Team rankings show a plain "—" where a stat has no number (was "—% —").

### Nov 12 (b): the player page on a phone after PickFinder's

- The owner, with PickFinder's phone page: "look how its set up for mobile i
  want it like this make sure we have the linemovment to and the depth
  seperate and the supporting stats just how they have it set up".
- Narrower than 1051px (finder-player-app.css): the chart, then his
  sections each a card of their own and always shown (Supporting stats,
  Depth charts, then the Line Movement / Prop History card in the full game
  log's place), then the research tabs as tiles (five to a row, the last
  row's stretching to share it; `.fp2-tabs-research`, the old swiped row
  `.fp2-tabs-all` is off), then the research picked. A computer is
  unchanged (the trail card is hidden there; the full game log stays).
- FinderPlayerLayout tags his sections `data-his`. WNBAPlayerPage adds
  `['trail','Line movement']` → PropTrail.jsx: Line Movement = this line's
  PrizePicks moves tonight newest first, then where it opened ("No moves
  yet" otherwise; goblin/demon lines show as they stand), from
  resource=line-history (the NBA's; rows in prop-trail.js `lineTrail`,
  tests/prop-trail.test.mjs); Prop History = his last 15 games in this stat
  against tonight's line, each Hit / Miss / Push.
- Other sports' phone pages also stack their own sections now (no trail
  card for them, so their game log stays).

### Nov 12 (a): the board's Defense rank is the player page's; brighter cells

- The owner: Trevon Brazile's Points line showed Defense 24th on the board,
  14th on his page ("it should be the defense for that stat line"). Both
  count the same way (position_table, total, season), but the league
  context (the board's) blends last season in early on (opportunity.blend)
  while the page's card (resource=dvp, season_dvp) is this season alone.
  `context.league_context(..., dvp_from=own)` (api/wnba.py passes this
  season's payload when it blended) now ranks Defense vs position from this
  season's games once every team has played one; before that the blend
  stands so no team is left unranked. Test:
  test_wnba_context `test_the_boards_defense_ranks_are_this_seasons_like_the_page`.
- "the gradient doesnt look nice on ours its like darker and less
  gradiented": cells (finder-board-app.css, computer and phone) are clear at
  the top and deepen into a vivid color at the bottom over a 2px bright edge,
  like PickFinder's: teal-green 70%+, amber 45-69%, red under 45% (by tone
  now, not the rate's own hue, which went olive), a strong rate (or a very
  weak one) filling deeper (`--r`); grey-blue when neutral; numbers near
  white with a touch of their color.

### Nov 11 (o): the Pick Builder fits in the side bar

- The owner, with the builder filling the whole rail and PickFinder's
  sitting under its menu: "i dont want a full screen builder fit it on the
  side bar".
- VortexSidebar: the rail opens to 300px (was 380) and the links stay, only
  tighter (34px rows, 26px icon tiles, at most 56% of the height, scrolling
  past that); the builder takes the space between them and the account
  footer (vortex-sidebar.css `.vortex-sidebar-builder`, 180px at least).
- PickBuilder `compact` (the rail's): a small "Pick Builder 2 of 6" heading
  with Clear N (red) and the x, the cards a touch tighter and scrolling, then
  Export (white, PrizePicks logo) and Copy link. The phone side panel keeps
  the full builder.

### Nov 11 (n): Moneyline filled, gradient cells, tidy top, phone cards, Pick Builder, Admin badge

- The owner, with PickFinder's phone list, its computer board, its Pick
  Builder and ours: "now for mobile", "why doesnt it show the moneyline",
  "the trend colors should be gradient like pickfinder", remove the props
  count / history time and the color key, "fix that top area in the finder
  because it looks super messsy and empty gaps", "make our builder better",
  and an Admin role (below).
- Moneyline: only soccer rows had `winChance`. Now `/api/board?view=
  finder-moneylines&sport=nba|nfl` (Finder tab switch) returns
  `game_predictor.finder_moneylines` → `team_chances(slate)`: each team's
  no-vig chance from DraftKings' moneyline (ESPN's book as the fallback),
  the same lines the Game Predictor uses, no paid odds. The Finder asks
  whenever a board comes in fresh (`loadFinderMoneylines`) and
  `withMoneylines` matches each row by team (aliases GSW→GS etc.) and the
  game starting within 6 hours of the row's. Tests: test_game_predictor
  `test_team_chances_for_the_finder`, tests/finder-moneylines.test.mjs.
- The meta line under the filters shows only while a league loads.
- Cells (finder-board-app.css, computer and phone): gradients dark at the
  top into the color at the bottom; the hue follows the rate itself
  (`--r` on the Heat cell: red under 30%, orange, yellow, green, teal at
  100%), the streak by its tone; L10 avg and Diff are green/red cells too.
- Top (computer): search row and filters in one panel (#0D0D0E, hairline,
  16px corners) 12px above the table; every control 40px; the filters
  stretch to fill the row, Saved and reset close it; ≤1100px they wrap.
- Phone: each prop a card — photo, name (position), the pick, the game; the
  books' over/under as a ring (`--over` on the IP span; no prices, no
  ring); Defense chip (rank "15th" with a shield) on the left, Moneyline
  chip on the right (none without a chance); a flush strip L5 L10 L15 H2H
  STRK AVG Diff SZN; the apps with prices. Sort buttons are outlined pills.
  The legacy `td:nth-child(11)::before{content:'SZN'}` in
  unified-finder.css is cancelled for the apps cell.
- Pick Builder (PickBuilder.jsx, pick-builder.css): each pick a card —
  photo + team logo, name with a team chip, line + stat, the x; prices and
  a start chip (`startChip`: "in 36 min", "in 2h 10m", amber within 3h,
  "Live"; re-read every 30s); Under | Over as full buttons (Over green,
  Under red when picked; goblin/demon still More only). Export is the white
  button with PrizePicks' logo. Unders stay allowed here (the no-Unders
  rule is the Parlay Builder's and the bot's).
- Admin badge (site_members.py `BADGES['admin']`, picked in the admin
  panel's Members tab like the others, with a hint under the badges):
  `full_access(rule)` opens every access item (sections added later too),
  `viewer_policy` clears disabledTabs/Sports/FinderSports/Sheets/
  PropsLeagues/Research and sets `comped` and `fullAccess`; the server's
  `site_controls.member_full_access` opens ADMIN_TABS (Moneylines) and
  switched-off sheets; whop billing counts it as free access; the Game
  Predictor's full record (game-record, game-prop-record) opens to them
  (`useFullAccess`). Not an admin session: `siteIsAdmin()`/`useIsAdmin()`
  stay false, so admin notes, error messages and the admin panel stay the
  admin's. Maintenance and suspension still apply; guests (temporary
  public access) never load member rules.

### Nov 11 (m): no white edges or highlight lines on the Finder

- The owner, with our Defense vs position card beside PickFinder's:
  "remove all the extra white lines on the sides and on the boxes like the
  highlights mak eit clean like pickfinders".
- prop-focus.css (every research table, site-wide): no edge down the left
  of the line's rows or the related rows; the line's row keeps its soft
  tint, related rows no tint; the Related pill is a grey fill, no outline.
- finder-player-app.css: `--fp2-sheen` without its 1px lit top line,
  `--fp2-line` fainter (.055), the research cards a single hairline (their
  border is off), and no white top highlights, white rings or white glows
  on buttons, tabs, tiles, the window picker or the chart and supporting
  bars (the colored glow under the chart bars stays).
- finder-board-app.css: no lit edges on the panel, pills, cells, pages or
  filters; outlines .05; the site's gloss sheen is off the search, the app
  picker and the filters on every screen.
- unified-finder.css (phone bar): the sport picker's outline .08 and no top
  highlight, the profile circle's ring .14, the photo star without its
  highlight.
- The site-wide gloss (gloss.css) still lights card edges on other pages;
  offered to the owner, not done unasked.

### Nov 11 (l): the Finder board finished like an app

- The owner, with PickFinder's props table and ours: "now the finder lets
  make ours look better and cleaner like pickfinder". Their layout, our
  black and white (not their colors).
- `src/finder-board-app.css`, imported last in UnifiedFinder.jsx, computer
  widths only (761px+); the phone board is unchanged. Selectors carry
  `html:root body .unified-finder.unified-finder` to win over
  finder-board.css.
- The board is one glass panel (hairline border, 16px corners, lit top
  edge): the titles in a strip, the rows, the pages in its foot as one pill.
- Rows are two lines and about 56px: name and position, then the pick
  (More/Less, line, stat) with the game after a dot. On laptops (≤1180px)
  the game takes a third line and Apps shows only the logos.
- Moneyline and Defense are outlined pills; the defense reads as a rank
  with a shield ("15th"). The ending comes from `ordinal()` in the row
  (`.finder-ord`, hidden on phones, which still say "15 of 30").
- Hit rates and the streak are flush cells with no gaps, filled in their
  color with a light along the top. A good rate fills deeper the higher it
  is (`--rate` × .34) and a bad one the lower it is; the rate is in white
  over its record.
- Filters, search and the app picker are dark glass with a hairline.
- Columns: wide screens use their own `--fb-cols` (more room for the
  player, less for Apps); laptops too.

### Nov 11 (k): his sections stacked, research kept on the device, no chart fades, "2026"

- The owner: "i dont want game log stats and depth together i want them
  seperate like pickfinder it should be depth first stats then game log at
  the bottom it should line up with the end of right side of the data and
  also fix the loading speeds ... it should be instant like the trends ...
  remove the fade animation of the team logos and stats on the trend ...
  also why does it say 2027? its 2026".
- Stacked (finder-player-app.css, 1051px+ only; a phone keeps them among
  the swiped tiles): `.fp2-his` drops its tabs and shows every section as
  its own card in reverse order (`column-reverse`: Depth, Stats, Game log
  for the NBA). The grid stretches both columns; the game log (first
  section) takes what's left (`flex: 1 1 0; contain: size; min-height:
  320px`) and scrolls inside, so the left ends with the right whenever the
  right is longer.
- Speed (src/sports/wnba/wnba-research.js): each research answer is kept
  in localStorage (`wnba-saved:v1:` + URL; under 900KB each, 2.4MB in all,
  oldest dropped, two days at most) and a page shows it at once while the
  fresh one loads (`savedAnswer`; on a failed refresh the kept one stays).
  `prefetchResearch(row)` asks for league-context, player-context, dvp and
  matchup when a Finder row is hovered, pressed or focused; the board warms
  league-context and each shown game's matchup in idle time (UnifiedFinder,
  `warmKey`). `dvpParams` / `matchupParams` keep the page's and the
  prefetch's URLs identical. The server side is unchanged: a cold instance
  still reads the stored season (and last season, for player-context) from
  KV, which is the real wait; caching computed answers in KV is the next
  step if it's still slow.
- Chart motion (trend-edge.css): only the bars grow (.42s, 18ms apart); the
  numbers, logos, dates, next game, line tag and windows have no fade. The
  player page's cards no longer rise in.
- Seasons by start year (app.js `learnSeasonStarts` / `seasonLabel` /
  `seasonKey`): when the loaded games show end-year naming (a game dated
  the year before its season's name), every season shows as the year it
  started (NBA 2027 -> "2026"), in the season tile, the Year filter and the
  filter chip. The keys stay ESPN's.

### Nov 11 (j): the player page's sections after PickFinder's

- The owner sent PickFinder's Defense vs Position, Offense vs Defense,
  Supporting Stats, Depth Charts and Similar players beside ours; asked
  which to rework: "All of them". Layout only, our colors. JSX in
  `src/sports/wnba/WNBAFinderContext.jsx`, styles at the end of
  `src/finder-player-app.css` (scoped `.fp2`):
  - Defense vs position: only the line's stat and what feeds it at first
    (`leading`, from prop-focus), "Show all N stats" for the rest (and back);
    one line a stat with the tag beside the name, a narrower bar.
  - Offense vs defense: the two teams over a row of column names (Off rank
    / Advantage / Def rank); each rank with its number in brackets beside
    it; plain rows (no boxes); glossy bars.
  - Supporting stats: the stats as words over their averages, the picked
    one underlined (one row to swipe on a phone); a tall chart (280px, 200
    on a phone) of glossy grey bars.
  - Depth charts: small polish only (already PickFinder's layout).
  - Similar players: the summary chips and a position menu on one line,
    then Player / Minutes / Result: the avatar with his team's logo, his
    name and team, "5 days ago vs NY", minutes, the result with the stat's
    short name (`STAT_SHORT`), a bar with his average marked and "Avg: x"
    under; a key at the foot. It still measures each player against his
    own average (we have no lines for those games), not a line as theirs.
- Checked in a browser at 390 and 1600 wide with made-up data (the check
  script fakes `dvp` and `player-context`'s similar players).

### Nov 11 (i): the Finder's player page finished like an app

- The owner, with PickFinder's player page beside ours: "can you make our
  design and layout like pickfinder make it nice and mobile friendly and
  make it look like a real app not just a generic website". The layout was
  already after its page (Nov 9); what read as a website was the finish.
  `src/finder-player-app.css` (new, loaded after finder-player-v2.css in
  FinderPlayerLayout.jsx, same selectors and `!important` where v2 has
  them), in our black and white (its page is the layout's reference only):
  - The header is a panel of its own, lit from behind by the team's logo
    blurred (`fp2-glow` in FinderPlayerBanner's v2 header: the team's
    colors as a glow, no color table needed), the logo faint on the far
    side (`fp2-mark`, not on a phone), the photo larger with a ring.
  - Panels: `--fp2-panel` #151517 with `--fp2-sheen` (a lit top edge fading
    down) and `--fp2-depth` (a shadow under); the cards on the right carry
    their title on a strip (`> header`); sunken boxes are `--fp2-well`.
  - Chart: bars as wide as their column (`.gl-col` up to 92px, the shell's
    50px cap off, gaps up to 10px), glossy gradients with a glow in their
    color; no grain. The two tones at the line are kept.
  - The windows (L5 ... Season): a sunken box, the picked one raised; each
    line kept on one row (a two-figure average wrapped under "Avg" on a
    computer before this).
  - Tabs: on a phone every section's tab is an icon tile in one row to
    swipe (`fp2-tabs-all` now gets `icons`; his own sections have icons:
    `log`, `stats`, `depth` in `TAB_ICONS`); the picked one raised. On a
    computer the tiles are glass, the picked one lit.
  - A phone: every panel the same width, 6px off the screen's edges.
- Every sport's player page shares the layout, so all of them get it.
  Checked in a browser at 390, 900, 1120 and 1600 wide with a made-up NBA
  player; not seen with real data or other sports.
- The admin's ranks note on the Game Predictor is back to one line (the
  source); `ranksFrom.alt` is still sent, unused.

### Nov 11 (h): the ranks' automatic source (PBPStats), and what PickFinder's numbers are

- The owner, with both cards again (defense still 16 / 15 against 17 / 14,
  prices different): "We need to figure out how to get their exact data".
- Rounds three and four of the Team ratings check: opponent-adjusted
  ratings (ours and Basketball-Reference's), points a game over the latest
  games, home / road splits and TeamRankings' tables all missed
  (Basketball-Reference and TeamRankings agree with our box-score ranks).
  PBPStats' totals (api.pbpstats.com, free, every possession counted from
  NBA.com's play-by-play) came within a place or two on all eight: CLE
  12 / 17, NY 9 / 5, WSH 24 / 16, IND 21 / 15 against PickFinder's 12 / 19,
  10 / 6, 23 / 17, 21 / 14; the teams between sit within half a point. So
  PickFinder's ranks are counted-possession ratings, almost surely NBA.com's
  own OFF_RATING / DEF_RATING. Only NBA.com's table can match exactly, and
  it only answers a home or phone connection (it timed out from GitHub
  again; cdn.nba.com's schedule file and old games' box scores didn't load
  from GitHub either, so counting from its plays there wasn't possible).
- `game_predictor.nba_counted_ratings` (new): PBPStats' Team and Opponent
  totals, points per 100 counted possessions and ranks, kept in the store
  three hours (`COUNTED_KEY`, `COUNTED_SECONDS`), the last copy standing in
  up to 36 hours when PBPStats is down. The card's order now: NBA.com's
  table from the phone relay (36 hours fresh) -> PBPStats -> the box-score
  estimate. Tests never ask PBPStats (`_no_pbpstats` in the test module).
- Round five (PBPStats through each of the last nights): no single night
  gives PickFinder's eight, so its table isn't simply a day behind (all
  games 2 of 8, through Nov 9 1, Nov 8 3, Nov 7 1). The owner's 2:42 PM
  screenshot had ours at WSH 23 / 16, IND 21 / 15 (the box scores say IND
  18th, PBPStats WSH 24th on offense), which reads like NBA.com's own table
  having come from the phone. To stop guessing, the prediction carries
  `ranksFrom` ({source: nba | counted | box, at}) and the Players tab's
  Side by side shows the admin one line saying which it is (`ranksNote`,
  `gp-ranks-from`; members never see it).
- The note read "NBA.com's own ratings, sent by your phone Nov 11, 10:00
  AM": the relay works, and the card was on NBA.com's table (WSH 108.1 /
  113.2, IND 109.9 / 113.1). Then the owner's laptop screenshots, four more
  teams each side. PickFinder that afternoon: CLE 13 / 18 (12 / 19 that
  morning: its own numbers move with no games played), NY 10 / 6, BOS 4 /
  3, TOR 9 / 15, SA 5 / 4, CHI 25 / 30, WSH 23 / 17, IND 21 / 14. Ours from
  NBA.com's 10 AM table: CLE 11 / 17, NY 9 / 5, BOS 3 / 3, TOR 8 / 14, WSH
  23 / 16, IND 21 / 15: a place or two apart, mostly ours a place better.
- `nba_official_ratings` now takes NBA.com's own rank columns
  (OFF_RATING_RANK / DEF_RATING_RANK) when it lists them for every team:
  its ratings come rounded to a tenth, and ranking those here ties teams
  NBA.com tells apart (ours gave tied teams the better place). The admin's
  note lists, for the two teams, NBA.com's listed ranks, the ranks of its
  rounded ratings and of its estimated ratings (E_OFF_RATING /
  E_DEF_RATING), to hold against PickFinder's (`ranksFrom.alt`).
- Round six of the check (sixteen ranks): season totals against each
  game's rating averaged over the games, box-score or counted possessions
  (PBPStats' game logs), sorted by how far each lands from PickFinder's.
- Prices: PickFinder shows the best price across many sportsbooks; the
  Game Predictor reads DraftKings' own free feed. The Moneylines tab
  already reads The Odds API for NFL / MLB / NHL / WNBA (ten books, a
  credit a refresh); the NBA isn't on it. Left for the owner to decide
  (credits).
- A reusable check workflow that runs a script given as its input was
  turned down by the safety check (it would run anything handed to it):
  each new test stays a fixed script in a workflow, a push each.

### Nov 11 (g): the glossy finish site-wide, in our own black and white

- The owner, after the navy sample: "I didn't want their colors I just
  want the glossy look and I want it for the whole website". The Game
  Predictor's Gloss block is back on black (`--gp-ink` #070707, neutral
  glass `--gp-glass`, white edges); team colors still glow there (lifted).
- `src/gloss.css` (new, the last shared sheet in main.jsx), the whole site:
  - Tokens: `--ace-bg` #070707 (deeper, so cards stand off it), and the
    result colors at full strength (`--ace-positive` #12E09A,
    `--ace-negative` #FF5A6A, `--ace-warning` #FFC94F).
  - Flat cards (a list by page: slip analyzer, cheat sheets, my bets, promo
    board, scout assistant, smart slip, moneylines, bot, NFL, pitcher,
    results...): `--gloss-sheen` (a bright hairline at the top, a faint
    light fading down), `--gloss-depth` (a shadow under), a lit top border.
    Cards with a shadow of their own: sheen and edge. Cards that paint
    their own gradient: only the lit top border.
  - Controls (Finder filters, search, segment rails): the sheen.
  - Buttons (`.mb-primary`, `.ss-next`, `.ace-primary`,
    `.main-menu-primary`): a light across the top over their own color.
  - Green / yellow / red numbers glow in their own color (`.nm-grade b`,
    `.nm-l10 b`, `.nm-rate-cell`, the Finder's `.finder-heat strong`), and
    the Finder's hit bars are lit with a glow.
  - The sections' own sheets load after it, so its rules lift their
    specificity with `:is(..., #gloss#gloss)` (two ids that are never on
    the page) instead of `!important`. Nothing changes a card's color,
    size or layout. To add a page's cards, put their classes in the list
    that fits (flat / own shadow / own gradient).

### Nov 11 (f): the glossy look, on the Game Predictor first

- The owner, with PickFinder's card beside ours: "look at the colors how do
  they make their colors and apps look 4k and our looks bland just grey ...
  theirs is like glossy shiny glowy ... That's how we make the web app look
  like a real app". A sample on the Game Predictor only (the "Gloss" block
  at the end of game-predictor.css), layout untouched:
  - A deep blue-black base (`--gp-ink` #060a14) with a navy light at the
    top, instead of the site's charcoal.
  - Cards are glass: `--gp-glass` (navy, lighter at the top) and
    `--gp-lift` (a lit top edge, a hairline edge, a deep shadow), instead of
    white film over grey.
  - Colors at full strength (`--gp-up` / `--gp-down` / `--gp-gold`) with a
    soft text glow; numbers white; greys cool.
  - Team colors are lifted before they glow (`--away-lit` / `--home-lit` /
    `--team-lit`: oklch relative colors, lightness at least .64, chroma
    x1.3; plain team colors where that's unsupported), so a navy team
    still shows on navy. The scoreboard carries `--away` / `--home` now.
  - Win bar and last-10 bars glossy (a light top) with a glow in their color.
- Next, if the owner likes it: the same tokens app-wide (ace-theme.css's
  `--ace-*` surfaces are charcoal by design: "PropScout is black and
  white").

### Nov 11 (e): offense and defense ranks from NBA.com, through the phone relay

- The owner: "Figure it out to match pickfidner". The Team ratings check
  (workflow, run by hand, `.github/workflows/team-ratings-check.yml`)
  ranked this season every way from ESPN's box scores against PickFinder's
  eight (CLE 12 / 19, NY 10 / 6, WSH 23 / 17, IND 21 / 14): the game's
  possessions with players' turnovers (what we had) matched 3, the best;
  team turnovers in, each team's own possessions, Basketball-Reference's
  formula and its own ratings, the last 10 or 5, the season through Nov
  5-9, preseason counted, shooting allowed and last season blended in all
  did worse. Offense lines up (ours CLE 13th sits in a three-way tie at
  113.3 with DAL and TOR); every way puts IND's defense 16th-20th, theirs
  14th. Read: PickFinder uses NBA.com's OFF_RATING / DEF_RATING, which
  count each possession from the play-by-play. stats.nba.com timed out
  from GitHub too.
- So the phone relay now also asks for NBA.com's Advanced team table
  (`nba_relay.team_ratings`, second in `tables()`; `sent_at` says when it
  came). `game_predictor.nba_official_ratings` reads it (team ids in
  `NBA_TEAM_IDS`) when sent within 36 hours (`OFFICIAL_SECONDS`), and
  `nba_model_v2`'s profile takes its ratings and ranks over the box-score
  ones; without it, the box-score ranks as before. Points a game stay ours.
- Needs the owner's phone Shortcut to run (it reads the job list, so
  nothing to change on the phone). Not yet seen arriving: check the
  Matchup card's ranks against PickFinder after the phone's next run.

### Nov 11 (d): the Matchup card's numbers checked against PickFinder's

- The owner, with PickFinder's card for CLE @ NYK beside ours: "Our data is
  just not correct". Three real faults (the card's look is untouched):
- Rest read a day high: `prediction.rest` is days since the last game
  (`predictor_nba.rest_of`; 1 = played last night), and the card printed it
  as days of rest. The NBA's now shows days off (`restOf` / `restText` in
  game-predictor-core.js): last night "Back-to-back" (red), two nights ago
  "1 day". The NFL's stays days between games. The Why tab's table too.
- Offense and defense ranks are per 100 possessions again (`ortg` / `drtg`
  from `season_numbers`, this season's own). The Nov 11 switch to points a
  game was a wrong read of PickFinder: its offense ranks had matched ours per
  100 (WAS 23rd, IND 21st); a game ranked NYK's slow offense 22nd, PickFinder
  10th. Points a game only show when there are no ratings.
- Head to head counts the last three meetings, last season's included
  (PickFinder showed 3-0 for WAS / IND with none this season, and 3-0 for
  NYK / CLE with one). `season_meetings` reads last season's stored
  schedule once (`_nba_last_meetings`, kept under `MEETINGS_KEY`);
  `nba_context(..., earlier)` puts it before this season's. Live, the card
  still read 1-0 (the owner's next screenshot): last season was stored
  before the schedule kept final scores (Oct 30), so it now falls back to
  last season's box scores (`game_meetings`), then ESPN's team schedules;
  nothing found is asked again an hour later, not on every read.
- The Game predictor check (workflow, run by hand) prints every team's
  ranks both ways, tonight's days since the last game and the meetings, from
  ESPN's box scores built in the run. Its Nov 11 run against PickFinder's two
  cards: offense ranks the same (NY 10th, WSH 23rd, IND 21st; CLE 13th vs
  12th); rest the same (CLE 1 day, NY back-to-back, WSH / IND 1 day); head to
  head the same, 3-0 both (the last three, playoffs included: NY's 2026
  sweep of CLE). Defense ranks a few places off in the packed middle (NY 3rd
  vs 6th, CLE 15th vs 19th, IND 18th vs 14th): our possessions are the
  box-score estimate, theirs likely NBA.com's own count.

### Nov 11 (c): the game page on a computer redesigned; one win chance on phones

- The owner, with a laptop screenshot: "DO NOT TOUCH THE NEW MATCHUP THING
  WE ADDED BUT REDESIGN THE REST FOR PC SEE HOW NOW WE HAVE 2 WIN %? the
  top one and the new one only change that for mobile and the redesign
  only for pc". The Matchup card (`MatchupTab`, `gp-mu-*`) is untouched.
- Phones (and any game page not beside the list): the top board hides its
  win chance while the Matchup tab is open (`showChance` in GamePage);
  nothing else changed there.
- Computers (`embedded`, 1100px+): `GameHeader` replaces the title and the
  two board rows: a scoreboard card, each team with a 58px logo (a soft
  glow in its color), name, record and home / road record, the score big
  once it's on, the status and the line (and DraftKings before the game)
  in the middle. The left column leads with Our pick (CSS order), bigger,
  with `gp-ourpick-kpis` (our chance, market, edge, price, confidence;
  `ChanceTab` gets `wide`) and "Our projected final" before a game; the
  chart is 236px tall. Styles at the end of game-predictor.css (`gp-gh-*`).
- Then, with a screenshot of the header: "but this for mobile to". The
  header is on every game page now; the old title row and the two board
  rows (`gp-board`, with their win chances) are gone. On a phone (760px or
  less) each logo sits over the team's short name, the record under it,
  the score under that once it's on, the time and line between.
- Then, with a phone screenshot of the empty row above it: "look at that
  top gap I don't want that". The back button sits beside the header card
  (`gp-page-head`, a flex row), not on a row of its own; on a phone the
  line wraps and the sportsbook line is left out to fit.
- Then, with a phone screenshot of that: "This looks super weird" (the
  button outside the card, the card narrower than the tabs under it).
  `gp-page-head` is gone: `GameHeader` takes `onBack` and puts the button
  (`gp-gh-back`) in the card's top-left corner (28px on a phone, 34px with
  room made for it on a tablet), so the card is full width again. A game
  open on a phone (`.game-predictor.is-game`) starts 10px under the safe
  area instead of the site's full clear band (`--site-status-inset`, which
  also clears iOS's blur band); the card's own top padding keeps its logos
  clear. Computers never get the button (no `onBack` beside the list).

### Nov 11 (b): a Matchup tab on every game (PickFinder's moneyline card as the reference)

- The owner, with PickFinder's moneyline game card: "i like what pickfinder
  does with moneylines look". Its layout taken as a reference only (no
  wording or branding copied); framed soft panels are fine here since the
  owner asked for PickFinder's look.
- Game page tabs: Matchup, Chance, (Live / Recap), Odds, Why, Players.
  Matchup is the first tab before a game; once it's on, Chance. On a
  laptop the right column defaults to Matchup before the game.
- `MatchupTab` (GamePredictor.jsx): our win chance split as a two-color
  bar (counts up), each side's moneyline with its implied chance, the
  teams side by side (`matchupRows`: Open → now with the move colored,
  offense and defense ranks, last 10, home / road records, rest, head to
  head this season; the better side bold), their last games as margin bars
  up and down with opponent logos and L5 / L10 averages (`recentGames`: the
  NBA's last 10 from the stored season, else ESPN's last five), and who's
  out (ppg, Out / Questionable, games missed; `outPoints` totals the points
  likely out, a questionable one at his chance to sit).
- Server: `predictor_nba` regulars carry `lastDate` / `missed`, team states
  a `recent` list (last 10 margins), injury entries `ppg`, `missed`,
  `since`, `headshot`; `nba_context` keeps this season's `meetings` per
  pair; `prediction()` passes `recent` and `meetings`. Styles `gp-mu-*`.
- Then the owner, with a screenshot of it live: "make it nicer more 4k".
  Panels with a soft lift (a fine light top edge, a deep soft shadow),
  the win chance as big team-colored numbers by each logo with a glossy
  two-color bar, price cards tinted in the team's color, every
  side-by-side row with a meter from the middle (`share` from
  `matchupRows`: rank, record or rest as 0-1; the better side in its team
  color), margin bars with a light tip on a center line, L5 / L10 as
  pills, who's out with 46px photos ringed in team colors, a soft status
  chip and the points out split by team. On a phone the out lists stack
  and the price cards drop the logo.
- Then: "add some color on the numbers also why is it so long now and the
  defesne and offesen all the rankings dont seem correct". The ranks were
  per 100 possessions (a slow team's defense ranked lower than the
  points-a-game ranks PickFinder and most sites show): `season_numbers`
  now also keeps `ppg` / `oppg` and their ranks, the NBA profile carries
  `pts` / `ptsAllowed`, and the card ranks Offense / Defense by those
  ("112.4 a game", "114 allowed"); the Why tab's per-100 numbers stay.
  Colors: a rank's top third green, middle gold, bottom red; a record's
  60%+ green, 40% or less red; a back-to-back red; the line's move green
  or red. Shorter: no meters, compact striped rows, smaller panels and
  chart, who's out only players scoring 2+ a game or in the rotation,
  three a side, names as "T. Haliburton", two columns on a phone too.

### Nov 11: live games disappeared from the list after midnight Eastern

- The owner, with a screenshot starting at "Tomorrow": "why did the live
  games go away?". `slate()` read the NBA's today and tomorrow by the US
  East date (`_us_day`, UTC-5), so at midnight Eastern it jumped to the next
  day and a West Coast game still on dropped out; the list only shows live
  games that are in the slate (`liveFirst`).
- Now the NBA slate also reads yesterday until 6 AM Eastern (the same rule
  as `game_live.live_list`); finished games still drop out. Its cache key
  carries the days read. Test: `test_a_late_game_still_on_after_midnight_in_the_east_stays_in_the_list`.

### Nov 9 (d): parlays between the two sports (moneyline Generator)

- The owner: "i want the generator to have an option to give me a parlay
  between the 2 sports". The League choice (NBA / NFL / NBA + NFL) was a
  menu pill; it's now a switch at the top of the moneyline Generator.
- `parlays(board, {mixed: true})` (game-predictor-core.js) keeps only
  parlays with a leg from every league on the board (none when there's one
  league); games are keyed by league + id now.
- With NBA + NFL, a league with no playable games on the picked day (the
  NFL most days) brings its next games (`game-board` without a day), with a
  note saying so ("No NFL games today: its legs are from its next games").
  Leg chips show the league, and the day when the legs aren't all on one;
  the value picks show the day and time.

### Nov 9: Game Predictor polish; no small bars

- The owner: "a better nicer layout ... more clean nice buttons and visuals",
  and remove "the little bars above the live feed" (Momentum, gone) and "the
  bars that show in the history" (GameRecord DayChart, gone). The look is
  CSS at the end of src/game-predictor.css: pill tab switches, the scoreboard
  as one card with each team's color down its side, sections as soft cards,
  team-tinted pick buttons, game rows as cards.
- Then History: "get straight to the point of our record not all this extra
  stuff". GameRecord shows one record card (record, %, units, picks since,
  still to play) and the picks (each: the call, day and score, units won or
  lost); the last 7 / 30 days, favorite/underdog, by-confidence, by-strength,
  by-stat, by-grade, by-sport and the posted record are gone.

### Nov 9: Finder board and player page after PickFinder's layout

- The owner, with PickFinder's props table and player page: "i want this
  layout" (both). Computer board (finder-board.css, last block): the line
  under the player; Apps (each app's O/U), Moneyline (team win chance),
  Defense, IP (a book's over/under odds with the margin out), Avg L10, Diff,
  then L5 L10 L15 H2H, Streak and Season as filled green/amber/red cells.
  The new cells are the last children of each row (the phone layout places
  cells by nth-child) and `order` lays them out on a computer. Player page:
  the research tabs are icon tiles on a computer (FinderPlayerLayout Tabs
  `icons`), the basketball win predictor is a ring again (the owner asked
  for the bar on Oct 30; this layout has the ring). The odds cards row was
  already there. The Finder hides the site background photo (styles.css).
- Then: "wheres like the border on the trends and stuff". From 761px up
  (finder-player-v2.css, "Framed panels" block) each part is a framed card
  (#141414, 1px white-8.5% line, 14-18px corners): the odds cards, the stat
  tabs as a row of pills, the chart (a `.gamelog-modal::before` drawn behind
  grid rows bet-start / summary-end, the phone's trick, with the modal padded
  by --fp2-pad), his Game log / Stats / Depth, the research tiles (all seven
  on one row) and every card on the right. 1051-1320px puts the windows
  strip under the filters (the left column is too slim beside them). The
  phone keeps its own panel.
- Then, with PickFinder's board: the hit-rate cells "should be nice and
  gradient". On a computer the L5-Season and Streak cells are dark at the
  top, fading into their color (--heat RGB per tone) over a 2px edge, the
  rate in that color (finder-board.css, the "hit rates and the streak" rules).

### Nov 9: Generator moneylines open on Most likely, every game listed

- The owner: "I want it to be on most likely on default and it should show
  all the games coming up and show the % our model has them as". The
  Generator's moneyline Order starts on Most likely (was Best value). Under
  the top pick, "Every game {day}" lists each game that day (both leagues
  with NBA + NFL), our model's side and its chance, most likely first
  (game-predictor-core `gamePicks`); a game still waiting on its moneyline is
  in it with "No line yet" (the parlays still take priced games only, via
  boardLegs). Best value keeps its own list.

### Nov 9: History follows the pick up to tip-off (hourly record timer)

- The owner: "if any lines switch for the predictor and it changes its
  prediction make sure it changes in the history aswell". `remember` already
  replaced a game's entry whenever side, chance, market, price or confidence
  changed while the game was still to start; the record only missed changes
  between writes (board reads while the page is open, timer at 16:50 and
  22:50 UTC). vercel.json now runs `predictor-cron&step=record` every hour at
  :50 from 16:50 to 02:50 UTC (11:50 AM-9:50 PM Eastern), each its own
  once-a-day entry (`&run=HHMM` keeps the paths apart; the Hobby plan takes
  one run a day per entry and may fire any time in that hour). The timer
  reads the Eastern date (`_us_day`), so the runs after midnight UTC still
  read that night's games. A pick saved by the admin is replaced by the live
  pick the same way until tip-off.

### Nov 9: Game Predictor counts day-to-day players at their chance to sit

- The owner, on MEM @ TOR (TOR 74% with Barnes and Quickley day-to-day,
  Leonard out): "kinda concerning". Leonard was right (0.1: he'd missed 7 of
  9, so TOR's ratings already lack him). Day-to-day players counted as
  playing. Now predictor_nba.miss_chance: doubtful 75%, questionable / GTD 50%,
  probable 10%, plain day-to-day 40% (from ESPN's status, fantasy code and
  note; no injury-report history to fit them on). Each counts at value x that
  chance in the margin; scenarios carry chance, ifOut, ifIn; "Who's out" names
  them with "(N% to sit)"; the page's injury rows say "N% to sit".
  game_predictor._sit_warnings adds a Check first line when a team's
  day-to-day players are worth 1.5+ points together: the pick's chance if they
  all sit and if they all play.
- Tested and NOT shipped: pulling an early-season player's value toward his
  last-season Game Score a minute instead of toward 0. Walk-forward backtest
  (validation 2025-26 before Jan 15): MAE 10.834 -> 10.850, early games
  10.466 -> 10.484, logloss and test the same; the injury weight drops
  0.210 -> 0.166 to make up for it. No gain, so values stay as they were.

### Nov 9: History's record is live picks only

- The owner: the record said 139 NBA games "since Oct 20" — "thats not true ive
  only had this like 3 days". game_record.fill replays past games (marked
  `filled`) and summary_of counted them with the live picks. Now the record,
  the day-by-day, splits and the pick list are live picks only; the replay is
  summed apart (`record.replay`) but not shown on the page at all (the owner:
  "it still shows 93-46"; src/GameRecord.jsx).
- Then: "i wanted it to use my history as the record". game_record.from_history
  (on every read) adds the admin's saved picks and the site-wide predictions
  kept Nov 5-6 (krazy_data:predictor:v1|v2:history) as real entries, when made
  before tip-off; they replace a replay for the same game.

### Oct 27: phone dock like YouTube's new one

- The owner sent YouTube's new floating dock: "I want a nice dock like
  this". `src/MobileNavigation.jsx` + the dock block in `src/mobile-app.css`:
  icons only (the names stay for screen readers, `.mobile-sr-only`), a
  glass capsule (light tint .46, blur 20px, a thin light rim, soft
  shadow), and a lighter pill behind the current tab that slides with a
  small spring when the tab changes (`use-ink.js`, which now takes a
  selector: `[aria-current=page]` here). My Slip's count is a red badge.
  Same five slots and the same hide-on-scroll as before. Headless
  Chromium here doesn't render the blur reliably; phones do.
- Then: "I want the bar to be glass like the yt one and thin like it not a
  plastic foggy look". Now 54px tall (was 64), 4px inset, almost no tint
  (rgba .16) with a light blur (5px, saturate 175%, brightness .92), a
  bright rim and a soft sheen gradient across the top; icons 25px with a
  faint drop shadow so they read over any content. Keep it clear glass:
  more tint or blur is what made it look foggy.

### Nov 9 (c): the Game Predictor on a laptop

- The owner, with laptop screenshots of the games list and a game page:
  "we need to make this better for laptop its just to empty and same for
  the inside" (both were the phone's single 780px column).
- `useMedia(query)` in GamePredictor.jsx; `WIDE` (1100px+) and `WIDER`
  (1380px+). On WIDE, Predict is `.gp-split`: the list (320-380px) on the
  left, the picked game on the right in `.gp-detail` (a soft surface in its
  two teams' colors, the page background contained in it). Opening a game
  there picks it in place (no history entry, no scroll); the first live
  game, else the next to start, is picked on its own. The picked row has a
  soft fill. The live list keeps polling while a game is open. The page
  container widens to 1480px (`#panel-predictor:has(.game-predictor.is-wide)`)
  for Predict only; Generator and History stay the phone column.
- `GamePage` takes `embedded` (no back button; header left-aligned, bigger)
  and on WIDER splits (`is-split`): Chance on the left always, the other
  tabs on the right with their own tab bar (Live / Recap first when the
  game is on or over, else Why). Narrower or on a phone it's as before.

### Nov 9 (b): the admin's record in History (moneylines and props)

- The owner: "Is there any way to see our full record for the props and
  moneylines and can we get the past ones? I want to be able to see the
  overall record for admin only tho so for admin just automatically put it
  in history".
- Before: no predictions were kept, only the picks members save; the prop
  generator's picks weren't kept at all.
- Moneylines, `game_record.py` (new): one hash per league and season
  (`game-predictor:record:v1:{sport}:{season}`, field = ESPN event id).
  `remember` runs inside `game_predictor.board()`'s load (every board read)
  and the new timer step (v2-admin `predictor-cron&step=record`, crons
  16:50 and 22:50 UTC in vercel.json: `timer` = today's board, settle,
  a 15 s fill step): each game still to start keeps its latest pick (side,
  our chance, market's no-vig chance, moneyline, confidence, pickedBy).
  `settle_due` uses `gp._finals` + `gp.settle` (units at the moneyline).
  `fill` = the season so far: `past_games` (NBA from the stored season,
  `predictor_nba.games_of`, before today; NFL from ESPN's scoreboard week
  by week), oldest date first, the model built as of 2 h before each game
  (`_nba_v2(before)` / `_nfl_v2(before)` only read games before that date),
  `prediction()` on ESPN's summary (`summary_game`, split out of
  `_summary`), settled from the final. Marked `filled` (a game nothing can
  call is kept as `skipped`, not tried again or counted). `summary_of`:
  overall, last 7 / 30 days, took the market's favorite vs the underdog,
  by confidence, day by day.
- Props, `slip_ledger.py`: `GEN = "gen:"` hashes a day (kept 400 days,
  from `GEN_START` 2026-11-09). The generator page posts its calls
  (`game-prop-plays`: plays and passes on games 10+ min away, again only
  when they change; `_gen_pick` takes NBA Overs on regular main-stat lines
  within 40 h). A kept play takes newer reads until its game; a pass after
  a play marks it `dropped` (not counted). Settled by `tick()` (and on
  read). `generator_record`: overall, by strength, by stat, days, latest.
  The Props tab's own top picks (ledger `board` source: Elite / Strong /
  Lean Overs on regular lines) are summed up a day at a time
  (`archive_board_days`, 3 days a tick, days 2-39 back, `boardday:` keys
  kept 800 days) so they outlive the ledger's 40 days; `board_record` sums
  them by tier and sport. The posted record (Results page) is
  `slip_ledger.record()`.
- API (api/prediction.py): GET `game-record` (sport) and `game-prop-record`
  are admin only (`admin_auth.is_admin_request`); POST `game-record-fill`
  ({sport}, admin) and `game-prop-plays` (anyone signed in to the section:
  a member could post made-up plays; low risk, noted here).
- Page: History shows the admin `GameRecord.jsx` (+ `game-record.css`,
  `game-record-core.js`) above "Your saved picks": Moneylines / Props
  switch. Moneylines for the league picked at the top: the record, units,
  last 7 / 30, a day-by-day chart (wins up, losses down, tap a day), the
  favorite / underdog and confidence splits, every pick. While past games
  are missing it fills them in a step at a time ("Filling in the season so
  far: N games to go"). Props: the generator's record (empty until its
  first plays settle), the Props tab's top picks, the posted record.
  `Segmented` moved to gp-parts.jsx.
- The check workflow has a step replaying last weeks' NFL finals and
  printing whether finished NBA games keep their line in ESPN's summary.
  Not yet seen on the live site: the first fill (NBA about 150 games, NFL
  about 140) runs when the admin opens History, or a step per timer run.

### Nov 9: the prop generator reads each game and makes the call

- The owner, on the Nov 8 (g) boards: "I feel those aren't confident
  enough and aren't using the correct data it should think more human less
  robot and actually make decisions that may happen in the game using real
  raw data to support it".
- What was missing: the board pass (`propGrades`) never saw tonight's
  injury report for the prop model (only the matchup score did, and for a
  starter it leaves his own team's absences out), nor his splits with and
  without a teammate (the strongest read in the backtest), nor who's back.
- `src/prop-gameread.js` (new). `deepCandidates(strict, loose, league)`:
  the board's best 16 (`generateProps`), plus up to 6 regulars from a team
  with a 24+ minute player likely out tonight (`generateProps(..., {strict:
  false})`, since PrizePicks moves those lines and his record at the new
  number understates him). For each: `tonightGame(row, league)` builds his
  game from `league.tonight` (ESPN report, a GTD code read as a game-time
  decision; spread and total), `teammateSplits` takes his with / without
  splits from the player-context, then `gradeLeg` again with the game in
  (prop model reads the splits; the news caps a questionable player).
- `readGame(item, league, context)` gives the projection (`read.projection`,
  now also kept on board grades as `projection`), minutes (`model.usage`),
  `beats` (each `{key, title, text, side: for/against/info, weight,
  short}`, every one from his games or tonight's reports): his status;
  who's out (his average without them and with them, how often over);
  who's back (`backTonight` + split; under the line with him is a pass);
  their side's outs (`outTonight`); his minutes (last five, his games at
  tonight's minutes or more, the trend); the game line (points his team
  should score vs its usual `teamStats.off.pts`, this season's when 5+
  games); blowout risk (spread 8+, chance of a 15+ margin, margin SD 12.5)
  or a close game (4.5 or less); pace (both teams' possessions vs league);
  their defense (the matchup score's position / defense / recent reads);
  players like him against them (player-context `similar`); his form and
  streak; the line vs his season average; head to head; home / away; rest
  (`league.rest`, back-to-backs). `scenariosOf`: close / his team pulls
  away / they do, from the spread, starters 86% of their minutes in a
  blowout (bench 112%), the three averaging to tonight's minutes.
- The call: a pass (with its reason) if he's out or doubtful, a teammate
  back puts him under the line, the model with the news in is under 52%,
  our number isn't 3% over the line, a starter in a likely blowout (35%+)
  would be under, or confidence is under 56. Confidence: model (50% to
  60%), projection room (16% = full), record, the case (share of the
  weight for it), matchup at 30/25/20/15/10. Best bet 78+, Strong play 68+,
  Play. `summaryOf` writes the read: our number and minutes, the top
  reasons, the worry.
- Page (`PropGenerator.jsx`): loads each candidate's player-context (4 at
  a time, 9 s each, kept for the visit) and tonight's reports; a "Reading
  tonight's games" bar meanwhile (12 s at most, then it reads without
  what's missing). Best play: strength word, Confidence ring, our number
  on a line with his last 10 as dots (slides out from the line), the read,
  His games (Last 10 bars / By minutes scatter, tap for the nearest game),
  How the game could go (three rows: chance, minutes, his number, check or
  cross), The case (green for, red against, plain info). More plays (rows
  show the confidence and "34.5 proj"), then "We passed on" behind a
  button (each with its reason), then slips from the plays. Order: best,
  most over the line, chance, matchup, form. `analysisOf` and the old
  Signals / Why panel are gone.
- Checked with made-up rows and contexts in the browser (Playwright, the
  board seeded into IndexedDB, player-context and tonight answered by the
  script). Not yet on a real board: the first real night may show few
  plays if the model's held-back chances sit near 52%; `CALL` and
  `CONFIDENCE` in prop-gameread.js are the knobs.

### Nov 8 (g): the prop generator, better picks and a page to explore

- The owner, on the live board ("Precious Achiuwa Over 7.5 points 55%",
  "Saddiq Bey Over 1.5 3-pointers", "Wiggins Over 1.5 assists"): "is this
  really the best we can do and i want a nicer look and more options to see
  data ... cool animations and transitions and visual effects that dont
  look ai or robotic".
- Picks (`prop-generator.js`): `MIN_LINE` per stat (points 11.5, rebounds
  4.5, assists 3.5, P+R / P+A 14.5, PRA 19.5, 3PM 2.5); his record at the
  line blended (`formRate`: L10 35%, L20 25%, season 40%, each pulled toward
  50/50 by 3 games) must be 55%+ and his L10 average over the line;
  `signalsOf` turns the model (62%+ = 100), the record (75%+ = 100), the
  matchup (90+ = 100) and the average's room over the line (20% = 100) into
  0-100 reads and a Confidence (35/30/20/15). Ranked by confidence (3PM -3).
  Items carry `confidence`, `signals`, `form`, `average`, `games` (last 10).
- Page moved to `src/PropGenerator.jsx` + `src/prop-generator.css` (`pg-`
  classes); shared bits (Shimmer, Empty, Section, ChipMenu) to
  `src/gp-parts.jsx`. A stat strip (All / Points / Rebounds / Assists / PRA
  / P+R / P+A / 3PM, sliding pill), Order (best picks, highest chance, best
  matchup, hottest form, most room) and Game menus. The best pick: photo,
  Over line, game / role / minutes, a Confidence ring that fills and counts
  up, his last 10 as bars against the dashed line (dotted average, legend
  under), the four reads as bars, "Why we like it" (open), Save to slip.
  The rest: a row each with his last 10 in mini bars and the confidence
  (and "55% chance"), growing open (grid-rows transition) to the chart,
  reads, reasons and Save. Slips (positive value only) under All / All games.
- Fixed in passing: the first version's `.gp-why` rules restyled the game
  page's Players-tab notes (same class); the generator's list is
  `pg-whylist` now and the Players tab's `.gp-why` is its own again.

### Nov 8 (f): an NBA prop generator; the moneyline Generator restyled

- The owner: "I want to do more cool things like the moneyline predictor
  maybe for props tho like a prop generator that does a full analysis
  rmemver our mlb props that would generate good props that's what I want
  to but for nba and I also want to make the moneyline generator look
  nicer". (MLB's props are the bot's board: tier, Vortex Score, L10, EV,
  matchup, app.js renderBotBoard.)
- The Generator tab has a switch at the top: Moneylines / NBA props
  (`GEN_KINDS`, remembered as `game-predictor-gen`). Inside the Game
  Predictor section, so no new Admin switch.
- `src/prop-generator.js`: `generateProps(rows, league)` reads tonight's NBA
  board the Props tab keeps warm (`nba-props-data.js`), grades each line with
  `propGrades` (the prop model's over chance vs 50%, tier) and
  `spreadScores` (0-100 matchup and its reads); keeps regular Overs, Elite /
  Strong / Lean with an edge, games 10+ min away, one line a player, ranked
  tier, then edge, then matchup. `analysisOf(item)`: The model (chance, points
  better than even, what a PrizePicks slip needs), His form (L10 / season,
  his L10 average against the line), The matchup (score and its three
  biggest reads), Tonight's game (blowout tag). `bestSlips(items)`: the best
  2-6 pick slip from the top 12 at Power payouts (3/6/10/20/37.5x), two legs
  a game at most, every leg hitting taken as independent; the page shows
  only slips with positive value (else a line saying none pays tonight).
- Page (`PropGenerator`): "Best prop tonight" card (photo, Over line, chance,
  our model vs even bar, Edge / Matchup / Last 10 / Season, the analysis,
  Save to slip), "More props worth playing" (tap for the game, L5/L10/L20/
  season and the analysis, Save to slip), "Best slips tonight" (payout,
  chance to hit, value, legs as chips). Learning (learning.js) is loaded as
  the Props tab does.
- Moneylines restyled: the top card in the picked team's colors (gradient
  and glow), a bar of our model's chance with the market's as a tick
  (`VersusBar`), Edge / Value / Price under it; value picks carry the same
  small bar; parlays' legs as team chips (`LegChips`).
- Then the owner: "these are bad props tho like its going for bench players
  and i want like points PRA PA PR assist rebounds things like that and
  less blocks steal". Now only `MAIN_MARKETS` (points, rebounds, assists,
  P+R, P+A, PRA) and 3-pointers (-3 in the ranking); blocks and steals out.
  Only the heart of the rotation (`rotationRegular`, `MINUTES`): 28+ minutes
  a game over his last 10 (game log `usage`), or a starter (`lineupRole`) on
  22+, or 26+ when the rotation doesn't list him. The analysis adds "His
  role" (starter / bench text, minutes); the page shows "Starter · 34 min".
- Browser check: the props board seeded into the device cache
  (IndexedDB krazy-finder/boards 'nba' and 'nba:league-context' with the
  test fixture league); rows need `apps` or the Finder (same cache) throws.

### Nov 8 (e): the model decides the pick; the Generator leads with best value

- The owner: "I feel like the model is just giving us the low odds ones
  like -200 ... I wanna know that it's actually finding the edge and not
  just going for what the market is favoring", then "I want the model to be
  the deciding factor not just what the market says in that case I can just
  go to draft kings and pick all the -200". It was so: the pick was the
  blend (NBA 75% line + 25% ours, NFL 90/10), and the Generator ranked by
  chance to win.
- `MODEL_PICKS = {"nba": True, "nfl": True}` (game_predictor.py): when our
  model rated the game, `prediction()`'s winner / chance / margin / score
  are our model's (its margin over the line's total, the closer total);
  `pickedBy` "model" (else "blend" / "line"). `predictions.blend` stays (Odds
  tab's second opinion). `ev.pick` = ev at the pick's chance (ours), and
  `ev.best` from it; confidence from it. `board_game` carries `market` (the
  no-vig chances) and the pick's ev. The story, the pick block, saved
  picks' chance, all follow. Backtest: NBA ours alone 74% of winners vs
  the line's 73% (fine); NFL ours 63% vs 66% (weaker: set False to put the
  NFL back on the blend). The "ours vs line 7+ apart" high warning still
  holds a game out of the board.
- Generator: Order "Best value" first and the default (`valuePicks`: each
  side our model gives a better chance than the market, 0.5 pt+, positive
  value, best one a game, by a dollar's average return). The top card says
  "Best value today" with Our model / The market / Edge (+14 pts) / Value;
  "More value picks" show "+9 pts" by the price. No value pick: a line says
  the model agrees with the market, then the most likely. Parlays by payout
  now stay within 3x the payout asked for (value order put 42x long shots
  first). Game page "Our pick": "Market 68% · +4 pts · High confidence".
- Not built yet (offered): a History "Model vs market" panel (record and
  profit where the model disagreed with the line, against betting every
  favorite) to show whether the edge is real.

### Nov 8 (d): NBA live feed from NBA.com's own live data

- The owner, on HOU @ PHX in the 2nd: "The live feed is super slow still
  shows kd rebound". ESPN's summary had its clock at 0:54.4 and its newest
  play at 1:21 in the same answer: ESPN's play-by-play trails its own
  clock (and the TV). Our API already sends no-store.
- `nba_live.py` (new): cdn.nba.com/static/json/liveData (NBA.com's game
  pages' feed: todaysScoreboard, playbyplay_{id}, boxscore_{id}), read every
  2 s (the board every 5). Matched to ESPN's game by tricodes (`TRICODES`:
  GS/GSW, NY/NYK, SA/SAS, NO/NOP, UTAH/UTA, WSH/WAS). If it doesn't
  answer, it's left alone 2 minutes and ESPN stands in. This isn't
  stats.nba.com (the phone relay's).
- `chart()` for an NBA game on now: the last play, the run, the quarter
  scores, the top players and the props' box score from NBA.com
  (`game_live.extras(..., fast)`), the score and clock too ("0:31.2 -
  2nd", ESPN's form); `liveSource` says which. The win chance line, swings
  and stretches stay ESPN's (NBA.com has no win chance). The list and the
  History tab's live rows take NBA.com's score / clock / state
  (`game_live.with_nba_scores`). A live game page now reads every 3 s.
- The GitHub check has a step comparing both on games on now (ESPN's clock
  and last play, its cache headers, NBA.com's, the chart's source).
- First live check (run 42441732261): NBA.com turned GitHub's runner away
  at once (0 games in 0.16 s), so it may turn Vercel away too (then the
  chart says `liveSource: "espn"`). ESPN: its summary is cached 2-6 s
  (max-age); its last play was 0, 0 and 17 s behind its own clock on three
  games: the lag is ESPN's logging.
- So the phone reads NBA.com itself when the server couldn't
  (`src/nba-live.js`, `useNbaLive` in GamePredictor.jsx): an NBA game on now
  whose chart says `liveSource: "espn"` gets NBA.com's play-by-play and box
  score every 3 s, laid over the chart (`withNbaLive`: score, clock, last
  play, run, quarters, top players, each prop's count by its page name; the
  win chance line stays ESPN's). The games list / History take NBA.com's
  scoreboard from the phone too (`liveWithScores`). A 403 or a blocked
  cross-site read switches it off for the visit. No CSP on the site, so the
  fetch is allowed; it still needs NBA.com to allow other sites to read it
  (not confirmed from here).
- Then (the owner: "The live feed is super slow I want it to be instant",
  sent as that deploy finished): the phone reads NBA.com for every NBA game
  on now (not only when the server is on ESPN), every 2 s, asking whether
  the file changed (`cache: 'no-cache'`, so an unchanged one is a few
  bytes); off for the visit only after three misses in a row (a 403 counts
  three). The server's ESPN summary read carries `_=<seconds>` to skip
  ESPN's 2-6 s cache. nba_relay.py's notes: stats.nba.com turned away
  Vercel, GitHub and Cloudflare (Oct 21), so no server of ours is likely to
  reach cdn.nba.com either; the phone is the way. If it's still slow on the
  owner's phone, NBA.com isn't letting other sites read its feed, and the
  feed stays ESPN's (its logging lag can't be helped).

### Nov 8 (c): the History tab redone; live fixes from the real-data check

- The owner, with the History tab: "Now how can we make this look better".
  It had the record twice (header and tab), a grey dot per row with a tiny
  logo, "1 unit" on every row, a grey x circle on every pending pick, and
  picks on now that looked like they hadn't started.
- Now (`HistoryView` / `PickRow`, `historyGroups`, `pickScoreText`,
  `dayText` in game-predictor-core.js): the record in one row (Record ·
  Profit · Units, thin rules between; the header shows the tagline on this
  tab instead), then Live (the score from the pick's side, the time left,
  "Up 6" / "Down 2" and its chance now; "Won" / "Lost" once final, before
  it's settled), Upcoming (soonest first; stake and to-win, or our chance;
  a plain x to take it back), Settled (a small check / x on the logo, the
  day and final score, what it paid). Live data from the same
  `action=game-live` read as the games list (polled while the History tab
  shows picks that have started).
- A pick can no longer be taken back once its game starts:
  `remove_pick(..., now)` keeps it (a losing pick deleted mid-game would
  have cleaned up the record), and the x shows on upcoming picks only.
- Real-data check of the live parts (run 42440551466, OKC-ATL and a
  JAX-BAL final): game clock, last play, quarters, leaders and the live
  list right; NBA stretches added up to the final exactly. Two fixes:
  `swings` walked ESPN's win probability list, which isn't in play order
  (a substitution came out as a 17% swing): now the plays in order, as
  `game_clock_series` too; `momentum` counted a score ESPN showed and then
  corrected (NFL 34 for a final 33): now each stretch is the score at its
  end less the score at its start. Props couldn't be seen (no KV store in
  the check).

### Nov 8 (b): live games, all seven ideas (feed, props, pick, swings, stretches, alerts, list)

- The owner, offered seven ideas for live games after the game-clock chart
  (a live feed, a live prop tracker, how our pick is doing, biggest swings,
  a momentum strip, close-game alerts, a live list view): "Yes add all".
- Server: `game_live.py` (new), all from the ESPN summary the chart already
  reads every 3 s. `game_predictor.chart` adds `feed` (last play {text,
  when, side}, `run` {side, points}: unanswered points, NBA 7+ / NFL 10+;
  `quarters` from the linescores; `leaders`: NBA top two scorers, NFL top
  passer / rusher / receiver; `lead`: each team's biggest lead), `swings`
  (the 2-3 plays that moved ESPN's chance most, 5%+, 90 s / 150 s apart;
  the final buzzer's jump to 0/100% left out), `momentum` (points each team
  scored per stretch: NBA 3 min, OT 2.5; NFL 5 min) and `props`. Each part
  stands alone: one failing is null, the chart still answers.
- Props: the lines come down at tip-off, so they come from
  `line_archive.lines_on` (the last number each NBA/NFL line had before its
  game, kept by game day; read every 2 minutes), matched to the box score
  by name without Jr./III (`person_key`). NBA stats from the box score's
  keys (as wnba/league.py), NFL from `nfl/preseason._read_group`. Stat
  names: `NBA_PROPS` (incl. PrizePicks' fantasy score: pts 1, reb 1.2, ast
  1.5, blk/stl 3, TO -1), `NFL_PROPS` via `nfl/markets.market_for`. NFL
  players show once they're in the box score (ESPN leaves out a receiver
  with no catch yet).
- `action=game-live` (`game_live.live_list`): the scoreboard every 15 s
  (NBA: yesterday's too until 6 am ET, for late tips) and each game on now's
  chance line cut to ~40 points.
- Page: the Chance tab in a game: one alert line at the top
  (`liveAlert`: within 5 (NFL one score) in the last 5:00 of the 4th/OT; a
  comeback from 15+ (NFL 14+) to within 5/7; the pregame underdog (market
  under 40%) ahead from Q2; after the game, an upset), swing rings on the
  chart (tap: the play and how much it moved), the stretches strip under the
  chart (home above the line, away below), the last play and the run under
  it, and "Our pick, live": "72% before the game → 48% now", "Down 6"
  (`pickStatus`; final: "Won 112-104"). A new tab after Chance, "Live" ("Recap"
  after): score by quarter, top players, biggest swings, player props (count
  / line, a bar, "Needs 3" / "Hit" / "Missed" / "Push"; the first eight,
  then "Show all"). The list: "Live now" at the top (`liveFirst`), each with
  both scores, the time left and a sparkline of the team ahead's chance.
- Checked on made-up data (Playwright, phone): list, Chance, swing tip,
  Live tab, no sideways scroll, no errors. The GitHub check now prints the
  feed, swings, stretches against the final score, the box score and the
  live list for a real finished game. Not yet seen live: a real in-game
  feed and props with real archived lines (the check has no KV store).

### Nov 8: live games on the game's own clock; pregame prices say so

- The owner, with a live HOU @ PHX page: "How could we make this better for
  live games?" Offered: a game-clock chart, a live feed (last play, runs,
  quarter scores, top scorers), a live prop tracker, "how our pick is
  doing". Picked: the game-clock chart. Also fixed unasked: the price
  buttons showed the pregame line (HOU 70¢ -264) next to a live 53%.
- `game_clock_series(sport, summary)`: each ESPN win-probability point at
  its play's time into the game (`game_elapsed`: NBA quarters 720 s, OT 300;
  NFL 900 / 600; from each play's period and clock, NBA `plays`, NFL
  `drives`), the game's length (grows with each overtime), the periods
  (Q1-Q4, OT / OT2...) and the time now. On the chart as `chart.clock`.
- `TwoLineChart` in a game with a clock: x runs 0 to the game's length, a
  dashed line between quarters, their names under the chart (the one being
  played in white), the line stops where the game is (`chartPath` takes
  `toEnd: false`), the dots and the team labels there; a touch reads
  "Q2 4:00 left" (`gameClockText`). Without a clock (no play times), as
  before on clock time.
- Prices in a game: `with_dk` marks `inPlay` from DraftKings' event status
  (`parse_dk` "live": STARTED / LIVE / IN_PROGRESS, not yet seen on a live
  game), the chart's `now.priceLive`. Not in-play: the buttons read
  "Pregame -264" with no cents. The GitHub check prints a finished game's
  game-clock series.
- Shipped as 23ced04 (deployed). Its GitHub check failed on a bad indent in
  the new game-clock print (the workflow only, not the site). Fixed and
  committed, but not pushed: per CLAUDE.md, it goes out with the next site
  change. After that push, run the check and read the "game clock:" lines
  (NBA and NFL finals: points, length 2880 / 3600, Q1-Q4). Real ESPN plays
  were already seen to carry `period.number` and `clock.displayValue`.

### Nov 7: the Why tab's analyst write-up (worked-out pick + Groq sections, checked)

- The owner: "On the write up part I want better detail tho like are the
  suns struggling etc", with a full brief for a professional NBA moneyline
  analysis (the pick block, why, the matchup that matters, what could go
  wrong, injuries, moneyline value, final verdict; only the app's data, no
  invented numbers, value separate from the likely winner, NO BETTING EDGE
  when there is none). The brief is `ANALYST_BRIEF` in game_predictor.py.
- New data (NBA): `team_profiles` (in `nba_context`, from the stored
  season's box scores): per team, the season's and the last 10 games'
  points scored / allowed per 100, possessions a game and the four factors
  both ways (eFG%, turnovers per possession, offensive rebound share, free
  throws per shot, three-point share and %), league ranks for the season,
  the last 10's record and margin, the last 5 results. `nba_model_v2` adds
  `profiles`, `adjusted` (the model's schedule-adjusted ratings) and
  `boxScoresThrough`; `prediction` passes them on with `homeInfo` and
  `possessions`.
- `pick_block(made)`: the numbers, never the model's: winner, score, model
  chance, the moneyline, implied chance with and without the vig, edge
  (model less no-vig), expected return on $1 at the price (and the
  underdog's), verdict (> +2% Positive value, within ±2% Fairly priced,
  below Negative value, no price Insufficient data).
- `analysis_facts` -> `write_analysis` (Groq through slip_reader._ask, JSON
  with why / matchup / risk / injuries / value / verdict) ->
  `unverified_numbers`: any write-up quoting more than 2 numbers the facts
  don't hold (small counts and years aside) is thrown away. `analysis()`
  keeps it 30 min per game and facts digest (store + memory);
  GET action=game-analysis. NFL: the pick only (the plain write-up stays).
- The plain write-up (`story`) gained a "Form" point (`_form_line`): the
  last 10's record and margin and its net rating against the season's, and
  which end changed ("are the Suns struggling").
- Page: the Why tab loads the analysis when first opened ("Writing the
  analysis…"): THE PICK as rows with the verdict, then the six sections;
  without sections, the plain write-up. Not seen live yet: Groq's answer
  (GROQ_API_KEY is in Vercel only); sections on an NBA game's Why tab mean
  Groq wrote and passed the check, the plain write-up means it didn't.

### Nov 7: the Game Predictor's Generator controls, cleaner

- The owner, with the Generator tab: "Make this look cleaner". It was
  four rows: big two-line day tiles, two segmented controls (league,
  order), a Payout / Legs switch and its chips.
- Now two rows: the days as one line of words ("Today", "Tomorrow",
  "Sun 8"; `dayName`) on a gliding soft pill, then three small pills
  (`ChipMenu`): league (NBA / NFL / NBA + NFL), order (Most likely / Best
  value) and parlays (one list: "Pays 2x or more"... under "By payout",
  "2 legs"... under "By legs"; the pill reads "Pays 2x+" or "3 legs"). A
  pill opens a short list under it (the last one opens to the left),
  closes on a pick, outside tap or Escape. `Chips` is gone.
- No games left today: "No games left today" and a "See tomorrow" button.

### Nov 7: the Finder player page tighter on a phone (and no PrizePicks card)

- Then, of the PrizePicks card (logo + goblin) under the player: "Let's
  remove this so it's more compacted". FinderPlayerBanner.jsx `pickCard`:
  the card only on the older layout; the v2 page's line picker already
  shows PrizePicks and the tier. A night with sportsbook odds still shows
  their cards (and the market-chance card); with none, no odds row at all
  (the stats panel starts under the player, ~48px higher).

- The owner, beside PickFinder's page: "Ours needs to be way more compact
  look at the difference". finder-player-v2.css, the "Nov 7" phone block
  at the end: odds cards 46px (logos 30), tabs 38px (smaller badges),
  title 18px, buttons and filter fields 34px (labels 11.5px), the windows
  ~60px (12px text, no wrapping: "Avg 16.3" broke onto two lines beside
  "L20 ⌄"), the bars' track 170px (`--gl-track-height`, was 196) with 20px
  logos and smaller dates, 8-10px between blocks. Measured in a 390px
  Chromium: the panel ends at 672px (was 777px); the chart and the
  average fit on one screen with the research tabs showing.

### Nov 7: Game Predictor live games refresh every few seconds

- The owner, with a live WSH @ ATL page (WSH up 30-28 late in the 1st, ATL
  69%): "Is this correct? On live it should [move] most instantly".
- Correct: the live line is ESPN's own win probability after each play,
  which starts from the pregame odds (ATL was a ~70% favorite), so a team
  down 2 in the 1st can still be the favorite. The buttons' price is
  DraftKings' (live: it had moved from -241 pregame to -324).
- It lagged up to ~35 s: the page asked every 15 s and the server kept
  ESPN's answer 20 s. Now `useChart` asks every 4 s in a game (60 s
  before), `LIVE_SECONDS` 3, `DK_SECONDS` 6. More function calls while a
  game page is open (one every 4 s per viewer); ESPN's own feed still
  trails the TV by a few seconds.
- The header's clock reads period first (`liveText`: "54.7 - 1st" ->
  "1st · 0:54.7").

### Nov 6 (Finder player page, round 2): the page after PickFinder's layout; Game Predictor list solid

- The owner: "you didn't make the finder layout like pickfidner" (only the
  filters had changed), and of the Game Predictor's list: "fix the see
  through background on this aswell".
- Game Predictor: `.gp-list-bg` (a fixed, solid `--ace-bg` layer first in
  `.game-predictor`, under the accent glow), like the game page's
  `.gp-page-bg`. Checked: it covers the screen.
- Finder player page (finder-player-v2.css, "Nov 6 (b)" section at the end;
  layout only, our colors):
  - The odds: cards (60px, 14px corners), each book's logo with its O and
    U stacked; the market-chance card's O in green, U in red.
  - The stats: folder tabs, the line in a badge beside the name; the picked
    tab is filled with the panel's color, its badge white (the old
    underline, `box-shadow: inset 0 -2px`, is off).
  - Phone: one panel from the stats to the averages, `.gamelog-modal::before`
    as a grid item over `tabs-start / summary-end` (needs `align-self:
    stretch`: the grid aligns items to the start, which left it 0px tall),
    #171717 on the page's #0e0e0e; the tabs on a #121212 strip along its
    top.
  - The line stepper framed (one group, hairlines between); the windows on
    a darker strip, left aligned, "HR 100%" and "Avg 5.6" both in the
    rate's color (`.gl-window-avg` is an older class with !important
    colors and sizes elsewhere, hence the !important here); the chart's
    numbers plain over the bars (`.gl-val`, no pill).
- Not done from their page: quarter / half buttons by the title, split bars
  (OREB / DREB), the "Supporting stats" section; the owner was offered them.

### Nov 6 (Finder player page): More filters (minutes, days rest); filters and windows after PickFinder's layout

- The owner, with PickFinder's player page and its filter sheet (Minutes
  Played range, Days Rest "(Upcoming: 1 day)", Spread): "I want this and
  also I want the finder to look like this this design is clean just with
  out colors but I like their design more". Layout only: no PickFinder
  name, colors or wording.
- More filters (app.js, after `filterGames`): `gameLogState.minRange`
  ([low, high] or null) and `restFilter` ("any" or a bucket), reset for a
  new player. Minutes: the game card's `details.min` (basketball; the field
  hides when no game has minutes). Rest: `restGap` (days since his previous
  game in the log, cached per chart), `restBucket`: basketball and the rest
  count days off (0 back-to-back, 1, 2, 3+), football the days between
  (short week 6 or less, normal 7, extra 8+). `upcomingRestText`: tonight's
  from the config's `startsAt`. Spread isn't offered: there are no past
  game lines to filter by (free data).
- The sheet: `#gl-more` (index.html) last in the filter row, a sliders
  button with a count when on; `#gl-more-pop` moves to `<body>` on first
  use (the panels around the filters clip it) and sits under the button,
  or over it with no room; two range inputs on one track, rest chips,
  Reset. Shown on the Finder's player pages only (`EXTERNAL_TREND_ADAPTER`).
  Gotcha: a chip is redrawn during its own click, so outside-click closing
  checks `composedPath()`, not `contains`.
- Layout (finder-player-v2.css, the Nov 6 section at the end): each filter
  its name above a 40px soft field, all on one row with the button
  (`flex: 1 1 0`, the season part 1.6; the grid needed
  `grid-template-columns: minmax(0, 1fr)` and `justify-content: stretch`
  or an older `space-between` shrank the field to its text). The season
  part's "Regular + Playoffs" is now "No preseason". The windows show the
  hit rate and "Avg 5.6" (the record moved to the tooltip).
- Checked in Chromium, phone and computer (the mock can open a player's
  page again once its matchup answer is an error: the Win predictor reads
  `teams` from it).

### Nov 6 (Finder): the phone board as one full page, solid, no frame

- The owner, with a phone screenshot of the NFL Finder: "I want this to be
  full page not floating please and I don't want a transparent background
  it shouldn't the see through either I need a sleek clean redesign that
  looks high quality".
- `src/finder-phone.css` (loaded last by UnifiedFinder.jsx; phones only,
  rules carry `html:root body` to win over finder-cards / finder-board /
  unified-finder.css). The computer board is unchanged.
  - The page: `.unified-finder::before` is now a fixed, full-screen solid
    layer (`--ace-bg`) inside the Finder's own stacking layer. It replaces
    the old accent glow over the top 200px (unified-finder.css set its
    `height`, hence `height: auto` here). `::after` is the same color under
    the status bar and iOS's glass band (`--site-status-inset`) so the list
    never scrolls through it; not on a player's page (its banner reaches up
    there on purpose).
  - The board: no border, radius, frame or margins; each prop a full-width
    row with a hairline inset 14px from both edges, no alternating shade.
  - The sort buttons stay at the top while the list scrolls (sticky under
    the status inset): words with a soft fill under the sorted one, no
    outlines. Sticky needed `overflow-x: clip` (not `hidden`) on html and
    body while the Finder is open: "hidden" made them scroll boxes that
    never scroll, so nothing could stick.
  - The controls: soft filled fields, no outlines; the filter row scrolls
    to the screen's edge.
- Then: "now this is just see through" on a player's page. The site showed
  through there because unified-finder.css hides `.unified-finder::before`
  on `.finder-detail-active` (it was the glow) and the first version of
  this file had set the Finder's own background to none. Now the Finder's
  background is the solid color too and `::before` is `display: block
  !important` on every page.
- Checked in a 390px Chromium: solid page, the bar stuck at the top after
  scrolling, no sideways overflow, the computer board unchanged; with the
  player-page class on, the solid layer and background are there. The mock
  data here can't open a player's page (a TypeError, the same on the code
  from before this change).

### Nov 6 (share): moneyline picks and parlays as a picture to send

- The owner, with a sportsbook's "3 Pick Parlay" screenshot: "a nice
  copyable image the website gives when I do moneyline wither it's a
  straight or parlay this is how I send my current parlays".
- `src/game-share.js`: `drawMoneyline({legs, stake})` draws the site's own
  card on a canvas, 1080 wide and as tall as its legs: "Moneyline" or
  "3-Pick Parlay" with the total odds and "pays 2.04x", then each leg (the
  game and its time, the team's logo through `viaSite`, now exported from
  slip-share.js so the canvas can be saved, the team, "Moneyline", its odds
  and our chance), then Amount / To win / Payout (dollars, or units when no
  amount), and the site's name as on the other share cards (`SITE`).
  `cardText` holds the words (tested). `shareMoneyline` hands it to a
  phone's share sheet (the picture alone, so Copy copies the picture), else
  copies it to a computer's clipboard ("Copied"), else downloads it.
- `ShareButton` (GamePredictor.jsx) on the saved pick screen, the
  generator's "Most likely to win" pick and each parlay (an icon only on
  phones). On the saved screen it's just the icon in the top right corner,
  opposite the close button (the owner: "remove that and use the little
  share icon ... on the top corner"; it was a big button over Done). The saved screen's Payout now reads "1.40 units" when no amount
  was entered (it was a dash).
- Not changed yet: the saved screen still says "You picked"; the owner was
  offered "Locked in" + "Mavericks to win" and other wordings, no answer yet.

### Nov 6 (latest of all): home edge from the records, this season's ranks, the DraftKings-style chart

- The owner: "don't just automatically give the team a plus for being at
  home check are they performing well at home? Or are they performing
  better away and also make sure we use mainly this seasons stats for
  defense and offensive rankings". And, of DraftKings' game chart: "look how
  nice theirs looks love that".
- `season_numbers` (game_predictor): each team's offense and defense from
  this season's finished games only (NBA: per 100 possessions from the
  stored season's box scores; NFL: points a game from the nflverse games
  index, regular season), league ranks, and its record and average margin
  at home and on the road. On the contexts as `seasonTable` (not "season":
  the NFL context already has `season`, the year).
- Ranks: the teams' `ortg` / `drtg` (NBA, after 3 games) and `pf` / `pa`
  (NFL, after 2) are now this season's numbers, `basis: "season"`; the
  write-up says "this season". The model's ratings are unchanged (they
  start from last season and lean on this one more every game, as
  backtested); only what the page shows as ranks changed.
- Home edge: `_with_home` swaps the model's flat home edge (NBA 2.05, NFL
  1.02 points) for tonight's: each team's own edge, half its home margin
  less its road margin this season, pulled toward the usual by
  `HOME_SHRINK` games (NBA 25, NFL 20; 5 home and 5 road games move it a
  sixth of the way), the home team's and the visitor's averaged, kept
  between half and twice the usual. Moves the margin, the questionable
  scenarios and the "Home court" part ("ATL 1-4 at home · WSH 1-4 on the
  road"). Not backtested (a few games are mostly noise, hence the pull).
  The write-up's "Home and away" point gives each team's record and margin
  where it plays tonight and in its other split (the first version showed
  only "0-3 at home" next to "about the usual edge", which read as a
  contradiction when the team is even worse away), then whether home court
  counts more or less than usual tonight.
- Chart (`TwoLineChart`): after DraftKings' layout, our own colors: dotted
  rules every 15 points (the range snapped to them, at least 35-65%) with
  the numbers down the right, each line running on to now at the latest
  price with a dot at its end, then the team in a small label in its color
  (`inkOn` picks dark or white text) and the chance big under it.

### Nov 6 (after final): "these aren't draft king odds" and "why are the lines just flat?"

- They were DraftKings' odds: the owner's DraftKings screenshot showed WAS
  +199 / ATL -241, spread 6.5, total 230.5, the same as the Odds tab. The
  page showed them only as a chance (32% / 68%) and cents, Polymarket-style,
  so they didn't look like DraftKings'. Now each price button also shows
  DraftKings' own odds under the cents (`.gp-buy small`), the Odds tab's
  section is "DraftKings moneylines", and a note under the chart names the
  book.
- Flat: DraftKings hadn't moved that game's price all day (-241 / +199 at
  06:26 UTC and still at 16:48 UTC in their app). Pre-game moneylines often
  sit for hours; in a game the chart is ESPN's win probability, play by play.
  The note under the chart (`marketNote`, core) now says so: "DraftKings ·
  ATL opened -218, now -241" when it moved from its opening price, "no
  change since it opened", or "no change since 1:26 AM" (`steadySince`, from
  our own samples) when the opening price isn't known.
- Opening prices: `_line` keeps ESPN's scoreboard `moneyline.{home,away}.open`
  as `line.open` (the summary's pick center doesn't carry it), and `chart()`
  reads it from the slate (`chart.open` {moneyline, market}) for a game still
  to start. The GitHub check prints each slate game's opening line.

### Nov 6 (final): Game Predictor — a tighter game page with its own background; Why in plain words

- The owner, with screenshots of WSH @ ATL: "Compact this all a little more
  and let's get a background tho so it's not just transparent also for
  people who don't understand like odds and other stuff in the why let's
  make a detailed ways to read and understand write up ... include
  defensive rankings injuries only the injuries that matter".
- Background: `.gp-page-bg` (a sibling of `.gp-page`, fixed, z-index -1
  inside `.game-predictor`'s own layer, not inside the animated page: a
  transform there would pin it to the page) is the site's dark with each
  team's color soft in its top corner. Checked: it covers the viewport.
- Tighter: smaller header, team rows (32px logos, 24px chances), tabs (42px),
  chart 150px (was 210), price buttons 48px (was 58), "Our pick" and the
  sections' spacing. The whole Chance tab fits on a phone screen.
- Colors: ATL and WSH are both red on ESPN, so both lines and buttons were
  red. `_competitor` now keeps ESPN's `alternateColor` (`alt`, passed on by
  `prediction`), and `pairColors` (core) swaps the away team to it when the
  two look alike (redmean distance under 150), else the home team's, else
  gray; a near-black second color isn't used.
- Why, top: "the short version", written by the server
  (`game_predictor.story`, on every prediction as `story` {headline,
  points [{key, text}]}): who we pick and the score; the chance in "games in
  10" against DraftKings' price (more / less / agree / against the market);
  the winner's offense against the loser's defense with league ranks (or the
  defense end if that's the bigger edge; "on paper the other team rates
  better" when neither is); the player to watch on each side (the best
  matchup's first reason, "WSH allows" turned into "the Wizards allow");
  injuries that matter (NBA: out and worth 1+ point, questionable worth
  1.5+; NFL: a starting QB out from the new `qbOut` on `nfl_model_v2`, and
  QB / RB / WR / TE out); rest, home and form; what the confidence means and
  how often a team at that chance still loses. The page labels each point.
- Then "Check first" (without the questionable "if he sits" lines, already in
  the story), "Injuries that matter" (`keyInjuries`; the rest is a count),
  "What moves our number", and "New to odds? How to read these numbers"
  (closed until tapped; `readGuide` with this game's own numbers: the % and
  ¢, the moneyline, what $10 pays, our pick against the price, value,
  confidence, spread, total).

### Nov 6 (newest): Game Predictor — moneylines straight from DraftKings

- The owner asked where the free odds come from (ESPN's copy of DraftKings'
  line, refreshed every few minutes), then: "Yeah use draft king odds".
- `game_predictor.py`: `dk_events(sport)` reads DraftKings' own public league
  feed (`DK_URL`, the one its sportsbook pages read; `DK_LEAGUES` NBA 42648,
  NFL 88808), at most every 15 s (`DK_SECONDS`); `parse_dk` keeps each game
  with a "Moneyline" market priced on both sides (its American odds use a
  Unicode minus; "EVEN" is +100). `dk_match` pairs it with ESPN's game by
  both nicknames at the end of DraftKings' names ("POR Trail Blazers" ends
  with ESPN's short name) within six hours, a neutral-site game listed the
  other way round turned back. `with_dk` puts DraftKings' moneyline and its
  no-vig chance on the line (`source: "draftkings"`), keeps ESPN's spread and
  total, and returns copies (the cached ESPN games aren't changed).
- Used everywhere a line is read: the slate (again after its 5-minute
  cache), the generator's days, a game's summary (so predictions, EV and the
  blend use DraftKings' price) and the chart (`chart.source`); the chart's
  15-second polls sample it, so the market line moves with DraftKings.
- Unofficial feed: if it fails, blocks us or matches nothing, ESPN's line
  stands and DraftKings isn't tried again for 2 minutes (`DK_RESTING`), so no
  page waits on it. The container can't reach DraftKings (proxy 403); the
  GitHub check (`game-predictor-check.yml`) has a step that reads it and
  prints the matches.
- Checked on GitHub after the push (Nov 6): DraftKings answered 200 for
  both leagues (NBA 9 games, NFL 27, markets named Moneyline / Spread /
  Total, selections `outcomeType` Home / Away), and every game on the slate
  matched (8 of 8 each), the page's line marked `draftkings`. Right then
  the prices equalled ESPN's copy; the difference is that ours is seconds
  old. The live site (Vercel) can't be read from here without a member
  login; if DraftKings blocks Vercel, the page quietly keeps ESPN's line.

### Nov 6 (last): Game Predictor — each game its own page with tabs; the pick full screen

- The owner, with Polymarket screenshots: "Make them a page when we click on
  it not a dropdown ... not a bunch of useless information ... not just a
  long scroll down page ... keep the odds and % seperate like make tabs in
  the game page ... the slide up should be a full screen".
- Predict's list rows open `GamePage` (no drawer): a back arrow and
  "AWAY @ HOME" with the time or "Live · Q2 5:00", the two teams with their
  chance now in team color (live win probability, else the latest market,
  else the prediction; `chancesNow`) and the score live, then tabs:
  Chance (`TwoLineChart`: both teams' lines in their colors, the latest at
  each end, a touch readout of both; two big price buttons; "Our pick" with
  confidence and the final score), Odds (moneyline value, the line, our model
  vs with the line, the buttons), Why (check first, what moves the number,
  who's out), Players (best matchups, side by side). Gone: the pace / blowout
  facts and the confidence-reasons line.
- Back: the page pushes a history entry marked `gpGame` (as MatchupList's
  `nbaMatchup`), so the phone's back closes it; the list's scroll comes back.
  Careful: inside `GamePredictor` the name `history` is the picks state, so
  the browser's is always `window.history` (the first try silently failed on
  that).
- `PickScreen` (portaled, fixed, full screen, slides up): close, the team
  "to win", the amount in big numbers with +$10/25/50/100 and a keypad (or
  the keyboard), "To win" in green, then `SwipeBar`, a team-colored bar at the
  bottom ("Swipe up to pick BOS"; drag up 90 px; Enter / Space). Saved, the
  whole screen turns the team's color: "You picked Celtics", amount, odds,
  to win, payout, Done.
- Then: "I want this swipe thing to actually move up and down smoothly".
  `SwipeBar` writes `--lift` straight to the bar each frame (no React render
  per move), no transition while `data-dragging`, rubber-banded below rest
  and past the line (110 px), "Release to pick ATL" past it, flies up then
  saves, springs back short of it; its color runs on below it (`::after`).
  The real reason it never moved on phones: styles.css
  `button:active:not(:disabled){transform:scale(.965)}` replaced the lift
  while the finger was down; `.gp-screen .gp-swipebar` now sets its own
  transform with !important.

### Nov 6 (latest): Game Predictor — picks only when saved, Kalshi-style markets, swipe up to save, live charts

- The owner: "I don't want To automatically add props to the history make
  it only if I add the prediction ... a Kalshi look ... the poly market
  swipe up to buy thing that would save it to the history ... the % graph
  ... use espn and make sure it auto updates ... live odds for free".
- Nothing is kept automatically any more: `predict` and `board` keep
  nothing, and the cron's `snapshot` only samples odds. A member's history
  is their own saved picks: `save_pick` / `remove_pick` (POST
  `action=game-save` {sport, event, side, stake?} / `game-remove`, routed
  in api/prediction.py `do_POST` → `_game_predictor_post`, member from
  `_member_id`), `PICKS_KEY = krazy_data:predictor:v2:picks:{member}:{sport}`.
  One pick a game (a new save replaces it); a pick closes at tip-off; a
  pending pick can be removed. Settled with `units` (at its saved
  moneyline) and `profit` (if a stake was given); the record has W-L,
  units, money staked / profit, pending. The old site-wide histories
  (`...:v1|v2:history:{sport}`) are left in the store, not shown.
- Charts: `sample_odds` keeps each game's market chance (no-vig moneyline)
  under `ODDS_KEY = krazy_data:predictor:v2:odds:{sport}:{event}` when it
  moves 0.2 points or every 15 minutes, from every fresh slate read, the
  cron and the chart itself. `chart(sport, event)` (GET `game-chart`)
  reads ESPN's summary at most every 20 s: the line now, the kept series,
  and in a game ESPN's win probability after every play (`live_series`,
  each at its play's wallclock, else spread from tip-off to now). The page
  polls it every 15 s live, 60 s before (paused while hidden). Free, but
  only as live as ESPN's lines (they update every few minutes); tick-by-tick
  sportsbook odds would need a paid feed. The GitHub check now prints a
  finished game's win probability and a game to come's pickcenter + chart.
- Page: the open game shows a Market section after the winner: the
  predicted winner's market chance now and its move, the chart (a step
  line; our pick as a dashed line; a touch / hover readout; a pulsing dot;
  live: "Live · Q2 5:00" and the score), then each team with our chance and
  a price button in cents (team-tinted). The button opens `PickSheet`
  (portaled to body; slides up, drag the grab bar down or tap outside to
  close): price, our chance, value, an amount with +$10/25/50/100, to win
  and payout, and `SwipeUp` (drag the knob up past 84 px; a tap nudges it;
  Enter / Space saves). History is "Your picks" with remove buttons.

### Nov 6 (later): Game Predictor redesigned as one full page; a day-by-day generator

- The owner, with a phone screenshot: "this all looks super cheap ... I hate
  how it's all floating I want to look like a full page not random floating
  islands use nicer buttons and layout smooth visuals and effects ... a
  moneyline generator for certain days like ... tmrw or another day or today
  ... for what sports or a mix".
- src/GamePredictor.jsx rewritten, src/game-predictor.css rewritten: no
  outlined cards anywhere. A header (title, record, league with a gliding
  pill, `Segmented` on use-ink.js) over a soft accent glow (`.gp-aurora`,
  radial-masked so it never shows an edge; `.game-predictor` is
  `overflow-x: clip` so it can't widen the page), then tabs Predict /
  Generator / History (sliding underline; the last tab is remembered in
  `game-predictor-view`).
  - Predict: the slate by day ("Today", "Tomorrow", weekday); tapping a game
    opens its prediction in place (grid-rows drawer) and scrolls to it; the
    old "Select a game" menu and "Predict winner" button are gone. The
    prediction is flat sections split by hairlines: the winner (with a glow
    in the team's ESPN color), the score, the chance bar (grows in), facts,
    line / total / ESPN, our model and with the line, moneyline value, check
    first, what moves the number, who's out, best matchups, side by side.
  - Generator: a day strip (today and six more, `dayOptions`), NBA / NFL /
    Both, Most likely / Best value, Payout (2x+ to 10x+) or Legs (2 to 4).
    Both leagues load as two `game-board` calls merged (`mergeBoards`); legs
    then show their league. The most likely winner that day leads, the next
    five under it, then the top three parlays with a chance meter.
  - History: the record as big numbers, then the list.
  - Motion: rise-in with a stagger, gliding pills, drawer, growing bars, a
    slow drift on the glow, shimmer while loading; all off under
    prefers-reduced-motion.
- Server: `game_predictor.day_games(sport, day)` (NBA: that date's
  scoreboard; NFL: this week's and next week's boards, kept to that US
  date) and `board(sport, day=...)` (cached per day). api/prediction.py
  `game-board&day=YYYYMMDD` takes the US East's yesterday to a week ahead
  (the member's own today, whatever their time zone).

### Nov 6: Game Predictor — best picks and a moneyline parlay builder

- The owner: "give me the best most confident game to win and like I can do
  a pair for example if I want least 2x my money or 2 legs it'll give me the
  correct valued moneylines".
- Server: `game_predictor.board(sport)` (action=game-board): every game still
  to start (the slate's pre games, at most BOARD_GAMES 16), predicted four at a
  time (`_predict_many`, shared with `snapshot`), each kept for the record
  too, cached 5 minutes. `board_game` keeps the blend's chances, both
  moneylines, each side's value, confidence, and `held` ("No moneyline yet",
  or the first high warning) so the builder leaves it out.
- Page: "Best picks and parlays" under Predict opens a card: "Most likely to
  win" (the highest blend chance), the next four, then "Build a parlay":
  Payout (2x+, 3x+, 5x+, 10x+; 2 to 4 legs) or Legs (2, 3, 4), ordered Most
  likely (chance to hit) or Best value (a dollar's average return). One leg a
  game, either side of it; games taken as independent; top 3 shown with pays
  (x and American), chance to hit and value. Math in game-predictor-core.js
  (`decimal`, `boardLegs`, `likeliest`, `parlays`), tested.
- Honest note for the owner: the blend's chances sit close to the market's,
  so parlays usually show negative value (each leg's vig multiplies).

### Nov 5 (latest): Game Predictor v2 live — two predictions, warnings, EV, snapshots

- The owner pasted the v2 to-do list ("wire the new models in ... two
  predictions per game, our model alone and blended with the line, plus
  data-quality warnings, a confidence rating, and moneyline EV"; "build the
  NFL EPA tables daily, and save a snapshot of every game automatically").
- game_predictor.py `V2` holds the backtest's settings and weights (README in
  tools/game-predictor-backtest). NBA: `nba_context` (predictor_nba rate /
  team_states / defense_by_position, last season's v2 prior kept under
  `krazy_data:predictor:v2:nba-prior:{season}`), `nba_model_v2`,
  `nba_players_v2`. NFL: `nfl_context` from `nfl_team_epa.stored(season)` and
  last season's, `nfl_model_v2` (starters by `pick_starter`; nflverse names
  are "P.Mahomes", so injuries match on `_short_key`, first initial + last
  name; a starter out gets an impact = the margin with him minus without).
  NFL total: the line's, else 2*mu + the points ratings (the fitted total
  weights weren't kept).
- `_model` tries v2 and falls back to the v1 numbers (still in the file)
  with a warning "Using the simpler model..." and `fallback` = why
  (e.g. "no play-by-play table" before the cron's first run, or an
  exception name). The response has `model` ("v2" / "v1" / "line").
- `prediction()`: `predictions.ours` (our margin, total, score, chance with
  its own sigma: NBA staged by games played, NFL 9.56) and
  `predictions.blend` (line + V2 "ours" share: NBA 25%, NFL 10%; chance
  with the market sigma, NBA 12.5, NFL 11.03). The top-level winner /
  chance / score are the blend's. `ev.blend` / `ev.ours`: each moneyline's
  expected value a unit at that chance, `ev.best` the blend's best above 0.
  `warnings` [{level high/medium/info, text}]: early season, box scores or
  play-by-play stale, last season missing, questionable regulars (the swing
  if he sits), QB unknown / a guess / new, no line, the line and ours 7
  (NBA) / 6 (NFL) points apart (high). `confidence` High/Medium/Low from the
  blend's chance, whether ours and the line pick the same team, and the
  warnings; `confidenceWhy` says why. The old `edge` is gone.
- History: new key `krazy_data:predictor:v2:history:{sport}` (v1's kept, not
  shown). Entries add `model`, `ours` (pick), `bet` (the best +EV
  moneyline, one unit) and `confidence`; the record adds `ours` and `bets`
  (count, units, roi). `record_many` saves several in one write.
- Crons (api/v2-admin.py `predictor-cron`, vercel.json): `step=epa` 12:30
  UTC builds this season's NFL table; `step=epa-last` 12:50 builds last
  season's if not kept; `step=snapshot` 16:40 and 22:40 UTC predicts every
  game in the next 36 hours in both leagues (`snapshot`) and settles.
- Page: "Our model" and "With the line" side by side under the verdict,
  "Moneyline value" (each side: price, EV, chance, fair price, our model's
  EV), a "Check first" card for the warnings, confidence reasons under the
  tags; History adds "Our model alone" and "Value bets" (units). NFL side by
  side adds EPA a play / allowed.
- Not checked live from here: ESPN, nflverse and the stored NBA seasons
  aren't reachable from the container. The GitHub "Game predictor check"
  workflow (run by hand) now also builds the NFL tables from nflverse and
  prints v2 for this week's games. numpy comes from requirements.txt (first
  live use of it); if it ever failed, every game would say "simpler model".

### Nov 5 (later): Game Predictor v2 — backtest done, production half built

- The owner asked for a full upgrade (data checks, opponent-adjusted NBA, EPA NFL,
  two predictions, calibration, EV, auto history). Stopped at their request (usage).
  Everything measured and what is left: `tools/game-predictor-backtest/README.md`.
  New modules there are not imported by the site yet.

### Nov 5: the Game Predictor (NBA and NFL winners, scores and edges)

- The owner, with another app's "select a game, predict winner, history"
  screens: a moneyline predictor for the NBA and NFL from free sources
  (who's out, spreads, blowout chance, pace, matchups, each team's best
  player edge) that ends with a final score like "112-96". A new section,
  **Game Predictor** (tab key `predictor`, URL `/game-predictor`), behind
  its own switch in Admin's section list. It starts **off** (not in
  `tabsSeen`); admins always see it.
- Server: `game_predictor.py`, routed through `api/prediction.py`
  (`action=game-slate|game-predict|game-history&sport=nba|nfl`; the site
  is at Vercel's 12-function limit, so no new `api/*.py`). ESPN's
  scoreboard and summary give the schedule, the DraftKings line
  (spread, total, moneylines; `_price` also reads ESPN's newer
  `moneyline.home.close.odds`), ESPN's projection, both injury reports and
  each team's last five. NBA numbers come from the stored seasons
  (`league.ensure`, last season's ratings kept once under
  `krazy_data:predictor:v1:nba-prior:{season}`); NFL from nflverse
  (`finder.games_index`, `player_rows`, `league`).
- The model, backtested on real games (scripts in the session scratchpad,
  not in the repo):
  - NBA, 2025-26, 979 games with lines: ORtg / DRtg / pace this season with
    last season worth 12 games, met the usual way, + home court 1.6, a
    back-to-back 1.2, last-10 net x 0.2, and who's out (0.19 x each
    regular's Game Score over the last 20 games x how often he played in
    them, so a long absence is already in the team's numbers). Alone: 74%
    of second-half winners (line 73%), margin miss 11.3 vs the line's 11.0.
    Final = 75% line + 25% ours (did best). The site's own code replayed
    over the season: final 11.06 vs line 11.08 margin miss.
  - NFL, 2013-25, 3,562 games: points for / against with last season worth
    4 games, home 2.1, rest, starting QB out 3.2 (the team's most-attempts
    QB listed Out). The line was clearly better (66% vs 63%), so final =
    90% line + 10% ours.
  - Total: the line's (ours was no closer), else ours. Win chance: normal,
    NBA sigma 12.5, NFL 12; blowout (NBA 15+, NFL 14+) with 15 / 13.5,
    calibrated on the same games.
  - **Edge** = only our own disagreement: how far our part moves the
    line's chance, laid on the moneyline's no-vig chance; 2% or more shows
    "Moneyline edge" with the price and our fair price. (Comparing our
    spread-based chance straight to the moneyline invented edges from the
    spread/price gap.)
- Best matchup on each team: NBA, rotation players (22+ min, playing
  lately, not out) — pts / reb / ast x what the defense allows his G / F /
  C per 36 (shrunk on few games) x the game's pace vs his team's, plus half
  of the out teammates' points by scoring share; NFL, the QB, top 2 backs
  by carries, top 3 targets — fantasy and main yards x the defense's
  allowed to the position.
- History: every prediction made before tip-off is kept (latest one per
  game, `krazy_data:predictor:v1:history:{sport}`, 400 max) and settled
  when the history is read, a game's ESPN summary each (16 a read), with
  picks right, how often the market's favorite won (to compare), and how
  far off the score was.
- ESPN's NFL scoreboard answers a date range (`dates=A-B`) with 400: the
  NFL slate is its plain scoreboard (the current week), plus `week=N+1`
  once this week is all played. The NBA's is today's and tomorrow's dates.
- Page: `src/GamePredictor.jsx`, `src/game-predictor-core.js` (words and
  numbers, tested), `src/game-predictor.css`. Wired like My Bets:
  `site_controls.TABS`, `site-access.js` names + slug, `site-access-core`,
  `navTabs` (Crosshair), sidebar Discover group, dock item + icon,
  `app.js` titles / slugs / panel, `index.html` panel, `main.jsx` mount,
  `site-access.css` hidden rule.
- `.github/workflows/game-predictor-check.yml` (run by hand) prints ESPN's
  slates and one summary per league, since the container can't reach ESPN.
- Same day, the owner's phone: the title sat under the clock ("Not mobile
  friendly it's bugged"). The panel now pads its top by
  `--site-status-inset` on phones, as My Bets does (Playwright doesn't
  emulate the inset: set `--site-status-inset` to ~94px in the preview to
  check a page).
- Checked live (the GitHub check, Nov 5): 11 NBA and 15 NFL games with
  DraftKings lines, ESPN projections and injury reports; NBA finals settle.
  Known limit: the NFL's "main QB" is this season's most attempts, so a
  backup who has been starting (BAL's Huntley while Jackson was hurt)
  counts as the starter; at a tenth of the final number it moves it about
  0.3 points.
- Next ideas: an automatic daily snapshot so the history covers every game
  (now only games someone predicted), questionable players at part weight,
  NFL injuries beyond the QB, and checking the record after a few weeks.

### Nov 1: a News card on the Finder player page (ESPN news, Groq notes)

- The owner, with LineCrush's "Vibes" cards (a player saying he's trying to
  take more shots, teammates out, minutes cut in a blowout, each tagged up
  or down with its source and age): "We need information like this this is
  super important." LineCrush reads tweets, podcasts and press
  conferences; free here means ESPN's player news.
- player_news.py: ESPN's fantasy player news
  (site.api.espn.com/apis/fantasy/v2/games/{fba|wfba|ffl|fhl|flb}/news/players
  ?playerId=, `feed`), the last NEWS_DAYS (21) days, MAX_ITEMS (12);
  Groq's free text models (slip_reader._ask, TEXT_MODELS) read them for the
  line into {read, notes: [{text, tone up/down/flat}]}. clean_notes keeps a
  note only when it names a real item, whose date, source and link it
  takes (never the model's). Without Groq, the headlines. NFL ids
  (00-...) go through finder.espn_ids. Kept 45 min per player and line in
  the store (krazy_data:news:v1:...).
- api/prediction.py GET action=player-news (sport, playerId, player, team,
  market, line, when). src/PlayerNews.jsx: the card (read, then one row a
  note with a thumbs up / down / dash, age, source, link), a "News" tab
  last in the NBA / WNBA and NFL player pages' research tabs.
- Switch: site_controls RESEARCH_SECTIONS ('news'), `disabledResearch`,
  `researchSeen`; starts OFF (owner's rule); admins see it; the admin
  screen's new "Research" fieldset turns it on.
- .github/workflows/espn-news-check.yml (run by hand) prints what ESPN
  answers for a few players: the container can't reach ESPN, so the feed's
  shape is confirmed there, not here. Run Nov 1: `feed` with headline,
  story, published, type, links.web.href, as read; RotoWire player updates
  ("Curry (rest) won't play Sunday...") mixed with general ESPN articles
  that only mention the player (rankings, highlight clips). The prompt
  marks each item's source and says to skip those; without Groq the
  headlines are RotoWire's updates first. Not yet seen: Groq's answer on
  the live site (GROQ_API_KEY is in Vercel only) -- an admin's News tab is
  the check: notes with thumbs up / down = Groq; dashes only = headlines.

### Nov 1: the parlay builder said "No games" for sports still loading

- "Why does the generator show no games for nfl nhl and others": the
  builder (SmartSlip.jsx, /builder) loads each sport's board on its own,
  but its "…" only showed while no board at all was in; the first one (the
  NBA's, the quickest) turned every sport still loading to "No games", and
  a board that failed (the NHL turns requests away for a minute when asked
  too often) stayed "No games" with no second try.
- Now `slate.pending` / `slate.failed` per sport: a chip reads "…" until
  its own board is in; the Games and Players steps wait while a chosen
  sport is pending; a failed board is asked again up to BOARD_TRIES (3),
  after the server's retryAfter or BOARD_RETRY_SECONDS (5, 20). A board
  that never comes back reads "No games" / "Off today" for members (an
  off-season league can answer with an error) and "Didn't load" for admins.
  Checked in the browser with an NFL board 4 s slow, an NHL board refused
  once, and CFB down.
- (Stopping `vite preview` with `pkill -f "vite preview"` kills the shell
  running that command too -- its command line matches. Stop it on its own.)

### Nov 1: the slip's "teammate is out" lines, long-term and backups left off

- The owner, on a graded Mahomes pick ("Smith (RB) is out: Mahomes averages
  224.8 Pass+Rush Yds without Smith (4 games) ... 290.9 with Smith"), with
  the Chiefs' depth chart showing nobody out: "its not correct look no
  body is out". The back is off the depth chart (a long-term absence) and
  barely played; his split mostly compared last season to this one.
- slip-games.js newsFacts: a teammate on a long-term list (injured
  reserve, PUP, suspension, N-day IL) or not due back for LONG_TERM_DAYS
  (14) or more by ESPN's return date never makes a line, split or not (it
  used to be left off only without a split). A football teammate needs
  ROLE_TOUCHES (5) targets, carries, passes or tackles a game when he
  played (the split's `usage` over its `with.games`; loadTeammates now
  keeps `usage`). slip_games.py _entry keeps ESPN's details.returnDate as
  `returns`.

### Oct 30: Defense vs position is G / F / C again (the owner's call)

- "Let's just go back to the G F AND C I think it's better than just
  guessing." The card's positions are ALL, G, F and C, as ESPN's box scores
  list players; the views (Total / Per player / Per 36), the four windows,
  the game list, the "L10 (5)" labels and the box-score check all stay.
- Removed with it: context.split_positions / inches / PG_ASSISTS /
  PF_INSIDE / WING_INCHES / SPECIFIC, season_dvp's specific / split /
  heights / place_from / sources (season_dvp(payload) now), api's ESPN
  fantasy-list reader (_espn_positions, _fantasy_positions), the roster
  height in _team_rosters, the admin "positions" line, and the
  espn-positions-check workflow. The sections below about the PG / SG /
  SF / PF / C split and ESPN's fantasy list are history; if the owner asks
  for specific positions again, ESPN's fantasy list (lm-api-reads.fantasy.
  espn.com .../fba/seasons/{year}/players, view players_wl,
  x-fantasy-filter filterActive; defaultPositionId 1-5 = PG..C) answered
  from GitHub's machines with 1,099 players, but was never confirmed from
  Vercel.

### Oct 30: ESPN's own positions for Defense vs position

- The owner compared Miami vs SGs (ours 11.0 rebounds, 29th; PropsEdge 7.8,
  22nd), asked for an audit (every player, ESPN position, rebounds, date;
  PGs or SFs counted as SGs; double counting; total or per player), then:
  "it's just not accurate". The audit: no double counting; the rank is the
  total a game (all SGs added up); every player counted was ESPN "G", and
  our SG label was a guess (Kyrie Irving at 5.0 assists a 36 read as SG;
  6'5" wings Javonte Green, Sion James, Dort, Wiggins too).
- api/wnba.py _espn_positions(season): ESPN's fantasy player list
  (lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}/players,
  view players_wl, x-fantasy-filter filterActive), defaultPositionId 1-5 =
  PG SG SF PF C, same ids as the box scores. Kept a day in the store
  (krazy_data:nba:espn_positions:{season}); a failure retries after 30 min
  and the card falls back to split_positions (the estimate). It is passed
  as `specific`, so it wins over the estimate; season_dvp's `sources` says
  the share of minutes ESPN placed vs estimated, and admins see it on the
  card's check line (amber under 80% ESPN).
- .github/workflows/espn-positions-check.yml (run by hand) prints the list
  from GitHub's machines (`POS,<season>,<id>,<position>,<name>`) -- the
  container can't reach ESPN. Not yet confirmed that Vercel reaches the
  fantasy host: the admin line shows it (0% ESPN = not reached).

### Oct 30: Defense vs position rebuilt (views, L15, game list, box-score check)

- The owner pasted a ChatGPT spec (total / per-player / per-36 views,
  Season/L15/L10/L5, sample labels, game-by-game audit, dedup, freshness,
  reconciliation against ESPN, keep the frontend). Audit first:
  - Already right: ESPN box scores, every player with minutes (bench too),
    each stat and window ranked on its own, rank 1 = allows the least.
  - Fixed earlier today: games with nobody at the position counted as 0.
  - Was missing: L15; any way to see the games behind a number (Miami 30th
    vs SGs = Anthony Edwards' 10 rebounds on Oct 21); a window shorter than
    its name (L10 on 5 games) looked like a real L10; no "through" date;
    no check that the stored box scores add up; positions read off five
    games early in a season (Schroder as an SG).
  - The prop analysis already has the spec's inputs (nba-matchup-score.js:
    minutes, recent form, pace, rebound/assist chances, who's out or back),
    so nothing was rebuilt there.
- context.py: spot_games (one pass: each team-game as what the position
  put up, None when nobody played) feeds position_table(view, windows).
  defense_vs_position (league-context, the board's Defense column) is the
  same numbers as before plus `g` (games counted). season_dvp builds VIEWS
  total / player / per36 over DVP_WINDOWS szn / l15 / l10 / l5, `through`,
  and `place_from` (a young NBA season places players on last season's
  games too, opportunity.blend, under BLEND_GAMES a team).
  position_log(table, team, position): the games newest first, each
  counted player's line (LOG_KEYS = STAT_KEYS), [] when nobody played.
  reconcile(payload): each player's points vs his shots, each team's
  players' points vs the final score, the same game stored twice, a player
  twice in a box, finished games not stored.
- league.py: the schedule listing keeps each finished game's `score`
  (_score reads the scoreboard's "112" and a team schedule's {value}), so
  the check runs from the next build on; stored games get it then too.
- api/wnba.py _dvp(league, season, position, playerId, view, team): adds
  view / views / windows / played (finished games per team, from the
  schedule) / through / log (the asked team's) / audit.
- The card: a View menu (Total, Per player, Per 36 min), SZN L15 L10 L5,
  a window the team hasn't filled reads "L10 (5)" and is dimmed, a stat
  opens its games, the note says "5 games" or "5 of 6 games" and "thru
  Oct 29"; the Matchup pill hides on phones so four windows fit (the ranks'
  colors carry it). Admins see "Box scores: N of M games match ESPN's final
  scores" (amber with anything off, doubled or not stored).
- Checked on real ESPN data (sportsdataverse player_box / team_box): 2025-26
  1,224 of 1,231 games match; the 7 are Bulls games where ESPN's box has a
  blank player row (82 of 91 points, Feb 1), a real ESPN gap the check now
  shows. 2026-27 so far: 71 of 71. Building a full season's tables takes
  about 2 s, once per build (memoized on builtAt).

### Oct 30: Defense vs position, checked on real games and corrected

- The owner asked whether the ranks are right for each stat. Run on the
  2025-26 regular season's ESPN box scores (hoopR's player_box files): every
  team's ALL points allowed matched the real scoreboard (biggest gap 0.14),
  and every stat ranks on its own. Two fixes, both in context.py:
- defense_vs_position leaves out a game where the opponent played nobody at
  the position. It counted as 0 allowed: about 1 game in 10 at PG, SF and C,
  moving teams 1-4 places on average and up to 16. A team that never faced
  the position has no number and no rank. This is also the G / F / C table
  in league-context (the Finder board's Defense column, slip-matchup).
- split_positions reads height too: a guard under 5.5 assists a 36 who
  stands 6'6" or more is an SF (Mikal Bridges). `inches()` reads "6'5" and
  ESPN's 6' 5"; heights come from the roster directory (_team_rosters now
  carries `height`). Guards placed as known 67% -> 74%; forwards unchanged
  (height doesn't split SF from PF). Minutes by position last season now
  PG 18%, SG 21%, SF 28%, PF 18%, C 14% (SG was 32%, SF 17%).
- The heights for checking came from sportsdataverse-data's release
  `espn_nba_rosters/rosters_{year}.csv` (ESPN itself is blocked here).

### Oct 30: the player page's back arrow was under the phone's clock

- "I can't get out the prop page the back arrow and the header are all the
  way at the top and I can't scroll to click" (iPhone home-screen app).
  finder-player-v2.css's phone rule gave `.finder-trend-view.fp2` a 0 top
  padding (and 24px at the foot), beating unified-finder.css's detail
  padding, so the top bar sat under the status bar and iOS's blur band,
  where taps don't reach the page. It now starts below
  `--site-status-inset` (+10px) and ends clear of the dock
  (`--app-bottom` + 18px), like the site's other phone pages. Checked with
  Chromium's safe-area override (59px top): the arrow sits at 107px, below
  the 95px band, and goes back.

### Oct 30: hit-rate tiles, small menus, PG / SG / SF / PF / C defense

- The owner, from a phone: the L20 tile's "Game history" card "takes the
  whole screen"; tiles "L5-20 then h2H then the 2027"; logos on the Team
  menu; the alt-lines menu without "1 BOOK" or the Goblin / Demon words,
  icons kept, smaller; the Defense vs position menu "specific instead of
  just G C F".
- app.js renderGameLogTabs: L5, L10, L20 (its menu), H2H, this season. The
  menu (#gamelog-window-menu) is a small dropdown now, one short row a
  window, placed under its tile by placeGameLogWindowMenu (measured from
  where it lands at 0,0, so whatever box holds it); a tap elsewhere or a
  resize closes it. Its old card styles in trend-edge.css are gone, and
  finder-player-v2.css no longer gives it the tiles' grid area.
- main.jsx: an option can carry `logo` (OptionWithLogo); app.js sends team
  logos for the Team and Opponent filters (a game's own logo first, then
  trendTeamLogo). AltLinesSelectHost rows are the line and LinePrimaryMark
  only (book logo, or PrizePicks + Goblin / Demon); the tier is in the
  row's aria-label. `.pp-select-line-tier` styles removed.
- Defense vs position: ESPN gives G, F or C for 99.6% of last season's
  minutes (box scores; its rosters read the same), so the PG / SG / SF / PF
  split never had enough to go on and fell back to G / F / C.
  context.split_positions places each NBA G / F by how he plays, a 36
  minutes: 5.5+ assists PG else SG; 7.5+ rebounds and blocks PF else SF
  (checked on the 2025-26 box scores, about 4 in 5 known players placed as
  known; Brunson, Luka PG, Edwards SG, LeBron SF, Giannis, Tatum PF). A
  roster's own PG / SG... still wins. season_dvp(split=True) for the NBA
  only; the WNBA stays G / F / C. `placed` gives the player's own spot.
  SG runs large (a third of the minutes): ESPN files wings like Bridges and
  Nesmith as G.

### Oct 30: the site froze coming back to its tab; depth charts cut players

- "EVERYTIME i switch tabs ... and come back its just frozen and refreshing
  wont help". Cause (Finder, a player page open): coming back reloads every
  league's board (UnifiedFinder's refresh on visibilitychange,
  `load(key,true)`), and a refreshed board renders as a transition. While
  it waited, the soccer-only effect on `allRows` still called `setSelected`
  for every sport; React then replayed the waiting `setBoards` updaters,
  each replay built new board objects, `allRows` changed, the player page's
  trend-panel config changed, app.js's panel set state again, the effect
  fired again: an endless render loop, so the tab locked up (and Chrome
  kept the hung renderer for a reload). Fixed twice over: the board
  updaters go through `once()` (same boards in, same boards out), and the
  effect returns early unless a soccer page is open. Checked with headless
  hide/show, Chrome's freeze and both, three rounds each, on the player
  page, the list and home: answers and taps every time. Found with an
  unminified build (`vite build --minify false`) and a counter in React's
  `dispatchSetState`, which named the looping setState by call site.
- Coming back when a new release is out reloads the site (app-update.js);
  that used to drop you on the list. The reload now fires
  `vortex:update-reload` first, the Finder saves the open player for the
  tab (sessionStorage `finder:reopen`, a minute), and the reload opens it
  again through the link path (`keepOpenPlayer` / `takeOpenPlayer` in
  unified-finder-data.js).
- "also missing players on the depth chart" (Deandre Ayton missing from the
  Wizards' chart on his own page): `rotation()` cut every team to 13 and an
  NBA roster runs to 18. It now lists everyone (the other readers of
  `rotation.players` filter on minutes, so a deep bench changes nothing
  there). The Finder's depth card also adds the page's own player to his
  team's chart when the rosters haven't caught up with a trade yet.

### Oct 30: defense rankings by season and position; older H2H games

- The owner compared PropsEdge (Nesmith vs MIA H2H 6 games, ours 2; their
  Defensive Rankings with Season / position / team menus) and said "ours is
  wrong". Ours wasn't miscounted: the Finder's Defense vs position card read
  the league numbers that blend last season in while a team has played under
  15 games (opportunity.blend), under this season's name ("2027"), and split
  G / F / C only. The Props matchup page's card counts this season alone, so
  the two disagreed (DET vs forwards 3rd fewest blended, 2nd most in 5 games).
  ESPN's NBA box scores label almost everyone G / F / C (2025-26: 26.5k rows,
  ~100 PG/SG/SF/PF), so the first-letter rule (`primary_position`) is fine.
- Now `resource=dvp` (api/wnba.py `_dvp`, context.py `season_dvp`): one
  stored season alone, one position, every team; seasons offered back to
  DVP_SEASONS (4) where stored (2027 and 2026 today: older NBA seasons were
  never stored). The NBA splits ALL / PG / SG / SF / PF / C, the positions
  from ESPN's team rosters (`_team_rosters`, current rosters: a player no
  longer on one counts only in ALL, a box-score C still in C); if the rosters
  place under 60% of the minutes, ALL / G / F / C. `defense_vs_position` takes
  `positions` and `bucket`. The card (WNBAFinderContext DefenseVsPosition):
  three small menus (Season "26/27 Season", Position, vs team with logos),
  the player's own position first, the note "26/27 · 5 games" for the picked
  defense; the last table stays up while another loads.
- H2H: the Finder's NBA player page asks `resource=gamelog&deep=1`, two
  seasons before the usual two (OLDER_SEASONS; full-game lines only, no
  quarters / dunks / game cards there; cached a week). The board's batches
  and the Props matchup page (its meetings read was backtested on two
  seasons) stay at two.
- Dates: the chart's bar labels read UTC (app.js `trendDateParts`), so an
  NBA game at 7:30 pm Eastern showed the next day (Dec 28 for Dec 27) and the
  next game Oct 31 for Fri Oct 30. A timestamp now reads in the viewer's time
  zone, like the game card; a bare date stays as written.

### Oct 30: every sport's Finder player page on the NBA page's layout

- The owner, with screenshots of the rebuilt NBA page: "grab the same exact
  code layout ... and apply it for all the sports". `src/FinderPlayerLayout.jsx`
  is that layout, lifted out of WNBAPlayerPage: the v2 top bar, the chart with
  his own sections under it on tabs, the sport's research panel on the right
  with one tab row (one row of every tab on a phone). Every page uses it:
  NBA / WNBA, MLB and tennis (FinderTrendView.jsx), NFL, CFB, NHL, soccer,
  CS2. His sections: Game log / Stats (all), Depth (NBA, NHL, NFL, CFB), Usage
  (NFL, CFB). Each research panel (MLB/NFL/CFB/NHL/Soccer/Tennis
  FinderContext) takes `tab` from the page and exports its tab list
  (`MLB_TABS`...); without `tab` it keeps its own row. The sport classes stay
  on the page (`nfl-player-page`...) for their cards' styles. CS2's "recorded
  results" note is a plain line under the chart now. Checked in the browser
  with made-up data for every sport, phone and computer.
- NBA Defense tab: Defense vs position first, Who guards him under it (the
  owner: "put it under the defense vs position ... flipped").
- With / without (the owner: "make sure when i use a filter with/out player
  it gives the actual games"): the NBA filter itself was right (Gordon's
  "W/O Braun" games line up with Braun's ankle and Gordon's own hamstring
  absences), but the game card's "Sat out" only named players ESPN listed as
  DNP; an injured player left off the box score never showed, so the card
  looked like it contradicted the filter. `context.game_notes` now counts a
  teammate absent from a game during his time with the team (first to last
  game listed there, open-ended while the directory still has him there),
  the way the splits do. The NBA splits now always read last season too
  (`player_context(history=...)`, the two seasons the chart shows; before,
  past a team's 15th game they dropped last season). NHL, CFB, soccer
  (client) and NFL (server) no longer count games from before a teammate
  joined as "without" him; soccer's unused subs aren't "with".

### Oct 30: the NBA / WNBA Finder player page, rebuilt

- The owner: "new buttons new everything ... new placements ... nice and
  mobile friendly and user friendly easy to navigate and see data nothing
  complex". All the data stays; only this page (`.fp2`, WNBAPlayerPage.jsx
  + `src/finder-player-v2.css`); every other sport took this layout the
  same day (see above).
- Top bar (FinderPlayerBanner `layout="v2"`): back, photo, name, position,
  team logo, game and time; account button on a phone. No brand logo, no
  team watermark, no Trends / Matchup / Depth switch.
- Then the owner: "hate how the buttons are so close to the line buttons
  are also ugly and i hate how to bottom is just empty", and with a
  PickFinder trends screenshot: "see how they make their trends all clean
  nice buttons and layout perfectly placed we need it like this". Only its
  layout idea was used (no branding, no wording).
- The chart column now, top to bottom: the odds as soft chips (the panel's
  "Odds" label hidden); stat tabs (words with their lines, underlined when
  picked); a title, "Points" with "More 21.5" in green (red for Less), tier
  icon and price; one row of small even buttons (36px, 9px corners, soft
  fill): the panel's own line - / + (unhidden; it drives the title through
  `vortex:trend-odds`), PrizePicks lines, save star, Analyze (portaled into
  `.gamelog-toolbar-head`); the filters as soft chips under them. On a
  computer the hit-rate windows sit as one compact block to the right of
  those rows (label, % in its color, record; the picked one lit). Then the
  chart, Average and Median, then Game log / Stats / Depth tabs under the
  chart (`.fp2-his`, so the bottom isn't empty).
- Phone: one column in the same order, the buttons on one line (the lines
  select takes what's left), the filters sharing their lines evenly, the
  windows an even row over the chart.
- Then: the hit-rate block "thin like" the phone's (a wide, flat strip:
  the windows evenly spread, 42% of the chart column, centred beside the
  title, buttons and filters). And a Team filter: "when someone wants to
  see H2H stats we want to see stats from the current team not from 2
  years ago when they were on another team ... the dropdown should only
  show the teams he was in". Each ESPN game-log row now carries `team`
  (api/wnba.py `_game_logs`, ESPN's event `team.abbreviation`, else his
  side by homeTeamId / awayTeamId and an id seen as an opponent; cache key
  v7), the chart's games keep it (trend-data.js), and the page turns on
  the panel's existing Team filter (`filters: ['seasonKind','team']`). In
  app.js the Team menu lists his teams latest first and shows even with
  one team. It narrows the chart and every window, H2H included (not the
  Game log table). ESPN couldn't be reached from the container, so the
  `team` field was checked only against the test; if the menu doesn't
  show on the live site, ESPN's events lack `team` and the fallback
  missed (his current team is never an opponent).
- Phone filters: two even rows (Season and Year, Location and Team).
- The research column (computer): Matchup, Defense, Shooting, Similar,
  Injuries, Rankings (WNBAFinderContext takes `tab` from the page and
  hides its own tab row). Under 1051px it's one tab row with all nine
  (`.fp2-tabs-all`, Game log / Stats / Depth included). Every section stays
  mounted and is hidden when not picked (instant, keeps its state).
- Win predictor is now two teams with their chances and one split bar
  (`wp-*`), not a ring. Cards are soft panels without outlines.
- How: the chart is app.js's shared trend panel (#gamelog-overlay) moved
  into the page; v2 places its parts with grid areas on `.gamelog-modal`
  (`.gamelog-workbench` is `display: contents`, `.gamelog-toolbar` forced
  back to block: a phone rule had made it `contents`, which spilled the
  line controls over the bet). Its rules carry
  `#gamelog-overlay#gamelog-overlay.trend-edge` to outrank the panel's own
  last layer (gamelog-premium / trend-edge rules), with !important where
  those use it; grid-area and grid-template need !important too.

### Oct 30: the colors are the site's own colors now, not a tint

- The owner, on a green pick: "this all just looks like a tint tho its not
  even the actual website color?" The first build laid a see-through
  layer (screen blend) over everything: photos, numbers and all got
  washed, and a bright color flattened every panel into one. Replaced:
- `build/look-surfaces.mjs` (a PostCSS plugin in vite.config.js) rewrites
  every grey in every stylesheet (~3,980) into
  `color-mix(in srgb,var(--ls) keep%,#lifted)`, worked out so that on the
  site's own #0A0A0A it is exactly the grey it was (checked: Black
  screenshots match the old build pixel for pixel, apart from clock
  times). Grey text (color/fill/stroke, or custom properties named like
  text: muted, faint, dim, label...) follows `--lst` instead. A grey is
  channels within 14 (or a fifth of the brightest, for #626A74-like
  blue-greys), #040404-#E6E6E6. Only 7 colors are set from JS.
- Dark colors: `--ls` = the page color; `--lst` = the page color lightened
  just enough that the dimmest text (#606060) keeps its contrast on black
  (`textOn`). White text, colored numbers, photos stay put.
- Light colors: the site still flips (invert + hue-rotate + brightness on
  `html`), but `--ls` is set BEFORE the flip (`beforeFlip`) so the flipped
  greys land on the color; no layer, so photos aren't tinted. Light pages
  stay at relative luminance >= 0.5 (green/red numbers stay readable);
  dark pages <= 0.1.
- Gradients: `.look-grad-layer` (index.html, fixed, z-index -1, twice the
  screen, swaying transform) is the page behind everything for light and
  dark (pre-flip colors on light); page-wide backgrounds are cleared
  (body, #app-shell, .hero, .tab-panel, .unified-finder, and the Props
  tab's own #app-shell rule outranked); cards sit in the two colors'
  middle (`--ls`). The `html::after` layer and `data-look-lift` are gone.
- The look saved for the head script is now {mode, page, surface, text,
  grad, layer, page2, still}.

### Oct 30: account-sheet colors tint the site; swaying gradients

- The owner: "make it so those colors on the account setting can also
  change the website colors and add like a gradient color option ...
  like that discord gradient look where the color like sways".
- Account sheet (AccountSheet.jsx): a Color dot is the accent AND a tint
  of the whole site (`tintOf`: 16% of the color on the dark page, or on
  white when the site is light; White is the plain page). A new Gradient
  row (site-look.js `GRADIENTS`: Aurora, Candy, Sunset, Ocean, Grape,
  Mint, Lime, Ember; + opens Settings). The sheet talks to app.js through
  `window.propscoutColors` (`current`, `pickColor`, `pickGradient`) and
  listens for `propscout:colors`, so it saves and syncs like Settings.
- Settings: Gradient chips (Off first), From / To pickers, a Sway switch.
  The accent object carries `grad: [from, to] | null` and `sway`; a
  Background swatch turns the gradient off; the gradient follows the
  background's dark or light (30% of each color on the page).
- (Replaced, see the section above.) How it was: `data-look-grad` made the `html::after` layer twice the screen's
  size with a 115deg band of the two colors' layers, swaying on a 16s
  transform (no repaint); the name (`.vortex-sidebar-me-text > b`,
  `.as-name`) gets the raw colors as moving gradient text. Still with
  Sway off (`data-look-still`) or reduced motion. The head script applies
  gradients before the first paint too.
- A strong color on a light site can't always be drawn exactly (the flip
  clips it): `lookOf` then reports the nearest color it draws. Very
  bright yellows look duller in the light-mode color pickers (flipped
  twice).

### Oct 30: a Background color for the whole site (Settings)

- The owner: "a new color setting that changes EVERYTHING ... incase i
  dont want to use black i can use white grey pink different brightness
  etc i want cool customizations". Settings, Accent studio: Background
  (10 swatches: Black, Graphite, Navy, Forest, Plum, Pink, White, Light
  grey, Blush, Sky, plus Custom, a color picker) and Brightness (-30 to
  +30) replace the old Background tint slider. Per device, saved in the
  accent object (`vortex_custom_accents`: `base`, `bright` and the
  worked-out `look`), so it syncs with the account and goes in presets.
- (Replaced by the build-time greys, see above.) How it was (most pages paint their own dark colors, so theme variables can't
  reach them): `src/site-look.js` + `src/site-look.css`. A dark color is
  a full-screen `html::after` layer in screen blend (`data-look-lift`,
  `--look-lift`); a light color flips the site (`data-look="light"`:
  invert + hue-rotate(180deg) + brightness(1.0408) on `html`), with
  photos, logos, video and canvas flipped back and PropScout's white logo
  and mark left to flip to black. The layer's color is solved so the page
  lands on the picked color: checked in Chromium, every swatch within 1
  shade (tests/site-look.test.mjs does the math). Readability limits: a
  dark page never lighter than ~#4C4C4C, a light one never darker than
  ~#C6C6C6. Black can't go darker than the site's own #0A0A0A.
- Gotchas: modal dialogs are drawn in the top layer, outside `html`'s
  filter, so `dialog:modal` takes its own copy in light mode (and gets no
  tint layer). In light mode the color pickers, preset previews and the
  account sheet's color dots flip back so they show the real color. The
  `:where()` on the image rule matters: an ID inside `:is()` outranked the
  logo exception. `index.html`'s head has an inline script that applies
  the saved look before the first paint (no black flash on a light site).
- An old Background tint is turned into the background it made
  (`withBackground` in app.js), so nobody's colors jump. The admin's
  "everyone sees this" theme still sends only the accents and tint
  (`site_controls.py` checks those fields); its tint now shows as a
  background the same way. A site-wide background for everyone would
  need `site_controls.py` to accept `base` / `bright`: a next step if the
  owner asks.
- Also fixed: Settings showed an empty notice bar under "Make it yours."
  (`.site-appearance-notice` had display:flex over `hidden`).
- Light mode limits: emoji in text flip too (darker); an element's own
  CSS filter on an image gives way to the flip-back.

### Oct 30: the computer Finder board, open and fuller

- The owner, on a 2560-wide screen: "make it more fuller clean and higher
  quality it looks so low quality right now and isnt pleasing to research
  with". Computer only (min-width 761px); the phone cards are unchanged
  apart from the sort chips' new words.
- No frame: the bar, controls and board sit on the page (`--fb-page` =
  `--theme-bg`, which the sticky column titles use so they don't show as
  a strip). The page cap is 1880px (was 1700, `unified-finder.css` top).
- `finder-desk.css` (bar and controls, rewritten): sports as words with
  logos, the picked one on a soft fill; search and Apps as soft 44px
  fields; the filters as soft chips as wide as their words, Saved and
  reset at the row's end. No outlines anywhere.
- `finder-board.css` computer block (rewritten): rows 66px on faint rules,
  hover shade, rows ease in (`--i` from Row's index); 44px photos; the
  line 18px with More green / Less red; Defense, L10 avg and Streak
  numbers colored for the pick (Row's `defTone` / `avgTone`: a defense
  in the most-allowed third is good for a More, the fewest-allowed third
  for a Less); each hit rate is its % in its color, the record beside it
  and a 4px bar filled to the rate (fills in on show) instead of the
  gradient boxes. Titles in words: Defense, L10 avg, Streak, Season (the
  phone cards still say SZN). Pagination soft, the rows-per-page select
  no longer has a box inside a box (its trigger has min-w 160px from the
  shared Select: override it).
- The player trends page opened from the board is unchanged (it still
  has its older boxed tiles); offer it as a next step if the owner wants
  it to match.

### Oct 28: are our New Orleans vs centers ranks right? (yes)

- The owner showed Jokić PR vs NO: ours "each center 11.8 points (1st
  most)" and a 96, another app "22.7, 7th most", and ChatGPT calling our
  "22.7 · #1 / 4.0 · #1" unverified (getBettor 22.7 #25, NBA House 32.3 #1).
  Recounted from sportsdataverse's box scores (same files as the Kings
  check below; drop the WORLD / STARS / STRIPES All-Star teams):
  - Both seasons, 85 games (what the score reads): each center 11.9 pts
    1st most, 7.7 reb 1st; all centers together 18.4 3rd, 11.9 2nd.
  - This season, 3 games (Zubac 16/15/0, Hayes 17/5/2, Jokić himself
    35/15/10 on Oct 24): each center 22.7 / 11.7 / 4.0, 1st most in all
    three; together the same numbers but 3rd / 10th / 6th, because NO's
    opponents played one center a game while other teams faced two or
    three. The other apps add all centers together (their own position
    lists), so 22.7 lands 6th-7th there.
  No bug: each source counts differently. Nothing changed on the site.

### Oct 28: Props tab, matchup page and Pick Builder redesigned; save to slip

- The owner (screenshots of the list, the matchup page and the Pick
  Builder): "redesign this whole thing make it look nicer and easier to
  research DONT REMOVE DATA ... ONLY DO A VISUAL REDESIGN AND NOTHING
  SHOULD LOOK ALIKE ... also add a button to save a prop to our bet slip
  and redesign the Pick Builder and make it easier to navigate it".
- The look (all three), after two misses the same day: a first stat-sheet
  take (Barlow Condensed capitals, neon solid score blocks, white pill
  switches) got "straight AI slop ... not professional or polished at
  all", and a calmer boxed one got "the thing i dont like is how boxy
  things are ... it all looks like low quality components". What's live
  is open: no outlines anywhere. The site's Inter in sentence case,
  numbers tabular; tabs are words with an underline (the Props tab's
  glides, `use-ink.js`); switches, filters and chips are words whose picked
  one sits on a soft pill; the list's rows lie on the page between faint
  rules; scores are colored numbers (75+ green, 60-74 soft green, 40-59
  grey, under 40 coral), no badge; the only containers are soft fills with
  no border (the preview, the matchup page's sections, the opened soft
  spots / track record, the Pick Builder); nothing boxed inside them
  (number tiles are just label + number). The list page is capped at
  1480px and centered (`#props-league-root:not([data-page=player])`, the
  player page's CSS lifts the cap for itself, 1560px). Don't bring back
  borders, condensed capitals or solid neon blocks.
- Props list (`src/MatchupList.jsx`, `src/nba-matchups.css` rewritten):
  title, search, a Slip button with the count (opens the Pick Builder) and
  refresh across the top; the games as stubs (a strip, sideways on a
  phone, wrapping on a computer; the old game dropdown and sidebar list
  are gone); the stat tabs show how many props each has; on a computer Sort /
  Lines / Players and Soft spots / Track record sit in the open on one row
  (a phone keeps the Filters button). Rows: the Last 10 bars now go up or
  down from his line by how far over or under he went; L5 / L20 / season
  join Last 10 when the list is 920px+ wide (container queries on
  `.nm-table`); the rank sits on the photo on a phone. The preview beside
  the list (1500px+) has Save to slip and Open his matchup page right
  under the line and score, and a + on each of his other lines.
- Save to slip (`src/SlipToggle.jsx`, `slip-toggle.css`): a + on every row,
  in the preview, on the matchup page's lines and in its pinned bar. It
  puts the line on the one slip as More (`finderSlipProp`, the same ids as
  the Finder's stars, so a line saved in both places is one pick) and
  takes it off again; app.js shows its usual toast. One `useSlipIds` per
  page, handed down.
- Matchup page (`src/MatchupPageShell.jsx` Hero, Oct 28 block at the end of
  `src/sports/wnba/nba-scout.css`; the old banner rules are deleted): the
  banner is a player card (photo on a tile of his team's color, name,
  facts, next game) with "His lines tonight" (one per stat, of this line's
  kind, each with its +). NBA and NFL pass `lines` and their stat names to
  the shell. Every section is its own panel on a 12px grid (10px on a
  phone); the stat tiles are cells split by hairlines; the grade's score
  is a solid badge (`data-tone` on `.ng-score`, NbaScout and the NFL page)
  over a ticked tough-to-soft scale.
- Pick Builder (`src/PickBuilder.jsx`, the panel half of
  `src/pick-builder.css`; the Finder star menu above it is untouched), then
  "I want a nicer builder like high quality looking": a slip with no
  outlines. A ticket mark and the title over "3 of 6 picks" and six slots;
  each pick a row (photo with his team's logo, name and game, the x), its
  line large with an Over / Under switch beside it (Over first, green with
  an up arrow; Under red with a down arrow), the books' prices as a quiet
  line under it ("Standard" / the tier / the price); Export full width (a
  dim surface until it can export), Copy link and Clear as quiet buttons,
  all held at the bottom while the list scrolls. In the desktop rail the
  links step aside while it's open; its "Menu" button closes it.
- Checked with fixture data at 1600, 1280 and 390 wide.


- The owner: "i hate this desktop layout design its like low down ... i
  want a normal page thats higher up". From 761px the Props tab drops the
  site banner (`.hero`, 133px) and its page padding goes 56px -> 14px, as
  the Finder, Cheat Sheets, Line Moves and the rest already do
  (`src/nba-matchups.css`, top). The league tabs now sit at 14px and the
  list frame at 67px (was 242px). Phones unchanged.

### Oct 28: a new Props concept, dropped

- The owner liked LineCrush's page (the site shown in a tablet and a phone)
  and asked for something as eye-catching. Three mockups (a card deck, a
  clipboard, an arena board) got "yeah i hate those designs". They then
  picked only the device frame: the Props tab inside a tablet or phone
  frame on a computer, with a Tablet / Phone / Full page switch. It was
  built (the site at `/props?device=1` in an iframe) but the owner called
  it off before it shipped: "ok lets just give up on that". Nothing was
  pushed. Don't bring the idea back unless they do.

### Oct 27: Finder cards without boxes; Lines tab on the NBA player page

- The owner, on the phone Finder: "I don't like how it's just squares ...
  the prop strips where it shows the prop and the trends last 5,10,15
  etc it's like rectangles where they are placed in". Phone rules only
  (`src/finder-board.css`, max-width 760px; the computer table is
  unchanged): DEF / AVG L10 / STREAK are plain numbers with thin rules
  between (no grey strip), and each hit rate is its label, the % in its
  colour, the record, and a thin bar filled to the rate (`--rate`, which
  Heat in UnifiedFinder.jsx already set) instead of a coloured box. Both
  cells need `justify-items` / `justify-content: start`: the computer
  rules centre them and Chromium applies justify-items to block cells too.
  (The old standing note "the Finder stays as is" is overridden by the
  owner here, for these cards' look.)
- "put the line movement in its own tab in the matchup page ... so it's
  not in the way of other research": a fifth tab, Lines
  (`NbaMatchupPage.jsx` TABS), holds `LineMovement`; it left Overview. On
  a computer it's a section (`mp-sec-lines`) in the research column. Five
  tabs fit a phone: `.mp-tabs[data-count="5"]` shrinks the labels
  (MatchupPageShell.jsx sets data-count).

### Oct 27: Line movement on the NBA player page

- The owner asked "Where is the line movement" (idea 5); first version had
  a "His line by game" chart under tonight's moves. Then: "Remove the
  bottom his line by game ... make the line movement better more sleek and
  compact add actual icons and logos ... premium like polished". Now
  `LineMovement` in `src/sports/wnba/NbaFacts.jsx`, first under His games:
  header with the PrizePicks logo (`/prizepicks/logo.png`) and how long ago
  the NBA lines were last checked; one grouped list of tonight's lines that
  moved (page's own first, accent edge): a toned mark (trending up / down,
  pulled), the stat with "N moves · time" or "Pulled time", a small step
  chart of its path, the number now with "+1 from 21.5", a tap for each
  move's time on a dot timeline; a line pulled tonight (off the board)
  still shows, struck through; the unmoved ones as "Steady" chips.
- Server: `/api/wnba?league=nba&resource=line-history&player=` returns
  `moves` (`line_moves.player_moves`: every move still on the list, 1500
  across sports, so a busy day's early moves can roll off) and `checked`
  (`line_moves.checked()['nba']`). The by-game closing numbers and
  `line_archive.player_lines` were removed with the chart. Nothing new is
  recorded. Tests in tests/test_line_moves.py.

### Oct 27: Home / away, Minutes & shots, Rest on the NBA player page

- The owner picked 4 of 6 ideas (1-4; 5 line history and 6 spread/total
  not asked for yet). `src/sports/wnba/NbaFacts.jsx`, on Overview under
  His games (phone: after His games; computer: in the games section):
  - Home / away: the prop's stat over the row's line at home and on the
    road, hits/games, % and average; this season once it has 10 games,
    else both seasons the log holds (the note says which); "Tonight" on
    tonight's side.
  - Minutes & shots: last 10 games' minutes as bars with a dashed line at
    his usual minutes, then a table of Minutes / Shots (FGA) / Threes (3PA)
    / Free throws (FTA) for L5, L10 and SZN. SZN is "Last SZN" until this
    season has 5 games. L5/L10 go green/red at 12% and half a unit from it.
  - Rest (beside the injury report): both teams, Back-to-back / 3rd game in
    4 nights / N days off, last played, plays again tomorrow. From
    `league.rest`; `restBefore` moved to `src/rest.js` (slip-matchup.js
    re-exports it) with a new `nextGameIn` (tests/nba-rest.test.mjs).

### Oct 27: Depth tab redone

- The owner didn't like the first version (slot rows of wrapping chips:
  G, G, F, F, C, which also put Castle at C and Wembanyama at F, and
  outlined Champagnie as "him"). `NbaDepth.jsx` now: STARTERS, last game's
  five as photo tiles (5 across from 560px, 3 over 2 on phones so
  Wembanyama / Antetokounmpo fit; a hyphenated name may wrap), position
  letter + minutes; BENCH, everyone else with minutes, most first, a
  minutes bar (full = 40) and the number; INJURY REPORT, report entries
  with no minutes lately or not in the rotation, with the injury. Tonight's
  status on every player, sitting players faded, "Next up for <starter>"
  on the bench player at the sitting starter's position (then the nearest)
  with the most minutes. Minutes are the rotation's `min` (his last 5
  games), matching the card's note. His own tile/row is outlined, matched
  on id and name together, then name, then id (`lineup` in NbaDepth.jsx):
  the board's id and the box score's can disagree. Healthy players with no
  minutes are left out. The slot layout (`depthRows`) stays for the
  Finder only.

### Oct 27: the line on the player page's chart

- The owner sent Wembanyama H2H: a 28 drawn under the 27.5 dashed line.
  The line was placed right; the tallest bar was short. Its number above
  it made the column too tall, so flexbox shrank the bar (about 9% fewer
  pixels per point than the others). `.nba-mp .mp-bars>:is(span,button)>*`
  now has `flex-shrink:0` (the number sits in `--mp-bars-room`), and the
  2px dashed line is centred on its value (`translateY(50%)`). Measured in
  the browser: same pixels per point on every bar, line within 0.1px.

### Oct 27: double-click a Props row to open his page

- The owner: "make it so when i double click it opens the prop and i dont
  have to click the open his matchup page". On the big-screen Props list
  (list + preview, 1500px and up) one click still picks the row for the
  preview; a double-click on the row opens his matchup page
  (`PropRow` in `src/MatchupList.jsx`, `onDoubleClick`). Phones and
  smaller computers are unchanged: one tap already opens the page.

### Oct 27: Depth tab on the NBA player page

- The owner: "can we add a depths thing here" (the Overview / Matchup /
  Stats tabs). New 4th tab "Depth" (phones) and a Depth part in the
  computer dashboard (column 1 on a big monitor, column 2 below that):
  `src/sports/wnba/NbaDepth.jsx` DepthCard, his team / tonight's opponent
  switch, five slot rows (G, G, F, F, C): last game's starter first, the
  bench by minutes (min10, else the rotation's min), tonight's report on
  each player (Out / Doubtful / GTD...), "Next up" for the first healthy
  player behind a starter who sits tonight, his own chip outlined. The
  rows come from `src/sports/wnba/depth.js` `depthRows`, moved out of the
  Finder's WNBAPlayerPage.jsx (which now imports it; same behaviour) and
  given a position reader: the NBA page passes `positionCode` so PG/SG read
  as guards.

### Oct 27: tap a game on the player page's chart

- The owner: "make this look nicer ... the trends closer to each other ...
  when I click on them show the info like the Finder ... minutes ... the
  starters who were out and did he start or not ... I need to know if it
  matches tonight's matchup". `MatchupPageShell.jsx` Trend: bar columns
  are at most 54px and centered (L5 no longer spreads across the card),
  solid colors, opponent with @ for away and the date under each bar. On
  the NBA page (`notes` + `tonight` props from NbaMatchupPage.jsx) a bar is
  a button; the picked game (default the latest) shows under the chart in
  `GamePanel`: opponent, date, his number vs the line, W/L and score,
  Started / Bench (with "same as tonight" or tonight's role when
  lineup-role knows it), usage, MIN/PTS/REB/AST/3PM/STL/BLK/TO (the line's
  stats outlined), FG/3PT/FT, then who sat on his team and on theirs (season
  points, "starter" if he usually starts) with "Out tonight too" / "GTD
  tonight" from tonight's injury report, and for this season's games "Out
  tonight, not out this game: ..." for his teammates.
- Server: `context.game_notes` (resource=game-notes, also the Finder's game
  cards) now marks each player who sat with `starter` (started half his
  games) and adds `oppOut`, the other side's who sat, same rule (6+ points
  a game over 3+ games, top 3). NFL's chart is unchanged (no notes).

### Oct 27: the Props list on a computer, list + preview

- The owner ("make a better layout design", screenshot at ~2000px wide):
  from 1900px the list had been two columns of rows that read 1 left,
  2 right, with wide gaps across each row. Now (`MatchupList.jsx`
  `Preview`, "Big screen" block at the end of `nba-matchups.css`):
  - Always one ranked list (the two-column rule is gone).
  - From 1500px (`picking`), a preview of the picked prop sits beside the
    list and stays in view while it scrolls: photo, team, game, the line,
    the matchup with its label, his last 10 games as bars against the line
    (opponents under them), L5 / L10 / L20 / season hit rates, what made
    the score (the same `Reads` as a row's Why), his other lines tonight
    (each with its score; a tap shows that one) and "Open his matchup
    page". A row click picks instead of opening the page; rows have no Why
    arrow there. Below 1500px nothing changed (a row opens the page).
  - For the preview to stay in view, `position:sticky` had to work: on the
    Props tab from 1100px the page body is `overflow-x:clip;
    overflow-y:visible` (site-wide it's `hidden/auto`, which stops sticky).
    Phones are untouched.

### Oct 27: whose Kings numbers are right (ours vs RotoBot)

- The owner showed Wembanyama vs SAC: ours "121.1 allowed, 4th most",
  RotoBot "124.0, 6th most", and forwards 11.2 points (4th most) vs 43.0
  (12th fewest). Checked on sportsdataverse's box scores (reachable at
  github.com/sportsdataverse/sportsdataverse-data/releases/download/
  espn_nba_team_boxscores/team_box_YYYY.csv, and espn_nba_player_boxscores/
  player_box_YYYY.csv; 2027 = the 2026-27 season; no pandas here, use csv):
  - The Kings' last season + this season (85 games): 121.1, 4th most = ours.
  - This season alone (3 games): 124.0, 6th most, pace 103.5 = RotoBot's.
  - RotoBot's "vs forwards" is all forwards together, this season only (our
    count: points 44.3, assists 9.3, steals 3.3, near its 43.0 / 9.3 / 3.3);
    ours is each forward, both seasons.
  Both right, different games. The defense card (`TheirDefense`) now has a
  This season / Both seasons switch (shares the shot chart's saved choice,
  `propscout:shot-season`; 'last' shows Both there) and says how many games
  ("3 games", "85 games, last season included"). This season hides the
  "Shooting and more" rows (kept for the whole sample only). The score
  still reads both seasons until teams have 15 games.

### Oct 27: the Props tab, premium but plain

- The owner: only they will have the Props tab now ("make it feel admin and
  premium ... surprise me"). A first try (gold "Private" pill, pulsing
  live dot, a stats strip, glowing score rings, gradient title, court-line
  art) got: "I don't want it to look like it was made with AI, I don't want
  the futuristic look, I want nice looking animations not AI slop". Don't
  bring any of those back: no glows (text-shadow / glow box-shadows), no
  gradient text, no animation that loops forever, no decorative line art,
  no gold badges, no KPI strips. Think sports app (solid colors, team
  colors, plain type), with short motion that has a job.
- What stayed (`src/MatchupList.jsx`, "Clean" block at the end of
  `src/nba-matchups.css`):
  - Title with "Updated 8:44 PM · 140 props" under it.
  - League and stat tabs share one underline that glides to the picked tab
    (`src/use-ink.js`).
  - Soft spots (`SoftSpots`): every defense on the board by stat, the
    average matchup of the props against it, as a flat colored table.
    Phone: teams down, stats across; computer: teams across. A tap lists
    only the props against that defense in that stat, with an "Against
    CHI's defense" chip to clear it (`facing`; picking a game clears it).
    It and the track record are two buttons side by side; both start
    closed, the device keeps which was left open (`props-fold`).
  - Rows: a rank column (top three in white), the matchup number with its
    bar as before (its glows and the 90+ pulse removed), Last 10 with ten
    small bars of his games against tonight's line (`Spark`, `row.gameLog`).
  - Rows ease in (6px, 35ms apart), bars fill, panels fade open.
  - The list's background is a plain dark gradient now (the accent and
    green glows are gone). The player page keeps its team-color wash; its
    gauge glow is gone.

### Oct 25: cleaner list, full rosters neutral

- The owner: the list looked crowded ("hitting and prop grade and blowout
  stuff"), wanted just the matchup like RotoBot. Rows now show the photo,
  name, line, game, a big matchup number with a bar under it, and a quiet
  Last 10 (`5/10`). Gone from rows: Prop grade column and sort, Hitting
  pill, Blowout mark, Starter/Bench, "Strong edge" text, "% over". Sort is
  Matchup | Last 10. The Why panel keeps the blowout and role notes; the
  track record shows matchup bands only. Prop grades are still computed
  and still reported to the track record in the background.
- The owner: Reaves @ UTA (the league's softest defense) read 44 for
  points. Cause: with nobody out on either team, the who's-out reads took
  up to ~38 points off (centred on a usual night's minutes out). Now only
  minutes out beyond a usual night count (`beyond()` in
  nba-matchup-score.js); a clean report adds nothing and shows no line.
  This shifts ordinary nights up versus the backtest's bands, so the
  out-of-sample numbers in the file's header are no longer exact: watch
  the track record. If it should be re-fitted, the backtest is in
  `tools/nba-backtest/`.
- Same night, the owner: Reaves @ UTA still only 79 ("his matchup is
  great"). On the backtest's scale a defense alone topped out in the low
  80s; the 90s were left to injury nights. Now each stat's opponent reads
  are stretched (`STRETCH` in nba-matchup-score.js) so an opponent 1.65
  spreads soft on all of them reads 97. On last season's numbers the
  opponent alone now spans about 1-98, median 49, ~8% at 90+. The
  backtest's own number is kept as `calibrated` and is what the Analyzer's
  chances and tiers read (slip-matchup.js `odds`, slip-check.js), so the
  stretch changes what members see, not the model's chances.
- Then: a starter (lineup-role.js: started his team's last game) is
  scored on the opponent alone. His teammates out / back reads are left
  out for him; a bench player still reads them; the opponent's players out
  count for everyone. A who's-out line that adds 0 points isn't shown.
  Checked on last season's numbers: every stat and combo scores 0-100,
  medians 42-52, 2-14% at 90+.
- Slip Analyzer speed (the owner: "buggy and takes forever loading to
  give a rating"). Server (slip_reader.py `read_slip`): the screenshot
  readers ran one after another with 25-40 s timeouts each, so a slow Groq
  could run past the 60 s function limit and fail after a minute. They now
  race (`race()`, as `read_bet` does): Groq vision, Gemini beside it after
  8 s (SLIP_HEAD_START) or a failure, then the OCR text read; first answer
  wins, 45 s at most (SLIP_DEADLINE). Page (SlipAnalyzer.jsx `run`): it
  waited for every league's board (all 7) before grading; now only the
  leagues on the slip (all of them only when a leg's league wasn't read),
  each held to 12 s, other boards used if already in; matchups held to
  8 s, learning to 3 s, each pick to 15 s (then graded from the board
  without the lookup). The ~1.7 s of deliberate pauses between steps are
  gone. 4 errors in tests/test_slip_reader.py are older (they import
  analyze.py / api modules this container can't load).
- Filters on the Props list (the owner: only regular lines and starters,
  or only Demons, or quick Goblins). Two switches under sort: Lines
  (Regular / Goblins / Demons / All, default Regular) and, where the
  league knows starters (the NBA's rotation), Players (All players /
  Starters / Bench; one the rotation doesn't list shows under neither).
  Both remembered on the device per league (`props-kind:<league>`,
  `props-role:<league>`). The store now keeps one line of each kind per
  player and stat (props-lines.js `pickLines`: the standard, the highest
  Goblin, the lowest Demon); `mainLines` keeps the old rule (standard,
  else lowest Demon, never a Goblin) and is what the track record gets, so
  its rates stay comparable. Goblins show PrizePicks' goblin icon beside
  the line, as Demons do. Hit rates now load for those extra lines too.
- Look (the owner: "animations ... colors ... not just black and
  boring"). Pages stay solid and dark; color comes from the content.
  List: each row washed faintly in the player's team color (league.teams
  color) with a team strip and a ring on the photo; scores glow in their
  tone, 90+ pulse softly; the first 14 rows slide in one after another and
  count their scores up (`src/count-up.jsx`), bars fill; Why unfolds;
  Goblins/Demons chips green/red. Player page: accent from his team
  (`--mp-accent` mixed with white), banner eases in, each tab's sections
  fade up, averages count up on a team-tinted wash, chart bars grow one by
  one (good green, miss pink), the gauge knob slides to its score, tiles
  pop in tinted by tone, defense bars grow from the middle. Everything is
  in the "Personality" blocks at the end of nba-matchups.css and
  nba-scout.css, off with reduced motion; entrance animations use
  `backwards` fill so nothing keeps a transform.
- Background (the owner: "a nicer background, not just plain black").
  The NBA/NFL Props pages now paint #app-shell edge to edge (the panel goes
  clear): the list a deep slate with soft accent and green glows from the
  top, a player page his team's color glowing from the top and tinting the
  page all the way down (MatchupPageShell sets `--props-team` on
  #app-shell), both with a fine grain. The banner fades into it and the tab
  bar is clear, frosted when pinned. Rules at the end of nba-matchups.css
  (Background) and nba-scout.css. The site's background photo and glow
  still stay off on the Props tab; this replaces the flat black only.
- Compact top (the owner: "I see all buttons then I have to scroll down
  to see props"). Title row is one line (the blurb, now shorter, only on
  wider screens) with a small refresh; one row of 40px controls: search,
  game, and a Filters button (badge = how many are set away from the
  usual). Sort / Lines / Players open under it as a small panel; when it's
  closed, the ones set show as green chips that clear with a tap. Stat tabs,
  track record (one line) and the table sit tighter. Rules in the "Compact
  top" block at the end of nba-matchups.css.
- Desktop (the owner: "not a good layout for pc ... a small centered
  floating ui"). From 1100px (`src/use-wide.js`), the NBA/NFL Props panel
  takes the screen's width (to 2200px). List: a sidebar on the left
  (title, search, Sort / Lines / Players always open, every game listed
  with logos, time and count) and the table filling the rest; two columns
  of props from 1900px. NBA player page: no floating card; a big banner,
  then every section at once in panels (`.mp-dash`): grade + why |
  averages, his games, injuries | research (shot / rebound / assist
  charts, play types, defenders, vs them), then position ranks + game log;
  three columns from 1500px, two below. The tabs become pills that jump
  to each part and light the one in view. Phones and tablets keep tabs.
  NFL player page still uses the old two-column tabbed layout (wider now).
  Rules in the "Desktop" blocks at the end of nba-matchups.css and
  nba-scout.css. tests/slip-matchup.test.mjs's NHL test fails by date
  (its fixture's last game is now "first game back"), not from this work.
- Desktop, round 2 (the owner: "I don't want it just floating, I want a
  template on it ... I don't like these gaps"; his screenshot showed the
  page still in the site's narrow container). Both the list and the NBA
  player page are now one framed surface (border, rounded corners, solid
  dark fill) that breaks out of the container to the screen's width:
  `width:var(--frame)` with `--frame:min(2200px,100vw - 80px)` and
  `margin-left:calc(50% - var(--frame)/2)` (assumes the panel is centered,
  as .tab-panel is). Player page: banner at the top of the frame, a bar
  with the section pills, then columns split by thin lines, each column
  its own stack (`.mp-dcol` > `.mp-part`), so no holes: 3 columns from
  1500px (grade + ranks | season, his games, injuries, game log |
  research), 2 below (grade + ranks + research | the rest). List: the
  sidebar is the frame's left pane.
- Pop-ups (the owner: the shot chart opened from the bottom on a computer,
  and the page under any pop-up still scrolled). `src/scroll-lock.js`
  (`lockScroll` / `useScrollLock`, counted, keeps the scrollbar's width as
  padding) now holds the page still under the NBA chart sheets, the
  Analyze pop-up and My Bets' form. From 761px the chart sheets open in
  the middle over a blurred page (`.mp-sheet-panel[data-kind]`), the shot
  chart 1180px wide with the court beside its zones from 1000px; phones
  keep the sheet rising from the bottom. Focus starts on Close; Escape
  closes. Use useScrollLock for any new pop-up.
- Back arrow bug (the owner: back from a player page went to the Parlay
  Builder). A history entry left from before a reload (app-update.js
  reloads after each release; app.js keeps `...history.state` on load)
  still said `nbaMatchup`, so back trusted it and went one page too far.
  MatchupList.jsx now marks each pushed entry with a token made when this
  visit opened it (`opened` ref); only that token counts, a stale one is
  cleared on load, and back without it just closes the page.
- Back arrow, round 2 (the owner: "sometimes" still another page, phone
  and PC). app.js's tab switch did `pushState({...history.state})`, so a
  player page left open while visiting another tab put its mark on that
  tab's entry; back trusted it. app.js (tab switch and first load) and
  CheatSheets.jsx no longer carry `nbaMatchup`, and MatchupList.jsx only
  calls history.back() when `history.length` is what it was right after
  the page opened; otherwise the arrow just closes the page.
- Write-ups for Discord (the owner's community posts, admins only:
  `siteIsAdmin()`). A "Write-up" button on an NBA player page's banner
  opens WriteupSheet.jsx: pick one of his lines, "Add to post" (legs from
  several players' pages gather in a slip kept on the device, at most 6),
  title (PLAY / MINI NUKE / NUKE / EXCLUSIVE PLAY / LOCK), units,
  confidence, reasons per leg, an editable text box and "Copy for
  Discord". src/writeup.js `legFacts` builds only reasons FOR the over,
  strongest first: what they allow his position (dvpEach), their defense /
  pace, rebounds and FG% allowed (misses to clean up), assists and threes
  allowed, his best shot zone vs their zone defense, his rebound / assist
  chances and 3PA volume (player-context opportunity), his last 10 / last
  5 / games vs them against the line, how similar players did vs them
  (player-context similar), teammates and their players out tonight.
  `formatPost` writes ## title, **bold** legs, • reasons, -# small lines.
  No odds (the site has none). Tests: tests/writeup.test.mjs.
- Write-ups, round 2 (the owner: different emojis, not a copy of the
  posts he showed; fewer numbers, explained for people who don't know
  sports). Reasons are plain sentences with at most a place ("3rd most")
  or "8 of his last 10", never decimals; teams by name ("the Heat").
  PropScout's own layout: `## 🔎 PropScout PICK · 2-Leg Parlay`, a -#
  details line (sport, units, confidence), each leg as a ### heading with
  its reasons in > quotes, each starting with its own emoji (🎯 position,
  🛡️ defense, 💨 pace, 🧲 / 🧱 rebounds, 🤝 assists, 🏹 threes, 📍 zones,
  📈 / 🌡️ form, 🔁 vs them, 👀 similar players, 🚑 who's out), a -# grade
  line and a -# sign-off. Labels: PICK / TOP PICK / BEST BET / LEAN /
  SLEEPER. Don't bring back ☢️, "Write-Up 📝", "Confidence Rating ⭐" or
  "BOL & React": those were the other account's. Slip key is now v2.
- Write-ups, round 3 (the owner posts in a general community, not his
  own): the post is only the analysis. No PropScout name, no matchup
  grades, no sign-off: `## 🏀 NBA PICK` (· N-Leg Parlay), an optional -#
  units / confidence line, then each leg's ### heading and > reasons.
  The pop-up was under the phone's dock (.tab-panel's z-index:2 caps
  anything inside it): NbaMatchupPage now renders its pop-ups through a
  portal on document.body inside `.nba-mp.mp-layer` (a frameless wrapper
  so the page's colors still apply). Write-up screen rebuilt: his lines
  as small cards, the leg with Add, the parlay's legs as chips, one row
  of options, a Discord-look preview (or Edit text) and a Copy bar stuck
  to the bottom (safe-area aware), nearly full screen on a phone.
- Write-ups, round 4: Goblin and Demon lines are their own choices in the
  write-up (icon on the card, "(Goblin)" after the leg's line, key
  player|market|kind), with a +/- stepper to move the line. New reasons
  from his games against the line, strongest first and never repeating
  each other: never under all season (N for N), N straight overs (6+),
  never under in his last 5, never under vs them (2+ games), and how far
  above the line he's been averaging (rounded), then the plain counts only
  where a streak doesn't already cover them.
- Write-up accuracy (the owner checked a post against PropsEdge and
  another AI: "is this true data?"). Three real problems, fixed:
  1. Early in a season league-context blends ALL of last season's games
     in until teams average 15 (BLEND_GAMES): ranks were mostly last
     season's. context.py `this_season_tables` now sends `thisSeason`
     (dvpEach, teamStats, opportunity, zoneDefense, games per team) when
     blended; writeup.js reads it, says "so far this season", and says no
     team numbers for a team with under 3 games. The matchup SCORE still
     reads the blended numbers on purpose (steadier).
  2. ESPN's status can say Out while its fantasy code says GTD (Cooper
     Flagg). _nba_tonight now sends `code`; nba-matchup-score.js
     `CODE_SITS` lets the code decide (GTD 0.5, Q/DTD 0.35, D 0.8, OUT 1).
     This also lowers scores that counted a GTD player as fully out.
  3. Position: writeup.js reads ESPN's position (league.rotation) before
     the props app's (Diabate is a C, PrizePicks said F). The score still
     uses the row's position.
  Still different from PropsEdge by design: we count each player at a
  position (G/F/C), they count the position's total by PG/SG/SF/PF/C.
- Write-ups, round 5: a "Compare him to" Guards / Forwards / Centers
  switch (starts on ESPN's position, else the line's; the writer's pick
  wins: Diabate still came out as a forward). Streak lines never repeat:
  a run reaching back past this season is said once ("..., every game
  this season included"), else "never under all season (N for N)".
- Write-ups, round 6 (the owner: lead with what they give up, not "they
  play fast"; hated Davion's emojis; injuries only when sure and it
  matters). "Give up" reasons lead: his position in the stat, then each
  part of a combo on its own (dvp-pts / dvp-reb / dvp-ast) and points per
  game allowed (teamStats); "the most" / "the 3rd most". Pace is filler
  (weight 1, top 4 only). Form emojis: ✅ straight / last 5, 💯 all
  season, 📊 averaging above the line, 📈 counts, 🆚 vs them, 📋 out.
  Injuries only when ruled out (code/status OUT, not GTD/Q), 24+ minutes,
  and at his spot (or 30+ minutes on his team; their center for a
  rebounding line).
- Write-ups, round 7: a combo's part gets its own line only when it ranks
  3+ spots worse than the combo (no "6th most points" beside "7th most
  PRA"); the vs-them line needs 2+ games and most of them over (no "1 of
  2"). The owner hand-edits titles ("2 MAN · (2x)"), writes "PRA" and
  dropped "(Goblin)": ask before making those the defaults.
- Matchup score, ranked (the owner: "sometimes I don't get why some
  matchups are high or low": P.J. Washington's 3PM vs MIA read 96 while
  MIA allow forwards an ordinary number of threes). The earlier STRETCH
  (opponent reads x~3) is gone: one read could carry a score (threes read
  only 3PA allowed, which MIA's pace inflates). Now (nba-matchup-score.js
  `opponentSide`, `rankedComposites`): each team's opponent reads as a
  weighted average of softness (backtest weights), with what they allow
  his position always POSITION_SHARE (0.4) of it; the 30 teams ranked
  (cached per league object, per stat + position): softest ~98, middle
  50, toughest ~2; his own reads (who's out, meetings) added on top in the
  backtest's points through the tanh curve. `calibrated` (Analyzer odds)
  unchanged. Shown read points are each read's share of the ranked
  score. On last season's numbers P.J. vs MIA went 79/84/63/84/36/77 ->
  75/88/52/68/45/65 (RotoBot 67/70/55/75/53/85); every stat spreads 2-98,
  10% at 90+. The Matchup tab's "Tonight" card is now "What moved it":
  every part (opponent's and tonight's) with its effect, biggest first.
- Matchup score, round 2 (P.J.'s 3PM still 92 live: MIA's 3PA allowed
  +30 and ONE game vs them +18). A single meeting is now shown beside the
  score, not counted (meetingsRead, n < 2); POSITION_SHARE 0.5; "What
  moved it" always lists what they allow his position.
- Jaime Jaquez (Oct 26): "Teammates back -43" for three Bucks who hadn't
  played this season, and no Starter label though he starts. Fixes: the
  rotation now sends `playedSzn` (his games for the team this season,
  context.py `_recent_minutes`); backTonight needs playedSzn >= 1 (early
  in a season the last 10 games reach into last season). Teammate in/out
  reads apply only to a KNOWN bench player (lineupRole starter === false),
  not an unknown role. lineup-role.js `rotationPlayer` falls back to the
  name without Jr./Sr./II/III when the line's id doesn't match (likely why
  Jaquez Jr. wasn't found; his #24 was missing too). An attempt to add
  players missing from ESPN's roster was dropped: it kept departed players.
- Jaquez, round 2: his shot zones and rebound chances were empty. Cause:
  api/wnba.py `_norm` kept name suffixes, so PrizePicks' "Jaime Jaquez"
  never matched ESPN's "Jaime Jaquez Jr.": no ESPN id on his rows (no
  player-context, jersey, role). `_norm` now drops jr/sr/ii/iii/iv/v (names
  of 3+ words) and reads curly apostrophes; the saved directory keys moved
  to v3 (ROSTER_KEYS) so it rebuilds with the new keys.
- Kyrie Irving read "Bench" (Oct 26): he sat Dallas's last game (rest, a
  back-to-back's second night) and the five came from that game alone.
  context.py `_starting_five`: a player whose latest of the team's last 3
  games (SAT_OUT) was a start but who missed its last game competes with
  that game's five on his own start share (then: started last game, then
  minutes); the fill-in starter drops to Bench. Both rotation paths. New
  `playedLast` field; lineupRole adds `sat` ("he sat out the team's last
  one"), and returns null (neither filter) for someone back after missing
  3+ games who'd started most of his own games before.
- Shot chart season switch (Oct 26: the owner compared RotoBot's this-
  season-only chart with ours, which blends last season in until 15
  games). ShotZones (NbaScout.jsx) shows This season / Last season / Both
  (default Both, remembered on the device: localStorage
  'propscout:shot-season') when the league context has `thisSeason` and
  the new `lastSeason` (context.py `last_season_zones`: zone tables only)
  and player-context has the new `zoneSeasons` ({season: zones}). The
  detail line says "this season"/"last season". Desktop pop-up grid rows
  moved down one for it.
- npm's registry wasn't reachable from the container this session, so no
  `vite build` ran here: checked with esbuild + Playwright on a harness
  page and the JS tests (4 failures there are older, missing packages).

## Current project: NBA and NFL matchups on the Props tab

Where members find it: Props tab → NBA / NFL / MLB tabs. Each league is
off by default: Admin → Access → Props tab → NBA matchups / NFL matchups
(`site_controls.py` and `src/site-access-core.js` `PROPS_LEAGUES`). Tapping a player opens
his matchup page; the back button (or the phone's back gesture) returns to
the list.

The owner wants this to work like RotoBot's "Analyze Props" (list of
players with a 0-100 matchup score, then a player page with Overview /
Matchup / Stats), in PropScout's own style, showing only the matchups,
not book odds.

### Files

- `src/PropsLeague.jsx`: the NBA / NFL / MLB tabs on the Props tab (only
  the leagues switched on show).
- `src/MatchupList.jsx`: the list both leagues use, given a config
  (`src/NbaMatchups.jsx`, `src/NflMatchups.jsx`: data store, stat tabs,
  score function, player page, words). `src/props-data.js` is the shared
  keep-warm store (`nba-props-data.js`, `nfl-props-data.js` wrap it).
  `src/MatchupPageShell.jsx` is the shared player-page frame (banner,
  pinned bar, tabs) and the "His games" chart.
- `src/nba-matchups.css`: the list. On "All"
  each player shows once, with his best line. Laid out as a page like the
  player page: NBA/MLB and the stat as underlined tabs, search + game +
  sort in one row of 44px controls, column names on wide screens, rows
  split by thin lines (no cards). The whole Props tab hides the site's
  background photo and glow (`styles.css`, next to `.user-bg-layer`): the
  owner wants solid pages there, nothing showing through or floating.
- `src/nba-props-data.js`: keeps the list's lines and league numbers warm
  and saved on the device (IndexedDB), so the tab opens instantly.
  `src/main.jsx` (`warmPropsLeague`) preloads it after the site opens.
- `src/NbaMatchupPage.jsx`: the player page. Full-width banner (team
  colors, team-logo watermark, photo, two-line name, next game), a slim
  bar + tab bar (underlined, attached to the banner) that pin to the top
  on scroll, then Overview (averages, his games vs the line, injuries),
  Matchup, Stats (position ranks, game log by month). The owner wants it
  to read as one page, not floating boxes: sections sit straight on the
  page split by thin lines (`nba-scout.css`, `.mp-body>*+*`); on wider
  screens the whole page is one surface. Don't bring back bordered cards
  or pill tabs there. On a computer (1100px+) it takes up to 1440px (the
  Props tab widens while a player page is open) with a bigger banner and
  each tab in two columns (`.mp-cols`/`.mp-col` in `NbaMatchupPage.jsx`);
  a column with nothing in it gives the other the full width.
- `src/sports/wnba/NbaScout.jsx` + `nba-scout.css`: the Matchup tab's
  cards. MatchupGrade (stat + opponent, G/F/C switch, verdict, number,
  gauge, six stats in a row), then a "Why this score" label, the
  opponent's defense card (team baseline + "vs guards, by stat" with the
  picked stat marked + his games vs them), play types, likely defenders,
  shot chart sheet, vs that team, position ranks.
- NBA matchup score v3 (Oct 24, owner: "build everything you think is
  best to get our matchups most accurate"). Same backtest, new reads
  (scripts now in `tools/nba-backtest/`, README there; data from
  sportsdataverse's GitHub releases):
  - Who's out: a team's recent rotation players (3+ of its last 10 games,
    one of its last 3, 15+ minutes in them) who sat. Per 30 minutes his
    teammates had out at his position, he beat his average far more often
    (log-odds x 245: points +71/+75 in the two seasons, threes +40/+50,
    assists +65/+44), elsewhere less (+48/+55 points); the opponent's out
    a little (their center for rebounds +26/+21). By far the strongest
    read. Centred on a usual night (`OUT_CENTRES`: about 12 minutes out
    at a guard's position, 17 elsewhere), so nobody out reads a bit
    below. Fitted together, defense flipped sign for rebounds and assists
    (dropped there); last-10-games defense added (`recent`, small);
    back-to-backs too unsteady (opponent's for rebounds only, left out:
    the Analyzer's rest facts cover it); combos weighted by his stat mix
    read worse than the even average (kept even).
  - New scale K 133 (weights in `WEIGHTS`; meetings refitted 70.6 / 45.6).
    Out of sample: 90+ (2.6%) +13.5 points of % over usual, 75-89 +6.9,
    60-74 +2.6, 40-59 even, 25-39 -2.8, under 25 (10.8%) -7.0; best tenth
    vs worst tenth 15 points apart (8 before; points 20, PRA 26). Without
    tonight's report the opponent alone ranges about 18-83.
  - Live: `resource=tonight` (api/wnba.py `_nba_tonight`: each game's
    ESPN injury report via matchup.py, 5 min; a game whose report lists
    nobody is unknown, not healthy) and league-context `rotation` players'
    `played10`/`min10`/`last3` (context.py `_recent_minutes`) and
    opportunity `ptsAllowed10`/`drtg10`. `outTonight` counts Out /
    Suspended fully, Doubtful 0.8, Questionable / Day-To-Day 0.35 (public
    rates; the backtest counted who actually sat). ESPN positions
    (PG/SG/SF/PF) go through `positionCode` (positionOf alone read PG as
    F). The list and the Analyzer load tonight's reports (props-data.js
    `refreshTonight`, slip-matchup.js `loadMatchups`); never saved on the
    device. In the Analyzer the teammates read is marked counted when the
    prop model has used a teammate's absence (`mate:` keys).
  - Shown: list Why ("His teammates out", "Their players out", "Their last
    10 games") and a "Tonight" block on the player page under Why this
    score; footnotes rewritten.
  - Track record (`props_record.py`, `src/props-record.js`): the NBA list
    POSTs what it shows (`resource=props-log`, at most every 10 min per
    tab, games still to come; KV `krazy:props-record:v1:nba:<day>`), and
    `resource=props-record&days=14` grades it against the stored season's
    box scores by score band and Prop tier (pushes left out of rates). The
    list shows it once a band has 20 props. This is the real test against
    PrizePicks' lines (which already price injury news): watch whether
    75+ and Elite beat ~54% over the next weeks, and refit if not.
- Hit-rate round (Oct 24, owner: "make money ... really good hit rate",
  then "Do everything"). Five pieces, each backtested first (scripts 8-12
  in `tools/nba-backtest/`):
  - Teammate back (`nba-matchup-score.js` `backTonight`, read `back`,
    "Teammates back"): a rotation player (20+ min over 5+ games) who
    missed his team's last 3 but played one of its last 10, not listed
    out tonight (questionable counts 0.65). Per 30 of his minutes at the
    player's position about -20 points on the 133 scale (rebounds -31,
    blocks -20), elsewhere -9 (`WEIGHTS` backPos/backOther, centred on
    `BACK_CENTRES`). Signs held in both seasons. Skipped when the team's
    last game is over 20 days old (a season's first game reads last
    season's games). Newcomers (no games for this team in its last 10)
    don't count.
  - Hot shooting (`prop-model.js` `HOT`, `shootingContext`; history ->
    `unified-finder-data.js` `shootingForm`, on NBA rows as `shooting`):
    a projection on recent rates runs ahead of hot shooters. Points x
    (1 - 0.54 hotFg - 0.49 hot3), threes x (1 - 1.67 hot3), combos with
    points by points' share, held to +-12%. Same in both seasons. Against
    his season average hot shooting points the other way (real form), so
    it's a projection fix, not a matchup read.
  - Game line: `nba-odds-history.yml` (by hand) got ESPN lines for 980
    games, all 2025-26 (ESPN kept none for 2024-25), so tested on the
    season's two halves. Starters (28+ min) lose 1.3 minutes at a 10-13
    point spread and 2.8 past 13 but only come in ~2% under projection;
    bench players (15-28 min) beat projection in points, assists and
    threes by 3-4% at 7-13 and 7% past 13. `prop-model.js` `blowoutOf`
    replaced the old guessed cut. The team's expected points (the old
    `scoringRatio`) held up: +2-6% per 10 over usual, kept as is.
    `_nba_tonight` now sends each team's `spread` and `total`;
    `props-grade.js` `withTonight` gives list rows that line as their
    game's odds, and a 10+ spread shows "Blowout risk" (starter) or
    "Blowout boost" (bench) under the Prop grade, with a line in Why.
    `matchup.py` `_odds` now flips ESPN's spread when `details` names the
    other side as favorite.
  - Hitting mark (`props-record.js` `hittingTiers`): the record now keeps
    what each prop needed (`priced`, `pricedRate`, `needed` per band and
    tier). A tier whose props went over more than they needed, by one
    standard error, over 40+ props, gets "Hitting" under its grade and a
    line in Why; the record's grade table shows "Needed".
  - Slip correlations (`slip-correlation.js`): measured on every pair of
    rotation players in a game. Teammates' points ~0 (was -0.05),
    opponents' points ~0.01 (was +0.08: removed), assists with a
    teammate's scoring +0.045 (was 0.08, now under the "together"
    threshold, so smart slips no longer seek those pairs), two centers'
    rebounds -0.06 (avoided), other boards 0. One player's two lines:
    points/threes 0.48, points/rebounds 0.21, assists/rebounds 0.165,
    points/assists 0.15, threes with either 0.09.
- Rebound and assist research (Oct 24, owner: points has shot zones vs
  their zone defense, rebounds and assists only "5th most allowed"). On
  the NBA player page's Matchup tab, beside "Where he scores", two doors
  open sheets (`NbaScout.jsx` ChancesLink / Chances, math in
  `src/sports/wnba/chances.js`): "Where his rebounds come from" (tonight's
  misses on each end: their misses they don't get back and his team's
  misses it gets back, each team's usual met halfway, against his team's
  usual game, his own defensive / offensive boards moved by as much; his
  shares; why they allow what they do: misses, how hard they crash, how
  weak their glass is; who's out with his splits) and "Where his assists
  come from" (his team's baskets and the share assisted, halfway with
  what the opponent allows; his assist share and teammates' shooting;
  baskets allowed, % of baskets assisted against them, FG% allowed). The
  prop's own stat's door comes first. New team-table keys (opportunity.py):
  fgm, fgmAllowed, orebPct, orebAllowedPct, assistedPct, assistedAllowed.
  Backtested first (scratchpad chances.py): alone they line up with overs
  (fgm allowed top vs bottom third +6.1, % assisted allowed +3.9, game
  misses +2.6, their weak glass +2.8) but add nothing on top of
  rebounds/assists allowed, so they explain the score, not join it; the
  sheets say "Arithmetic, not a pick". The without-a-teammate average
  shows only on the prop's own stat's sheet (player-context's split is
  in the prop's market).
- `src/nba-matchup-score.js`: the 0-100 score, rebuilt Oct 22 on a
  backtest like NFL's (the owner's call, after RotoBot's per-player grades
  proved impossible to explain): every 2024-25 and 2025-26 player-game with
  15+ minutes, the opponent read as it stood that morning, against whether
  he beat his own average (season so far, last season worth 10 games). A
  read counts only where its sign held in both seasons; weights are the
  log-odds x 245 (2.5% of props at 90+), score 50 + 50 tanh(points/50).
  Weights a spread (`WEIGHTS`): points defense 19 (points allowed and per
  100 possessions as one read), pace 12, position 3.5; rebounds defense 6,
  position 6, rebounds allowed 18.5; assists defense 5, pace 7.5, position
  13, assists allowed 18; threes only the threes they let teams take 22;
  steals defense 10, position 6, their turnovers 18.5; blocks defense 7,
  pace 9, position 17.5. Out of sample: 90+ (3% of props) beat their
  average 4.4 points of % more often than usual, 75-89 +3.7, 60-74 +2.3,
  40-59 even, 25-39 -2.3, under 25 -3.9. The RotoBot-fitted weights before
  it put 19% at 90+ (+3.3) and 30% under 25. Findings: "vs position" a
  player at a time (`dvpEach`, RotoBot's way) beat the position's total
  and tied per-minute; FG% allowed pointed the wrong way for assists and
  3P% allowed predicted nothing, so neither is read. OKC guards vs Denver
  on last season's numbers: PTS 56, REB 44, AST 62, 3PM 72, STL 25, BLK 66
  (Denver turn it over the fewest). Backtest scripts aren't in the repo
  (ESPN box scores from sportsdataverse's GitHub releases, reachable from
  the container). RotoBot comparisons, for the record: its Denver numbers
  match ours to the decimal, but it gives each guard its own grade
  (points: McCain 89, Wallace 73, SGA 63) and nothing on its pages explains
  that: not his games against them, players like him, his averages, or
  who guards him (McCain and Wallace share Murray). Not chased further.
- Threes and blocks also read his own record (`MEETINGS` in
  `nba-matchup-score.js`, owner's call Oct 22): his last three games
  against the opponent in the two-season history (`meetingsOf` in
  `unified-finder-data.js`; board rows carry it as `row.meetings` from
  `applyWnbaHistory`, the player page works it out from the history, saved
  rows without it reload), against his usual (this season, last season
  worth 10 games): ln((made + 0.5) / (games x usual + 0.5)) x n/(n+3),
  centred (-0.095 threes, -0.114 blocks), weights 80 and 51. Backtested
  with his last-10 form held: consistent in both seasons for threes and
  blocks only (points, rebounds, assists, steals flipped). The log form
  was picked over a ratio for calibration (ratio scored 40-59 props +3).
  It shows as a "Why" line and as "His games against them · Counted in
  this score" on the page. Last season's OKC guards vs Denver, threes:
  McCain 89, Wallace 89, SGA 71, Caruso 89, no meetings 72 (RotoBot 91,
  91, 84, 72). Recent form (last 10 vs his average) predicted far more
  than any matchup read, but lines price it in; it isn't in the score.
- Props lists' lines (owner's rule, Oct 22; `src/props-lines.js`, NBA and
  NFL): one line per player and stat, the standard one; a stat PrizePicks
  posts only as Demons shows its lowest Demon (marked "Demon" in red); a
  Goblin never shows.
- Dunks (Oct 23): PrizePicks' NBA "Dunks" lines had no history (the box
  score has no dunks), so the Finder showed them blank. Now
  `periods.dunk_counts` counts made dunks from ESPN's play-by-play shot types
  ("Cutting Dunk Shot", "Alley Oop Dunk Shot"...; ~12,000 made in 2025-26,
  Zubac 1.7 a game) into each stored game side as `dk` ({pid: n}, None when
  the plays and box disagree), `backfill_periods` fills older games newest
  first on the moves timer (every few minutes; it now runs beside the
  line checks from the start instead of waiting behind them, which mostly
  starved it), and `api/wnba.py _with_periods` adds
  `player_dunks` to his game logs (absent, not 0, for a game not counted).
  The market is `player_dunks` ("Dunks"); context/matchup tables don't cover
  it (`periods.PLAY_MARKETS`), so no matchup score or player-context for it.
  The owner still couldn't research dunks after that (the catch-up hadn't
  reached the games yet), so opening a player's research page
  (`resource=gamelog`, `_with_saved_dunks(fill=True)`) now counts his 15
  most recent games still without dunks on the spot (ESPN summaries, 8 at
  once, 8s cap) and saves each game for everyone in it to the KV hash
  `krazy_data:nba:v1:dunks` (game id -> {pid: n}, 0s included; {} when
  neither team could be counted, so it isn't fetched again; a game without
  plays yet isn't saved). The Finder's batch (`gamelogs`) only reads that
  hash, it never fetches. Dunks has its own tab ("DNK", after B+S) in
  `trend-data.js WNBA_STATS`.
  Checked on PrizePicks' live partner feed (Oct 23, hand-run workflow
  `.github/workflows/prizepicks-check.yml`, GitHub's machines can reach it;
  pause between asks or it answers 429): league 7 "NBA" carried 9,554
  lines incl. 52 "Dunks", but none for Zubac (his 59 lines: Points,
  Rebounds, Assists, combos, Blocks, Steals, Turnovers, Fantasy). PrizePicks
  keeps quarters/halves in their own leagues (NBA1Q 192: 1,061 lines of
  Points/Rebounds/Assists; NBA1H 84; NBA2H 80; NBA4Q 149), which
  `_nba_board` never reads (it reads league 7 only), so the board has no
  NBA 1Q/1H lines although periods.py could chart them. Not fixed yet.
  PrizePicks posts Dunks only some nights (the owner's Zubac page had no
  Dunks tab), so an NBA page now offers Dunks from his game logs on a night
  with no Dunks line (`trend-data.js researchRows`, `researchOnly` rows):
  chip with no line, chart starting at the half nearest his last-10 average
  (adjustable with -/+, lines menu "No lines"), banner "Dunks · No
  PrizePicks line tonight" and no Analyze. The shared panel (`app.js`
  vortexTrendPanel.update) now redraws its chips when the stat list
  changes without a market change (they used to stay as first drawn).
- Props lists are a clean table (Oct 24; the owner had picked cards on Oct
  23, then "hate the cards look", and chose the table over grouping by
  game or the old list; `MatchupList.jsx` PropRow, `.nm-table`): headings
  once (Player, Line, Matchup, Last 10, Prop grade; the last three sort,
  like the sort buttons), one slim row per prop (61px desktop, ~71px phone),
  each number with its meaning under it, an arrow column for Why, which
  opens under the row. Rows and headings share `--nm-cols`, so the columns
  line up (checked at 360/393/1440). On phones the line goes under the
  name, the headings shorten (Match, L10, Prop) and the position is
  dropped from the game line. Don't bring back boxes or tiles.
  Oct 24, from the owner: Starter or Bench at the front of each NBA row's
  game line and in the matchup page header (`src/lineup-role.js`, from
  league-context `rotation`: lastStart = in the five who started his team's
  last game; it's not tonight's announced lineup, the Why says so). A
  Demon shows PrizePicks' Demon icon (`public/prizepicks/demon-64.png`, a
  5 KB copy of the 286 KB original) instead of the word. The owner asked
  why a 43% Demon was "Elite": the grade measures the chance against what
  the line needs (`slip-check.js baselineOf`: 50% regular; Demon/Goblin the
  books' chance at that line where priced, else 35% / 70%), so Prop shows
  "needs 35%" under a Demon's or Goblin's grade and the Why spells it out
  (`props-grade.js` returns `needs` and `priced`). The game menu is our own
  (GamePicker: logos, time, prop count, keys, outside tap) and a game is its
  two teams on the day, so lines posted at 6:30 and 6:40 are one game.
  Photos: `src/photo-url.js` asks ESPN's resizer for 208x152 (the 1040px
  originals came out jagged in 44-52px circles), falling back to the full
  photo, then initials. The resizer URL couldn't be checked from the
  container (ESPN blocked): if photos show initials live, check it first.
- Prop grade on the Props lists (Oct 22, `src/props-grade.js`): a third
  number a row, the over at tonight's line as the Analyzer grades it
  (`slip-check.js gradeLeg`: prop model on his games and role, the matchup
  case on top, `learning.js` calibration, Demons against what they pay),
  without tonight's game news (the player page / Analyze add that). Shown
  as a chance with the tier (Elite..Fade), sortable ("Prop grade"),
  explained first in Why. It's what RotoBot's "matchup" number really is
  (its assistant says it mixes form, role, odds, injuries and a
  projection), kept beside our pure matchup score. Not backtestable on
  free data (no past PrizePicks lines). Phone layout: four cells a row,
  checked at 360/393px.
- "Who guards him" on the Props page: his pts/75 against a defender with
  under 25 possessions is grey and never the "toughest" (McCain read 73.8
  against Braun on about 16).
- Server: `api/wnba.py` (resources `league-context`, `scout`,
  `play-types`, `defender`, `matchup`, `player-context`, `gamelog`),
  `backend/sports/wnba/context.py`, `scout.py`, `opportunity.py`,
  `nba_matchups.py`, `nba_relay.py` (NBA.com tables come in through the
  owner's phone relay).
- Tests: `tests/nba-matchup-score.test.mjs`, `tests/test_nba_scout.py`,
  `tests/test_nba_matchups.py`.

### Recent history

- Last pushed: `2a0fac3`. Full-width banner, pinned bar, pill tabs, grade
  laid out like RotoBot's with "Why this score", score measured from the
  league average, shot zones under 5 tries left uncoloured.
- `5313561`: at the season start (2026-27 began Oct 21) the league numbers
  were built from a few games only, so every row said "Not enough data".
  The server now blends in last season (and answers 503 if it can't read
  it); the client ignores league numbers covering under 25 teams and
  retries every 45 seconds.

- Jersey number in the banner: ESPN's rosters (`api/wnba.py`
  `_roster_directory`, cache key now `nba:v2`) give each NBA row a
  `jersey`; the banner reads "#5 · Timberwolves · Guard".
- "Who guards him" (both the Matchup tab card and the Finder's Defense
  tab): the owner showed RJ Barrett vs Chicago listing Jordan Hawkins,
  who guarded him for New Orleans and only joined the Bulls in Oct 2026,
  and missing Isaac Okoro (RotoBot: Okoro, Giddey, Buzelis). NBA.com's
  season matchups don't say which team a defender was on, so
  `nba_matchups.against()` now splits each pair by the games the
  defender played for each team against him (ESPN box scores,
  `faced_teams()`), over this season and last. The answer's `theirs`
  list (with `share`, `seasons`) is what both cards show, less anyone
  listed Out on tonight's injury report (`src/sports/wnba/defenders.js`).
  The rest of the card (`defenders`, `usual`) is still one season.
- The matchup score vs RotoBot's per-player grades: tested his games vs
  the team, similar players vs the team, defenders, play types and shot
  zones against RotoBot's Dallas guards (Sheppard, Thompson, Smart); none
  explains their player-by-player part, which looks like a trained model.
  The owner was told; the team + position part stays as fitted. Offered,
  not built: a small "his games vs them" piece (narrows the gap ~1 point).

### Also on the site (another session, same week)

- The Finder's NBA/WNBA player page has an Opportunity card first in its
  Matchup tab (`src/sports/wnba/Opportunity.jsx`, `opportunity.js`;
  server `backend/sports/wnba/opportunity.py`, `tracking.py`): minutes,
  usage, shots, rebound and assist shares, pace, what the defense gives
  the stat, and his numbers without each injured teammate. The owner
  asked for it, so it stays in the Finder.
- Finder Analyze has "The opportunity" section: what the line takes at
  his usual rate against what he's been getting.

### One matchup number, and the assistant's breakdowns (Oct 22)

- The owner saw RJ Barrett's matchup at 100 on the Props tab but 60-70 in
  the Slip Analyzer / Parlay Builder: those graded an NBA line with their
  own formula (`slip-matchup.js` matchupCase: 50 plus small pieces for
  defense, pace, rest, form, history). An NBA line's matchup is now the
  Props tab's score and reads (`nba-matchup-score.js`) everywhere: Slip
  Analyzer, Parlay Builder, Finder Analyze, the assistant. The case
  carries `cuts` (that scale's bands: 75 Strong edge, 60 Edge, under 40
  Tough) for the tiers and red flags (`slip-check.js` tierOf,
  `krazy-bot.js` withMatchup) and `pull: 0.5` on the chance. WNBA and the
  other sports keep the old formula and `CUTS`. Test:
  `tests/nba-one-score.test.mjs`.
- The owner sent RotoBot's chat ("best nba props": 5 plays, each with Key
  Analysis / Matchup / Recent Trends / Game Script / Usage & Roles and a
  verdict each) and wants the assistant that smart, in our own style.
  Now: "best NBA props" (plural, no number) asks for 5; a basketball list
  answers with a plays card (`AceCards.jsx` AcePlays, classes `ace-pb-*`;
  `ace-plays` is the side panel's, don't reuse it): the players along the
  top, the picked one broken down by `src/play-breakdown.js` into The
  read, Matchup, Recent form, The game, Role & minutes, each Helps /
  Mixed / Hurts with the numbers in sentences. It shows at once from the
  answer, then again with the research Analyze does (`prop-analyze.js`
  gradeProp: game odds, news, minutes and usage, NBA tracking). A single
  basketball pick ("How's X looking?") opens with the same breakdown.
  Other sports still answer with the plain list. Tests:
  `tests/play-breakdown.test.mjs`, the last test in
  `tests/krazy-bot.test.mjs`.

### NFL on the Props tab (Oct 22)

The owner sent RotoBot's NFL screens (list with hit rate + matchup; player
page with Trends, Matchup, Metrics, Games, News; box count, run concept,
run direction, coverage; RBs vs that defense; defense injuries; a bio
slide) and asked for NFL on the Props tab. Built in phases:

- Phase 1 (pushed, switched off until the owner turns it on): the NFL
  list (PrizePicks' standard lines for QBs, backs, receivers, tight ends,
  from the Finder's NFL board) and a player page
  (`src/NflMatchupPage.jsx`): Overview (last 10 vs season averages, his
  games vs the line, both teams' injury reports), Matchup (grade with a
  tile per stat, the reads behind it, what that defense allows his
  position this season and last 5, his games vs them, their defense's
  injuries), Stats (game log by season with each opponent's rank).
- The score (`src/nfl-matchup-score.js`, rebuilt Oct 22 after the owner
  asked why the list was all 90s and whether target share counts): built
  from a backtest of every 2024 and 2025 player-game with a real role,
  scored with only pre-game data against whether he beat his own average
  (scripts were in the session scratchpad; the method is in the file's
  header). What held up out of sample is all it reads, weighted by its
  log-odds x 140: what the defense allows his position (counted g/(g+4)
  after g games), what it allows every offense, the spread (game script:
  favorites run more and throw less), the team's implied points (the only
  thing that predicted touchdowns) and his role (`league.usage`: his share
  of the targets / carries a game, last season as three games of it). It
  needs `league.usage` and `league.slate` from `finder.league()`
  (`usage_of`, `slate_of`; finder VERSION nfl-finder-v6) and still scores
  on the defense alone without them. About 2.5% of props score 90+ (1.5% on
  the real week-7 board); out of sample those beat their average 7 points
  more often than usual, 75-90 about 3, under 40 3-4 less. Wide receivers'
  matchups barely mattered in the backtest, so their scores sit nearer 50;
  passing TDs and QB rushing had no signal and stay near even. Against
  RotoBot's week-7 grades: Gibbs TD 90 (91), Nacua TD 82 (85), Boutte 36
  (41), Skattebo 20 (25), Kraft 93 (82), Golden 66 (84), Stroud 11 (82:
  Houston are 10.5-point favorites against a stingy pass defense, which
  the backtest says means fewer passing yards). Tests:
  `tests/nfl-matchup-score.test.mjs` on the week-7 fixture (now with
  `usage`, `slate` and each defense's games).
- Phase 2 (done, Oct 22): `nfl_plays.py` builds a season table from
  nflverse (play-by-play streamed, FTN charting, weekly stats, snap counts,
  PFR rushing) and `/api/nfl?resource=finder-plays` serves one player's
  slice; the page shows it in `src/NflPlays.jsx` (words in
  `src/nfl-plays.js`):
  - Matchup tab: "How it plays" (box count, direction, run lane for backs;
    target depth, field area, blitz for receivers; throw depth,
    play-action, blitz for quarterbacks; coverage for all), each split
    folding open under a one-line read, and a bottom line; "Running backs
    vs GB" (everyone at his position who faced them, against his
    PrizePicks line that day where kept, else his average going in).
  - Metrics tab (new, 4th): production, volume and efficiency ranked at his
    position (this season or last), and "Where he does best".
  - The run side reproduces RotoBot's Gibbs page to the carry (light box
    54 car, 289 yds, 11th of 65; GB 2.62 a carry up the middle, the
    fewest): designed runs only; a run at either guard is "middle"; box 6
    or fewer light, 7 base, 8+ stacked; the defense side counts running
    backs only; a player is ranked in a look with 8+ plays there. Locked
    in by `tests/test_nfl_plays.py` RotoBotTests on a real week-6 fixture.
    Production/volume ranks match too. The bars scale with each player's
    own team games (regulars: 1.5 carries+targets a game; efficiency 7
    carries / 3.33 targets / 14 attempts a game), so a bye or a Thursday
    game doesn't move anyone; RotoBot uses flat league weeks, so our pools
    run one or two bigger (89 backs to its 88), same ranks.
    First downs include those by penalty (as RotoBot counts them); dropbacks
    use `passer_id` so scrambles count; ANY/A takes sack yards as stored
    (negative). Fullbacks aren't in "Running backs vs X" (RotoBot lists backs).
    Yards after contact is PFR's (RotoBot's comes from paid charting, so
    it differs).
  - Not in free data: RotoBot's run concepts (outside zone, power...). The
    "run lane" (end / tackle / guard / center, the hole the play-by-play
    logs) stands in, and the page says what it is. Coverage (man, Cover 3,
    split safety) only comes in the NFL participation file, published
    after a season: until 2026's is out the page shows 2025's, labelled
    "2025" (`data/nfl/coverage-2025.json`, rebuild with
    `python3 tools/build_nfl_coverage.py 2025`). Once
    `pbp_participation_2026` exists the table picks it up by itself.
  - Past PrizePicks NFL lines weren't kept, so weeks 1-6 compare each
    player with his average before that game. `line_archive.py` now keeps
    NFL lines too (from Oct 22), so later weeks show real lines.
  - The table is rebuilt daily by a cron (`/api/v2-admin?action=nfl-plays-cron`,
    12:00 UTC, `vercel.json`) into the PLAYS cache (26h; last season's 14
    days); a miss builds it on the request (about 1s locally at week 6).
- Phase 3 (next): bio slide (height, weight, age, experience), news, and
  the assistant's sectioned breakdowns for NFL plays (play-breakdown.js
  is basketball only). RotoBot's Games tab also has a career block
  (half-PPR finish by year) we don't have yet.

### What the owner may ask next

- They compare our numbers with RotoBot's screenshots. Ours won't match
  exactly: RotoBot's formula is private and it uses NBA.com data, while
  ours mostly comes from ESPN box scores. Say so plainly, and fix any
  number that's clearly wrong.
- Not built: a Highlights tab (RotoBot has one). The owner said to leave
  it ("Nothing sir that"); don't bring it up unless they do.
- The shot chart's corner-three counts come from ESPN play-by-play
  coordinates and can differ from NBA.com's.
