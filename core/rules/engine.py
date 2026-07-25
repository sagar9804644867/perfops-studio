"""Deterministic rule engine — the offline brain of the suite.

A rule pack is YAML:
  rules:
    - id: high_p95
      when: "p95 > sla_p95"
      severity: high
      title: "p95 breached"
      message: "p95 {p95:.0f} ms exceeds SLA {sla_p95:.0f} ms"
      remediation: ["..."]

Expressions are evaluated with a tiny, whitelisted evaluator (no eval of
arbitrary code, no imports, no attribute access).
"""
from __future__ import annotations
import ast
import operator
from dataclasses import dataclass, asdict
from typing import Any, Dict, List

_BINOPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.FloorDiv: operator.floordiv,
}
_CMPOPS = {
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Eq: operator.eq, ast.NotEq: operator.ne,
}
_FUNCS = {"min": min, "max": max, "abs": abs, "round": round, "len": len}

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


class RuleError(ValueError):
    pass


def safe_eval(expr: str, ctx: Dict[str, Any]) -> Any:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise RuleError(f"bad expression: {expr}") from exc
    return _eval(tree.body, ctx)


def _eval(node, ctx):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in ctx:
            raise RuleError(f"unknown variable '{node.id}'")
        return ctx[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_eval(node.left, ctx), _eval(node.right, ctx))
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return not _eval(node.operand, ctx)
        if isinstance(node.op, ast.USub):
            return -_eval(node.operand, ctx)
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, ctx) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, ctx)
            if type(op) in _CMPOPS:
                if not _CMPOPS[type(op)](left, right):
                    return False
            elif isinstance(op, ast.In):
                if left not in right:
                    return False
            elif isinstance(op, ast.NotIn):
                if left in right:
                    return False
            else:
                raise RuleError("unsupported comparison")
            left = right
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _FUNCS.get(node.func.id)
        if fn is None:
            raise RuleError(f"function '{node.func.id}' not allowed")
        return fn(*[_eval(a, ctx) for a in node.args])
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(e, ctx) for e in node.elts]
    raise RuleError("unsupported expression element")


@dataclass
class Finding:
    id: str
    severity: str
    title: str
    message: str
    remediation: List[str]
    source: str = "rule"

    def dict(self) -> Dict[str, Any]:
        return asdict(self)


def evaluate(pack: Dict[str, Any], ctx: Dict[str, Any]) -> List[Finding]:
    """Run a rule pack against a context dict. Unknown vars simply skip a rule."""
    findings: List[Finding] = []
    for rule in (pack or {}).get("rules", []):
        try:
            if not safe_eval(rule.get("when", "False"), ctx):
                continue
        except RuleError:
            continue
        try:
            message = rule.get("message", "").format(**ctx)
        except Exception:
            message = rule.get("message", "")
        findings.append(Finding(
            id=rule.get("id", "unnamed"),
            severity=rule.get("severity", "info"),
            title=rule.get("title", rule.get("id", "Finding")),
            message=message,
            remediation=list(rule.get("remediation", [])),
        ))
    findings.sort(key=lambda f: SEVERITY_ORDER.get(f.severity, 9))
    return findings


def worst(findings: List[Finding]) -> str:
    if not findings:
        return "info"
    return min((f.severity for f in findings), key=lambda s: SEVERITY_ORDER.get(s, 9))
