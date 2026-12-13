import os
import pickle
from pathlib import Path

import requests


def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()

SEERR_URL = os.environ.get("SEERR_URL", "http://localhost:5056")
SEERR_API_KEY = os.environ.get("SEERR_API_KEY", "")
PUSHOVER_API_TOKEN = os.environ.get("PUSHOVER_API_TOKEN", "")
PUSHOVER_USER_KEY = os.environ.get("PUSHOVER_USER_KEY", "")
STATE_FILE = "notified_requests.pkl"


def load_notified_ids():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "rb") as f:
            return pickle.load(f)
    return set()


def save_notified_ids(notified_ids):
    with open(STATE_FILE, "wb") as f:
        pickle.dump(notified_ids, f)


def notify_pushover(message):
    payload = {
        "token": PUSHOVER_API_TOKEN,
        "user": PUSHOVER_USER_KEY,
        "message": message,
    }
    response = requests.post("https://api.pushover.net/1/messages.json", data=payload)
    response.raise_for_status()


def get_media_title(media_type, tmdb_id, headers):
    """Fetches the title from Seerr's TMDB cache."""
    if not tmdb_id or media_type not in ["movie", "tv"]:
        return "Unknown Title"

    try:
        url = f"{SEERR_URL}/api/v1/{media_type}/{tmdb_id}"
        resp = requests.get(url, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        # Overseerr uses 'title' for movies and 'name' for TV shows
        return data.get("title") or data.get("name") or "Unknown Title"
    except requests.RequestException:
        return "Unknown Title"


def main():
    notified_ids = load_notified_ids()
    headers = {"X-Api-Key": SEERR_API_KEY}
    params = {"take": 20, "sort": "added"}

    response = requests.get(
        f"{SEERR_URL}/api/v1/request", headers=headers, params=params
    )
    response.raise_for_status()

    status_map = {
        1: "Pending",
        2: "Approved",
        3: "Declined",
        4: "Processing",
        5: "Available",
    }
    state_changed = False

    for req in response.json().get("results", []):
        req_id = req["id"]

        if req_id not in notified_ids:
            media_type = req.get("type", "unknown")
            tmdb_id = req.get("media", {}).get("tmdbId")
            status = status_map.get(req.get("status"), "Unknown")
            is_4k = req.get("is4k", False)

            # Extract the user who requested it
            requested_by = req.get("requestedBy", {})
            user_name = (
                requested_by.get("displayName")
                or requested_by.get("username")
                or "Unknown User"
            )

            # Extract the actual media title
            title = get_media_title(media_type, tmdb_id, headers)

            msg = f"New {media_type.upper()} Request: {title}\nRequested By: {user_name}\nStatus: {status}\n4K: {is_4k}"

            try:
                notify_pushover(msg)
                notified_ids.add(req_id)
                state_changed = True
                print(f"Notified: ID {req_id} - {title} by {user_name}")
            except requests.RequestException as e:
                print(f"Failed to send Pushover notification for ID {req_id}: {e}")

    if state_changed:
        save_notified_ids(notified_ids)


if __name__ == "__main__":
    main()
