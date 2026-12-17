# Copilot Usage Tracker — Agent Instructions

## Project Overview

Single-file SwiftBar/xbar menu bar plugin for macOS that displays GitHub Copilot AI Credits usage and Cursor included usage. Written in pure Python 3 with no external dependencies.

This repo is a fork of https://github.com/bristena-op/copilot-usage-tracker, modified to show AI Credits instead of Premium Requests, with per-model breakdown, burn-rate indicator, monthly reset countdown, total cost, optional Cursor usage, and optional OpenRouter balance tracking.

## Key Files

- `copilot-spending.py` — the entire plugin, one file
- `.env` — local credentials and settings, never committed
- `.env.example` — template for configuration
- `README.md` — user-facing setup and usage documentation
- `AGENTS.md` — instructions for coding agents working in this repo

## Installation / Symlink Convention

The plugin runs via a symlink in the SwiftBar Plugins folder:

```bash
~/Library/Application Support/SwiftBar/Plugins/copilot-spending.py → /path/to/repo/copilot-spending.py
```

When moving or renaming the plugin, always update both the repo file and the symlink:

```bash
# Remove old symlink
rm "$HOME/Library/Application Support/SwiftBar/Plugins/copilot-spending.py"

# Create new symlink pointing to repo
ln -s "$(pwd)/copilot-spending.py" "$HOME/Library/Application Support/SwiftBar/Plugins/copilot-spending.py"
```

## Schedule

Refresh schedule is controlled only by the SwiftBar metadata header in `copilot-spending.py`:

```python
# <swiftbar.schedule>*/2 * * * *</swiftbar.schedule>
```

**Do not use the filename to control schedule** (e.g. `15m` suffix is not used). Always edit the `swiftbar.schedule` header instead.

## Configuration

Loaded from `.env` in this priority order:

1. Same directory as `copilot-spending.py`
2. Parent of the `Plugins` directory when the script is symlinked from `~/Library/Application Support/SwiftBar/Plugins`
3. `~/.copilot-tracker/.env`

See `.env.example` for all variables:

- `GITHUB_TOKEN` — Fine-grained PAT with **Account → Plan (read-only)** permission
- `GITHUB_USERNAME` — GitHub username
- `PLAN_LIMIT` — Monthly AI Credits limit. Examples: Pro `1500`, Pro+ `7000`, Max `20000`
- `ORANGE_THRESHOLD` — Burn-rate warning threshold; `1.0` means usage is on expected monthly pace
- `RED_THRESHOLD` — Burn-rate critical threshold; `1.2` means usage is 20% ahead of expected pace
- `OPENROUTER_MANAGEMENT_KEY` — Optional OpenRouter Management API key
- `SHOW_COPILOT`, `SHOW_CURSOR`, `SHOW_OPENROUTER` — `true` or `false`. Missing means the section is on. Menu clicks write these keys and leave tokens unchanged
- `MENU_BAR` — `copilot` or `cursor`. Missing means Copilot. The menu bar shows that one percentage

Cursor does not use an API key. A user Cursor key cannot read plan usage. The plugin reads `cursorAuth/accessToken` from Cursor's `state.vscdb`. When the value starts with `cursor-safe-storage:v1:`, decrypt it with the Keychain item `Cursor Safe Storage` / `Cursor Key` (`security` and `openssl`, no Python crypto package). The first prompt must be **Always Allow** so the two-minute refresh does not ask again. Do not write Cursor's database and do not cache the token in a file.

## SwiftBar Metadata Headers

All SwiftBar/xbar behavior is controlled via comment headers at the top of `copilot-spending.py`. Keep them in sync with actual behavior:

```python
# <swiftbar.hideAbout>true</swiftbar.hideAbout>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>
# <swiftbar.hideDisablePlugin>true</swiftbar.hideDisablePlugin>
# <swiftbar.hideSwiftBar>true</swiftbar.hideSwiftBar>
# <swiftbar.schedule>*/2 * * * *</swiftbar.schedule>
# <swiftbar.refreshOnOpen>false</swiftbar.refreshOnOpen>
```

