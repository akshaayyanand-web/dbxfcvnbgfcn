"""Configuration loaded from the environment (and a .env file if present)."""
import os
from pathlib import Path

_ENV_PATH = Path(__file__).resolve().parent / ".env"


def _load_dotenv(path: Path = _ENV_PATH) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

OPENSANCTIONS_API_KEY = os.environ.get("OPENSANCTIONS_API_KEY", "").strip()
OPENCORPORATES_API_TOKEN = os.environ.get("OPENCORPORATES_API_TOKEN", "").strip()

# A /match candidate scoring below this is treated as noise, not a result — an
# unrelated same-ish-sounding name should never stand in for "we found them".
MATCH_SCORE_THRESHOLD = float(os.environ.get("MATCH_SCORE_THRESHOLD", "0.5"))

OPENSANCTIONS_BASE_URL = os.environ.get(
    "OPENSANCTIONS_BASE_URL", "https://api.opensanctions.org"
).rstrip("/")
OPENCORPORATES_BASE_URL = os.environ.get(
    "OPENCORPORATES_BASE_URL", "https://api.opencorporates.com/v0.4"
).rstrip("/")

# Set this when the app is reachable from the internet. Blank locally.
APP_PASSWORD = os.environ.get("APP_PASSWORD", "").strip()
APP_USERNAME = os.environ.get("APP_USERNAME", "sanctionsplus").strip()

HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "30"))
PORT = int(os.environ.get("PORT", "5000"))

# Claude research worker (see research.py, worker.py, CLAUDE.md). The worker
# authenticates with this token; with no token, the worker routes stay off.
WORKER_TOKEN = os.environ.get("WORKER_TOKEN", "").strip()
# Where worker.py sends its requests — localhost by default, or the deploy.
SITE_URL = os.environ.get("SITE_URL", f"http://localhost:{PORT}").rstrip("/")
# Render sets RENDER=true. Its filesystem is wiped on redeploy, so a token
# generated there would silently change; it must come from the dashboard.
ON_RENDER = bool(os.environ.get("RENDER"))


def set_env_value(key: str, value: str, path: Path = _ENV_PATH) -> None:
    """Write KEY=value into .env, replacing an existing line or appending one."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for i, raw in enumerate(lines):
        if raw.split("=", 1)[0].strip() == key:
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def set_worker_token(token: str) -> None:
    global WORKER_TOKEN
    set_env_value("WORKER_TOKEN", token)
    WORKER_TOKEN = token


def ensure_worker_token() -> bool:
    """Generate and save a worker token on first local run. Returns True when
    one was created. Never on Render, where it must be set in the dashboard."""
    if WORKER_TOKEN or ON_RENDER:
        return False
    import secrets
    set_worker_token(secrets.token_urlsafe(32))
    return True

# Jurisdictions that raise a flag during legal due diligence. Not an accusation:
# a hit means "ask where the money is actually from", not "this is laundering".
HIGH_RISK_JURISDICTIONS = {
    "vg": "British Virgin Islands",
    "ky": "Cayman Islands",
    "pa": "Panama",
    "sc": "Seychelles",
    "bz": "Belize",
    "mh": "Marshall Islands",
    "cy": "Cyprus",
    "mt": "Malta",
    "li": "Liechtenstein",
    "ws": "Samoa",
    "vu": "Vanuatu",
    "bs": "Bahamas",
    "cw": "Curacao",
    "gi": "Gibraltar",
    "je": "Jersey",
    "gg": "Guernsey",
    "im": "Isle of Man",
    "mu": "Mauritius",
    "ae": "United Arab Emirates (free zone structures)",
}


def redact(text: str) -> str:
    """Scrub credentials out of anything user-visible.

    OpenCorporates takes its token as a query parameter, so a request exception
    carries the full URL — and therefore the key — in its message.
    """
    if not text:
        return ""
    for secret in (OPENCORPORATES_API_TOKEN, OPENSANCTIONS_API_KEY, WORKER_TOKEN):
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***redacted***")
    return text


def status() -> dict:
    """What the frontend header chips render."""
    return {
        "opensanctions": bool(OPENSANCTIONS_API_KEY),
        "opencorporates": bool(OPENCORPORATES_API_TOKEN),
        "demo_mode": not (OPENSANCTIONS_API_KEY or OPENCORPORATES_API_TOKEN),
    }
