from __future__ import annotations

import argparse
import json

from .config import load_config
from .notifiers import build_notifiers
from .paj_api import sync_latest_notifications
from .service import VigilanceService
from .storage import Storage


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync PAJ notifications into CVB vigilance")
    parser.add_argument("--config", required=True)
    parser.add_argument("--db", required=True)
    args = parser.parse_args()

    config = load_config(args.config)
    storage = Storage(args.db)
    notifiers = build_notifiers(config.notifiers)
    service = VigilanceService(config, storage, notifiers)
    results = sync_latest_notifications(service, config)
    print(json.dumps({"processed": len(results), "results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
