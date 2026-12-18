# Game Deals Auto-Poster (Steam & Epic Games)

Automated Python pipeline that fetches 75%+ discounts and 100% free giveaways from CheapShark (Steam & Epic Games), generates a `1080x1080` social media deal card (`output/deal_card.jpg`), and publishes every 3 hours via GitHub Actions to a Facebook Page and an Instagram Business Account—using direct store links only (no redirect bridges).

## Required GitHub Secrets

Go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Description |
| :--- | :--- |
| `FB_PAGE_ID` | Your Facebook Page numeric ID |
| `IG_USER_ID` | Your linked Instagram Business Account ID |
| `META_ACCESS_TOKEN` | Long-lived Meta User/Page access token |

If a platform ID is omitted, that platform is skipped gracefully without crashing the run.

## Required Meta App Permissions

When generating `META_ACCESS_TOKEN` in the Meta Developer / Graph API Explorer, grant:

- `pages_show_list`
- `pages_manage_posts`
- `instagram_basic`
- `instagram_content_publish`

## How the Workflow Runs

The GitHub Actions workflow (`.github/workflows/game_deals.yml`) runs every 3 hours (`0 */3 * * *`) using a two-step publish flow so Instagram can reliably fetch the hosted card:

1. `python post_deals.py --generate-only` fetches the best unposted deal, builds `output/deal_card.jpg`, and writes `output/pending_deal.json`.
2. Actions commits and pushes `output/deal_card.jpg` so its raw GitHub URL is live.
3. `python post_deals.py --publish` uploads the card to Facebook (with the direct store link in the **first comment**), publishes to Instagram via the raw GitHub URL (`?v={dealID}` cache-buster), and records the ID in `posted_deals.json`.
4. Actions commits and pushes `posted_deals.json` if changed.

> **Note:** For Instagram Business publishing via `raw.githubusercontent.com`, the repository must be **public**. For a private repository, set an optional `PUBLIC_IMAGE_BASE_URL` environment variable pointing to a public host.

## Manual Test Run

1. Open the **Actions** tab in your GitHub repository.
2. Select **Auto-Post Game Deals** in the left sidebar.
3. Click **Run workflow → Run workflow**.
4. Check the logs for card generation, Facebook post + first comment status, and Instagram container publish status.

## Local Run

```bash
pip install -r requirements.txt
python post_deals.py --generate-only
```
