"""Keep this server's Fuseki on the live release. Only needed if people or tools query Fuseki.

python -m ngont.sync_fuseki            checks every 15 seconds; --once checks one time
"""
import os
import sys
import time

import requests

from ngont.release import current_id
from ngont.store import shared


def sync(base: str, auth: tuple[str, str], loaded: str | None) -> str | None:
    """base: http://fuseki:3030/sop. Returns the release Fuseki now holds."""
    rid = current_id()
    host, name = base.rstrip("/").rsplit("/", 1)
    there = requests.get(f"{host}/$/datasets/{name}", auth=auth, timeout=20)
    if there.status_code == 404:                       # a new or emptied Fuseki
        requests.post(f"{host}/$/datasets", data={"dbName": name, "dbType": "mem"}, auth=auth, timeout=20).raise_for_status()
        loaded = None
    else:
        there.raise_for_status()
    if rid and rid != loaded:
        ttl = shared().get(f"release/{rid}/ontology.ttl")[0]
        requests.put(f"{base}/data?default", data=ttl, headers={"Content-Type": "text/turtle"}, auth=auth, timeout=300).raise_for_status()
        print(f"Fuseki now has release {rid}", flush=True)
    return rid


if __name__ == "__main__":
    url, login, have = os.environ["FUSEKI_URL"], ("admin", os.environ["FUSEKI_PASSWORD"]), None
    if "--once" in sys.argv:
        sync(url, login, None)
        raise SystemExit
    while True:
        try:
            have = sync(url, login, have)
        except Exception as e:                         # Fuseki or the store is away for a moment: keep trying
            print(f"will retry: {e}", file=sys.stderr, flush=True)
        time.sleep(15)
