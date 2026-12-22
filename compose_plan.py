"""Retrieve governing whole-page Design Systems and compatible components."""

import re

import compose_rank
from delivery_packet import export_packet
import design_system
from search_design_showcases import SOURCE_MATERIAL, exact_references, pack_reference
from semantic_index import MODEL_ID, REVISION
from source_material import full_evidence, material_contract
from training_archive import record_export_key
from trained_plan import apply_palettes


DESKTOP_SCOPES = {
    "desktop_page", "desktop_hero", "desktop_3d_experience", "bundled_page", "dashboard",
}
RICH_TIERS = {
    "verified_source_bundle", "verified_source_snapshot",
    "specification_with_code", "specification_with_media", "specification_only",
}
_BOILERPLATE_HEADING_SUBSTRINGS = (
    "technical setup",
    "required packages",
    "tech stack",
    "color palette",
    "type and colour",
    "type & color",
    "asset urls",
    "responsive breakpoints",
    "key design principles",
    "acceptance check",
)
_BOILERPLATE_HEADINGS = frozenset({
    "overview",
    "fonts",
    "scale",
    "css",
    "dependencies",
    "setup",
    "installation",
    "palette",
    "typography",
})


def _clean_section_cues(sections):
    kept = []
    for raw in sections or []:
        normalized = re.sub(r"^\d+[\.\)]\s*", "", str(raw)).strip()
        lower = normalized.lower()
        if not normalized or lower in _BOILERPLATE_HEADINGS:
            continue
        if any(sub in lower for sub in _BOILERPLATE_HEADING_SUBSTRINGS):
            continue
        kept.append(normalized)
        if len(kept) >= 3:
            break
    return kept


def has_original(row):
    return row.get("source_bundle") or (
        row.get("source_site") == "skiper-ui.com" and row.get("prompt_archive")
    )


def reusable(delivery):
    if not delivery.get("files") or not delivery.get("license"):
        return False
    if delivery["tier"] == "source_bundle":
        return delivery.get("bundle_status") == "verified" and bool(delivery["source_bundle"].get("rights"))
    return (delivery["tier"] == "source_snapshot"
            and delivery.get("original_prompt_entry", {}).get("status") == "verified")


def summary(row, pool, delivery, score=None, *, sys_contract=None):
    result = {
        "id": row["id"], "title": row["title"], "pool": pool, "source": row.get("source_site"),
        "url": row.get("source_url"), "description": str(row.get("description") or "")[:420],
        "tier": delivery["tier"], "reusable": reusable(delivery), "license": delivery.get("license"),
    }
    if score is not None:
        result["score"] = float(score)
    if sys_contract is not None:
        result["viewport_scope"] = sys_contract["viewport_scope"]
        result["provenance_tier"] = sys_contract["provenance_tier"]
        result["richness_score"] = sys_contract["richness_score"]
        result["theme_polarity"] = sys_contract["palette"]["theme_polarity"]
    if delivery.get("bundle_error"):
        result["source_issue"] = delivery["bundle_error"]
    if bundle := delivery.get("source_bundle"):
        result["upstream_url"] = bundle.get("upstream_url") or bundle.get("source_url")
        result["revision"] = bundle.get("revision")
    return result


def requested_picks(picks, names):
    selected = {}
    for pick in picks:
        name, equals, identifier = pick.partition("=")
        name, identifier = name.strip(), identifier.strip()
        if not equals or not identifier or name not in names:
            raise ValueError(f"Pick must name a requested section as NAME=ID: {pick}")
        if name in selected:
            raise ValueError(f"Choose one original per section: {name}")
        selected[name] = identifier
    return selected


def _material(row, cache, *, full=False):
    kind = SOURCE_MATERIAL.get(row.get("source_site"), "catalog_text")
    if not full:
        return material_contract(row, kind)
    if row["id"] not in cache:
        cache[row["id"]] = material_contract(row, kind, full=True)
    return cache[row["id"]]


