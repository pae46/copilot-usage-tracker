#!/Library/Frameworks/Python.framework/Versions/3.12/bin/python3

# <xbar.title>Copilot AI Credits</xbar.title>
# <xbar.version>v1.0</xbar.version>
# <xbar.author>pae46</xbar.author>
# <xbar.author.github>pae46</xbar.author.github>
# <xbar.desc>GitHub Copilot and Cursor usage, with per-model Copilot breakdown and optional OpenRouter balance.</xbar.desc>
# <xbar.dependencies>python3</xbar.dependencies>
# <xbar.abouturl>https://github.com/pae46/copilot-usage-tracker</xbar.abouturl>

# <swiftbar.hideAbout>true</swiftbar.hideAbout>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>
# <swiftbar.hideDisablePlugin>true</swiftbar.hideDisablePlugin>
# <swiftbar.hideSwiftBar>true</swiftbar.hideSwiftBar>
# <swiftbar.schedule>*/2 * * * *</swiftbar.schedule>

# <swiftbar.refreshOnOpen>false</swiftbar.refreshOnOpen>

"""
SwiftBar plugin for GitHub Copilot AI Credits and Cursor included usage.
The menu bar shows one chosen provider. Dropdown sections can be toggled.
Configuration loaded from .env file.
"""

import base64
import hashlib
import json
import math
import sqlite3
import subprocess
import sys
import urllib.request
import urllib.error
import os
from datetime import datetime
from calendar import monthrange
from pathlib import Path


CURSOR_DB = Path.home() / "Library/Application Support/Cursor/User/globalStorage/state.vscdb"
CURSOR_SAFE_PREFIX = "cursor-safe-storage:v1:"
CURSOR_OAUTH_CLIENT_ID = "KbZUR41cY7W6zRSdpSUJ7I7mLYBKOCmB"
CURSOR_USAGE_URL = "https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage"


def load_env_file(env_path=".env"):
    """Load environment variables from .env file.
    Searches in multiple locations:
    1. Same directory as the script path SwiftBar invoked
    2. Resolved script directory (repo root when the plugin is a symlink)
    3. Parent of the Plugins directory when the script is symlinked from SwiftBar
    4. ~/.copilot-tracker/.env
    """
    env_vars = {}
    script_path = Path(__file__)
    script_dirs = []
    for directory in (script_path.parent, script_path.resolve().parent):
        if directory not in script_dirs:
            script_dirs.append(directory)

    search_paths = []
    for directory in script_dirs:
        search_paths.append(directory / env_path)
        if directory.name == "Plugins":
            search_paths.append(directory.parent / env_path)
    search_paths.append(Path.home() / ".copilot-tracker" / env_path)

    for env_file in search_paths:
        if env_file and env_file.exists():
            try:
                with open(env_file, "r") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if "=" in line:
                            key, value = line.split("=", 1)
                            env_vars[key.strip()] = value.strip()
                return env_vars, env_file
            except Exception:
                continue

    return env_vars, None


def env_flag(env_vars, name, default=True):
    """Parse a boolean .env value. Missing or blank uses the default."""
    raw = env_vars.get(name)
    if raw is None or raw == "":
        return default
    return raw.lower() in ("1", "true", "yes", "on")


def env_choice(env_vars, name, allowed, default):
    raw = (env_vars.get(name) or "").strip().lower()
    if raw in allowed:
        return raw
    return default


def update_env_key(env_file, key, value):
    """Replace one KEY=value line, or append it. Other lines stay as they are."""
    if env_file is None:
        env_file = Path(__file__).resolve().parent / ".env"
    lines = env_file.read_text().splitlines() if env_file.exists() else []
    found = False
    updated = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            current, _ = stripped.split("=", 1)
            if current.strip() == key:
                updated.append(f"{key}={value}")
                found = True
                continue
        updated.append(line)
    if not found:
        if updated and updated[-1] != "":
            updated.append("")
        updated.append(f"{key}={value}")
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text("\n".join(updated) + "\n")


