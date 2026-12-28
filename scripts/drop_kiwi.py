"""THROWAWAY (never merge): the pack without Passable Foliage and Kiwi, and nothing in their place."""
import re
from pathlib import Path
p = Path("pack/roster.toml"); s = p.read_text()
for table, name in (("modrinth", "passable-foliage"), ("library", "kiwi")):
    s, n = re.subn(r'\[\[%s\]\]\nid = "%s"\n.*?(?=\n#|\n\[\[)' % (table, name), "", s, flags=re.S); assert n == 1, name
p.write_text(s)
p = Path("scripts/sickos_pack.py"); s = p.read_text(); assert s.count("passable-foliage ") == 1
p.write_text(s.replace("passable-foliage ", ""))
p = Path("pack/curseforge.toml"); s = p.read_text()
for name in ("passable-foliage", "kiwi"):
    s, n = re.subn(r'\[\[file\]\]\nid = "%s"\n.*?\n\n' % name, "", s, flags=re.S); assert n == 1, name
p.write_text(s)