def _select_principal(brief, catalogs, blueprint_id, limit):
    """Select the governing Whole-Page Design Foundation without mobile/thin-stub pollution."""
    designs = catalogs.get("designs", [])
    comp_pages = [row for row in catalogs.get("components", []) if (row.get("source_bundle") or {}).get("composition")]
    all_candidates = [("designs", row) for row in designs] + [("components", row) for row in comp_pages]
    if not all_candidates:
        return None, None, 0.0, None, [], None

    if blueprint_id:
        matches = []
        for pool, rows in (("designs", designs), ("components", catalogs.get("components", []))):
            for row in exact_references(blueprint_id, rows):
                matches.append((row, pool))
        if not matches:
            raise ValueError(f"Unknown blueprint reference: {blueprint_id}")
        row, pool = matches[0]
        sys_contract = design_system.extract_design_system(row, include_code=False)
        return row, pool, 1.0, sys_contract, [], "catalog_exact"

    wants_mobile = design_system.query_requests_mobile(brief)
    wants_social = design_system.query_requests_social(brief)
    design_cands, page_cands, contracts = [], [], {}
    for pool, row in all_candidates:
        c = design_system.extract_design_system(row, include_code=False)
        contracts[row["id"]] = c
        if c["viewport_scope"] == "mobile_screen" and not wants_mobile:
            continue
        if c["viewport_scope"] == "social_card" and not wants_social:
            continue
        if c["viewport_scope"] == "promo_video":
            continue
        if pool == "designs":
            design_cands.append(row)
        else:
            page_cands.append(row)

    # Prefer rich architectural specs / verified page bundles whenever available in the catalog.
    rich_designs = [r for r in design_cands if contracts[r["id"]]["provenance_tier"] in RICH_TIERS or contracts[r["id"]]["richness_score"] >= 0.40]
    rich_pages = [r for r in page_cands if contracts[r["id"]]["provenance_tier"] in RICH_TIERS or contracts[r["id"]]["richness_score"] >= 0.40]
    rank_pool = {}
    mobile = [r for r in design_cands if contracts[r["id"]]["viewport_scope"] == "mobile_screen"]
    if wants_mobile and mobile:
        rank_pool["designs"] = mobile
    elif rich_designs or rich_pages:
        if rich_designs:
            rank_pool["designs"] = rich_designs
        if rich_pages:
            rank_pool["components"] = rich_pages
    else:
        if design_cands or page_cands:
            if design_cands:
                rank_pool["designs"] = design_cands
            if page_cands:
                rank_pool["components"] = page_cands
        else:
            rank_pool = {"designs": designs, "components": comp_pages}

    head = compose_rank.principal_head()
    backend, hit_lists = compose_rank.rank_slots(
        rank_pool, [brief], max(40, limit * 6), **({"head": head} if head else {})
    )
    hits = hit_lists[0] if hit_lists else []
    if not hits:
        pool, row = all_candidates[0]
        c = contracts.get(row["id"]) or design_system.extract_design_system(row, include_code=False)
        return row, pool, 0.0, c, [], backend

    rescored = _score_principals(hits, contracts)
    if head:
        # Compare on the same candidate pool. The query head can over-correct
        # for unseen references that share a topic with its training examples.
        _, base_lists = compose_rank.rank_slots(rank_pool, [brief], max(40, limit * 6))
        base = _score_principals(base_lists[0], contracts)
        if prefer_original(base, rescored):
            rescored = base
            backend += "_original_margin"

    _, best_sem, best_row, best_pool, best_sys = rescored[0]
    alternatives = rescored[1 : max(1, limit)]
    return best_row, best_pool, best_sem, best_sys, alternatives, backend


def prefer_original(base, adapted):
    if min(len(base), len(adapted)) < 2 or base[0][2]["id"] == adapted[0][2]["id"]:
        return False
    margin = base[0][0] - base[1][0]
    return margin >= 0.10 and margin > adapted[0][0] - adapted[1][0]


