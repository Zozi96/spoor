"""A 21-second example film with the spoor mascot: searching Django. Replace every scene, word and number.

Shape: name -> the problem -> the trail -> the product answering -> one number -> name and link.
The hound sets off two of them: it presses the key that prints the answer, and lands beside the name.

Render the takes first, small ones for drafts (see references/mascot.md):

    cd @FOLDER@
    for act in lost sniff found; do
      python3 @SCRIPTS@/mascot3d.py render $act takes/$act --size 640x540 --samples 12
    done
    for act in press settle; do
      python3 @SCRIPTS@/mascot3d.py render $act takes/$act --size 640x540 --samples 12 --yaw 14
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
film = Film("spoor-mascot", 21, look)

sp = Terminal(look, "~/django", 6.0)
sp.cmd("spoor search QuerySet .", 0.3)
at = 2.04  # when the paw is on the key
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

film.cloth(8.4, 14.4, seed=12)
film.panel(sp, 8.4, 14.4, yaw=15, looks=[(11.6, 0.32, 0.36, 1.6)])
film.caption(["THE RIGHT FILE", "*COMES FIRST."], 11.8, 14.4)
film.keycaps(["enter"], 8.4, 14.4, y=966, press=10.38, x=1300)
film.mascot("takes/press", 8.4, 14.4, x=1600, ground=1050, height=660, reflect=False, hops=(2300, 1940, 1600))

film.void(14.4, 17.2, x=1440)
film.mascot("takes/found", 14.4, 17.2, x=1440)
film.headline(["112 LINES.", "*SAME SEARCH."], 14.4, 17.2, **side)
film.text("QuerySet in Django 6.0, spoor 0.11.0", 14.8, 17.2, [116, 760, 900, 50], 32, "dim", align="left", fade_in=10)

film.void(17.2, 21)
film.end_card("SPOOR", "Indexed code search for coding agents", "getspoor.dev", 17.2, 21, "Open source, written in Blood", kick=0.94)
film.paw(17.2, 21, y=175)
film.mascot("takes/settle", 17.2, 21, x=1640, ground=1010, height=480, hops=(2260, 1950, 1640))
film.main()