def apply_menu_action(argv, env_vars, env_file):
    """Handle SwiftBar menu actions. Returns True when the run should stop."""
    if len(argv) < 3:
        return False
    action, target = argv[1], argv[2]
    if action == "toggle" and target in ("copilot", "cursor", "openrouter"):
        key = f"SHOW_{target.upper()}"
        update_env_key(env_file, key, "false" if env_flag(env_vars, key) else "true")
        return True
    if action == "menubar" and target in ("copilot", "cursor"):
        update_env_key(env_file, "MENU_BAR", target)
        return True
    return False


def menu_action(param1, param2):
    script = str(Path(__file__).resolve())
    quoted = f'"{script}"' if " " in script else script
    return f"bash={quoted} param1={param1} param2={param2} terminal=false refresh=true"


# Load configuration from .env or environment variables
env_vars, ENV_FILE = load_env_file()

if apply_menu_action(sys.argv, env_vars, ENV_FILE):
    sys.exit(0)

GITHUB_TOKEN = env_vars.get("GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
GITHUB_USERNAME = env_vars.get("GITHUB_USERNAME") or os.environ.get("GITHUB_USERNAME", "")
PLAN_LIMIT = int(env_vars.get("PLAN_LIMIT", os.environ.get("PLAN_LIMIT", 1500)))

# Burn-rate thresholds based on expected usage pace
ORANGE_THRESHOLD = float(env_vars.get("ORANGE_THRESHOLD", os.environ.get("ORANGE_THRESHOLD", 1.0)))
RED_THRESHOLD = float(env_vars.get("RED_THRESHOLD", os.environ.get("RED_THRESHOLD", 1.2)))

# OpenRouter configuration (optional — requires management key)
OPENROUTER_MANAGEMENT_KEY = env_vars.get("OPENROUTER_MANAGEMENT_KEY") or os.environ.get("OPENROUTER_MANAGEMENT_KEY", "")

SHOW_COPILOT = env_flag(env_vars, "SHOW_COPILOT", True)
SHOW_CURSOR = env_flag(env_vars, "SHOW_CURSOR", True)
SHOW_OPENROUTER = env_flag(env_vars, "SHOW_OPENROUTER", True)
MENU_BAR = env_choice(env_vars, "MENU_BAR", ("copilot", "cursor"), "copilot")

# ===================================

def fetch_copilot_data():
    """Fetch AI Credits usage from GitHub API."""
    url = f"https://api.github.com/users/{GITHUB_USERNAME}/settings/billing/ai_credit/usage"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": e.code}
    except Exception as e:
        return {"error": str(e)}


def read_cursor_storage(key):
    """Read one Cursor auth value. The database is opened read-only."""
    if not CURSOR_DB.exists():
        return None
    try:
        connection = sqlite3.connect(f"file:{CURSOR_DB}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute(
            "SELECT value FROM ItemTable WHERE key = ?",
            (key,),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    if not row or not row[0]:
        return None
    return row[0]


def keychain_password():
    """Read Cursor's Safe Storage password. macOS asks once until Always Allow."""
    for account in ("Cursor Key", "Cursor"):
        result = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                "Cursor Safe Storage",
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    return None


def unseal_cursor_token(stored):
    """Return a JWT from a plaintext token or a cursor-safe-storage:v1 value."""
    if not stored:
        return None, "Sign in to Cursor"
    if stored.startswith("eyJ"):
        return stored, None
    if not stored.startswith(CURSOR_SAFE_PREFIX):
        return None, "Could not read Cursor login"
    try:
        raw = base64.b64decode(stored[len(CURSOR_SAFE_PREFIX):])
    except Exception:
        return None, "Could not read Cursor login"
    blob = raw[3:] if raw.startswith(b"v10") else raw
    password = keychain_password()
    if not password:
        return None, "Choose Always Allow for Cursor Safe Storage in Keychain"
    key = hashlib.pbkdf2_hmac("sha1", password.encode(), b"saltysalt", 1003, 16)
    decrypted = subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-128-cbc",
            "-d",
            "-K",
            key.hex(),
            "-iv",
            (b" " * 16).hex(),
            "-nopad",
        ],
        input=blob,
        capture_output=True,
    )
    if decrypted.returncode != 0 or not decrypted.stdout:
        return None, "Could not read Cursor login"
    plain = decrypted.stdout
    pad = plain[-1]
    if isinstance(pad, int) and 1 <= pad <= 16 and plain.endswith(bytes([pad]) * pad):
        plain = plain[:-pad]
    try:
        token = plain.decode()
    except Exception:
        return None, "Could not read Cursor login"
    if not token.startswith("eyJ"):
        return None, "Could not read Cursor login"
    return token, None


