"""Business logic constants: depth limits, enrichment limits, timeouts."""

DEPTH_LIMITS: dict[str, dict[str, int]] = {
    "github": {"quick": 15, "default": 30, "deep": 60},
    "hackernews": {"quick": 15, "default": 30, "deep": 60},
    "x": {"quick": 12, "default": 30, "deep": 60},
    "linkedin": {"quick": 10, "default": 25, "deep": 50},
    "digg": {"quick": 8, "default": 20, "deep": 40},
    "techmeme": {"quick": 8, "default": 16, "deep": 30},
    "polymarket": {"quick": 1, "default": 3, "deep": 4},
    # Companion read tools (deep-read after search)
    "hn_read": {"quick": 10, "default": 50, "deep": 200},
    "arctic_shift": {"quick": 10, "default": 50, "deep": 200},
    "linkedin_read": {"quick": 10, "default": 25, "deep": 50},
    "fxtwitter_read": {"quick": 12, "default": 30, "deep": 60},
    "appstore": {"quick": 5, "default": 15, "deep": 30},
    # Monid Free Reddit API (provider "sft"); list calls capped by the free endpoint
    "monid_search": {"quick": 5, "default": 10, "deep": 10},
    "monid_subreddit": {"quick": 5, "default": 10, "deep": 25},
    # Monid /free/reddit/comments (read_reddit): the endpoint caps at 25 comments
    "monid_comments": {"quick": 5, "default": 15, "deep": 25},
    # Monid Free TikTok API (provider "sft"); endpoint caps: search 20, videos 10, comments 20
    "monid_tiktok_search": {"quick": 5, "default": 10, "deep": 20},
    "monid_tiktok_videos": {"quick": 3, "default": 5, "deep": 10},
    "monid_tiktok_comments": {"quick": 5, "default": 10, "deep": 20},
    # Monid Free YouTube API (provider "sft"); endpoint caps: search 10, comments 20, videos 10
    "monid_youtube_search": {"quick": 5, "default": 10, "deep": 10},
    "monid_youtube_comments": {"quick": 5, "default": 10, "deep": 20},
    "monid_youtube_channel_videos": {"quick": 3, "default": 5, "deep": 10},
}

ENRICH_LIMITS: dict[str, dict[str, int]] = {
    "github": {"quick": 3, "default": 5, "deep": 8},
    "hackernews": {"quick": 3, "default": 5, "deep": 10},
    "linkedin": {"quick": 3, "default": 5, "deep": 8},
    "digg": {"quick": 0, "default": 3, "deep": 5},
}
