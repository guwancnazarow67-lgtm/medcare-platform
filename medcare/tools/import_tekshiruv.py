"""Paket ichidagi importlar: `from .modul import nom` — nom shu modulda aniqlanganmi? (ImportError'ni oldindan ushlash)"""
import ast, os, sys
ROOT = sys.argv[1]

def module_path(dotted):
    base = os.path.join(ROOT, *dotted.split("."))
    for cand in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.exists(cand): return cand
    return None

def top_level_names(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    names = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)): names.add(n.name)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name): names.add(x.id)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name): names.add(n.target.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names: names.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, (ast.If, ast.Try)):
            for x in ast.walk(n):
                if isinstance(x, (ast.FunctionDef, ast.ClassDef)): names.add(x.name)
                if isinstance(x, ast.Assign):
                    for t in x.targets:
                        if isinstance(t, ast.Name): names.add(t.id)
    return names

errors = checked = 0
for dirpath, _, files in os.walk(os.path.join(ROOT, "app")):
    for f in files:
        if not f.endswith(".py"): continue
        path = os.path.join(dirpath, f)
        pkg = os.path.relpath(dirpath, ROOT).replace(os.sep, ".")           # masalan app.services
        if f != "__init__.py": mod_pkg = pkg
        else: mod_pkg = pkg
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith("app")):
                if node.level:
                    parts = mod_pkg.split(".")
                    base = parts[: len(parts) - (node.level - 1)]
                    target = ".".join(base + ([node.module] if node.module else []))
                else:
                    target = node.module
                tpath = module_path(target)
                if not tpath:
                    print(f"MODUL YO'Q  {path}:{node.lineno}: {target}"); errors += 1; continue
                defined = top_level_names(tpath)
                for a in node.names:
                    checked += 1
                    if a.name == "*": continue
                    if a.name in defined: continue
                    if module_path(target + "." + a.name): continue         # submodul (masalan: from ..services import appointment_service)
                    print(f"NOM YO'Q    {path}:{node.lineno}: '{a.name}' {target} ichida topilmadi"); errors += 1
print(f"Tekshirilgan import nomlari: {checked}, xatolar: {errors}")
