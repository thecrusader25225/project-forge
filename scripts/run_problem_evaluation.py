import argparse

from forge.assessment.problem_evaluation import run


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of Ideas to evaluate",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-evaluate previously processed Ideas",
    )
    parser.add_argument("--offset", type=int, default=0)

    args = parser.parse_args()

    run(
        force=args.force,
        limit=args.limit,
        offset=args.offset   
    )