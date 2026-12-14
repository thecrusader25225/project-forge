import argparse
from forge.assessment.text_analysis import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    run(force=parser.parse_args().force)