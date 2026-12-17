"""Oddiy statik tekshiruv: aniqlanmagan global nomlar (NameError xavfi) va ishlatilmagan importlar (symtable asosida)."""
import symtable, builtins, sys, os, ast

def walk_tables(t):
    yield t
    for c in t.get_children():
        yield from walk_tables(c)

problems = 0
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if not f.endswith(".py"): continue
        path = os.path.join(root, f); src = open(path, encoding="utf-8").read()
        mod = symtable.symtable(src, path, "exec")
        defined = {s.get_name() for s in mod.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
        defined |= set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
        used_anywhere = set()
        for t in walk_tables(mod):
            for s in t.get_symbols():
                if s.is_referenced():
                    used_anywhere.add(s.get_name())
                    if t.get_type() != "module" and s.is_global() and s.get_name() not in defined:
                        print(f"ANIQLANMAGAN NOM  {path}: '{s.get_name()}' ({t.get_name()} ichida)"); problems += 1
                    if t.get_type() == "module" and s.get_name() not in defined:
                        print(f"ANIQLANMAGAN NOM  {path}: '{s.get_name()}' (modul)"); problems += 1
        # ishlatilmagan importlar (faqat ogohlantirish)
        tree = ast.parse(src)
        exported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                exported |= {e.value for e in node.value.elts}
        if f == "__init__.py": continue
        lines = src.splitlines()
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if "noqa" in lines[node.lineno - 1] or (node.end_lineno and "noqa" in lines[node.end_lineno - 1]): continue
                for a in node.names:
                    name = (a.asname or a.name).split(".")[0]
                    if name not in used_anywhere and name not in exported:
                        print(f"ishlatilmagan import  {path}:{node.lineno}: {name}")
print("Aniqlanmagan nomlar:", problems)