def refresh_cursor_access(refresh_token):
    """Exchange a refresh token for an access token. Nothing is written back."""
    body = json.dumps({
        "grant_type": "refresh_token",
        "client_id": CURSOR_OAUTH_CLIENT_ID,
        "refresh_token": refresh_token,
    }).encode()
    request = urllib.request.Request(
        "https://api2.cursor.sh/oauth/token",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
    except Exception:
        return None
    access = payload.get("access_token")
    if not access:
        return None
    return access


def fetch_cursor_period(token):
    request = urllib.request.Request(
        CURSOR_USAGE_URL,
        data=b"{}",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": e.code}
    except Exception as e:
        return {"error": str(e)}


def fetch_cursor_data():
    """Fetch included Cursor usage for the current billing cycle."""
    stored_access = read_cursor_storage("cursorAuth/accessToken")
    access_token, error = unseal_cursor_token(stored_access)
    if error:
        return {"error": error}
    data = fetch_cursor_period(access_token)
    if data.get("error") != 401:
        if isinstance(data.get("error"), int):
            return {"error": f"HTTP {data['error']}"}
        return data

    stored_refresh = read_cursor_storage("cursorAuth/refreshToken")
    refresh_token = None
    if stored_refresh and stored_refresh != stored_access:
        refresh_token, _ = unseal_cursor_token(stored_refresh)
        if refresh_token == access_token:
            refresh_token = None
    renewed = refresh_cursor_access(refresh_token) if refresh_token else None
    if renewed:
        data = fetch_cursor_period(renewed)
    if data.get("error") == 401:
        return {"error": "Sign in to Cursor"}
    if isinstance(data.get("error"), int):
        return {"error": f"HTTP {data['error']}"}
    return data


def fetch_openrouter_data():
    """Fetch OpenRouter account credits from management API."""
    if not OPENROUTER_MANAGEMENT_KEY:
        return None

    url = "https://openrouter.ai/api/v1/credits"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_MANAGEMENT_KEY}",
        "Accept": "application/json"
    }

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode())
            return result.get("data", result)
    except urllib.error.HTTPError as e:
        return {"error": e.code}
    except Exception as e:
        return {"error": str(e)}


def month_window(now):
    """Calendar month used for Copilot pace, from the 1st through the next 1st."""
    start = datetime(now.year, now.month, 1)
    if now.month == 12:
        end = datetime(now.year + 1, 1, 1)
    else:
        end = datetime(now.year, now.month + 1, 1)
    return start, end


def pace_ratio(used, limit, start, end, now=None):
    """Usage divided by the amount expected from elapsed time in the window."""
    now = now or datetime.now()
    if start is None or end is None or limit <= 0:
        return 0.0
    span = (end - start).total_seconds()
    if span <= 0:
        return 0.0
    elapsed = min(max((now - start).total_seconds(), 0), span)
    expected = limit * (elapsed / span)
    if expected <= 0:
        return 0.0
    return used / expected


def ms_to_datetime(value):
    if value is None or value == "":
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000)
    except (TypeError, ValueError, OSError):
        return None


