# Market News

Collects stock market headlines, keeps a daily archive, and publishes a searchable page.

## Setup (about 10 minutes)
1. On github.com create a new **public** repository, e.g. `stock-news`, with branch `main`.
2. **Add file > Upload files**: upload `sources.json`, `scripts/`, `site/`, `data/`, `README.md`.
3. The `.github` folder is hidden on most computers. Create it by hand:
   **Add file > Create new file**, name it `.github/workflows/update.yml`, paste the contents, commit.
4. **Settings > Pages > Build and deployment > Source: GitHub Actions**.
5. **Actions > Update market news > Run workflow**. Enter `30` to also collect 30 days of old news.
6. Your page: `https://YOUR-USERNAME.github.io/stock-news/`

## Add it to your website
    <iframe src="https://YOUR-USERNAME.github.io/stock-news/" title="Market news"
            style="width:100%;height:800px;border:0"></iframe>

## Change sources
Edit `sources.json`. The workflow log and `data/index.json` show which sources failed.

## Limits
- Not tick-by-tick real time. GitHub's shortest schedule is 5 minutes and runs can be late or skipped.
  For steadier timing, an external cron service can trigger the workflow through GitHub's API.
- Old news from before setup comes only from GDELT, up to about 3 months, headlines only.
- Only headlines, short summaries and links are stored. Check each publisher's feed terms,
  especially for business or commercial use.
- GitHub Pages is not meant for hosting an online business; its repository guideline is about 1 GB.
