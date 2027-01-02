"""Command-line interface for the OSO pipeline."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from . import aliassearch, changes, config, dossiers, eventviewer, evidence, extension, integrity, longsearch, manifest, payloads, pixel, pipeline, report, reviewqueue, secondlook, tpf_cache, triage, validate

log = logging.getLogger("oso")


def _load_raw():
    import json
    if not pipeline.RAW_PATH.exists():
        raise SystemExit("No survey results found. Run `python -m oso survey` first.")
    return json.loads(pipeline.RAW_PATH.read_text())


def cmd_prepare(args: argparse.Namespace) -> None:
    pipeline.prepare_survey(config.DEFAULT_CONFIG, refresh_catalogs=args.refresh_catalogs)


def cmd_survey(args: argparse.Namespace) -> None:
    t0 = time.time()
    records = pipeline.run_survey(config.DEFAULT_CONFIG, limit=args.limit, force=args.force, workers=args.workers)
    stats = pipeline.survey_stats(records, config.DEFAULT_CONFIG)
    log.info("Survey finished in %.0f s: %s", time.time() - t0, stats)


def cmd_vet(args: argparse.Namespace) -> None:
    t0 = time.time()
    records = _load_raw()
    vetted = pipeline.vet_followup(config.DEFAULT_CONFIG, records, limit=args.limit,
                                   force=args.force, workers=args.workers)
    ok = [v for v in vetted if v.get("status") == "ok"]
    counts: dict[str, int] = {}
    for v in ok:
        counts[v.get("label", "?")] = counts.get(v.get("label", "?"), 0) + 1
    log.info("Follow-up finished in %.0f s: %d ok; labels=%s", time.time() - t0, len(ok), counts)


def cmd_extend(args: argparse.Namespace) -> None:
    extension.extend_followup(
        config.DEFAULT_CONFIG, limit=args.limit, force=args.force, workers=args.workers,
    )


def cmd_validate(args: argparse.Namespace) -> None:
    result = validate.run_validation(config.DEFAULT_CONFIG, force=args.force)
    log.info("Validation: positive control %s; injection %s",
             result.get("positive_control", {}).get("summary"),
             result.get("injection_recovery", {}).get("summary"))
    multi = result.get("multi_year_injection") or {}
    for kind in ("planet", "binary", "blend"):
        overall = ((multi.get(kind) or {}).get("summary") or {}).get("overall")
        if overall:
            log.info("Validation multi-year %s: %d/%d recovered",
                     kind, overall.get("recovered", 0), overall.get("n", 0))


def cmd_report(_: argparse.Namespace) -> None:
    summary = pipeline.build_and_write_report(config.DEFAULT_CONFIG)
    log.info("Report written: %s", summary["survey"]["followup"])


def cmd_longsearch(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = longsearch.run_longsearch(
            limit=args.limit, force=args.force, validate=not args.skip_validation,
        )
    except FileNotFoundError as exc:
        raise SystemExit(str(exc)) from exc
    counts = payload.get("counts") or {}
    if counts.get("n_events_snr_ge_7", 0) == 0:
        log.info("Longsearch returned no events; check that cached sectors exist")
    elif args.limit:
        log.info("Longsearch limited to %d targets in %.0f s; canonical results untouched", args.limit, time.time() - t0)


def cmd_aliassearch(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = aliassearch.run_aliassearch(limit=args.limit, force=args.force)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    counts = payload.get("counts") or {}
    if counts.get("n_stars", 0) == 0:
        log.info("Aliassearch found no inconsistent signals to analyse")
    elif args.limit:
        log.info("Aliassearch limited to %d targets in %.0f s; canonical results untouched",
                 args.limit, time.time() - t0)
    else:
        log.info("Aliassearch finished in %.0f s: %d resolved period, %d resolved variability, %d unresolved",
                 time.time() - t0, counts.get("n_resolved_period", 0),
                 counts.get("n_resolved_variability", 0), counts.get("n_unresolved", 0))


def cmd_dossier(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = dossiers.run_dossiers(limit=args.limit, start_utc=args.start)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    counts = payload.get("counts") or {}
    planning = payload.get("planning") or {}
    if args.limit:
        log.info("Dossiers limited to %d candidates in %.0f s; canonical results untouched",
                 counts.get("n_candidates", 0), time.time() - t0)
    else:
        log.info(
            "Dossiers finished in %.0f s: %d planet candidates, %d of %d predicted transits observable "
            "(%s to %s)",
            time.time() - t0, counts.get("n_candidates", 0),
            counts.get("n_transits_observable_in_window", 0),
            counts.get("n_transits_predicted_in_window", 0),
            planning.get("start_utc"), planning.get("end_utc"),
        )


def cmd_secondlook(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = secondlook.run_secondlook(force=args.force, unflagged_limit=args.limit)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    counts = payload.get("counts") or {}
    unflagged = payload.get("unflagged_search") or {}
    log.info(
        "Secondlook finished in %.0f s: %d repeat target(s), %d repeat candidate(s), unflagged search %s "
        "with %d new dip(s) (%d single-dip classifications)",
        time.time() - t0, counts.get("n_repeat_targets_checked", 0),
        counts.get("n_repeat_candidates", 0), unflagged.get("status"),
        counts.get("n_unflagged_new_events", 0), counts.get("n_unflagged_new_single_dips", 0),
    )


def cmd_eventviewer(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = eventviewer.run_event_viewer(force=args.force)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    counts = payload.get("counts") or {}
    log.info(
        "Event viewer finished in %.0f s: %d ranked single transits, %d viewers (%d with pixel check)",
        time.time() - t0, counts.get("n_ranked_single_transits", 0),
        counts.get("n_viewers", 0), counts.get("n_with_pixel_check", 0),
    )


def cmd_pixel(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = pixel.run_pixel_checks(ids=args.id, limit=args.limit, force=args.force)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    cache = payload.get("cache") or {}
    log.info(
        "Pixel check finished in %.0f s: %s; TPF cache %s (%d from cache, %d downloaded, %d on disk)",
        time.time() - t0, payload["counts"], cache.get("tpf_dir"),
        cache.get("tpfs_from_cache", 0), cache.get("tpfs_downloaded", 0), cache.get("tpfs_cached_total", 0),
    )


def cmd_changes(args: argparse.Namespace) -> None:
    if getattr(args, "record", False):
        payloads.verify_shared_payloads()
        changes.record_run(force=getattr(args, "force", False))
    if getattr(args, "json", False):
        print(json.dumps(changes.changes_data(), indent=2, sort_keys=True))
    else:
        print(changes.format_changes())


def cmd_rollback(args: argparse.Namespace) -> None:
    try:
        info = changes.rollback_payload(args.payload)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    log.info(
        "Rolled back %s from pair version %s to %s; run history now has %d snapshot(s)",
        info["payload"], info["from_version"], info["to_version"], info["history_runs"],
    )


def cmd_reviewqueue(args: argparse.Namespace) -> None:
    source = Path(args.source) if args.source else (config.RESULTS_DIR / "secondlook.json")
    try:
        raw = source.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot read secondlook payload {source}: {exc}") from exc
    import hashlib
    queue = reviewqueue.build_queue(
        payload, generated_at=payload.get("generated_at"),
        source_sha256=hashlib.sha256(raw).hexdigest(),
    )
    if args.csv:
        payloads.write_text_atomic(Path(args.csv), reviewqueue.entries_csv_text(queue))
        log.info("Review queue CSV written to %s (%d rows)", args.csv, queue["counts"]["n_entries"])
    reviewqueue.write_queue(
        payload, generated_at=payload.get("generated_at"),
        source_sha256=hashlib.sha256(raw).hexdigest(),
    )


def cmd_manifest(args: argparse.Namespace) -> None:
    if args.write:
        info = manifest.write_manifest()
        log.info(
            "Provenance manifest written: %d files, %d bytes, bundle sha256 %s",
            info["n_files"], info["bundle_bytes"], info["bundle_sha256"],
        )
        if args.json:
            print(json.dumps(info, indent=2, sort_keys=True))
        return
    ok, issues, info = manifest.verify_manifest()
    if args.json:
        payload = info or {}
        print(json.dumps({"ok": ok, "issues": issues, "manifest": payload}, indent=2, sort_keys=True))
    else:
        if ok and info:
            print(
                f"Provenance manifest OK: bundle sha256={info.get('bundle_sha256')} "
                f"files={info.get('n_files')} bytes={info.get('bundle_bytes')}"
            )
        else:
            print("Provenance manifest FAILED:")
            for issue in issues:
                print(f"  - {issue}")
    if not ok:
        raise SystemExit(1)


def cmd_integrity(args: argparse.Namespace) -> None:
    report = integrity.run_checks()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for name, problems in report["checks"].items():
            status = "OK" if not problems else f"FAILED ({len(problems)})"
            print(f"{name}: {status}")
            for problem in problems:
                print(f"  - {problem}")
        print("Integrity checks passed" if report["ok"] else "Integrity checks failed")
    if not report["ok"]:
        raise SystemExit(1)


def cmd_triage(args: argparse.Namespace) -> None:
    queue_path = Path(args.queue) if args.queue else (config.RESULTS_DIR / reviewqueue.PAYLOAD_NAME)
    try:
        queue = json.loads(queue_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot read review queue {queue_path}: {exc}") from exc
    state_path = Path(args.state) if args.state else (config.RESULTS_DIR / triage.PAYLOAD_NAME)
    state = triage.load_state(state_path)
    changed = False
    if not args.key and (args.status is not None or args.note is not None or args.clear_note):
        raise SystemExit("--key is required with --status, --note or --clear-note")
    if args.key:
        known = {str(entry.get("key")) for entry in queue.get("entries") or [] if isinstance(entry, dict)}
        if args.key not in known:
            raise SystemExit(f"Unknown review queue key: {args.key}")
        try:
            if args.status is not None:
                triage.set_status(state, args.key, args.status)
                changed = True
            if args.clear_note:
                triage.set_note(state, args.key, "")
                changed = True
            if args.note is not None:
                triage.set_note(state, args.key, args.note)
                changed = True
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    export = triage.build_export(queue, state)
    if changed:
        triage.save_state(state, state_path)
    if args.export_json:
        payloads.write_text_atomic(Path(args.export_json), json.dumps(export, indent=1) + "\n")
    if args.export_csv:
        payloads.write_text_atomic(Path(args.export_csv), triage.csv_text(export))
    log.info(
        "Review triage: %d entries (%s); state %s",
        export["counts"]["n_entries"],
        ", ".join(f"{k}={v}" for k, v in export["counts"].items() if k.startswith("n_")),
        state_path if changed else "unchanged",
    )


def cmd_pixel_event(args: argparse.Namespace) -> None:
    t0 = time.time()
    try:
        payload = pixel.run_single_event_pixel_checks(
            ids=args.id, force=args.force,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    cache = payload.get("cache") or {}
    log.info(
        "Single-event pixel check finished in %.0f s: %s; TPF cache %s (%d from cache, %d downloaded, %d on disk)",
        time.time() - t0, payload["counts"], cache.get("tpf_dir"),
        cache.get("tpfs_from_cache", 0), cache.get("tpfs_downloaded", 0), cache.get("tpfs_cached_total", 0),
    )


def cmd_tpf_checksums(args: argparse.Namespace) -> None:
    code = tpf_cache.run_command(args)
    if code:
        raise SystemExit(code)


def cmd_cache_clean(args: argparse.Namespace) -> None:
    code = tpf_cache.run_clean_command(args)
    if code:
        raise SystemExit(code)


def cmd_evidence(args: argparse.Namespace) -> None:
    argv = []
    for item in args.candidate or []:
        argv.extend(["--candidate", item])
    if args.commit:
        argv.extend(["--commit", args.commit])
    if args.check:
        argv.append("--check")
    if args.json:
        argv.append("--json")
    code = evidence.main(argv)
    if code:
        raise SystemExit(code)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oso", description="OpenSpace Observatory exoplanet search pipeline")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare", help="fetch catalogues and select the survey sample")
    p.add_argument("--refresh-catalogs", action="store_true")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("survey", help="run transit/variability search on the sample")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--workers", type=int, default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_survey)

    p = sub.add_parser("vet", help="follow up flagged targets across both sectors and catalogues")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--workers", type=int, default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_vet)

    p = sub.add_parser("validate", help="positive-control and injection-recovery tests")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("extend", help="extend the baseline with other TESS sectors and re-vet")
    p.add_argument("--limit", type=int, default=None, help="limit targets (debugging)")
    p.add_argument("--workers", type=int, default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_extend)

    p = sub.add_parser("report", help="export results and web data")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser(
        "longsearch",
        help="single-transit and long-period search over all 2-minute sectors",
    )
    p.add_argument(
        "--limit", type=int, default=None,
        help="limit targets for a debug run (writes results/longsearch.limitN.json only)",
    )
    p.add_argument("--force", action="store_true", help="recompute even if results/longsearch.json exists")
    p.add_argument("--skip-validation", action="store_true", help="skip injection-recovery validation")
    p.set_defaults(func=cmd_longsearch)

    p = sub.add_parser(
        "aliassearch",
        help="global period-alias and harmonic search over all sectors for inconsistent signals",
    )
    p.add_argument(
        "--limit", type=int, default=None,
        help="limit targets for a debug run (writes results/aliassearch.limitN.json only)",
    )
    p.add_argument("--force", action="store_true", help="recompute even if results/aliassearch.json exists")
    p.set_defaults(func=cmd_aliassearch)

    p = sub.add_parser(
        "dossier",
        help="follow-up dossiers for planet candidates: transits, visibility, RV and imaging work",
    )
    p.add_argument(
        "--limit", type=int, default=None,
        help="limit planet candidates for a debug run (writes results/dossiers.limitN.json only)",
    )
    p.add_argument(
        "--start", default=None,
        help="planning start time in UTC, ISO format (default: now); use for reproducible runs",
    )
    p.set_defaults(func=cmd_dossier)

    p = sub.add_parser(
        "eventviewer",
        help="export interactive single-event viewer data for ranked single-transit candidates",
    )
    p.add_argument("--force", action="store_true", help="recompute even if single_event_viewer.json exists")
    p.set_defaults(func=cmd_eventviewer)

    p = sub.add_parser("pixel", help="pixel-level TPF difference-image check for planet candidates")
    p.add_argument("--id", default=None, help="only this OSO id (e.g. OSO-001); comma-separated ids allowed")
    p.add_argument("--limit", type=int, default=None, help="limit candidates (debugging)")
    p.add_argument("--force", action="store_true", help="replace the existing pixel-check file instead of merging")
    p.set_defaults(func=cmd_pixel)

    p = sub.add_parser(
        "pixel-event",
        help="pixel-level TPF difference-image check for the single-transit candidate(s)",
    )
    p.add_argument("--id", default=None, help="only this OSO id (e.g. OSO-050); comma-separated ids allowed")
    p.add_argument("--force", action="store_true", help="replace the existing single-event pixel file instead of merging")
    p.set_defaults(func=cmd_pixel_event)

    p = sub.add_parser(
        "secondlook",
        help="repeat-dip check and validation-gated lower-threshold search of unflagged stars",
    )
    p.add_argument(
        "--limit", type=int, default=None,
        help="limit unflagged stars for a debug run (writes results/secondlook.limitN.json only)",
    )
    p.add_argument("--force", action="store_true", help="recompute even if results/secondlook.json exists")
    p.set_defaults(func=cmd_secondlook)

    p = sub.add_parser(
        "changes",
        help="show what changed since the last run with the SHA-256 hash of each payload",
    )
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.add_argument(
        "--record", action="store_true",
        help="append a run-history snapshot for the current visible payloads",
    )
    p.add_argument("--force", action="store_true", help="with --record, append even if nothing changed")
    p.set_defaults(func=cmd_changes)

    p = sub.add_parser(
        "rollback",
        help="roll one shared payload pair back one version and keep run history in step",
    )
    p.add_argument("payload", help="shared payload file name, for example secondlook.json")
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser(
        "reviewqueue",
        help="export the guarded review queue of new dips with their common-mode maps",
    )
    p.add_argument("--from", dest="source", default=None,
                   help="secondlook.json path (default: results/secondlook.json)")
    p.add_argument("--csv", default=None, help="also write a CSV export to this path")
    p.set_defaults(func=cmd_reviewqueue)

    p = sub.add_parser(
        "manifest",
        help="build or verify the provenance manifest with one hash for the results bundle",
    )
    p.add_argument("--write", action="store_true", help="write results/manifest.json and its dashboard copy")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser(
        "integrity",
        help="run CI integrity checks: random draw, pointer/history sync, manifest and export claims",
    )
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.set_defaults(func=cmd_integrity)

    p = sub.add_parser(
        "triage",
        help="guarded review triage state, notes and JSON/CSV export (never changes a pixel verdict)",
    )
    p.add_argument("--queue", default=None, help="review_queue.json path (default: results/review_queue.json)")
    p.add_argument("--state", default=None, help="triage state path (default: results/review_triage.json)")
    p.add_argument("--key", default=None, help="review queue entry key to update")
    p.add_argument("--status", default=None, choices=triage.ALLOWED_STATUSES, help="triage status")
    p.add_argument("--note", default=None, help="follow-up note; empty clears it; confirmation claims are cleared")
    p.add_argument("--clear-note", action="store_true", help="clear the note for --key")
    p.add_argument("--export-json", default=None, help="write guarded triage export JSON to this path")
    p.add_argument("--export-csv", default=None, help="write guarded triage export CSV to this path")
    p.set_defaults(func=cmd_triage)

    p = sub.add_parser(
        "tpf-checksums",
        help="backfill or verify SHA-256 sidecars for every cache",
    )
    tpf_cache.add_tpf_checksums_arguments(p)
    p.set_defaults(func=cmd_tpf_checksums)

    p = sub.add_parser(
        "cache-clean",
        help="remove only leftover cache-writer temp files (never cache files or sidecars)",
    )
    tpf_cache.add_cache_clean_arguments(p)
    p.set_defaults(func=cmd_cache_clean)

    p = sub.add_parser(
        "evidence",
        help="build, validate and check per-candidate evidence packets",
    )
    p.add_argument("--candidate", action="append", default=None, help="candidate id (repeatable); default all")
    p.add_argument("--commit", default=None, help="input commit sha to record (default git HEAD)")
    p.add_argument("--check", action="store_true", help="validate written packets without writing")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=cmd_evidence)

    p = sub.add_parser("all", help="prepare, survey, vet, extend, validate, report, longsearch, pixel-event, eventviewer, secondlook, aliassearch, dossier")
    p.add_argument("--limit", type=int, default=None, help="limit survey targets (debugging)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if args.command == "all":
        pipeline.prepare_survey(config.DEFAULT_CONFIG)
        records = pipeline.run_survey(config.DEFAULT_CONFIG, limit=args.limit, force=args.force)
        vetted = pipeline.vet_followup(config.DEFAULT_CONFIG, records, force=args.force)
        extension.extend_followup(config.DEFAULT_CONFIG, force=args.force)
        validate.run_validation(config.DEFAULT_CONFIG)
        pipeline.build_and_write_report(config.DEFAULT_CONFIG)
        longsearch.run_longsearch(force=args.force, validate=True)
        pixel.run_single_event_pixel_checks(force=args.force)
        eventviewer.run_event_viewer(force=args.force)
        secondlook.run_secondlook(force=args.force)
        aliassearch.run_aliassearch(force=args.force)
        dossiers.run_dossiers()
        try:
            payloads.verify_shared_payloads()
            changes.record_run()
        except (OSError, ValueError) as exc:
            raise SystemExit(str(exc)) from exc
        ok = [v for v in vetted if v.get("status") == "ok"]
        log.info("All done: %d survey records, %d vetted", len(records), len(ok))
        return 0
    if args.command in ("changes", "rollback", "integrity", "triage", "manifest", "tpf-checksums", "cache-clean", "evidence"):
        args.func(args)
        return 0
    args.func(args)
    try:
        payloads.verify_shared_payloads()
        changes.record_run()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    return 0


if __name__ == "__main__":
    sys.exit(main())
