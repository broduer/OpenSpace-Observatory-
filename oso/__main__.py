import sys


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "tpf-checksums":
        from .tpf_cache import main as tpf_checksums_main

        return tpf_checksums_main(args[1:])
    if len(args) >= 2 and args[0] in ("-v", "--verbose") and args[1] == "tpf-checksums":
        from .tpf_cache import main as tpf_checksums_main

        return tpf_checksums_main(args[2:])
    from .cli import main as cli_main

    return cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