def _score_principals(hits, contracts):
    rescored = []
    for row, pool, score in hits:
        c = contracts.get(row["id"]) or design_system.extract_design_system(row, include_code=False)
        scope_bonus = 0.05 if c["viewport_scope"] in DESKTOP_SCOPES else (-0.06 if c["viewport_scope"] in {"section_showcase", "promo_video", "social_card"} else 0.0)
        spec_bonus = 0.02 if c["provenance_tier"] == "verified_source_bundle" else 0.0
        eff = float(score) + 0.04 * c["richness_score"] + scope_bonus + spec_bonus
        rescored.append((eff, float(score), row, pool, c))
    return sorted(rescored, key=lambda item: (-item[0], -item[1], item[2]["id"]))


def _build_principal_export(row, pool, score, material_cache):
    delivery = _material(row, material_cache, full=True)
    contract = design_system.extract_design_system(row, include_code=True)
    code_blocks = contract.pop("code_blocks", [])
    packed = pack_reference(row)
    inspection = full_evidence(row, packed.get("visual_evidence"))
    return {
        "id": row["id"],
        "title": row["title"],
        "source": row.get("source_site"),
        "url": row.get("source_url"),
        "score": float(score),
        "design_system": contract,
        "code_blocks": code_blocks,
        "delivery": delivery,
        "inspection": inspection,
        "record": row,
    }


def _recommend_components(brief, principal_sys, sources, material_cache, limit):
    """Discover compatible verified components grounded in the Principal Design System."""
    if not any(sources.values()):
        return None, []
    wants_mobile = design_system.query_requests_mobile(brief)
    wants_social = design_system.query_requests_social(brief)
    mechanics = (principal_sys.get("motion_choreography") or {}).get("mechanics") or []
    sections = _clean_section_cues((principal_sys.get("layout_architecture") or {}).get("sections"))
    cue_terms = " ".join([*(m.replace("_", " ") for m in mechanics[:3]), *sections])
    queries = [f"{brief} {cue_terms}".strip()]
    backend, ranked_lists = compose_rank.rank_slots(sources, queries, max(40, limit * 10))
    hits = ranked_lists[0] if ranked_lists else []
    scored = []
    for row, pool, score in hits:
        comp_sys = design_system.extract_design_system(row, include_code=False)
        if comp_sys["viewport_scope"] == "mobile_screen" and not wants_mobile:
            continue
        if comp_sys["viewport_scope"] == "social_card" and not wants_social:
            continue
        delivery = _material(row, material_cache, full=True)
        if not reusable(delivery):
            continue
        compat = design_system.component_compatibility(principal_sys, row, comp_sys)
        combined = 0.65 * float(score) + 0.35 * compat["score"]
        scored.append((combined, float(score), compat, row, pool, delivery))
    scored.sort(key=lambda item: (-item[0], -item[1], item[3]["id"]))
    return backend, scored


