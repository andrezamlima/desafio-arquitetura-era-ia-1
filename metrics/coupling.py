"""Mede acoplamento (Ca, Ce, I, A, D) dos componentes de app/helpdesk/.

Uso:
    python metrics/coupling.py <caminho/para/app/helpdesk> <nome>

Gera metrics/results/<nome>.csv (component,ca,ce,i,a,d) e metrics/results/<nome>.png
(gráfico A x I com a Main Sequence).

Régua (requisito 3 do desafio):
- componente: cada módulo .py sob o pacote, inclusive subpastas, exceto __init__.py,
  identificado pelo caminho com pontos relativo ao pacote (ex.: adapters.gateway);
- dependência: import relativo ou absoluto que resolve para outro componente;
  bibliotecas externas e da biblioteca padrão não contam;
- Ca: quantos componentes importam este; Ce: quantos este importa;
- I = Ce / (Ce + Ca), ou 0 quando ambos são zero;
- A = classes abstratas (herdam de typing.Protocol ou abc.ABC) / total de classes, ou 0 sem classes;
- D = |A + I - 1|; valores arredondados para 2 casas.
"""
from __future__ import annotations

import ast
import csv
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
ABSTRACT_BASES = {"Protocol", "ABC", "typing.Protocol", "abc.ABC", "typing_extensions.Protocol"}


def discover(root: Path) -> dict[str, Path]:
    """Mapeia nome do componente (com pontos) -> arquivo."""
    components = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        rel = path.relative_to(root).with_suffix("")
        components[".".join(rel.parts)] = path
    return components


def module_path(root: Path, path: Path) -> list[str]:
    """Partes do pacote que contém o arquivo, relativas à raiz (sem o nome do módulo)."""
    return list(path.relative_to(root).parent.parts)


def resolve(candidates: list[str], components: dict[str, Path]) -> set[str]:
    return {c for c in candidates if c in components}


def imports_of(root: Path, name: str, path: Path, components: dict[str, Path]) -> set[str]:
    package_name = root.name  # ex.: helpdesk
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    here = module_path(root, path)
    deps: set[str] = set()

    def strip_package(dotted: str) -> str | None:
        """Converte um import absoluto (helpdesk.x.y) em nome de componente (x.y)."""
        parts = dotted.split(".")
        if parts[0] != package_name:
            return None
        return ".".join(parts[1:])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = strip_package(alias.name)
                if target:
                    deps |= resolve([target], components)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = here[: len(here) - (node.level - 1)] if node.level > 1 else list(here)
                if node.level - 1 > len(here):
                    continue
                prefix = base + (node.module.split(".") if node.module else [])
            else:
                if node.module is None:
                    continue
                stripped = strip_package(node.module)
                if stripped is None:
                    continue
                prefix = stripped.split(".") if stripped else []
            # "from X import Y": Y pode ser um submódulo (componente) ou um nome dentro de X.
            for alias in node.names:
                candidates = [".".join(prefix + [alias.name])] if alias.name != "*" else []
                found = resolve(candidates, components)
                if not found and prefix:
                    found = resolve([".".join(prefix)], components)
                deps |= found
    deps.discard(name)
    return deps


def base_name(expr: ast.expr) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return f"{base_name(expr.value)}.{expr.attr}"
    if isinstance(expr, ast.Subscript):  # Protocol[T]
        return base_name(expr.value)
    return ""


def abstractness(path: Path) -> float:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    if not classes:
        return 0.0
    abstract = sum(1 for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases))
    return abstract / len(classes)


def measure(root: Path) -> list[dict]:
    components = discover(root)
    efferent = {name: imports_of(root, name, path, components) for name, path in components.items()}
    afferent = {name: {other for other, deps in efferent.items() if name in deps} for name in components}
    rows = []
    for name, path in components.items():
        ca, ce = len(afferent[name]), len(efferent[name])
        i = ce / (ce + ca) if (ce + ca) else 0.0
        a = abstractness(path)
        d = abs(a + i - 1)
        rows.append({"component": name, "ca": ca, "ce": ce,
                     "i": round(i, 2), "a": round(a, 2), "d": round(d, 2)})
    rows.sort(key=lambda r: r["component"])
    return rows


def write_csv(rows: list[dict], target: Path) -> None:
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["component", "ca", "ce", "i", "a", "d"], lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({**r, "i": f"{r['i']:.2f}", "a": f"{r['a']:.2f}", "d": f"{r['d']:.2f}"})


def plot(rows: list[dict], name: str, target: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.fill([0, 0.5, 0], [0, 0, 0.5], color="#f4c7c3", alpha=0.6, label="Zona de dor")
    ax.fill([1, 0.5, 1], [1, 1, 0.5], color="#c6dafc", alpha=0.6, label="Zona de inutilidade")
    ax.plot([0, 1], [1, 0], color="#5f6368", linestyle="--", label="Main Sequence (A + I = 1)")
    seen: dict[tuple, list[str]] = {}
    for r in rows:
        seen.setdefault((r["i"], r["a"]), []).append(r["component"])
    placed: list[tuple[float, float, float]] = []  # (i, a, altura ocupada pelo rótulo)
    for (i, a), names in sorted(seen.items()):
        ax.scatter(i, a, s=60, color="#1a73e8", zorder=3)
        left = 0.4 <= i < 0.6  # evita sobrepor os rótulos de pontos vizinhos à direita
        # Empilha o rótulo acima dos rótulos de pontos próximos já desenhados.
        lift = sum(h for pi, pa, h in placed if abs(pi - i) < 0.15 and abs(pa - a) < 0.05)
        ax.annotate("\n".join(names), (i, a), textcoords="offset points", fontsize=8,
                    xytext=(-6, 4 + lift) if left else (6, 4 + lift), ha="right" if left else "left")
        placed.append((i, a, 11 * len(names) + 2))
    ax.set_xlim(-0.05, 1.1)
    ax.set_ylim(-0.05, 1.1)
    ax.set_xlabel("Instabilidade (I)")
    ax.set_ylabel("Abstração (A)")
    ax.set_title(f"A x I — {name}")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(target, dpi=120)
    plt.close(fig)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("uso: python metrics/coupling.py <caminho/app/helpdesk> <nome>")
    root, name = Path(sys.argv[1]).resolve(), sys.argv[2]
    if not root.is_dir():
        sys.exit(f"pasta não encontrada: {root}")
    rows = measure(root)
    RESULTS.mkdir(parents=True, exist_ok=True)
    write_csv(rows, RESULTS / f"{name}.csv")
    plot(rows, name, RESULTS / f"{name}.png")
    for r in rows:
        print(f"{r['component']:<28} ca={r['ca']} ce={r['ce']} i={r['i']:.2f} a={r['a']:.2f} d={r['d']:.2f}")
    print(f"gravado: {RESULTS / (name + '.csv')} e {RESULTS / (name + '.png')}")


if __name__ == "__main__":
    main()
