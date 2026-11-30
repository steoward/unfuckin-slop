"""Generate a scoped override for inherited CSS tokens in original stylesheets."""
import re


RECORD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*", re.ASCII)
TOKEN = re.compile(r"--[A-Za-z_][A-Za-z0-9_-]*", re.ASCII)
HEX = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", re.IGNORECASE | re.ASCII)
NON_CSS = re.compile(r'''/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' ''', re.DOTALL | re.VERBOSE)
ROOT = re.compile(r"(?:^|(?<=[{}]))\s*(?::root|html)\s*\{([^{}]*)\}")
DECLARATION = re.compile(r"(?:^|;)\s*(--[A-Za-z_][A-Za-z0-9_-]*)\s*:")


def palette_overlay(record_id, files, colors):
    """Override global CSS variables at a wrapper. Literal colors and local redefinitions are outside this API."""
    if not RECORD_ID.fullmatch(record_id):
        raise ValueError(f"Record ID cannot be used as a palette scope: {record_id}")
    declared = set()
    for file in files:
        if file["path"].lower().endswith(".css"):
            css = NON_CSS.sub(" ", file["content"])
            for block in ROOT.findall(css):
                declared.update(DECLARATION.findall(block))
    for token, color in colors.items():
        if not TOKEN.fullmatch(token) or not HEX.fullmatch(color):
            raise ValueError(f"Palette override requires --token=#hex: {token}")
        if token not in declared:
            raise ValueError(f"Palette token {token} has no global declaration in the original CSS for {record_id}")
    rules = "\n".join(f"  {token}: {color};" for token, color in colors.items())
    return f'[data-unfslop="{record_id}"] {{\n{rules}\n}}\n'