## GitHub API

- Endpoint: `GET /users/{username}/settings/billing/ai_credit/usage`
- Uses `urllib` only, no `requests` or other third-party libraries
- Auth: `Bearer {GITHUB_TOKEN}` header
- Response field used for totals: `usageItems[].grossQuantity`
- Response field used for cost: `usageItems[].grossAmount`

## Cursor usage

- Storage: `~/Library/Application Support/Cursor/User/globalStorage/state.vscdb`, read-only
- Endpoint: `POST https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage`
- Auth: `Bearer` JWT, `Content-Type: application/json`, `Connect-Protocol-Version: 1`, body `{}`
- Percentage: `planUsage.totalPercentUsed`. Dollar fields are cents and may be absent; show the percentage when they are
- Burn rate uses `billingCycleStart` / `billingCycleEnd` and the same `ORANGE_THRESHOLD` / `RED_THRESHOLD`
- Limit forecast: days until included usage reaches 100% at the current pace. Append it to the reset line only when that moment is before `billingCycleEnd`. `Limit reached` at 100% or more. Leave the reset line alone when the pace fits in the cycle
- Cycle reset: `Resets in N days` at 24 hours or more. Under one day, hours and minutes (`5h 12m`). Under one hour, minutes
- Per-model rows: `GET https://cursor.com/api/dashboard/v2/query-billing-items` for the same cycle. Auth is a `WorkosCursorSessionToken` cookie built in memory from the JWT subject and the access token. Do not persist it. Query `scope=user`, `product=cursor`, ISO `startTime` and `endTime`, and `pageSize=200`. Split ranges longer than 30 days. Follow `pagination.nextCursor` for at most 20 pages per window. Model name is `displayExtras.model`. Sum `totalTokens` per model, and ignore `displayExtras.userEmail`. Show the top five as a share of tokens. If this call fails or returns nothing, keep the totals and do not show an error
- On HTTP 401 after a successful decrypt, refresh once in memory via `POST https://api2.cursor.sh/oauth/token` and retry. Do not persist the new token
- These endpoints are undocumented and can change. A Cursor failure stays inside the Cursor section

## OpenRouter API

- Endpoint: `GET /api/v1/credits`
- Uses `urllib` only
- Auth: `Bearer {OPENROUTER_MANAGEMENT_KEY}` header
- Response fields used: `data.total_credits`, `data.total_usage`
- Shows remaining balance, spent amount, and loaded credits when a management key is configured

## Output Format

Plugin prints to stdout in SwiftBar format:

1. First line → one menu-bar percentage, `C 12.3%` or `Cu 46.0%`, colored by that provider's burn rate. `C off` / `Cu off` when that section is hidden. `C err` / `Cu err` when it failed. Do not substitute the other provider
2. `---` separator
3. Dropdown content:
   - GitHub Copilot section, when `SHOW_COPILOT` is on, with burn-rate bar, credits progress bar, per-model breakdown, total cost, reset countdown, and GitHub link. Missing GitHub settings stay inside this section
   - Cursor section, when `SHOW_CURSOR` is on, with burn rate, included usage, per-model share when present, API percent when present, on-demand spend when non-zero, cycle reset, a limit forecast when the current pace hits 100% before reset, and Cursor link
   - Optional OpenRouter section, when a management key is set and `SHOW_OPENROUTER` is on
   - Footer with section toggles, the menu-bar source, and refresh

Menu actions run this script with `param1=toggle` or `param1=menubar` and must update only the matching `.env` key, then exit without printing the menu. Disabled sections are not requested.

## Development

Test locally:

```bash
python3 copilot-spending.py
```

When editing:

- Keep `README.md` in sync with actual configuration names, endpoints, and schedule.
- Keep SwiftBar metadata headers in sync with actual behavior.
- Do not add external Python dependencies unless explicitly requested.
- Avoid committing `.env`; it is local-only.

