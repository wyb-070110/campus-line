"""Fill the page template's /*KEY*/ placeholders with JSON files.
Usage: python assemble2.py <template> <out.html> KEY=file.json [KEY=file.json ...]
(old form: assemble2.py <template> <data> <base> <zones> <out> still works)"""
import sys
a = sys.argv[1:]
if len(a) == 5 and "=" not in "".join(a[1:4]):
    tpl, out, pairs = a[0], a[4], [("DATA", a[1]), ("BASE", a[2]), ("ZONES", a[3])]
else:
    tpl, out, pairs = a[0], a[1], [x.split("=", 1) for x in a[2:]]
t = open(tpl).read()
for key, f in pairs:
    t = t.replace("/*%s*/" % key, open(f).read().replace("</", "<\\/"), 1)
open(out, "w").write(t)
