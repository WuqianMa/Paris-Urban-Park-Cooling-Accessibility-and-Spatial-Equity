#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from park_size.pipeline import main
main()

# A validated catalogue update synchronizes the static dashboard automatically.
import subprocess
subprocess.run([sys.executable,str(Path(__file__).resolve().with_name("build_dashboard.py"))],check=True)
