import site_asset_loader
import site_mapper
from dotenv import load_dotenv
import sys
import os

load_dotenv()

if os.name == "nt":
    # Windows
    filepath = os.path.dirname(sys.argv[0])+"/"
else:
    try:
        if sys.platform == "darwin": # macosx
            filepath = 
            example_secret_var: str = os.environ.get("examplesecret")


        #elif sys.platform.startswith("linux"):  # could be "linux", "linux2", "linux3", ...
        # sorry linux guys 
    except: #add linux support to show we can handle flexible enviorments
            # also make it possible to run on containers
        print("OS not supported vro!")

url = "google.com"


pages = site_mapper.collect_site_pages(url)
print(f"\nTotal pages collected: {len(pages)}")
for p in pages:
    print(p)


site_asset_loader.scrape_assets(
url=url,
download=True,
outdir=filepath+"downloads", #unprofessional fix later
ignore_robots=True,
workers=5
)
