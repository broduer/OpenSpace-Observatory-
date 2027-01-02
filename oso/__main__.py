import sys


def main() -> int:
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] in ("-v", "--verbose"):
        if args[1] == "tpf-checksums":
            from .tpf_cache import main as tpf_checksums_main

            return tpf_checksums_main(args[2:])
        if args[1] == "cache-clean":
            from .tpf_cache import clean_main as cache_clean_main

            return cache_clean_main(args[2:])
        if args[1] == "evidence":
            from .evidence import main as evidence_main

            return evidence_main(args[2:])
    if args and args[0] == "tpf-checksums":
        from .tpf_cache import main as tpf_checksums_main

        return tpf_checksums_main(args[1:])
    if args and args[0] == "cache-clean":
        from .tpf_cache import clean_main as cache_clean_main

        return cache_clean_main(args[1:])
    if args and args[0] == "evidence":
        from .evidence import main as evidence_main

        return evidence_main(args[1:])
    from .cli import main as cli_main

    return cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