def optional_number(value):
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def get_days_until_reset():
    """Calculate days until monthly reset (end of current month)."""
    today = datetime.now()
    _, last_day = monthrange(today.year, today.month)
    reset_date = datetime(today.year, today.month, last_day)
    days_left = (reset_date - today).days + 1
    return max(0, days_left)


def days_until(end):
    if end is None:
        return None
    seconds = (end - datetime.now()).total_seconds()
    if seconds <= 0:
        return 0
    return max(0, math.ceil(seconds / 86400))


def format_number(num):
    """Format number with space thousands separator (for titles)."""
    return f"{int(num):,}".replace(",", " ")


def format_badge(num):
    """Format number with comma separator (safe for SwiftBar badge param)."""
    return f"{int(num):,}"


def meter_bar(fraction):
    """20-cell meter matching the existing Copilot bars."""
    fraction = max(0.0, min(float(fraction), 1.0))
    filled = int(fraction * 20)
    empty = 20 - filled
    return ("█" * filled) + "▓▒" + ("░" * empty)


def get_color(percentage):
    """Return hex color based on usage percentage."""
    if percentage < 75:
        return "#3fb950"  # Green
    elif percentage < 85:
        return "#d29922"  # Yellow
    else:
        return "#f85149"  # Red


def get_usage_color(used: int) -> tuple[str, float]:
    """Return burn-rate color and ratio based on elapsed time in the month."""
    now = datetime.now()
    start, end = month_window(now)
    ratio = pace_ratio(used, PLAN_LIMIT, start, end, now)

    if used == 0:
        return None, ratio

    if ratio <= ORANGE_THRESHOLD:
        return None, ratio
    if ratio <= RED_THRESHOLD:
        return "#d29922", ratio
    return "#f85149", ratio


def get_burn_rate_color(ratio: float) -> str:
    """Return burn-rate color: grey below expected pace, yellow/orange above, red significantly above."""
    if ratio <= ORANGE_THRESHOLD:
        return "#8c959f"  # Grey
    if ratio <= RED_THRESHOLD:
        return "#d29922"  # Yellow
    return "#f85149"  # Red


def copilot_totals(data):
    items = data.get("usageItems", [])
    total_credits = sum(item["grossQuantity"] for item in items)
    percentage = (total_credits / PLAN_LIMIT) * 100 if PLAN_LIMIT else 0
    _, ratio = get_usage_color(total_credits)
    return total_credits, percentage, ratio


def cursor_totals(data):
    plan = data.get("planUsage") or {}
    percent = optional_number(plan.get("totalPercentUsed"))
    if percent is None:
        percent = optional_number(plan.get("autoPercentUsed")) or 0.0
    start = ms_to_datetime(data.get("billingCycleStart"))
    end = ms_to_datetime(data.get("billingCycleEnd"))
    included = optional_number(plan.get("includedSpend"))
    limit = optional_number(plan.get("limit"))
    if included is not None and limit is not None and limit > 0 and start and end:
        ratio = pace_ratio(included, limit, start, end)
    elif start and end:
        ratio = pace_ratio(percent, 100, start, end)
    else:
        ratio = 0.0
    return percent, ratio, start, end


def print_title(text, color):
    print(f"{text} | color={color} size=11 font=Menlo")


def render_menu_title(copilot_data, cursor_data):
    """Show one provider in the menu bar. A failure does not switch providers."""
    prefix = "C" if MENU_BAR == "copilot" else "Cu"
    enabled = SHOW_COPILOT if MENU_BAR == "copilot" else SHOW_CURSOR
    data = copilot_data if MENU_BAR == "copilot" else cursor_data
    if not enabled:
        print_title(f"{prefix} off", "#8c959f")
        return
    if not data or "error" in data:
        print_title(f"{prefix} err", "#f85149")
        return
    if MENU_BAR == "copilot":
        _, percentage, ratio = copilot_totals(data)
    else:
        percentage, ratio, _, _ = cursor_totals(data)
    print_title(f"{prefix} {percentage:.1f}%", get_burn_rate_color(ratio))


