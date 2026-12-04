# ai-search-audit

A repeatable audit for "can AI search actually see and cite this site" — plus a list of the eight
ways this kind of audit lies to you if you do it naively.

Two files matter: `audit.py` (runs) and [AUDIT-NOTES.md](AUDIT-NOTES.md) (the pitfalls).

```bash
python audit.py --base https://example.com     # no dependencies, standard library only
```

## What it checks

| Group | Checks |
|---|---|
| **Crawlable** | `/robots.txt` exists and is real; which AI crawlers are blocked (GPTBot, ChatGPT-User, OAI-SearchBot, ClaudeBot, PerplexityBot, Google-Extended, CCBot, Baiduspider, Bytespider, YisouSpider) |
| **Discoverable** | `/sitemap.xml` present *and* parseable, with a real URL count; `/llms.txt` / `/llm.txt` |
| **Machine-readable** | H1 present and not a logo; JSON-LD types used; FAQPage markup; internal link count |
| **Entity** | `sameAs` links in the Organization/Person graph; which third-party profiles are live |
| **Trend** | snapshot diff against the previous run — the only honest way to say "is this improving" |

```mermaid
flowchart LR
    A["site.config.json<br/>base · pages · brand · platforms"] --> B["audit.py"]
    B --> C["fetch each page<br/>+ robots / sitemap / llms.txt"]
    C --> D["parse: H1 · JSON-LD · sameAs · links · FAQ"]
    B --> E["check registered profiles<br/>reachable or not"]
    D --> F["snapshot JSON"]
    E --> F
    F --> G["diff vs previous snapshot"]
    G --> H["reports/YYYY-MM-DD.md<br/>+ snapshot for next time"]
```

## Why snapshots instead of a score

AI search has no ranking to read. Impressions, citations, and "did it say the right thing" are
all slow-moving, and none of them has a threshold you can pass.

So the deliverable isn't a number, it's **a difference**. First run is a baseline; from the second
run on, the report opens with what changed. A one-off audit proves what the site looks like today
and nothing more.

## Configure

```bash
cp site.config.example.json site.config.json
```

```jsonc
{
  "base": "https://example.com",
  "pages": ["/", "/about/", "/products/", "/contact/"],   // pages worth auditing
  "brand": {"en": "Example Co", "domain": "example.com"},  // used in the manual-check prompts
  "profiles": {"LinkedIn": "", "YouTube": "", ...}         // fill in the URLs you actually have
}
```

`targets` are deliberately zeroed in the example. Setting them (`"sitemap_urls_min": 40`) turns
the report into pass/fail; leaving them at 0 reports raw counts. Pick one on purpose — a target
you didn't earn just produces ⚠️ on every line.

## The eight ways this audit lies

Read [AUDIT-NOTES.md](AUDIT-NOTES.md) before trusting any output, including this tool's. Short version:

1. **Hosting platforms serve `index.html` with a 200 for missing files.** `/sitemap.xml` and
   `/llms.txt` that "exist" may be the homepage. Check content type and body, not status code.
2. **GSC domain verification leaves no page trace** — only a DNS TXT. Scanning HTML will report
   "never connected" for sites that are connected.
3. **Bing can be connected without a single DNS record** (imported from GSC). Only the Bing
   dashboard knows.
4. **Reachability has four layers** (DNS / proxy / token / vendor). Testing one layer and
   reporting the whole thing is how "proxy blocks it" becomes "your token is expired".
5. **Zero Baidu indexing is normal for an English site.** Not a defect.
6. **Six sitemaps, one language actually built.** Count artefacts and compare byte sizes, don't
   count sitemap files.
7. **"No AI crawler blocked" means allowed to crawl, not cited.** Those are different claims.
8. **No single metric — only trend.** Hence the snapshots.

## What this tool cannot do

- **It cannot tell you whether you're cited.** It checks whether conditions for citation exist.
  Whether ChatGPT mentions you is measured by asking it, on a schedule, and keeping the answers.
- **It does not crawl your whole site.** It checks the pages you list.
- **`profiles` reachability is a proxy for "this identity exists"**, not proof that a model has
  linked it to your domain.

## Related

[`sim-ai-reader`](https://github.com/McKayDai-MKD/sim-ai-reader) covers the other half: what a
summary actually extracts from a page, character by character. This tool asks "are the doors
open"; that one asks "what does the reader see through the door".

MIT.
