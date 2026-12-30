#!/usr/bin/env python3
"""
extract-gods-data.py
Reads stoneford/gods.html and extracts each god card's id, name, domain
(the <p class="kind"> text), href, and computed aliases into data/gods-data.json.

Usage (from the interactivemap/ directory):
    python scripts/extract-gods-data.py

Output: data/gods-data.json
  Top-level shape: { "generated": "<ISO timestamp>", "gods": { "<slug>": { ... } } }

Alias derivation (automatic, from the h3 name):
  "NAME, description"      → alias: NAME (before first comma)
  "NAME the/of description" → alias: NAME (before first preposition)
  "The NAME"               → alias: NAME (strip leading "The ")
  "NAME (Parenthetical)"   → alias: NAME + Parenthetical content as extra alias
                             EXCEPT suffixes in PAREN_IGNORE (e.g. "Deceased")

Manual overrides in GOD_ALIASES_EXTRA add additional aliases beyond what is
auto-derived — keep this list minimal.

Re-run after any upstream update to gods.html.  The script is idempotent:
manually added fields are preserved across re-runs via merge.
"""

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

GODS_HTML = Path(__file__).parent.parent.parent / 'gods.html'
SYMBOLS_HTML = Path(__file__).parent.parent.parent / 'handouts.html'

# (html file, entry type) — the type is written to each entry's "type" field
FILES = [ 
    (GODS_HTML, 'god'),
    (SYMBOLS_HTML, 'symbol')
    ]

OUT_JSON  = Path(__file__).parent.parent / 'data' / 'gods-data.json'

# Prepositions/articles that separate the god's name from their epithet.
# "NAME <SPLIT_WORD> epithet" → alias is NAME.
SPLIT_WORDS = {'the', 'of', 'at', 'on', 'in', 'by', 'from', 'to'}

# Parenthetical suffixes that are NOT useful aliases (strip-only).
PAREN_IGNORE = {'deceased', 'dead', 'imprisoned'}

# Manual extra aliases beyond what auto-derivation produces.
# Only needed for genuinely irregular names (e.g. Cuthbert's parenthetical
# is an abbreviation, not a descriptor, so we add it explicitly).
GOD_ALIASES_EXTRA = {
    'cuthbert':  ['St. Cuthbert', 'Saint Cuthbert'],
    'sehanine':  ['Sehanine'],        # "Sehanine Moonbow" has no separator — short name added manually
    'syrul':     ['Syrul'],           # "Syrul Oathbreaker" has no separator — short name added manually
    'raven-queen': ['The Raven Queen'],
}

def auto_aliases(name):
    """
    Derive short-name aliases from a god's h3 display name.
    Returns a list of alias strings (may be empty if nothing can be derived).
    """
    aliases = []

    # Strip leading "The " → alias is the remainder
    if name.lower().startswith('the '):
        aliases.append(name[4:])
        return aliases  # e.g. "The Raven Queen" → ["Raven Queen"]

    # Strip parenthetical suffix: "NAME (stuff)"
    paren_m = re.match(r'^(.+?)\s*\(([^)]+)\)\s*$', name)
    if paren_m:
        base   = paren_m.group(1).strip()
        paren  = paren_m.group(2).strip()
        aliases.append(base)
        # Add the parenthetical as an alias too, unless it's ignorable
        if paren.lower() not in PAREN_IGNORE:
            aliases.append(paren)
        return aliases  # e.g. "Cuthbert of the Cudgel (St. Cuthbert)" → ["Cuthbert of the Cudgel", "St. Cuthbert"]

    # "NAME, epithet" → alias is NAME (before first comma)
    if ',' in name:
        aliases.append(name.split(',')[0].strip())
        return aliases  # e.g. "Beory, Heart of Oerth" → ["Beory"]

    # "NAME SPLIT_WORD epithet" → alias is NAME (before first split word)
    words = name.split()
    for i, word in enumerate(words):
        if word.lower() in SPLIT_WORDS and i > 0:
            aliases.append(' '.join(words[:i]))
            return aliases  # e.g. "Berei of the Hearth" → ["Berei"]

    # No separator found — name is already its own short form
    return aliases  # e.g. "Sehanine Moonbow" → []

def extract(files):
    n = 0
    generated = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    gods = {}

    # Load existing JSON to preserve manually added fields
    existing = {}
    if OUT_JSON.exists():
        try:
            data = json.loads(OUT_JSON.read_text(encoding='utf-8'))
            # Support both old flat shape and new { "gods": {...} } shape
            existing = data.get('gods', data)
        except json.JSONDecodeError:
            pass

    # Match each article: capture id, h3 text, and kind paragraph
    article_re = re.compile(
        r'<article[^>]+id="([^"]+)"[^>]*>'  # group 1: id slug
        r'.*?'
        r'<img[^>]+src="([^"]+)"'            # group 2: image path relative to the html file
        r'.*?'
        r'<h3>(.*?)</h3>'                    # group 3: name (may contain entities)
        r'.*?'
        r'<p(?: class="kind")?>(.*?)</p>',   # group 4: domain line (handouts.html has a plain <p>)
        re.DOTALL
    )

    for file, entry_type in files:
        # The folder name is the file's name without extension (e.g. "gods", "handouts").
        # Used to populate the symbol and href fields.
        folder = Path(file).stem

        # Currently filename is the same as folder, but this could change in the future
        filename = folder
        
        html = Path(file).read_text(encoding='utf-8')

        for m in article_re.finditer(html):
            slug   = m.group(1).strip()
            img    = m.group(2).strip()
            name   = re.sub(r'<[^>]+>', '', m.group(3)).strip()
            domain = re.sub(r'<[^>]+>', '', m.group(4)).strip()

            # Base: start from existing entry to preserve manual fields
            entry = dict(existing.get(slug, {}))

            # Script-owned fields — always overwrite from HTML source
            entry['id']     = slug
            entry['name']   = name
            entry['domain'] = domain
            entry['type']   = entry_type
            # Use the actual image path from the HTML (slug may not match the filename)
            entry['symbol'] = f'../{img}'
            entry['href']   = f'../{filename}.html#{slug}'

            # Build alias list: auto-derived short forms first, then full name,
            # then manual extras, then any previously-existing aliases not covered.
            # Short forms first makes the most natural alias the first in the list.
            derived = auto_aliases(name)
            script_aliases = (derived if derived else [name]) + ([name] if derived else []) + GOD_ALIASES_EXTRA.get(slug, [])
            existing_aliases = existing.get(slug, {}).get('aliases', [])
            seen = set()
            merged = []
            for append in script_aliases + existing_aliases:
                if append not in seen:
                    merged.append(append)
                    seen.add(append)
            entry['aliases'] = merged

            gods[slug] = entry

    if not gods:
        print('ERROR: no god articles found — check that gods.html has id= attributes.',
              file=sys.stderr)
        sys.exit(1)

    out = {'generated': generated, 'gods': gods}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + '\n',
        encoding='utf-8'
    )
    print(f'Wrote {len(gods)} gods to {OUT_JSON}  [{generated}]')
    for slug, d in gods.items():
        aliases_str = ', '.join(d['aliases'][:3])
        if len(d['aliases']) > 3:
            aliases_str += f' (+{len(d["aliases"]) - 3} more)'
        print(f'  {slug}: {d["domain"]}  |  aliases: {aliases_str}')

if __name__ == '__main__':
    extract([(str(path), entry_type) for path, entry_type in FILES])
