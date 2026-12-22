"""Public CLI routing. No matching or scoring is implemented here."""
import sys

def _legacy_reference(args):
    from saddlebench.reference.uma import REFERENCES
    for i, a in enumerate(args):
        if a == '--reference':
            value = args[i + 1] if i + 1 < len(args) else None
        elif a.startswith('--reference='):
            value = a.split('=', 1)[1]
        else:
            continue
        return value not in REFERENCES
    return False


def main(argv=None):
    args=list(sys.argv[1:] if argv is None else argv)
    if args and args[0]=='score':
        # Preserve explicit historical local-reference scoring syntax (--reference PATH). --reference uma-s-1p2 /
        # --reference nitro select the UMA answer key and stay on the UMA scorer.
        if _legacy_reference(args[1:]):
            from saddlebench.cli import main as legacy
            return legacy(args)
        # Preserve the previous provisional-score command when the user explicitly
        # requests its old --mode option. Default is the coverage/geometry board.
        if any(a == '--mode' or a.startswith('--mode=') for a in args[1:]):
            from saddlebench.score_modes import main as previous
            return previous(args[1:])
        from saddlebench.uma_cli import main as latest
        return latest(args[1:])
    if args and args[0]=='cases':
        from saddlebench.uma_catalog import main_cases
        return main_cases(args[1:])
    if args and args[0]=='seed':
        from saddlebench.uma_catalog import main_seed
        return main_seed(args[1:])
    if args and args[0]=='analyze':
        from saddlebench.uma_analyze import main as analyze
        return analyze(args[1:])
    if args and args[0]=='baseline':
        from saddlebench.uma_baseline import main as baseline
        return baseline(args[1:])
    if args and args[0]=='coverage-score':
        from saddlebench.coverage_tiers import main as coverage
        return coverage(args[1:])
    if args and args[0]=='provisional-score':
        from saddlebench.score_modes import main as previous
        return previous(args[1:])
    if args and args[0]=='legacy-score':
        from saddlebench.cli import main as legacy
        return legacy(['score',*args[1:]])
    if args and args[0]=='render':
        from saddlebench.coverage_leaderboard import main as render
        return render(args[1:])
    if not args or args[0] in ('-h','--help'):
        print('usage: saddlebench {score|analyze|cases|seed|baseline|coverage-score|provisional-score|legacy-score|render} [options]')
        print('  score               DEFAULT: public UMA per-seed recall at 0.20/0.10/0.05 A')
        print('  cases               List confident UMA seeds by dataset (or use --all-seeds)')
        print('  seed                Download ASE starting minima')
        print('  analyze             One HTML page: what your method finds and misses, with filters and subsets')
        print('  baseline            Reproduce the public UMA benchmark')
        print('  coverage-score      Archived HF coverage leaderboard')
        print('  provisional-score   Previous HF provisional score and diagnostic counts')
        print('  legacy-score        Original local-reference extxyz scorer')
        print('  render              Render an existing coverage-tier JSON without rescoring')
        print('Run saddlebench score --help for prediction-submission options.')
        return 0 if args else 2
    print('Unknown command. Use saddlebench --help',file=sys.stderr)
    return 2
