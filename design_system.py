"""Extract structured, verifiable visual-system contracts from catalog records.

This module parses concrete typography, palette, spatial layout, motion,
embedded code blocks, viewport scope, and media specifications directly from
stored catalog records without inventing or substituting design rules.
"""

import hashlib
import re
from urllib.parse import parse_qs, unquote, urlparse

FONT_URL_RE = re.compile(
    r"https?://(?:fonts\.googleapis\.com|api\.fontshare\.com|db\.onlinewebfonts\.com|use\.typekit\.net|fonts\.cdnfonts\.com)[^\s\"'\)`<>]+"
)
MEDIA_URL_RE = re.compile(
    r"https?://[^\s\"'\)`<>]+?\.(?:mp4|webm|mov|png|jpg|jpeg|webp|svg)(?:\?[^\s\"'\)`<>]*)?",
    re.IGNORECASE,
)
IMAGE_WRAPPER_RE = re.compile(
    r"https?://images\.higgs\.ai/\?[^\s\"'\)`<>]+",
    re.IGNORECASE,
)
CODE_BLOCK_RE = re.compile(r"```([A-Za-z0-9_-]*)[ \t]*\r?\n(.*?)```", re.DOTALL)
HEX_RE = re.compile(r"(?<![A-Za-z0-9_/-])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
CSS_VAR_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;}\n]{1,100});")
CUBIC_BEZIER_RE = re.compile(r"cubic-bezier\([^)]+\)")
FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;\n\}]+)", re.IGNORECASE)
MD_HEADER_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$", re.MULTILINE)
NUMBERED_HEADER_RE = re.compile(r"^(?:\d{1,2})\.\s+([A-Z][^:\n]{2,60}):?$", re.MULTILINE)
BAR_HEADER_RE = re.compile(r"^[═=\-]{4,}\r?\n([A-Z0-9 /&_-]{3,50})\r?\n[═=\-]{4,}$", re.MULTILINE)

GENERIC_FONT_NAMES = {
    "sans-serif", "serif", "monospace", "system-ui", "-apple-system",
    "blinkmacsystemfont", "segoe ui", "roboto", "arial", "helvetica",
    "helvetica neue", "ui-sans-serif", "ui-serif", "ui-monospace",
    "inherit", "initial", "unset", "sans", "mono",
}

SHOWCASE_RICH_CATEGORIES = {
    "carousel", "animation", "accordion", "card", "gradient", "marquee", "tabs", "audio",
    "minimal interactions", "scroll effects", "landing page", "hero", "3d & spatial",
    "testimonials", "pricing", "footer", "counter", "aspect ratio", "navigation",
}

BARE_PRIMITIVE_CATEGORIES = {
    "input", "textarea", "select", "checkbox", "switch", "label", "separator",
    "badge", "feedback", "spinner", "theme", "button", "radio", "slider", "toggle",
}
BARE_PRIMITIVE_ID_RE = re.compile(
    r"(?:^|-)(?:textarea|input|select|checkbox|switch|label|separator|spinner|badge|radio|theme-toggle)(?:-|$)",
    re.I,
)

MECHANIC_PATTERNS = (
    ("entrance_sequence", re.compile(r"\b(?:entrance|staggered entrance|rises? in turn)\b", re.I)),
    ("video_crossfade", re.compile(r"\b(?:loop|video|clip)\s+cross[- ]?fades?\b", re.I)),
    ("scroll_scrub", re.compile(r"\bscroll[- ]?(?:scrub|driven|locked|progress|trigger)|ScrollTrigger\b", re.I)),
    ("drag_rotation_inertia", re.compile(r"\b(?:drag[- ]to[- ]rotate|turntable|inertia|360°|pointer(?:down|move))\b", re.I)),
    ("webgl_shader", re.compile(r"\b(?:webgl|glsl|shader|fragmentShader|vertexShader|raymarch)\b", re.I)),
    ("threejs_3d", re.compile(r"\b(?:three\.?js|@react-three|r3f|PerspectiveCamera|OrbitControls|WebGLRenderer)\b", re.I)),
    ("gsap_motion", re.compile(r"\bgsap\b", re.I)),
    ("framer_motion", re.compile(r"\b(?:framer-motion|motion/react|animatePresence)\b", re.I)),
    ("swiper_carousel", re.compile(r"\b(?:swiper|EffectCreative|coverflow)\b", re.I)),
    ("glassmorphism", re.compile(r"\b(?:backdrop-filter|backdrop-blur|liquid[- ]glass|frosted glass|glassmorph)\b", re.I)),
    ("clip_path_reveal", re.compile(r"\bclip-path\s*:\s*(?:polygon|inset)|notched\b", re.I)),
    ("boomerang_video", re.compile(r"\bboomerang\b|forward\s*/\s*backward", re.I)),
    ("hotspot_callouts", re.compile(r"\bhotspots?\b|\bcallout", re.I)),
    ("marquee_loop", re.compile(r"\bmarquee\b|\binfinite\s+(?:scroll|strip|loop)\b", re.I)),
    ("accordion_reveal", re.compile(r"\baccordion\b|grid-template-rows\s*:\s*0fr", re.I)),
    ("audio_synthesis", re.compile(r"\b(?:AudioContext|Web Audio|oscillator|wavetable)\b", re.I)),
    ("smooth_scroll", re.compile(r"\blenis\b|locomotive[- ]scroll", re.I)),
    ("reduced_motion", re.compile(r"prefers-reduced-motion|\breduced motion\b", re.I)),
)

