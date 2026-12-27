# Third-Party Licenses

This project includes code adapted from third-party sources. Their original
licenses and copyright notices are reproduced below. Inclusion of these works
does not imply their endorsement of this project.

---

## research-sources (`rsrc`)

- **Project:** https://github.com/SamuelZ12/research-sources
- **Adapted from:** version 0.3.3, commit `d0b03f77c9c8cf14326523411c938f0d426c144e`
- **Modules in this project derived from it:**
  - `web_search_mcp/sources/base.py` — error taxonomy and HTTP-status semantics (from `src/rsrc/http.py`)
  - `web_search_mcp/sources/hackernews.py` — HN thread parsing (from `src/rsrc/channels/hn.py`)
  - `web_search_mcp/sources/reddit.py` — Reddit thread parsing (from `src/rsrc/channels/reddit_archive.py`)
  - `web_search_mcp/sources/linkedin.py` — LinkedIn post/profile parsing (from `src/rsrc/channels/linkedin.py`)
  - `web_search_mcp/sources/x.py` — X thread/replies/timeline parsing (from `src/rsrc/channels/x/fx.py`, `x/record.py`)
  - `web_search_mcp/sources/appstore.py` — App Store search/review parsing (from `src/rsrc/channels/appstore.py`)

  The I/O layer (`web_search_mcp/sources/base.py`) routes through this
  project's own `_http/client.py` and `_utils/rate_limiter.py` instead of the
  original CLI HTTP client; the return types are this project's Pydantic
  response models rather than the original CLI envelope. Each file carrying
  adapted code bears a provenance header pointing back to its source.

- **License:** MIT License

```
MIT License

Copyright (c) 2026 Samuel Zhang

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## @steipete/bird (vendored, `bird-search`)

- **Project:** https://github.com/steipete/bird
- **Vendored as:** version 0.8.0, `web_search_mcp/vendor/bird-search/` (search-only subset)
- **Modules in this project derived from it:**
  - `web_search_mcp/vendor/bird-search/bird-search.mjs` — search wrapper (from `@steipete/bird` CLI)
  - `web_search_mcp/vendor/bird-search/lib/` — `twitter-client-search.js`, `twitter-client-base.js`, `twitter-client-features.js`, `twitter-client-utils.js`, `cookies.js`, `paginate-cursor.js`, `query-ids.json`, `runtime-query-ids.js`, `runtime-features.js`, `twitter-client-constants.js`, `twitter-client-types.js`

  The vendored subset is imported by `web_search_mcp/social/x.py` (the `search_x`
  tool) as an alternative to Xquik; it needs `AUTH_TOKEN`/`CT0` session cookies.
  Its original `LICENSE` file is kept alongside the vendored code so the notice
  travels with it in the built wheel.

- **License:** MIT License

```
MIT License

Copyright (c) 2025 Peter Steinberger

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## Monid Free Social APIs (external per-call service)

`web_search_mcp/sources/monid_reddit.py`, `monid_tiktok.py`, and
`monid_youtube.py` are **not** adapted code — they are this project's own thin
clients for Monid's free social endpoints (`https://api.monid.ai/v1/run`,
provider `sft`), sharing one transport and one rate limiter in
`web_search_mcp/sources/monid_base.py`. They are remote HTTP APIs, not
libraries, so no source license applies; use of the service is governed by
Monid's own terms of service (https://monid.ai) and its per-call pricing. The
integration respects Monid's free tier: every list call is bounded by `limit`,
calls share one local rate limiter (the API free tier is 50 calls/hour, 200/day
across the sft social tools), and the tools return an honest
`rate_limited`/`auth_failed`/`not_found`/`upstream_error` rather than
fabricating data. The API key is read from the `MONID_API_KEY` environment
variable and is never logged or committed.

