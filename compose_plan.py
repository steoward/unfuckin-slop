"""Retrieve separate candidates for each element of a composed UI."""

import compose_rank
from delivery_packet import export_packet
from search_design_showcases import SOURCE_MATERIAL
from semantic_index import MODEL_ID, REVISION
from source_material import material_contract
from training_archive import record_export_key
from trained_plan import apply_palettes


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


def summary(row, pool, delivery, score=None):
    result = {
        "id": row["id"], "title": row["title"], "pool": pool, "source": row.get("source_site"),
        "url": row.get("source_url"), "description": str(row.get("description") or "")[:420],
        "tier": delivery["tier"], "reusable": reusable(delivery), "license": delivery.get("license"),
    }
    if score is not None:
        result["score"] = float(score)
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


def run(args, brief, catalogs):
    sections = args.section or []
    names = [name for name, _ in sections]
    if not names or len({name.casefold() for name in names}) != len(names):
        raise ValueError("Compose needs unique section names")
    picks = requested_picks(args.pick or [], set(names))
    if (args.export_dir or args.palette) and not picks:
        raise ValueError("Select a reusable original with --pick NAME=ID before exporting")

    rows = {row["id"]: (row, pool) for pool, records in catalogs.items() for row in records}
    materials = {}

    def material(row, *, full=False):
        kind = SOURCE_MATERIAL.get(row.get("source_site"), "catalog_text")
        if not full:
            return material_contract(row, kind)
        if row["id"] not in materials:
            materials[row["id"]] = material_contract(row, kind, full=True)
        return materials[row["id"]]

    entries = {}
    seen_keys = set()
    for identifier in dict.fromkeys(picks.values()):
        if identifier not in rows:
            raise ValueError(f"Unknown catalog ID: {identifier}")
        row, pool = rows[identifier]
        delivery = material(row, full=True)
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
    apply_palettes(entries, args.palette or [])

    sources = {pool: [row for row in records if has_original(row)] for pool, records in catalogs.items()}
    queries = [query for _, query in sections]
    reference_backend, references = compose_rank.rank_slots(catalogs, queries, 2 * args.limit)
    if any(sources.values()):
        source_backend, originals = compose_rank.rank_slots(sources, queries, 2 * args.limit)
    else:
        source_backend, originals = None, [[] for _ in queries]

    used_model = any(name and name.startswith("gemma2") for name in (reference_backend, source_backend))
    inference = {
        "backend": "gemma2_base" if used_model else "lexical",
        "references_backend": reference_backend, "reusable_backend": source_backend,
        "checkpoint_evidence": False, "record_ids": list(entries),
    }
    if used_model:
        inference.update(model=MODEL_ID, revision=REVISION)

    slots = []
    for (name, query), original_hits, reference_hits in zip(sections, originals, references):
        verified = []
        for row, pool, score in original_hits:
            delivery = material(row, full=True)
            if reusable(delivery):
                verified.append(summary(row, pool, delivery, score))
                if len(verified) == args.limit:
                    break
        seen = {entry["id"] for entry in verified}
        other = [summary(row, pool, material(row), score) for row, pool, score in reference_hits
                 if row["id"] not in seen][:args.limit]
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
        "build_allowed": bool(args.export_dir and not uncovered),
        "mode": "compose", "brief": brief, "inference": inference,
        "slots": slots, "uncovered_slots": uncovered,
    }
    if args.export_dir:
        selected_slots = [{"name": name, "reference_id": picks[name]} for name in names if name in picks]
        result["export"] = export_packet({
            "brief": brief, "items": list(entries.values()), "composition_slots": selected_slots,
            "uncovered_slots": uncovered, "inference": inference,
        }, args.export_dir)
    return result
