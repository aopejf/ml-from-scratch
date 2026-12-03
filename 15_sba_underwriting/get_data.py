"""
Download the SBA 7(a) loan records this project uses into data/.

    python get_data.py

Source: https://data.sba.gov/dataset/7a-504-foia (U.S. Government Works). About 575 MB.
The SBA republishes these files every quarter with a new date in the name. If a download fails with
"404", open the page above, read the new date off the file names and change AS_OF below.
"""

import shutil
import urllib.request
from pathlib import Path

AS_OF = "260930"  # 30 September 2026
BASE = "https://data.sba.gov/sites/default/files/uploaded_resources/"
FILES = ["7a_504_foia_data_dictionary.xlsx",
         f"FOIA_7a_FY2000_FY2009_asof_{AS_OF}.csv",
         f"FOIA_7a_FY2010_FY2019_asof_{AS_OF}.csv"]

if __name__ == "__main__":
    data = Path(__file__).parent / "data"
    data.mkdir(exist_ok=True)
    for name in FILES:
        target = data / name
        if target.exists():
            print(f"{name}: already here")
            continue
        request = urllib.request.Request(BASE + name, headers={"User-Agent": "sba-underwriting-project"})
        with urllib.request.urlopen(request) as response, open(target.with_suffix(".part"), "wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        target.with_suffix(".part").rename(target)
        print(f"{name}: {target.stat().st_size / 1e6:,.0f} MB")
