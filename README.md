<!-- mcp-name: io.github.zulu1978/web-search-mcp -->
# OmniSearch

> **ℹ️ Repository status:** This GitHub repository is a **read-only replica**. The project is **maintained on GitLab** — [gitlab.com/sydasif/web-search-mcp](https://gitlab.com/sydasif/web-search-mcp). Please file issues, submit merge requests, and track releases on GitLab; this mirror exists for discoverability only.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Code Style: Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![FastMCP](https://img.shields.io/badge/FastMCP-4.2-orange)](https://github.com/prefecthq/fastmcp)
[![HOL Guard Scanner](https://img.shields.io/badge/HOL%20Guard-passing-00a67e)](https://github.com/hashgraph-online/hol-guard)
[![PyPI version](https://img.shields.io/pypi/v/omni-search-mcp?color=blue)](https://pypi.org/project/omni-search-mcp/)
[![PyPI downloads](https://img.shields.io/pypi/dm/omni-search-mcp)](https://pypi.org/project/omni-search-mcp/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![GitLab CI](https://gitlab.com/sydasif/web-search-mcp/badges/main/pipeline.svg)](https://gitlab.com/sydasif/web-search-mcp/-/pipelines)
[![OmniSearch MCP server](https://mcprush.com/badge/zulu1978-omnisearch-mcp/card.svg)](https://mcprush.com/to/zulu1978-omnisearch-mcp?ref=badge)
[![OmniSearch — Serverdex Report Card A](https://serverdex.io/server/io-github-zulu1978-web-search-mcp/report-badge.svg)](https://serverdex.io/server/io-github-zulu1978-web-search-mcp?utm_source=badge)

[Serverdex – MCP server directory](https://serverdex.io)

A comprehensive **Model Context Protocol (MCP)** server built with **FastMCP 4.2** that provides LLMs with real-time, high-fidelity access to the web. This server aggregates multiple search engines, social platforms, and developer tools into a single interface, allowing AI agents to perform deep research, track community sentiment, and analyze technical documentation.

**New in 0.12.0**: Structured `ToolResult` output (markdown + JSON + metadata), response caching middleware (5-min TTL), error/timing/logging/rate-limiting middleware stack, and optional background tasks via `fastmcp[tasks]`.

**Demo (31s):** [Watch it on YouTube](https://youtube.com/shorts/ssV_Lr6VhMI)

> **Why OmniSearch?** Most AI assistants can only search one source — or none. OmniSearch gives any MCP client **40 tools** to search and read across the web, Hacker News, GitHub, arXiv, Wikipedia, Reddit, X, YouTube, TikTok, LinkedIn and more, with **no API key required for most sources**. It's for developers and agents who want real, current answers instead of one search engine's slice.

---

## 🚀 Features

The server provides 40 tools categorized by their primary use case:

### 🌐 General Web Search & Retrieval

| Tool         | Description                                                                                                                                                                               | Best For                                                        |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `search_web` | Fast web search via **DuckDuckGo** or **Exa** (SDK). Supports domain-scoping, date filtering, news mode, and geographic region. Default auto-provider tries DDG first, falls back to Exa. | Quick lookups, high-volume searches, pagination, broad coverage |
| `fetch_page` | High-fidelity text extraction from URLs with bot-detection bypass, SSRF protection (blocks private/internal IPs), and multiple output formats.                                            | Deep reading of search results, standalone URL fetching         |

### 💬 Social & Community Intelligence

| Tool                    | Description                                                                                                                      | Best For                                               |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `search_hackernews`     | Technical discourse, startup news, and developer opinions via the Algolia HN API.                                                | Tech news, startup discussions, developer opinions     |
| `search_github`         | Search for Issues and PRs to track bugs, feature requests, and community sentiment. Single-word queries match titles first; multi-word queries search all fields. Optional `GITHUB_TOKEN` (higher rate limit). | Bug tracking, feature requests, community sentiment    |
| `fetch_github_comments` | Fetch comments on a GitHub Issue/PR, ranked by reactions. REST-based; no `gh` needed.                                            | Reading the discussion on a known issue/PR             |
| `fetch_github_thread`   | Fetch a GitHub Issue/PR body + metadata (state, author, reactions). Requires `gh` CLI.                                           | Deep-diving into a specific issue/PR body              |
| `search_x`              | Real-time discourse and breaking news via Xquik API or vendored Bird CLI (requires session cookies or API key). If Xquik rejects the API key (HTTP 401/403), it falls back to the Bird CLI when available. Backend failures return an `XERR` warning item instead of an empty list. | Breaking news, community reactions, engagement signals |
| `search_linkedin`       | Search people, companies, jobs, posts via DuckDuckGo + Jina Reader (r.jina.ai). Retries DDG up to 3 times and falls back to Exa (needs `EXA_API_KEY`) when DDG fails or returns nothing. No API key needed. | Professional profiles, company research, job search    |
| `search_digg`           | Curated AI discourse clusters from ~1000 high-signal X accounts via digg-pp-cli. TLDRs + top X posts per cluster.                | AI trends, curated high-signal discourse               |
| `search_techmeme`       | Editorial tech news from live archive (2005+) via techmeme-pp-cli. Headlines with source attribution.                            | Tech industry news, major announcements                |
| `search_polymarket`     | Prediction markets with real-money odds via public Gamma API. Multi-query expansion + acronym credit.                            | Forecasting, sentiment, real-money odds on events      |

### 🔎 Deep-Read Tools (search → read)

Companion read tools that go deeper than a search: search finds candidates, then a read tool fetches the full thread / post / profile / listing. Adapted from [research-sources](https://github.com/SamuelZ12/research-sources) (MIT) — see `THIRD_PARTY_LICENSES.md`. All read-only; most need no API key (FxTwitter, LinkedIn, HN, App Store are keyless), but `read_reddit` and the Monid tools below require `MONID_API_KEY`.

| Tool                    | Description                                                                                              | Best For                                     |
| ----------------------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------- |
| `read_hackernews_thread`| A story (or poll/comment) and the comments below it via the Algolia HN API (no key). Depth caps comments. | Reading the full discussion on a known item  |
| `read_reddit`           | A Reddit thread (post + comments) via the Monid free API — no request goes to reddit.com.              | Reading a thread without scraping reddit.com |
| `read_linkedin_post`    | A public LinkedIn post: author, text, comments. One request, no cookies.                                 | Reading a specific public post               |
| `read_linkedin_profile` | A public LinkedIn profile: name, company, location, followers. One request, no cookies.                  | Company/person research                      |
| `read_x_thread`         | An X self-thread via FxTwitter (no login).                                                                | Reading a thread's posts                     |
| `read_x_replies`        | The replies to an X post via FxTwitter (no login).                                                        | Reading the replies to a post                |
| `read_x_timeline`       | An account's recent posts via FxTwitter (no login). Retries transient timeouts and network errors 3 times. | Reading an account's recent activity         |
| `read_x_post`           | A single X post via FxTwitter `GET /2/status/{id}` (no login).                                            | Reading one specific post                    |
| `read_x_media`          | An account's posts with media via FxTwitter (no login).                                                   | Reading an account's media posts             |
| `read_x_trends`         | X trending topics via FxTwitter (no login).                                                               | Current trends and topics                    |
| `search_appstore`       | Search the Apple App Store (iTunes search API).                                                           | Finding apps by name                         |
| `read_appstore`         | An App Store listing + customer reviews (public feeds).                                                   | App details and reviews                      |

### 🆓 Free Social & Video APIs (Monid)

Free, no-login access to Reddit, TikTok, and YouTube via the [Monid](https://monid.ai) free tier (`$0.00`, provider `sft`). Every list call is bounded by `limit`; the key is read from `MONID_API_KEY` (free at [app.monid.ai](https://app.monid.ai), no card). Monid is a third-party relay — treat as backup-only for low-sensitivity work.

| Tool                       | Description                                                                                | Best For                                   |
| -------------------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------ |
| `search_reddit`            | Search Reddit posts across every subreddit via the Monid free API.                         | Finding Reddit discussion by keyword       |
| `read_subreddit_posts`     | A subreddit's hot/new/top posts via the Monid free API.                                    | Reading what a subreddit is discussing     |
| `read_reddit_user`         | A Reddit user's public profile and posts via the Monid free API.                           | Researching a Reddit user                  |
| `search_tiktok`            | Search TikTok videos via the Monid free API (`postedWithin`, `sortBy`).                    | Finding TikTok videos by keyword           |
| `read_tiktok_profile`      | A TikTok account's profile via the Monid free API.                                         | Reading a creator's profile                |
| `read_tiktok_videos`       | A TikTok account's videos via the Monid free API.                                          | Reading a creator's videos                 |
| `read_tiktok_video`        | One TikTok video's details via the Monid free API.                                         | Reading a specific video                   |
| `read_tiktok_comments`     | A TikTok video's comments via the Monid free API.                                          | Creator and audience reaction              |
| `read_tiktok_transcript`   | A TikTok video's transcript (captions) via the Monid free API.                             | Exact wording (rarely archived)            |
| `search_youtube`           | Search YouTube videos via the Monid free API.                                              | Finding videos by keyword                  |
| `read_youtube_video`       | One YouTube video's details via the Monid free API.                                        | Reading a specific video                   |
| `read_youtube_transcript`  | A YouTube video's transcript via the Monid free API (optional `language`).                 | Exact wording for a quote                  |
| `read_youtube_comments`    | A YouTube video's comments via the Monid free API.                                         | Viewer discussion                          |
| `read_youtube_channel`     | A YouTube channel's profile via the Monid free API.                                        | Reading a channel                          |
| `read_youtube_channel_videos` | A YouTube channel's videos via the Monid free API.                                      | Reading a channel's uploads                |

### 🎓 Academic & Reference

| Tool               | Description                                                                                                                                                                                                                                                         | Best For                                                     |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `search_arxiv`     | Specialized search for academic papers with Lucene field prefixes (`au:`, `ti:`, `cat:`, `abs:`).                                                                                                                                                                   | Research papers, citations, literature reviews               |
| `search_wikipedia` | Factual summaries and background research via the MediaWiki API. Default output is capped at 12,000 chars (`WIKIPEDIA_MAX_CHARS` overrides it).                                                                                                                     | Factual summaries, background research, citations            |

---

## 📋 Prerequisites

| Requirement                               | Version | Notes                                                   |
| ----------------------------------------- | ------- | ------------------------------------------------------- |
| **Python**                                | 3.11+   | Required                                                |
| **[uv](https://github.com/astral-sh/uv)** | Latest  | Recommended for installation and environment management |

### Optional External Tools

| Tool                  | Required For                                                             | Installation                                                               |
| --------------------- | ------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| **`gh` CLI**          | Authenticated GitHub search & issue retrieval (higher rate limits)       | `brew install gh` / [github.com/cli/cli](https://github.com/cli/cli)       |
| **Node.js**           | Vendored Bird CLI for X/Twitter search (not needed with `XQUIK_API_KEY`) | 22+ recommended; `brew install node@22` / [nodejs.org](https://nodejs.org) |
| **`digg-pp-cli`**     | Digg AI 1000 curated clusters (free, no auth)                            | `npx -y @mvanhorn/printing-press-library install digg --cli-only`          |
| **`techmeme-pp-cli`** | Techmeme tech news archive search (free, no auth)                        | `npx -y @mvanhorn/printing-press-library install techmeme --cli-only`      |
| **`pdftotext`**       | Local corpus PDF extraction (optional, for future `--corpus` flag)       | `brew install poppler` / `apt install poppler-utils`                       |

### Optional Python Extras

| Extra       | Install Command                            | Enables                                              |
| ----------- | ------------------------------------------ | ---------------------------------------------------- |
| `tasks`     | `uv pip install 'web_search_mcp[tasks]'`   | Background task execution for long-running tools     |

---

## ⚙️ Installation

You have five options depending on your use case:

**Install from the Official MCP Registry (recommended):**

```bash
mcp add io.github.zulu1978/web-search-mcp
```

### Option A: Quick Run (via `uvx`)

Fastest way to try it out without cloning the repo. Add to your MCP client config:

```json
{
  "mcpServers": {
    "OmniSearch": {
      "command": "uvx",
      "args": [
        "--from",
        "omni-search-mcp",
        "omnisearch"
      ]
    }
  }
}
```

### Option B: Permanent Install

Fastest startup times with a globally installed tool:

```bash
uv tool install omni-search-mcp
```

Then configure your MCP client:

```json
{
  "mcpServers": {
    "OmniSearch": {
      "command": "omnisearch"
    }
  }
}
```

### Option C: Development Install

If you want to modify the code or contribute:

```bash
git clone https://gitlab.com/sydasif/web-search-mcp.git
cd web-search-mcp
uv sync
uv run omnisearch
```

### Verify It's Working

Once the server is running, try a simple search:

```text
search_web(query="current weather in Tokyo")
```

### Option D: Plugin Install

Install as a plugin for quick access from any project:

**From GitHub Marketplace:**

```bash
claude plugin marketplace add zulu1978/web-search-mcp
claude plugin install --scope user web-search@sydasif-web-search-mcp
```

> ℹ️ The GitHub mirror is a **read-only replica** — it may lag GitLab releases; install plugins from GitLab for the latest version.

**From GitLab (self-hosted or GitLab.com):**

```bash
claude plugin marketplace add https://gitlab.com/sydasif/web-search-mcp.git --scope user
claude plugin install --scope user web-search@sydasif-web-search-mcp -y
```

#### OMP Plugin Install

OMP pulls marketplaces from its configured sources (GitLab here), so use the full repository URL:

```bash
omp plugin marketplace add https://gitlab.com/sydasif/web-search-mcp.git --scope user
omp plugin install --scope user web-search@sydasif-web-search-mcp -y
```

#### OpenCode CLI Install

Add as an MCP server in OpenCode:

```bash
# Global (recommended)
opencode mcp add OmniSearch --global -- uvx --from omni-search-mcp omnisearch

# Or project-local
opencode mcp add OmniSearch -- uvx --from omni-search-mcp omnisearch
```

List configured servers:

```bash
opencode mcp list
```

---

## 🔐 Configuration & Authentication

Most tools work **out of the box with zero configuration**. The following environment variables are only needed for premium or authenticated features.

### Environment Variables Reference

| Variable                      | Required For                                                                       | How to Get It                                               |
| ----------------------------- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| `EXA_API_KEY`                 | Exa AI semantic search (optional fallback for `search_web`, `fetch_page`, and `search_linkedin`) | Sign up at [exa.ai](https://exa.ai)                         |
| `GITHUB_TOKEN`                | Higher GitHub API rate limits (optional)                                           | Generate a [GitHub PAT](https://github.com/settings/tokens) |
| `AUTH_TOKEN`                  | X/Twitter search via Bird CLI (required)                                           | Session cookie from x.com (see below)                       |
| `CT0`                         | X/Twitter search via Bird CLI (required)                                           | Session cookie from x.com (see below)                       |
| `XQUIK_API_KEY`               | X/Twitter search via Xquik API (alternative to cookies)                            | Sign up at [xquik.com](https://xquik.com)                   |
| `MONID_API_KEY`               | Reddit, TikTok & YouTube via Monid free API (`search_reddit`, `read_subreddit_posts`, `read_reddit_user`, `read_reddit`, `search_tiktok`, `read_tiktok_*`, `search_youtube`, `read_youtube_*`) | Sign up free at [app.monid.ai](https://app.monid.ai) (no card) |
| `SEARCH_MCP_SEARXNG_URL`      | Optional SearXNG instance for keyless web search fallback — _planned_              | Your SearXNG instance URL                                   |
| `SEARCH_MCP_CORPUS_DIRS`      | Local document directories for private search (colon-separated paths) — _planned_  | Paths to your `.md`/`.txt`/`.pdf` directories               |
| `SEARCH_MCP_DEFAULT_SOURCES`  | Fixed default source set (comma-separated, e.g. `x,github,hackernews`) — _planned_ | Source names from available sources                         |
| `SEARCH_MCP_INCLUDE_SOURCES`  | Opt-in additive sources (e.g. `perplexity,linkedin`) — _planned_                   | Source names                                                |
| `SEARCH_MCP_EXCLUDE_SOURCES`  | Hard-exclude sources (e.g. `x,linkedin`) — _planned_                               | Source names                                                |
| `SEARCH_MCP_VERIFY_FRESHNESS` | Enable default fact-checking for Polymarket odds, GitHub stars, etc. — _planned_   | `true` or `false`                                           |

Variables marked _planned_ are reserved but **not yet wired into any tool** — setting them has no effect today.

### Setting Up GitHub Authentication

**Option 1 — Recommended: Use `gh` CLI**

```bash
gh auth login
```

The server detects your local session automatically.

**Option 2: Manual Token**

```bash
export GITHUB_TOKEN="ghp_your_token_here"
```

### Setting Up X/Twitter Authentication

X/Twitter search requires **either** session cookies **or** an API key.

**Option 1 — Session Cookies (Bird CLI):**

1. Log into `x.com` in your browser.
2. Open DevTools (F12) → **Application** (or Storage) → **Cookies** → `x.com`.
3. Copy the values for `auth_token` and `ct0`.
4. Export them in the shell where the MCP server runs:
   ```bash
   export AUTH_TOKEN="your_auth_token"
   export CT0="your_ct0"
   ```
   > **Note**: These are session cookies. If searches return 401s, refresh them by logging out and back in.

**Option 2 — Xquik API Key (Recommended):**

1. Sign up at [xquik.com](https://xquik.com/en/signup) to get an API key.
2. Export it:
   ```bash
   export XQUIK_API_KEY="your_xquik_key"
   ```
   This bypasses the Node.js Bird CLI dependency entirely.

### Setting Up Exa AI (Optional)

Exa provides semantic search and JS-heavy page fallback for `search_web`, `fetch_page`, and `search_linkedin`:

```bash
export EXA_API_KEY="your_exa_key"
```

---

## 💡 Usage Examples

### Web Research

```python
# Broad search (auto: DDG first, falls back to Exa on error or zero results)
search_web(query="Latest NVIDIA H200 benchmarks")

# Force DDG explicitly
search_web(query="uv package manager", provider="ddg")

# Force Exa explicitly
search_web(query="uv package manager", provider="exa")

# Targeted documentation search
search_web(query="useEffect cleanup", domain="react.dev")

# News with region filter
search_web(query="elections", search_type="news", region="us-en", provider="exa")

# Date-filtered search
search_web(query="uv package manager", time_range="w", provider="auto")

# Deep read a page
fetch_page(url="https://docs.python.org/3/library/os.html")
```

### Technical Analysis

```python
# Track GitHub issues/PRs
search_github(query="uv package manager")

# Get issue/PR body + metadata (needs gh CLI)
fetch_github_thread(url="https://github.com/astral-sh/uv/issues/1")

# Get the comments/discussion (no gh needed)
fetch_github_comments(url="https://github.com/astral-sh/uv/issues/1")
```

### Community Sentiment

```python
# Hacker News technical discourse
search_hackernews(query="MCP server architecture")

# LinkedIn professional search
search_linkedin(query="site reliability engineer", content_type="people")
search_linkedin(query="machine learning startup", content_type="companies")
search_linkedin(query="kubernetes devops", content_type="jobs")
search_linkedin(query="AI agents", content_type="posts")

# Reddit via general web search (DDG provider)
search_web(query="Best mechanical keyboards 2024", provider="ddg", domain="reddit.com")
```

### Academic Research

```python
# arXiv paper search with field prefixes
search_arxiv(query="au:Goodfellow AND cat:cs.LG")
search_arxiv(query="transformer attention", sort_by="submitted_date")

# Wikipedia background research
search_wikipedia(query="Quantum computing")
```

### AI Trends & Forecasting

```python
# Digg AI 1000 - curated clusters from high-signal X accounts
search_digg(query="AI agents")
search_digg(query="Claude Code", depth="deep")

# Techmeme - editorial tech news
search_techmeme(query="Apple WWDC")
search_techmeme(query="AI funding", depth="deep")

# Polymarket - prediction markets with real-money odds
search_polymarket(query="US election 2024")
search_polymarket(query="Fed rate cut")
search_polymarket(query="AI breakthrough", depth="deep")  # expanded query search
```

---

## 🛠️ Troubleshooting

| Problem                                | Likely Cause                          | Solution                                                                         |
| -------------------------------------- | ------------------------------------- | -------------------------------------------------------------------------------- |
| **Auth errors on a tool**              | Env var not set in the server's shell | Export the variable in the same shell where the MCP server process runs          |
| **GitHub returns empty results**       | Not authenticated                     | Run `gh auth login` or set `GITHUB_TOKEN`                                        |
| **`search_x` returns 401**             | Expired X session cookies, or an invalid `XQUIK_API_KEY` | Re-extract `auth_token` and `ct0` from x.com. An invalid Xquik key falls back to the Bird CLI when Bird is set up |
| **`search_x` returns an `XERR` item**  | X backend failed (cookies, rate limit, or network) | Read the item text; refresh cookies or set `XQUIK_API_KEY` and retry             |
| **`search_linkedin` returns an error** | DDG failed and the Exa fallback also failed or is not set | Set `EXA_API_KEY` or retry later                                                |
| **`read_x_timeline` returns `network_error` / `timeout`** | FxTwitter timeline endpoint is slow or down | Wait and retry, or use `read_x_post` for one post; the tool already retries 3 times |
| **`fetch_page` blocked by Cloudflare** | Bot detection                         | Exa fallback is automatic; ensure `EXA_API_KEY` is set for server-side rendering |
| **`search_arxiv` returns 503**         | Upstream arXiv maintenance            | Wait a few minutes and retry                                                     |
| **Tool says "Query cannot be empty"**  | Missing or blank query                | Provide a non-empty search query                                                 |
| **Tool fails fast: "circuit open / try again in Ns"** | Upstream tripped the circuit breaker | Wait the cooldown (~60s) and retry; the breaker re-probes automatically |

---

## 🧪 Testing

```bash
# Run all tests
uv run pytest

# Run a single test file
uv run pytest tests/test_module.py

# Run a specific test
uv run pytest tests/test_module.py::test_function_name

# Run with coverage
uv run pytest --cov=web_search_mcp
```

---

## 🔒 Security

Security posture, trust boundaries, and accepted risks: [SECURITY.md](SECURITY.md).

---

## 🤝 Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) for the full contributor guide — conventions, verification gates, architecture, and the release process.

1. Fork the repository.
2. Create a feature branch: `git checkout -b feat/my-new-tool`
3. Ensure all tests pass: `uv run pytest`
4. Submit a pull request with a detailed description of the changes.

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).

Third-party and vendored code (research-sources, @steipete/bird, Monid) is
documented in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
