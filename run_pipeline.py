"""Run the full pipeline: generate data -> load SQLite -> analyse, forecast, export -> Power BI project."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("Generating retail datasets", "src/generate_data.py"),
    ("Loading SQLite warehouse", "src/load_db.py"),
    ("Running SQL + Python analysis, forecast, exports", "src/analysis.py"),
    ("Building Power BI project (.pbip)", "src/build_powerbi.py"),
]

for label, script in STEPS:
    print(f"\n=== {label} ===", flush=True)
    # extra CLI args (e.g. --data-folder "D:\\Retail\\powerbi\\data\\") go to the Power BI builder
    extra = sys.argv[1:] if script.endswith("build_powerbi.py") else []
    subprocess.run([sys.executable, "-u", str(ROOT / script), *extra], check=True, cwd=ROOT)
print("\nDone. See outputs/ and powerbi/.")