def render_copilot(data):
    """Render GitHub Copilot AI Credits section to stdout (dropdown part only)."""
    print("---")
    print("**Github Copilot** | size=13 md=true")
    if not GITHUB_TOKEN or not GITHUB_USERNAME:
        print("Configuration missing | size=12 color=#f85149")
        print("1. Create .env file from .env.example")
        print("2. Set GITHUB_TOKEN and GITHUB_USERNAME")
        print("More info | href=https://github.com/pae46/copilot-usage-tracker#setup")
        return
    if "error" in data:
        print(f"HTTP {data['error']} | size=11 color=#f85149")
        return

    items = data.get("usageItems", [])
    total_credits, percentage, ratio = copilot_totals(data)
    total_cost = sum(item["grossAmount"] for item in items)
    percentage_clamped = min(percentage, 100)
    color = get_color(percentage_clamped)
    burn_rate_color = get_burn_rate_color(ratio)

    progress_bar = meter_bar(percentage_clamped / 100)
    burn_rate_bar = meter_bar(min(ratio, 2.0) / 2.0)

    sorted_items = sorted(items, key=lambda x: x["grossQuantity"], reverse=True)
    days_left = get_days_until_reset()

    print(f"{burn_rate_bar}  Burn rate ({ratio * 100:.1f}%) | size=12 color={burn_rate_color} font=Menlo")
    print(f"{progress_bar}  {format_number(int(total_credits))} / {format_number(PLAN_LIMIT)} credits  ({percentage:.1f}%) | size=12 color={color} font=Menlo")

    max_name_len = max((len(item["model"]) for item in sorted_items), default=0)
    max_qty_len = max((len(format_badge(int(item["grossQuantity"]))) for item in sorted_items), default=0)
    for item in sorted_items[:5]:
        model_name = item["model"]
        quantity = int(item["grossQuantity"])
        pct = (quantity / total_credits * 100) if total_credits > 0 else 0
        mini_filled = int(pct * 8 / 100)
        mini_bar = ("█" * mini_filled) + "▓▒" + ("░" * (8 - mini_filled))
        padded_name = model_name.ljust(max_name_len)
        padded_qty = format_badge(quantity).rjust(max_qty_len)
        print(f"{padded_name}  {mini_bar}  {pct:5.1f}%  {padded_qty} cr | size=11 font=Menlo")

    print(f"Total Cost: ${total_cost:.2f} / Resets in {days_left} days | size=11 font=Menlo")
    print("View on GitHub | href=https://github.com/settings/copilot/features")


def render_cursor(data):
    """Render Cursor included usage for the current billing cycle."""
    print("---")
    print("**Cursor** | size=13 md=true")
    if "error" in data:
        print(f"{data['error']} | size=11 color=#f85149")
        return

    percent, ratio, _, end = cursor_totals(data)
    percent_clamped = min(percent, 100)
    color = get_color(percent_clamped)
    burn_rate_color = get_burn_rate_color(ratio)
    plan = data.get("planUsage") or {}
    included = optional_number(plan.get("includedSpend"))
    limit = optional_number(plan.get("limit"))

    print(f"{meter_bar(min(ratio, 2.0) / 2.0)}  Burn rate ({ratio * 100:.1f}%) | size=12 color={burn_rate_color} font=Menlo")
    if included is not None and limit is not None and limit > 0:
        spent_pct = min(included / limit * 100, 100)
        print(f"{meter_bar(spent_pct / 100)}  ${included / 100:.2f} / ${limit / 100:.2f}  ({percent:.1f}%) | size=12 color={color} font=Menlo")
    else:
        print(f"{meter_bar(percent_clamped / 100)}  {percent:.1f}% included | size=12 color={color} font=Menlo")

    auto = optional_number(plan.get("autoPercentUsed"))
    api = optional_number(plan.get("apiPercentUsed"))
    if auto is not None:
        print(f"Auto {auto:.1f}% | size=11 font=Menlo")
    if api is not None:
        print(f"API {api:.1f}% | size=11 font=Menlo")

    spend = data.get("spendLimitUsage") or {}
    on_demand = optional_number(spend.get("individualUsed"))
    if on_demand is None:
        on_demand = optional_number(spend.get("totalSpend"))
    if on_demand is None:
        on_demand = optional_number(spend.get("pooledUsed"))
    if on_demand is not None and on_demand > 0:
        print(f"On-demand: ${on_demand / 100:.2f} | size=11 font=Menlo")

    remaining_days = days_until(end)
    if remaining_days is None:
        print(f"Included usage {percent:.1f}% | size=11 font=Menlo")
    else:
        print(f"Resets in {remaining_days} days | size=11 font=Menlo")
    print("View on Cursor | href=https://cursor.com/dashboard/usage")


