"""Vendored job scraper.

Copied from the `personal-use/` scraper so this service deploys standalone
(Render can't reach a sibling folder on your Mac). Same connectors, same
keyword taxonomy -- only the imports were rewired for this package layout.

Keep `keywords.py` in sync by hand if you retune filters in `personal-use/`;
the two are deliberately independent, not linked.
"""
