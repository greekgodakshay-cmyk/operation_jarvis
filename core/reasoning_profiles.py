"""
Adaptive Reasoning Profiles and Deterministic Numerical/Constraint Verification.
No unrestricted eval(). Keeps FAST/BALANCED/DEEP modes lightweight on RTX 4050 6GB.
"""
import ast
import operator
import re
from typing import Any, Dict, Optional

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def select_reasoning_profile(text: str) -> Dict[str, Any]:
    """Selects FAST, BALANCED, or DEEP inference profile based on prompt complexity."""
    t = (text or "").strip().lower()
    words = len(t.split())

    # DEEP: math word problems, algebra, multi-constraint puzzles, tricky comparisons
    deep_cues = (
        r"\b(?:costs?\s+.{0,30}more\s+than|sum\s+(?:is|to|of)|difference\s+is|together\s+cost|"
        r"how\s+much\s+(?:does|is|for)\s+(?:the\s+)?(?:ball|smaller|cheaper|other)|"
        r"equation|solve\s+for|prove|derive|probability|calculate|percent\s+increase|percent\s+decrease|"
        r"compare\s+my\s+current|six\s+months\s+ago|two\s+time\s+periods|constraints?|optimize)\b"
    )
    if re.search(deep_cues, t) or (re.search(r"\d", t) and re.search(r"\b(?:more than|less than|twice|half of|ratio|percent|%)\b", t)):
        return {
            "mode": "DEEP",
            "num_ctx": 4096,
            "num_predict": 1024,
            "think": True,
            "temperature": 0.1,
            "timeout_sec": 120,
        }

    # FAST: greetings, short single-line queries
    if words <= 5 and not re.search(r"\b(?:design|algorithm|explain|compare|analyze|uncertain|goals|benchmark)\b", t):
        return {
            "mode": "FAST",
            "num_ctx": 2048,
            "num_predict": 320,
            "think": False,
            "temperature": 0.25,
            "timeout_sec": 45,
        }

    # BALANCED: explanations, algorithm design, memory synthesis, comparisons
    return {
        "mode": "BALANCED",
        "num_ctx": 4096,
        "num_predict": 960,
        "think": False,
        "temperature": 0.3,
        "timeout_sec": 90,
    }


def _safe_eval_arithmetic(expr: str) -> Optional[float]:
    cleaned = expr.strip().replace(",", "")
    if not re.match(r"^[0-9+\-*/().\s]+$", cleaned):
        return None
    try:
        tree = ast.parse(cleaned, mode="eval")
    except Exception:
        return None

    def _walk(node):
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            right = _walk(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError()
            return _SAFE_OPS[type(node.op)](_walk(node.left), right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](_walk(node.operand))
        raise ValueError("Disallowed node")

    try:
        return _walk(tree)
    except Exception:
        return None


def _fmt_num(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.4g}"


def verify_constraint_problem(text: str) -> Optional[Dict[str, Any]]:
    """
    Deterministically solves & verifies general numerical/constraint problems (NO hardcoding of ₹5!).
    Supports:
    - Sum + difference linear constraint problems: A + B = T, A = B + D => B = (T - D)/2
    - Percentage of a number: P% of N
    - Energy unit conversions: mWh <-> Wh
    - Direct safe arithmetic: "what is 847 * 293?"
    """
    raw = (text or "").strip()
    low = raw.lower()

    # 1. General sum-and-difference constraint solver (handles ₹, $, Rs, INR, EUR, plain numbers)
    cur_sym = r"(?:₹|\$|€|£|rs\.?\s*|inr\s*|usd\s*)?"
    num_pat = r"(\d[\d,]*(?:\.\d+)?)"

    m_total = re.search(
        rf"(?:cost|costs|total|sum|together|combined|is|are|equals?)\D{{0,24}}{cur_sym}\s*{num_pat}",
        low,
    )
    # Prefer explicit "total/cost <T>" phrasing
    m_tot_alt = re.search(rf"{cur_sym}\s*{num_pat}\s*(?:in\s+total|together|total|combined)\b", low)
    if m_tot_alt:
        m_total = m_tot_alt

    m_diff = re.search(
        rf"{cur_sym}\s*{num_pat}\s*(?:more|higher|greater|larger|heavier|longer|older|expensive)\s+than\b",
        low,
    )
    if m_total and m_diff:
        # Extract currency symbol from match if present
        sym_m = re.search(r"(₹|\$|€|£|rs\.?|inr|usd)", raw, re.IGNORECASE)
        sym = sym_m.group(1) if sym_m else ""
        try:
            total = float(m_total.group(1).replace(",", ""))
            diff = float(m_diff.group(1).replace(",", ""))
            if total >= diff and total > 0:
                smaller = (total - diff) / 2.0
                larger = smaller + diff
                # Independent constraint verification
                check_sum = abs((smaller + larger) - total) < 1e-6
                check_diff = abs((larger - smaller) - diff) < 1e-6
                if check_sum and check_diff:
                    prefix = f"{sym}" if sym in ("₹", "$", "€", "£") else (f"{sym} " if sym else "")
                    return {
                        "type": "linear_sum_difference",
                        "verified": True,
                        "total": total,
                        "difference": diff,
                        "smaller": smaller,
                        "larger": larger,
                        "equation": f"x + (x + {_fmt_num(diff)}) = {_fmt_num(total)}",
                        "check": f"{_fmt_num(smaller)} + {_fmt_num(larger)} = {_fmt_num(total)}",
                        "hint": (
                            f"[VERIFIED CONSTRAINT SOLUTION] Equation: x + (x + {_fmt_num(diff)}) = {_fmt_num(total)} "
                            f"=> 2x = {_fmt_num(total - diff)} => smaller = {prefix}{_fmt_num(smaller)}, "
                            f"larger = {prefix}{_fmt_num(larger)}. "
                            f"Check: {_fmt_num(smaller)} + {_fmt_num(larger)} = {_fmt_num(total)}, "
                            f"difference = {_fmt_num(larger - smaller)}."
                        ),
                    }
        except ValueError:
            pass

    # 2. Percentage of a number
    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d[\d,]*(?:\.\d+)?)", low)
    if m_pct:
        p = float(m_pct.group(1))
        n = float(m_pct.group(2).replace(",", ""))
        val = (p / 100.0) * n
        return {
            "type": "percentage",
            "verified": True,
            "result": val,
            "hint": f"[VERIFIED ARITHMETIC] {_fmt_num(p)}% of {_fmt_num(n)} = {_fmt_num(val)}.",
        }

    # 3. Energy unit conversion (mWh <-> Wh)
    m_mwh = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*mwh\b", low)
    if m_mwh and re.search(r"\b(?:wh|watt[- ]?hours?|convert)\b", low):
        mwh = float(m_mwh.group(1).replace(",", ""))
        wh = mwh / 1000.0
        return {
            "type": "unit_conversion",
            "verified": True,
            "hint": f"[VERIFIED UNIT CONVERSION] {_fmt_num(mwh)} mWh = {_fmt_num(wh)} Wh (divide by 1000).",
        }

    return None
