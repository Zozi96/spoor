"""A 20-second example film: spoor searching Django. Replace every scene, word and number.

Shape: name -> the problem on screen -> say it -> the product answering -> one number -> name and link.
"""
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, "@SCRIPTS@")
from launchfilm import Film, Look, Terminal

# Facts on screen, each from a real run (spoor 0.11.0, Django 6.0):
#   rg -n QuerySet . | wc -l            2182
#   spoor search QuerySet . | wc -l     112
look = Look()
film = Film("spoor-django", 20, look)

rg = Terminal(look, "~/django", 4.2)
done = rg.cmd("rg -n QuerySet .", 0.3)
for i, line in enumerate("""./django/db/models/sql/query.py:2:Create SQL statements for QuerySets.
./django/db/models/sql/query.py:4:The code in here encapsulates all of the SQL construction so that QuerySets
./django/db/models/sql/query.py:102:    from django.db.models.query import QuerySet
./django/db/models/sql/query.py:118:    elif isinstance(child, QuerySet):
./django/db/models/sql/query.py:119:        # QuerySet may contain OuterRef() references which cannot work properly
./django/db/models/sql/query.py:124:            "Passing a QuerySet within a FilteredRelation is not supported."
./django/db/models/sql/query.py:831:                # allowed to be passed to QuerySet.defer(). Ignore such field
./django/db/models/sql/query.py:877:        QuerySet class to work out which fields are being initialized on each
./django/db/models/sql/query.py:1393:                    'Cannot use QuerySet for "%s": Use a QuerySet for "%s".'
./django/db/models/sql/query.py:1817:                    # QuerySet.annotate() may introduce fields that aren't
./django/db/models/sql/query.py:2729:        # We need to use DEFAULT_DB_ALIAS here, as QuerySet does not have
./django/db/models/sql/compiler.py:56:        # QuerySet.iterator() these are set as a side-effect of executing the
""".rstrip().split("\n")):
    rg.out(line, done + 0.1 + 0.05 * i, "dim")

sp = Terminal(look, "~/django", 6.2)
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

film.void(0, 2.8)
film.wordmark("SPOOR", 0, 2.8)
film.slash(2.45)
film.cloth(2.8, 7)
film.panel(rg, 2.8, 7, yaw=-16, looks=[(5.0, 0.3, 0.45, 1.35)])
film.caption(["ONE SEARCH.", "*2,182 LINES."], 5.0, 7)
film.void(7, 8.6)
film.headline(["THAT'S A LOT", "*TO READ."], 7, 8.6)
film.cloth(8.6, 14.8, seed=12)
film.panel(sp, 8.6, 14.8, yaw=15, looks=[(10.9, 0.32, 0.36, 1.6), (13.0, 0.4, 0.72, 1.5)])
film.caption(["THE RIGHT FILE", "*COMES FIRST."], 10.9, 12.7)
film.void(14.8, 16.6)
film.stat("112", "LINES. SAME SEARCH.", "QuerySet in Django 6.0, spoor 0.11.0", 14.8, 16.6)
film.void(16.6, 20)
film.end_card("SPOOR", "Indexed code search for coding agents", "getspoor.dev", 16.6, 20, "Open source, written in Blood")
film.main()
