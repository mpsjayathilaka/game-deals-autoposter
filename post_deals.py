"""Fetch Steam & Epic Games deals from CheapShark and auto-post to Facebook & Instagram."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

import requests

from card_generator import generate_deal_card

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

CHEAPSHARK_API_URL = (
    "https://www.cheapshark.com/api/1.0/deals"
    "?storeID=1,25&onSale=1&lowerPrice=0&pageSize=15&sortBy=Savings"
)
META_GRAPH_BASE = "https://graph.facebook.com/v21.0"
HTTP_TIMEOUT = 15

MIN_SAVINGS_PCT = 75.0
POSTED_DEALS_PATH = Path("posted_deals.json")
DEAL_CARD_PATH = Path("output/deal_card.jpg")
PENDING_DEAL_PATH = Path("output/pending_deal.json")

STORE_MAP = {
    "1": "Steam",
    "25": "Epic Games",
}


def load_posted_deals(path: Path = POSTED_DEALS_PATH) -> list[str]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x) for x in data]
        logger.warning("Unexpected format in %s; resetting to empty list.", path)
        return []
    except Exception as exc:
        logger.warning("Could not read %s (%s); starting fresh.", path, exc)
        return []


def save_posted_deals(deal_ids: list[str], path: Path = POSTED_DEALS_PATH) -> None:
    path.write_text(json.dumps(deal_ids, indent=2) + "\n", encoding="utf-8")
    logger.info("Updated %s (%d total recorded deals).", path, len(deal_ids))


def fetch_deals() -> list[dict[str, Any]]:
    logger.info("Fetching deals from CheapShark API...")
    resp = requests.get(
        CHEAPSHARK_API_URL,
        timeout=HTTP_TIMEOUT,
        headers={"User-Agent": "GameDealsBot/1.0 (+https://github.com)"},
    )
    resp.raise_for_status()
    deals = resp.json()
    if not isinstance(deals, list):
        raise ValueError("CheapShark API returned unexpected payload format.")
    logger.info("Fetched %d candidate deals.", len(deals))
    return deals


def select_next_deal(deals: list[dict[str, Any]], posted_ids: set[str]) -> Optional[dict[str, Any]]:
    eligible: list[dict[str, Any]] = []
    for deal in deals:
        deal_id = str(deal.get("dealID", "")).strip()
        if not deal_id or deal_id in posted_ids:
            continue

        try:
            sale_price = float(deal.get("salePrice", 0))
            normal_price = float(deal.get("normalPrice", 0))
            savings = float(deal.get("savings", 0))
        except (TypeError, ValueError):
            continue

        is_free = sale_price <= 0.001 or savings >= 99.9
        if not (is_free or savings >= MIN_SAVINGS_PCT):
            continue

        store_id = str(deal.get("storeID", ""))
        store_name = STORE_MAP.get(store_id, "PC Store")
        thumb = str(deal.get("thumb", ""))
        if store_id == "1" and "capsule_sm_120" in thumb:
            thumb = thumb.replace("capsule_sm_120", "header")

        eligible.append(
            {
                "dealID": deal_id,
                "title": str(deal.get("title", "Untitled Game")).strip(),
                "storeID": store_id,
                "storeName": store_name,
                "normalPrice": normal_price,
                "salePrice": sale_price,
                "savings": savings,
                "isFree": is_free,
                "thumb": thumb,
                "redirectUrl": f"https://www.cheapshark.com/redirect?dealID={deal_id}",
            }
        )

    if not eligible:
        return None

    # Prefer 100% free giveaways first, then highest discount %
    eligible.sort(key=lambda d: (d["isFree"], d["savings"]), reverse=True)
    return eligible[0]


def build_captions(deal: dict[str, Any]) -> tuple[str, str]:
    store = deal["storeName"]
    title = deal["title"]
    normal_price = deal["normalPrice"]
    sale_price = deal["salePrice"]
    savings_pct = 100 if deal["isFree"] else round(deal["savings"])

    fb_store_tag = "#SteamDeals" if store == "Steam" else "#EpicGames"
    ig_store_tag = "#steamdeals" if store == "Steam" else "#epicgamesstore"

    if deal["isFree"]:
        hook = (
            f"Stop scrolling, PC gamers! {title} is currently FREE to claim on {store} "
            f"(normally ${normal_price:.2f})!"
        )
        value_line = "Grab it before the giveaway ends and keep it in your library forever."
    else:
        hook = (
            f"Stop scrolling, PC gamers! {title} just dropped {savings_pct}% on {store} "
            f"— now ${sale_price:.2f} instead of ${normal_price:.2f}."
        )
        value_line = "If it's been on your wishlist, now's the time to lock it in."

    fb_caption = (
        f"{hook}\n\n"
        f"{value_line}\n\n"
        f"Direct store link is in the first comment below.\n"
        f"Tag a friend who needs to see this!\n\n"
        f"#PCGaming #GameDeals #FreeGames {fb_store_tag} #GamingDeals"
    )

    ig_caption = (
        f"{hook}\n\n"
        f"{value_line}\n\n"
        f"Check the link in bio or grab it directly on {store} before the deal ends.\n"
        f"Save this post and share it with your squad!\n\n"
        f"#pcgaming #gamedeals #freegames #steam #epicgames {ig_store_tag} #gamingcommunity #pcgamer"
    )

    return fb_caption, ig_caption


def build_facebook_caption(deal: dict[str, Any]) -> str:
    fb_caption, _ = build_captions(deal)
    return fb_caption


def build_instagram_caption(deal: dict[str, Any]) -> str:
    _, ig_caption = build_captions(deal)
    return ig_caption


def build_public_image_url(deal_id: str) -> Optional[str]:
    base_url = os.getenv("PUBLIC_IMAGE_BASE_URL", "").strip().rstrip("/")
    if base_url:
        return f"{base_url}/output/deal_card.jpg?v={deal_id}"

    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    branch = os.getenv("GITHUB_REF_NAME", "main").strip() or "main"
    if repo:
        return f"https://raw.githubusercontent.com/{repo}/{branch}/output/deal_card.jpg?v={deal_id}"

    return None


def post_to_facebook(
    deal: dict[str, Any],
    image_path: Path,
    page_id: str,
    access_token: str,
) -> bool:
    photo_url = f"{META_GRAPH_BASE}/{page_id}/photos"
    caption = build_facebook_caption(deal)

    try:
        logger.info("Uploading deal card to Facebook Page...")
        with image_path.open("rb") as img_file:
            resp = requests.post(
                photo_url,
                data={
                    "caption": caption,
                    "access_token": access_token,
                },
                files={"source": ("deal_card.jpg", img_file, "image/jpeg")},
                timeout=HTTP_TIMEOUT,
            )
        resp.raise_for_status()
        payload = resp.json()
        post_id = payload.get("post_id") or payload.get("id")
        if not post_id:
            logger.error("Facebook photo upload succeeded but returned no post_id: %s", payload)
            return False

        logger.info("Facebook photo published (post_id=%s).", post_id)

        # Post the direct deal link as the first comment
        comment_url = f"{META_GRAPH_BASE}/{post_id}/comments"
        comment_msg = f"Claim it on {deal['storeName']} here: {deal['redirectUrl']}"
        c_resp = requests.post(
            comment_url,
            data={
                "message": comment_msg,
                "access_token": access_token,
            },
            timeout=HTTP_TIMEOUT,
        )
        c_resp.raise_for_status()
        logger.info("First comment with direct store link added to Facebook post.")
        return True
    except requests.RequestException as exc:
        err_detail = ""
        if getattr(exc, "response", None) is not None:
            err_detail = f" | Response: {exc.response.text}"
        logger.error("Facebook publishing failed: %s%s", exc, err_detail)
        return False


def post_to_instagram(
    deal: dict[str, Any],
    ig_user_id: str,
    access_token: str,
) -> bool:
    image_url = build_public_image_url(deal["dealID"])
    if not image_url:
        logger.warning(
            "Skipping Instagram: could not determine public image URL "
            "(set GITHUB_REPOSITORY or PUBLIC_IMAGE_BASE_URL)."
        )
        return False

    caption = build_instagram_caption(deal)

    try:
        logger.info("Creating Instagram media container with image URL: %s", image_url)
        create_resp = requests.post(
            f"{META_GRAPH_BASE}/{ig_user_id}/media",
            data={
                "image_url": image_url,
                "caption": caption,
                "access_token": access_token,
            },
            timeout=HTTP_TIMEOUT,
        )
        create_resp.raise_for_status()
        container_id = create_resp.json().get("id")
        if not container_id:
            logger.error("Instagram container creation returned no id: %s", create_resp.text)
            return False

        logger.info("Instagram container created (id=%s). Waiting for processing...", container_id)
        time.sleep(8)

        # Poll container status briefly to ensure Instagram finished fetching the image
        for attempt in range(1, 5):
            status_resp = requests.get(
                f"{META_GRAPH_BASE}/{container_id}",
                params={
                    "fields": "status_code",
                    "access_token": access_token,
                },
                timeout=HTTP_TIMEOUT,
            )
            if status_resp.ok:
                status_code = status_resp.json().get("status_code")
                logger.info("Instagram container status (attempt %d): %s", attempt, status_code)
                if status_code == "FINISHED":
                    break
                if status_code == "ERROR":
                    logger.error("Instagram container failed processing.")
                    return False
            time.sleep(3)

        pub_resp = requests.post(
            f"{META_GRAPH_BASE}/{ig_user_id}/media_publish",
            data={
                "creation_id": container_id,
                "access_token": access_token,
            },
            timeout=HTTP_TIMEOUT,
        )
        pub_resp.raise_for_status()
        media_id = pub_resp.json().get("id")
        logger.info("Instagram post published successfully (media_id=%s).", media_id)
        return True
    except requests.RequestException as exc:
        err_detail = ""
        if getattr(exc, "response", None) is not None:
            err_detail = f" | Response: {exc.response.text}"
        logger.error("Instagram publishing failed: %s%s", exc, err_detail)
        return False


def run_generate() -> Optional[dict[str, Any]]:
    posted_list = load_posted_deals()
    posted_set = set(posted_list)
    deals = fetch_deals()
    deal = select_next_deal(deals, posted_set)

    if deal is None:
        logger.info("No new eligible deals (75%+ off or FREE) found right now.")
        if PENDING_DEAL_PATH.exists():
            PENDING_DEAL_PATH.unlink()
        return None

    logger.info(
        "Selected deal: [%s] %s (%.1f%% off, $%.2f -> $%.2f, id=%s)",
        deal["storeName"],
        deal["title"],
        deal["savings"],
        deal["normalPrice"],
        deal["salePrice"],
        deal["dealID"],
    )

    generate_deal_card(
        title=deal["title"],
        store_name=deal["storeName"],
        normal_price=deal["normalPrice"],
        sale_price=deal["salePrice"],
        savings_pct=deal["savings"],
        thumb_url=deal["thumb"],
        output_path=DEAL_CARD_PATH,
    )

    PENDING_DEAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_DEAL_PATH.write_text(json.dumps(deal, indent=2) + "\n", encoding="utf-8")
    return deal


def run_publish(deal: Optional[dict[str, Any]] = None) -> int:
    if deal is None:
        if not PENDING_DEAL_PATH.exists():
            logger.info("No pending deal found at %s; nothing to publish.", PENDING_DEAL_PATH)
            return 0
        deal = json.loads(PENDING_DEAL_PATH.read_text(encoding="utf-8"))

    if not DEAL_CARD_PATH.exists():
        logger.error("Deal card image missing at %s; cannot publish.", DEAL_CARD_PATH)
        return 1

    access_token = os.getenv("META_ACCESS_TOKEN", "").strip()
    fb_page_id = os.getenv("FB_PAGE_ID", "").strip()
    ig_user_id = os.getenv("IG_USER_ID", "").strip()

    if not access_token:
        logger.warning("META_ACCESS_TOKEN is not set. Skipping Facebook and Instagram publishing.")
        return 0

    results: list[bool] = []
    attempted_any = False

    if fb_page_id:
        attempted_any = True
        results.append(post_to_facebook(deal, DEAL_CARD_PATH, fb_page_id, access_token))
    else:
        logger.warning("FB_PAGE_ID is not set. Skipping Facebook Page post.")

    if ig_user_id:
        attempted_any = True
        results.append(post_to_instagram(deal, ig_user_id, access_token))
    else:
        logger.warning("IG_USER_ID is not set. Skipping Instagram Business post.")

    if not attempted_any:
        logger.warning("Neither FB_PAGE_ID nor IG_USER_ID is configured; skipping publish.")
        return 0

    if any(results):
        posted_list = load_posted_deals()
        if deal["dealID"] not in posted_list:
            posted_list.append(deal["dealID"])
            save_posted_deals(posted_list)
        if PENDING_DEAL_PATH.exists():
            PENDING_DEAL_PATH.unlink()
        return 0

    logger.error("All configured publishing targets failed for dealID=%s.", deal["dealID"])
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-post Steam & Epic Games deals to Meta platforms.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--generate-only",
        action="store_true",
        help="Fetch the next unposted deal, generate output/deal_card.jpg, and write output/pending_deal.json.",
    )
    mode.add_argument(
        "--publish",
        action="store_true",
        help="Publish the pending deal created by --generate-only and record its ID.",
    )
    args = parser.parse_args()

    if args.generate_only:
        run_generate()
        return 0
    if args.publish:
        return run_publish()

    # Single-step mode (local testing or when image URL is already externally hosted)
    deal = run_generate()
    if deal is None:
        return 0
    return run_publish(deal)


if __name__ == "__main__":
    sys.exit(main())
