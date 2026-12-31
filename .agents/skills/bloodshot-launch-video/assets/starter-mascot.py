"""A 20-second example film with the spoor mascot: searching Django. Replace every scene, word and number.

Shape: name -> the problem -> the trail -> the product answering -> one number -> name and link.

Render the takes first, small ones for drafts (see references/mascot.md):

    cd @FOLDER@
    for act in lost sniff search found guard; do
      python3 @SCRIPTS@/mascot3d.py render $act takes/$act --size 640x540 --samples 12
    done
"""
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, "@SCRIPTS@")
from launchfilm import Film, Look, Terminal

# Facts on screen, each from a real run (spoor 0.11.0, Django 6.0):
#   rg -n QuerySet . | wc -l            2182
#   spoor search QuerySet . | wc -l     112
look = Look()
film = Film("spoor-mascot", 20, look)

sp = Terminal(look, "~/django", 5.0)
done = sp.cmd("spoor search QuerySet .", 0.3)
at = done + 0.15
sp.out("django/db/models/query.py (78 matches, +73 omitted)", at, "accent")
sp.out("  L2: The main QuerySet implementation. This provides the public API for the ORM.", at + .05, "dim")
sp.out("  L44: # The maximum number of items to display in a QuerySet.__repr__", at + .1, "dim")
sp.out("  L283: class QuerySet(AltersData):", at + .15, "paper", mark=True)
sp.out("  L2105: class EmptyQuerySet(metaclass=InstanceCheckMeta):", at + .2, "dim")
sp.out("  L2115: class RawQuerySet:", at + .25, "dim")
sp.out("django/shortcuts.py (8 matches, +3 omitted)", at + .3, "accent")
sp.out("  L58:     Return a QuerySet or a Manager.", at + .35, "dim")
sp.gap()
sp.out("... (+2111 omitted matches across 290 files; next cursor: ...)", at + .5, "paper")

side = dict(size=170, x=110, y=360, align="left")

film.void(0, 2.4)
film.wordmark("SPOOR", 0, 2.4)
film.paw(0, 2.4, y=265, size=190)
film.slash(2.05)

film.void(2.4, 5.4, x=1440)
film.mascot("takes/lost", 2.4, 5.4, x=1440)
film.headline(["ONE SEARCH.", "*2,182 LINES."], 2.4, 5.4, **side)

film.void(5.4, 8.4, x=1440)
film.mascot("takes/sniff", 5.4, 8.4, x=1440)
film.trail(5.4, 8.4, [(0.05, 110), (0.6, 1190), (2.2, 1650), (2.6, 1910)])  # under the words, past the nose, away
film.headline(["FOLLOW", "*THE TRAIL."], 5.4, 8.4, **side)

film.cloth(8.4, 13.4, seed=12)
film.panel(sp, 8.4, 13.4, yaw=15, looks=[(10.4, 0.32, 0.36, 1.6)])
film.caption(["THE RIGHT FILE", "*COMES FIRST."], 10.4, 13.4)
film.mascot("takes/search", 10.4, 13.4, x=1600, ground=1050, height=620, reflect=False)

film.void(13.4, 16.2, x=1440)
film.mascot("takes/found", 13.4, 16.2, x=1440)
film.headline(["112 LINES.", "*SAME SEARCH."], 13.4, 16.2, **side)
film.text("QuerySet in Django 6.0, spoor 0.11.0", 13.8, 16.2, [116, 760, 900, 50], 32, "dim", align="left", fade_in=10)

film.void(16.2, 20)
film.end_card("SPOOR", "Indexed code search for coding agents", "getspoor.dev", 16.2, 20, "Open source, written in Blood")
film.paw(16.2, 20, y=175)
film.mascot("takes/guard", 16.2, 20, x=1640, ground=1010, height=480)
film.main()