def render_openrouter(data):
    """Render OpenRouter credits section to stdout."""
    print("---")

    if data is None or "error" in data:
        if data and "error" in data:
            print("**OpenRouter** | size=13 md=true")
            print(f"Error (HTTP {data['error']}) | size=11 color=#f85149")
        return

    total_credits = data.get("total_credits", 0)
    total_usage = data.get("total_usage", 0)
    remaining = max(total_credits - total_usage, 0)

    print("**OpenRouter** | size=13 md=true")

    if total_credits > 0:
        spent_pct = (total_usage / total_credits) * 100
        spent_pct_clamped = min(spent_pct, 100)
        color = get_color(spent_pct_clamped)
        progress_bar = meter_bar(spent_pct_clamped / 100)
        print(f"{progress_bar}  ${remaining:.2f} remaining  ({100 - spent_pct_clamped:.1f}%) | size=12 color={color} font=Menlo")
        print(f"Spent: ${total_usage:.2f} / Loaded: ${total_credits:.2f} | size=11 font=Menlo")
    else:
        print(f"Balance: ${remaining:.2f} | size=12 font=Menlo")

    print("View on OpenRouter | href=https://openrouter.ai/activity")
    print("View Logs | href=https://openrouter.ai/logs")


def render_footer():
    print("---")
    copilot_mark = "✓" if SHOW_COPILOT else "○"
    cursor_mark = "✓" if SHOW_CURSOR else "○"
    print(f"{copilot_mark} Copilot | {menu_action('toggle', 'copilot')}")
    print(f"{cursor_mark} Cursor | {menu_action('toggle', 'cursor')}")
    if OPENROUTER_MANAGEMENT_KEY:
        router_mark = "✓" if SHOW_OPENROUTER else "○"
        print(f"{router_mark} OpenRouter | {menu_action('toggle', 'openrouter')}")
    menu_copilot = "●" if MENU_BAR == "copilot" else "○"
    menu_cursor = "●" if MENU_BAR == "cursor" else "○"
    print(f"{menu_copilot} Menu bar: Copilot | {menu_action('menubar', 'copilot')}")
    print(f"{menu_cursor} Menu bar: Cursor | {menu_action('menubar', 'cursor')}")
    print("Refresh | refresh=true")


def main():
    if SHOW_COPILOT and GITHUB_TOKEN and GITHUB_USERNAME:
        copilot_data = fetch_copilot_data()
    elif SHOW_COPILOT:
        copilot_data = {"error": "config"}
    else:
        copilot_data = None
    cursor_data = fetch_cursor_data() if SHOW_CURSOR else None
    openrouter_data = fetch_openrouter_data() if SHOW_OPENROUTER and OPENROUTER_MANAGEMENT_KEY else None

    render_menu_title(copilot_data, cursor_data)
    if SHOW_COPILOT:
        render_copilot(copilot_data or {"error": "config"})
    if SHOW_CURSOR:
        render_cursor(cursor_data or {"error": "Sign in to Cursor"})
    if openrouter_data:
        render_openrouter(openrouter_data)
    render_footer()


if __name__ == "__main__":
    main()
