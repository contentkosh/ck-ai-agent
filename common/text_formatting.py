"""
Turns LaTeX maths in LLM answers into plain, readable text.

The prompt asks the model not to use LaTeX, but small models don't always listen.
The API returns plain text, so LaTeX like "\\frac{2\\pi r}{T}" would show up as-is.
This converts it to "(2πr)/(T)" and similar.
"""

import re

# Commands replaced by a symbol or word. Longer names first so "\\leq" wins over "\\le".
_SYMBOLS = {
    "cdot": "×", "times": "×", "div": "÷", "pm": "±", "mp": "∓",
    "approx": "≈", "neq": "≠", "ne": "≠", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "infty": "∞", "propto": "∝", "degree": "°", "circ": "°",
    "rightarrow": "→", "to": "→", "leftarrow": "←", "Rightarrow": "⇒",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "theta": "θ", "lambda": "λ", "mu": "μ", "nu": "ν", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "phi": "φ", "varphi": "φ", "omega": "ω", "eta": "η", "kappa": "κ", "chi": "χ", "psi": "ψ",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Sigma": "Σ", "Phi": "Φ", "Omega": "Ω", "Pi": "Π",
    "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec", "csc": "cosec",
    "log": "log", "ln": "ln", "exp": "exp",
    "sum": "Σ", "int": "∫", "partial": "∂", "nabla": "∇",
    "quad": " ", "qquad": " ",
}

_SUPERSCRIPTS = str.maketrans("0123456789+-n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ")
_SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

_LATEX_HINT = re.compile(r"\\[a-zA-Z]+|\\[()\[\]]|\$")


def _read_group(text: str, start: int) -> tuple[str, int] | None:
    """Return the content of the {...} group starting at text[start] and the index after it."""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
    return None


def _replace_command_with_groups(text: str, command: str, groups: int, build) -> str:
    """Replace \\command{a}{b}... (nested braces allowed) using build(*group_contents)."""
    pattern = "\\" + command
    result = []
    position = 0
    while True:
        found = text.find(pattern, position)
        if found == -1:
            result.append(text[position:])
            return "".join(result)
        after = found + len(pattern)
        # Skip optional spaces and \sqrt[n] style options.
        while after < len(text) and text[after] == " ":
            after += 1
        if after < len(text) and text[after] == "[":
            close = text.find("]", after)
            after = close + 1 if close != -1 else after
        contents = []
        cursor = after
        for _ in range(groups):
            group = _read_group(text, cursor)
            if group is None:
                break
            contents.append(group[0])
            cursor = group[1]
        result.append(text[position:found])
        if len(contents) == groups:
            result.append(build(*contents))
            position = cursor
        else:
            # Not the expected shape: drop just the command name.
            position = found + len(pattern)


def _wrap(part: str) -> str:
    """Brackets around a fraction part only when it has more than one term."""
    part = part.strip()
    return part if re.fullmatch(r"[\w.°π√²³]+", part) else f"({part})"


def latex_to_plain_text(text: str) -> str:
    """Convert LaTeX maths in text to plain text. Text without LaTeX is returned unchanged."""
    if not text or not _LATEX_HINT.search(text):
        return text

    # Maths delimiters: \( \) \[ \] $$ $
    text = re.sub(r"\\[()\[\]]", "", text)
    text = text.replace("$$", "").replace("$", "")

    # Text-like commands keep their content.
    for command in ("text", "mathrm", "mathbf", "mathit", "textbf", "operatorname", "boxed", "displaystyle"):
        text = _replace_command_with_groups(text, command, 1, lambda content: content)

    # Fractions and roots (repeat so nested ones are handled too).
    for _ in range(5):
        before = text
        for command in ("dfrac", "tfrac", "frac"):
            text = _replace_command_with_groups(text, command, 2, lambda top, bottom: f"{_wrap(top)}/{_wrap(bottom)}")
        text = _replace_command_with_groups(text, "sqrt", 1, lambda content: f"√{_wrap(content)}")
        if text == before:
            break

    # Degrees: ^\circ, ^{\circ}, ^{o}
    text = re.sub(r"\^[ \t]*\{?[ \t]*\\circ[ \t]*\}?", "°", text)
    text = re.sub(r"\^[ \t]*\{[ \t]*o[ \t]*\}", "°", text)

    # Spacing and sizing commands.
    text = re.sub(r"\\[,;:! ]", " ", text)
    text = re.sub(r"\\(left|right|big|Big|bigg|Bigg)\b", "", text)
    text = text.replace("\\\\", "\n")

    # Named symbols, Greek letters and functions.
    text = re.sub(r"\\([a-zA-Z]+)", lambda match: _SYMBOLS.get(match.group(1), match.group(1)), text)

    # Superscripts and subscripts: x^2, x^{10}, v_0, v_{0}
    text = re.sub(
        r"\^\{([0-9+\-n]+)\}|\^([0-9])",
        lambda match: (match.group(1) or match.group(2)).translate(_SUPERSCRIPTS),
        text,
    )
    text = re.sub(
        r"_\{([0-9]+)\}|_([0-9])",
        lambda match: (match.group(1) or match.group(2)).translate(_SUBSCRIPTS),
        text,
    )
    text = re.sub(r"\^\{([^{}]*)\}", r"^(\1)", text)
    text = re.sub(r"_\{([^{}]*)\}", r"_\1", text)

    # Leftover braces from removed commands.
    text = text.replace("{", "").replace("}", "")

    # Tidy spaces but keep line breaks.
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