def run(args, brief, catalogs):
    sections = getattr(args, "section", None) or []
    blueprint_id = getattr(args, "blueprint", None)
    picks_arg = getattr(args, "pick", None) or []
    palettes_arg = getattr(args, "palette", None) or []
    export_dir = getattr(args, "export_dir", None)
    limit = getattr(args, "limit", None) or 3

    rows = {row["id"]: (row, pool) for pool, records in catalogs.items() for row in records}
    materials = {}
    sources = {pool: [row for row in records if has_original(row)] for pool, records in catalogs.items()}

    try:
        principal_row, principal_pool, principal_score, principal_sys, principal_alts, principal_backend = _select_principal(
            brief, catalogs, blueprint_id, limit,
        )
    except KeyError:
        if not sections or blueprint_id:
            raise
        principal_row, principal_pool, principal_score, principal_sys, principal_alts, principal_backend = (
            None, None, 0.0, None, [], None,
        )
    principal_summary = None
    if principal_row is not None:
        principal_delivery = _material(principal_row, materials, full=bool(export_dir))
        principal_summary = summary(principal_row, principal_pool, principal_delivery, principal_score,
                                    sys_contract=principal_sys)

    # Autonomous Whole-Page Mode (no --section provided)
    if not sections:
        if not brief and not blueprint_id:
            raise ValueError("Compose needs a brief or --blueprint ID")
        if picks_arg:
            raise ValueError("--pick requires --section NAME=ID; omit --pick in autonomous whole-page mode")

        comp_backend, comp_scored = (
            _recommend_components(brief, principal_sys, sources, materials, limit)
            if principal_sys is not None else (None, [])
        )
        recommended = []
        for combined, sem_score, compat, row, pool, delivery in comp_scored[:limit]:
            item = summary(row, pool, delivery, sem_score)
            item["compatibility"] = compat
            item["combined_score"] = round(combined, 4)
            recommended.append(item)

        used_model = any(name and name.startswith("gemma2") for name in (principal_backend, comp_backend))
        selected_comps = comp_scored[: min(2, len(comp_scored))] if export_dir else []
        entries = {}
        auto_slots = []
        seen_keys = set()
        for idx, (_, sem_score, compat, row, pool, delivery) in enumerate(selected_comps, 1):
            identifier = row["id"]
            key = record_export_key(identifier)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            slot_name = f"component_{idx}_{str(row.get('category') or 'module').lower().replace(' ', '_')}"
            files = {k: v for k, v in delivery.items() if k not in {"payload", "original_prompt_entry"}}
            if delivery["tier"] == "source_snapshot":
                files["snapshot_verified"] = True
            entries[identifier] = {
                **summary(row, pool, delivery, sem_score),
                "delivery": files,
                "record": {"media": []},
                "material": {"npm_deps": row.get("npm_deps")},
                "retrieval": {"selection": "compatibility_auto_pick", "compatibility": compat},
            }
            auto_slots.append({"name": slot_name, "reference_id": identifier})
        apply_palettes(entries, palettes_arg)

        inference = {
            "backend": compose_rank.semantic_backend() if used_model else "lexical",
            "principal_backend": principal_backend,
            "reusable_backend": comp_backend,
            "checkpoint_evidence": False,
            "record_ids": list(entries),
        }
        if used_model:
            inference.update(model=MODEL_ID, revision=REVISION)
        if principal_backend and principal_backend.startswith("gemma2_adapter") and (head := compose_rank.principal_head()):
            import hashlib
            inference["principal_head_sha256"] = hashlib.sha256(head.read_bytes()).hexdigest()

        result = {
            "status": "ok" if (export_dir and principal_summary) else "shortlist",
            "build_allowed": bool(export_dir and principal_summary),
            "mode": "compose",
            "composition_mode": "whole_page",
            "brief": brief,
            "inference": inference,
            "principal_reference": principal_summary,
            "principal_alternatives": [
                summary(r, p, _material(r, materials), sem, sys_contract=sc)
                for _, sem, r, p, sc in principal_alts
            ],
            "design_system": principal_sys,
            "recommended_components": recommended,
            "slots": [],
            "uncovered_slots": [],
        }
        if export_dir:
            principal_export = (
                _build_principal_export(principal_row, principal_pool, principal_score, materials)
                if principal_row is not None else None
            )
            packet = {
                "brief": brief,
                "principal": principal_export,
                "items": list(entries.values()),
                "inference": inference,
            }
            if brief and principal_backend and principal_backend.startswith("gemma2_adapter"):
                if visual := compose_rank.visual_head():
                    import hashlib
                    inference.update(visual_model="Gemma Design V6",
                                     visual_sha256=hashlib.sha256(visual.read_bytes()).hexdigest())
                packet["visual_candidates"] = compose_rank.visual_candidates(brief, catalogs.get("designs", []))
                result["visual_references"] = [
                    {k: v for k, v in hit.items() if k != "asset"} for hit in packet["visual_candidates"]
                ]
            if auto_slots:
                packet["composition_slots"] = auto_slots
                packet["uncovered_slots"] = []
            result["export"] = export_packet(packet, export_dir)
        return result

    # Explicit --section mode (preserves exact slotted contract + adds Principal Design System)
    names = [name for name, _ in sections]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Compose needs unique section names")
    picks = requested_picks(picks_arg, set(names))
    if (export_dir or palettes_arg) and not picks:
        raise ValueError("Select a reusable original with --pick NAME=ID before exporting")

    entries = {}
    seen_keys = set()
    for identifier in dict.fromkeys(picks.values()):
        if identifier not in rows:
            raise ValueError(f"Unknown catalog ID: {identifier}")
        row, pool = rows[identifier]
        delivery = _material(row, materials, full=True)
        if not reusable(delivery):
            raise ValueError(f"{identifier} does not have a verified reusable original")
        key = record_export_key(identifier)
        if key in seen_keys:
            raise ValueError(f"Source IDs collide during export: {identifier}")
        seen_keys.add(key)
        # Prompts and other reference-only material do not belong in the build packet.
        files = {key: value for key, value in delivery.items()
                 if key not in {"payload", "original_prompt_entry"}}
        if delivery["tier"] == "source_snapshot":
            files["snapshot_verified"] = True
        entries[identifier] = {
            **summary(row, pool, delivery), "delivery": files, "record": {"media": []},
            "material": {"npm_deps": row.get("npm_deps")},
            "retrieval": {"selection": "reviewed_pick"},
        }
    apply_palettes(entries, palettes_arg)

    queries = [query for _, query in sections]
    reference_backend, references = compose_rank.rank_slots(catalogs, queries, 2 * limit)
    if any(sources.values()):
        source_backend, originals = compose_rank.rank_slots(sources, queries, 2 * limit)
    else:
        source_backend, originals = None, [[] for _ in queries]

    used_model = any(name and name.startswith("gemma2") for name in (reference_backend, source_backend, principal_backend))
    inference = {
        "backend": compose_rank.semantic_backend() if used_model else "lexical",
        "references_backend": reference_backend, "reusable_backend": source_backend,
        "principal_backend": principal_backend,
        "checkpoint_evidence": False, "record_ids": list(entries),
    }
    if used_model:
        inference.update(model=MODEL_ID, revision=REVISION)

    slots = []
    for (name, query), original_hits, reference_hits in zip(sections, originals, references):
        verified = []
        for row, pool, score in original_hits:
            delivery = _material(row, materials, full=True)
            if reusable(delivery):
                verified.append(summary(row, pool, delivery, score))
                if len(verified) == limit:
                    break
        seen = {entry["id"] for entry in verified}
        other = [summary(row, pool, _material(row, materials), score) for row, pool, score in reference_hits
                 if row["id"] not in seen][:limit]
        selected = entries.get(picks.get(name))
        slots.append({
            "name": name, "query": query,
            "status": "selected" if selected else "review" if verified or other else "gap",
            "selected": {key: value for key, value in selected.items()
                         if key not in {"delivery", "record", "material"}} if selected else None,
            "reusable": verified, "references": other,
        })

    uncovered = [name for name in names if name not in picks]
    result = {
        "status": "shortlist" if not picks else "partial" if uncovered else "ok",
        "build_allowed": bool(export_dir and not uncovered),
        "mode": "compose", "brief": brief, "inference": inference,
        "principal_reference": principal_summary,
        "design_system": principal_sys,
        "slots": slots, "uncovered_slots": uncovered,
    }
    if export_dir:
        selected_slots = [{"name": name, "reference_id": picks[name]} for name in names if name in picks]
        principal_export = (
            _build_principal_export(principal_row, principal_pool, principal_score, materials)
            if principal_row is not None else None
        )
        result["export"] = export_packet({
            "brief": brief, "principal": principal_export,
            "items": list(entries.values()), "composition_slots": selected_slots,
            "uncovered_slots": uncovered, "inference": inference,
        }, export_dir)
    return result
