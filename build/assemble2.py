"""Fill the page template's /*KEY*/ placeholders with JSON files.
Usage: python assemble2.py <template> <out.html> KEY=file.json [KEY=file.json ...]
(old form: assemble2.py <template> <data> <base> <zones> <out> still works)"""
import html, json, sys
a = sys.argv[1:]
if len(a) == 5 and "=" not in "".join(a[1:4]):
    tpl, out, pairs = a[0], a[4], [("DATA", a[1]), ("BASE", a[2]), ("ZONES", a[3])]
else:
    tpl, out, pairs = a[0], a[1], [x.split("=", 1) for x in a[2:]]
t = open(tpl).read()
for key, f in pairs:
    raw = open(f).read()
    t = t.replace("/*%s*/" % key, raw.replace("</", "<\\/"), 1)
    if key == "FILES":   # start the data downloads while the page head is still parsing
        t = t.replace("<!--PRELOAD-->", "\n".join(
            '<link rel="preload" href="%s" as="fetch" crossorigin>' % html.escape(u) for u in json.loads(raw).values()), 1)
    if key == "CAMPUS":
        t = t.replace("/*TITLE*/", html.escape(json.loads(raw)["title"]["zh"]))
open(out, "w").write(t)
