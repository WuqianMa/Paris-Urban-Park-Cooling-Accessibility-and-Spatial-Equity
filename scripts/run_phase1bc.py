"""CLI entry point for independent Phase 1B and Phase 1C modules."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from park_analysis.pipeline import main
if __name__=='__main__':main()