STACK_PATTERNS = (
    ("react", re.compile(r"\b(?:react|useState|useEffect|jsx|tsx)\b", re.I)),
    ("typescript", re.compile(r"\b(?:typescript|\.tsx|interface\s+\w+)\b", re.I)),
    ("tailwind", re.compile(r"\btailwind(?:css)?\b|@import\s+\"tailwindcss\"", re.I)),
    ("threejs", re.compile(r"\bthree\.?js|@react-three/fiber\b", re.I)),
    ("gsap", re.compile(r"\bgsap\b", re.I)),
    ("framer_motion", re.compile(r"\bframer-motion|motion/react\b", re.I)),
    ("swiper", re.compile(r"\bswiper\b", re.I)),
    ("canvas_2d", re.compile(r"<canvas|getContext\(['\"]2d", re.I)),
    ("webgl", re.compile(r"\bwebgl|glsl|shader\b", re.I)),
    ("vanilla_html_css_js", re.compile(r"\b(?:vanilla\s+(?:html|js)|plain html|single-file|html,\s*css)\b", re.I)),
)


def _dedupe(items):
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _hex_luminance(hex_color):
    value = hex_color.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) not in (6, 8):
        return None
    r, g, b = (int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _extract_fonts(body):
    font_urls = _dedupe(FONT_URL_RE.findall(body))
    families = []
    for url in font_urls:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        for fam in qs.get("family", []):
            name = fam.split(":", 1)[0].replace("+", " ").strip()
            if name and name.casefold() not in GENERIC_FONT_NAMES:
                families.append(name)
    for match in FONT_FAMILY_RE.finditer(body):
        raw = match.group(1).strip()
        for part in raw.split(","):
            cleaned = unquote(part).strip().strip("'\"")
            if (
                cleaned
                and not cleaned.startswith(("var(", "theme("))
                and len(cleaned) <= 45
                and cleaned.casefold() not in GENERIC_FONT_NAMES
            ):
                families.append(cleaned)
    for m in re.finditer(
        r"(?:Load Google Fonts?|Font(?:\s+Family)?|Typography|Display\s+font|Body\s+font|Mono\s+font)\s*[:\-–]\s*\*?\*?([A-Z][A-Za-z0-9 +'-]{2,34})",
        body,
    ):
        cand = m.group(1).strip(" *`.,;")
        if cand.casefold() not in GENERIC_FONT_NAMES and not cand.lower().startswith(("http", "use ", "the ")):
            families.append(cand)
    # Markdown briefs often list weights after a bold family name.
    for m in re.finditer(r"\*\*([A-Z][A-Za-z0-9 -]{1,45})\*\*\s+(?=[1-9]00\b)", body):
        families.append(re.sub(r" (?:Italic|Regular|Bold)$", "", m.group(1)))
    families = _dedupe(families)
    type_lines = []
    for line in body.splitlines():
        s = line.strip(" -*#")
        if 12 <= len(s) <= 180 and re.search(
            r"\b(?:font-family|letter-spacing|tabular-nums|font-size|typography|wordmark|typeface|serif|italic|clamp\()\b",
            s,
            re.I,
        ):
            type_lines.append(s)
            if len(type_lines) >= 8:
                break
    return {"font_urls": font_urls[:8], "font_families": families[:10], "type_directives": type_lines}


def _extract_palette(body):
    # Strip URLs before hex scanning so URL fragments or query params never pollute palette tokens.
    text_no_urls = re.sub(r"https?://[^\s\"'\)`<>]+", " ", body)
    hexes = []
    for match in HEX_RE.finditer(text_no_urls):
        token = match.group(0)
        hexes.append(token.lower())
    hexes = _dedupe(hexes)

    css_vars = {}
    for name, val in CSS_VAR_RE.findall(body):
        if name not in css_vars and len(css_vars) < 35:
            css_vars[name] = val.strip()

    polarity = "unspecified"
    lower = body.lower()
    bg_match = re.search(
        r"(?:--bg(?:-[a-z]+)?|background(?:-color)?)\s*:\s*(#[0-9a-fA-F]{3,8})",
        body,
        re.I,
    )
    fallback = re.search(r"(?i)\bpage fallback\s+`?(#[0-9a-f]{6})\b", body)
    if not bg_match and fallback:
        bg_match = fallback
    if bg_match:
        lum = _hex_luminance(bg_match.group(1))
        if lum is not None:
            polarity = "dark" if lum < 0.35 else "light"
    if polarity == "unspecified":
        if re.search(r"\b(?:pure white background|off-white|cream ground|light background|parchment|paper background|bg-white)\b", lower):
            polarity = "light"
        elif re.search(r"\b(?:pitch[- ]black|dark background|dark mode|dark canvas|obsidian|color-scheme:\s*dark|bg-black)\b", lower):
            polarity = "dark"
        elif hexes:
            lum = _hex_luminance(hexes[0])
            if lum is not None:
                polarity = "dark" if lum < 0.35 else "light"

    return {
        "hex_colors": hexes[:20],
        "css_variables": css_vars,
        "theme_polarity": polarity,
    }


def _extract_sections_and_layout(row, body):
    sections = []
    for _, heading in MD_HEADER_RE.findall(body):
        h = heading.strip(" :#*")
        if h and len(h) <= 75:
            sections.append(h)
    if not sections:
        for heading in NUMBERED_HEADER_RE.findall(body):
            sections.append(heading.strip())
    if not sections:
        for heading in BAR_HEADER_RE.findall(body):
            sections.append(heading.strip().title())
    sections = _dedupe(sections)[:20]

    lower = body.lower()
    viewport_lock = bool(
        re.search(r"\b(?:single[- ]viewport|one[- ]screen|no scrolling|overflow-hidden|100svh|100vh\s+hero)\b", lower)
    )
    directives = []
    for line in body.splitlines():
        s = line.strip(" -*•")
        if 14 <= len(s) <= 200 and re.search(
            r"\b(?:grid-template|aspect-ratio|clip-path|max-width|columns?|notched|split|viewport|breakpoint|sticky|fixed\s+(?:header|nav)|responsive|mobile)\b",
            s,
            re.I,
        ):
            directives.append(s)
            if len(directives) >= 10:
                break

    return {
        "sections": sections,
        "viewport_lock": viewport_lock,
        "layout_directives": directives,
    }


def _extract_motion(body):
    curves = _dedupe(CUBIC_BEZIER_RE.findall(body))[:8]
    mechanics = [name for name, pat in MECHANIC_PATTERNS if pat.search(body)]
    directives = []
    for line in body.splitlines():
        s = line.strip(" -*•")
        if 14 <= len(s) <= 200 and re.search(
            r"\b(?:animation|transition|cubic-bezier|inertia|scrub|hover|keyframes|easing|scroll|stagger|parallax|delay)\b",
            s,
            re.I,
        ):
            directives.append(s)
            if len(directives) >= 8:
                break
    return {
        "easing_curves": curves,
        "mechanics": mechanics,
        "motion_directives": directives,
    }


def _extract_code_blocks(body, *, include_code=False):
    blocks = []
    for idx, (lang, content) in enumerate(CODE_BLOCK_RE.findall(body)):
        text = content.strip("\r\n")
        if len(text) < 24:
            continue
        item = {
            "index": idx,
            "lang": (lang or "text").lower(),
            "lines": text.count("\n") + 1,
            "chars": len(text),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        if include_code:
            item["content"] = text
        blocks.append(item)
    return blocks


def _infer_viewport_scope(row, body, layout):
    row_type = (row.get("type") or "").strip().casefold()
    category = (row.get("category") or "").strip().casefold()
    head = f"{row.get('title', '')}\n{row.get('description', '')}\n{body[:1200]}".lower()
    bundle = row.get("source_bundle") or {}

    if row_type == "mobile" or re.search(
        r"\b(?:phone mockup|inside a phone|390x844px|mobile .* screen|ios profile screen)\b",
        head,
    ):
        return "mobile_screen"
    if row_type in {"social-media", "social", "instagram", "linkedin"} or re.search(
        r"\b(?:instagram\s+carousel|1:1\s+(?:square\s+)?(?:instagram|carousel)|linkedin\s+carousel|social\s+card)\b",
        head,
    ):
        return "social_card"
    if row_type in {"video", "ad", "commercial"} or (
        re.search(r"\b(?:launch[- ]film|product[- ]launch[- ]video|motion[- ]commercial|announcement[- ]film|product[- ]demo[- ]ad)\b", f"{row.get('id', '')} {head}")
        and not layout["sections"]
        and len(body) < 800
    ):
        return "promo_video"
    if row_type == "dashboard" or "dashboard" in category or bundle.get("composition"):
        return "dashboard" if "dashboard" in (row_type + " " + category + " " + head) else "bundled_page"
    if row_type == "3d website" or "3d" in category and any(
        k in head for k in ("three.js", "webgl", "3d ", "turntable", "interactive")
    ):
        return "desktop_3d_experience"
    if row.get("source_site") in {"skiper-ui.com", "21st.dev"}:
        return "component"
    if row.get("source_site") == "motionsites.ai":
        if layout["viewport_lock"]:
            return "desktop_hero"
        if len(layout["sections"]) >= 4 or any(
            k in head for k in ("multi-section", "sections:", "landing page", "footer", "catalog", "store")
        ):
            return "desktop_page"
        if row_type in {"features", "footer", "cta", "faq", "pricing", "testimonials", "carousel"}:
            return "section_showcase"
        return "desktop_hero"
    return "visual_reference"


def _provenance_tier(row, code_blocks, media_urls):
    if row.get("source_bundle"):
        return "verified_source_bundle"
    if row.get("source_site") == "skiper-ui.com" and (row.get("prompt_archive") or code_blocks):
        return "verified_source_snapshot"
    if row.get("source_site") == "motionsites.ai":
        if code_blocks:
            return "specification_with_code"
        if media_urls or row.get("media"):
            return "specification_with_media"
        return "specification_only"
    if row.get("source_site") == "21st.dev":
        return "registry_pointer"
    if row.get("media"):
        return "visual_reference_only"
    return "description_only"


def extract_design_system(row, *, include_code=False):
    """Extract a structured visual & architectural system contract from a catalog record."""
    body = (row.get("full_prompt") or "").strip()
    typography = _extract_fonts(body)
    palette = _extract_palette(body)
    layout = _extract_sections_and_layout(row, body)
    motion = _extract_motion(body)
    code_blocks = _extract_code_blocks(body, include_code=include_code)
    stack = [name for name, pat in STACK_PATTERNS if pat.search(body)]

    raw_urls = list(MEDIA_URL_RE.findall(body)) + list(IMAGE_WRAPPER_RE.findall(body))
    if video_url := row.get("video_url"):
        raw_urls.insert(0, video_url)
    media_urls = _dedupe([u.rstrip(".,;:") for u in raw_urls])[:24]

    viewport_scope = _infer_viewport_scope(row, body, layout)
    provenance_tier = _provenance_tier(row, code_blocks, media_urls)

    # Richness score measures how much executable/observable design intelligence exists
    # (layout, typography, color, motion, verbatim code, media).
    richness = 0.0
    if row.get("source_bundle"):
        richness += 0.35
    elif len(body) >= 3000:
        richness += 0.25
    elif len(body) >= 800:
        richness += 0.15
    if palette["hex_colors"] or palette["css_variables"]:
        richness += 0.15
    if typography["font_urls"] or typography["font_families"]:
        richness += 0.15
    if motion["mechanics"] or motion["easing_curves"]:
        richness += 0.15
    if code_blocks:
        richness += 0.15
    if media_urls or row.get("media"):
        richness += 0.10
    richness = round(min(1.0, richness), 3)

    return {
        "id": row.get("id"),
        "title": row.get("title"),
        "source_site": row.get("source_site"),
        "source_url": row.get("source_url"),
        "category": row.get("category"),
        "type": row.get("type"),
        "viewport_scope": viewport_scope,
        "provenance_tier": provenance_tier,
        "richness_score": richness,
        "stack": stack,
        "typography": typography,
        "palette": palette,
        "layout_architecture": layout,
        "motion_choreography": motion,
        "required_features": [key for key, pattern in (
            ("perspective_carousel", r"(?i)(?:true 3d perspective ring|3d carousel ring)"),
            ("tilted_photo", r"(?i)tilted (?:photo|polaroid)"),
            ("oversized_watermark", r"(?i)giant (?:italic )?watermark"),
        ) if re.search(pattern, body)],
        "media_specs": {
            "reference_remote_urls": media_urls,
            "local_media_count": len(row.get("media") or []),
        },
        "code_block_count": len(code_blocks),
        "code_blocks": code_blocks,
    }


def query_requests_mobile(query):
    """True only when the brief explicitly asks for a mobile/phone UI screen."""
    q = (query or "").lower()
    return bool(
        re.search(
            r"\b(?:mobile\s+(?:\w+\s+){0,2}(?:app|screen|ui)|تطبيق\s+(?:جوال|هاتف|موبايل)|شاشة\s+(?:جوال|الهاتف)|iphone|ios\s+(?:app|screen)|phone\s+(?:mockup|screen|frame)|android\s+screen)\b",
            q,
        )
    )


def query_requests_social(query):
    """True only when the brief explicitly asks for a social-media carousel or card."""
    q = (query or "").lower()
    return bool(
        re.search(
            r"\b(?:instagram\s+(?:carousel|post|slide)|linkedin\s+carousel|social[- ]media\s+(?:post|card|carousel))\b",
            q,
        )
    )


def component_compatibility(principal_system, component_row, component_system=None):
    """Score how well a verified component complements the Principal Design System."""
    if component_system is None:
        component_system = extract_design_system(component_row, include_code=False)
    score = 0.0
    reasons = []
    if component_row.get("source_bundle"):
        score += 0.25
        reasons.append("verified_source_bundle")
    elif component_row.get("source_site") == "skiper-ui.com":
        score += 0.25
        reasons.append("verified_skiper_snapshot")

    p_stack = set(principal_system.get("stack") or [])
    c_stack = set(component_system.get("stack") or [])
    if p_stack & c_stack:
        score += 0.15
        reasons.append(f"shared_stack:{','.join(sorted(p_stack & c_stack))}")

    p_scope = principal_system.get("viewport_scope")
    comp_cat = (component_row.get("category") or "").strip().lower()
    comp_type = (component_row.get("type") or "").strip().lower()
    comp_id = str(component_row.get("id") or "")
    is_bare_primitive = (
        comp_cat in BARE_PRIMITIVE_CATEGORIES
        or comp_type in BARE_PRIMITIVE_CATEGORIES
        or bool(BARE_PRIMITIVE_ID_RE.search(comp_id))
    )

    if p_scope == "dashboard" and comp_cat in {"dashboard", "card", "chart", "table", "tabs", "form"}:
        score += 0.25
        reasons.append("dashboard_role_fit")
    elif p_scope in {"desktop_page", "desktop_hero", "desktop_3d_experience", "bundled_page", "section_showcase"}:
        if comp_cat in SHOWCASE_RICH_CATEGORIES or comp_type in SHOWCASE_RICH_CATEGORIES:
            score += 0.25
            reasons.append("showcase_motion_fit")
        elif is_bare_primitive:
            score -= 0.40
            reasons.append("bare_primitive_penalty")

    p_pol = principal_system.get("palette", {}).get("theme_polarity")
    c_pol = component_system.get("palette", {}).get("theme_polarity")
    if p_pol and c_pol and p_pol == c_pol and p_pol != "unspecified":
        score += 0.10
        reasons.append(f"matching_polarity:{p_pol}")

    return {"score": round(max(0.0, min(1.0, score)), 3), "reasons": reasons}
