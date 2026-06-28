"""
Retroactively recalibrate old demographic_records.

The demographics worker now applies a night-domain calibration (see
``backend/demographics.py``) so new rows have a realistic age/emotion
distribution. Rows written *before* the calibration kept the raw, biased labels
(all 'adult', mostly 'negative'). This one-off script reprocesses every face crop
still on disk through the *calibrated* analyzer and UPDATEs the matching
``demographic_records`` row (matched by ``image_path``), so the real data agrees
with the live pipeline. Rows whose crop has already rotated out of the ring buffer
keep their old labels (nothing to reprocess).

Synthetic rows are never touched (``WHERE NOT synthetic``).

Run inside the backend container:
    docker exec backend python3 backend/scripts/recalibrate_demographics.py
    # (or copy to /tmp and run there)
"""

import asyncio
import collections
import glob
import os
import sys

sys.path.insert(0, "/app")          # demographics, models, database live here in the image

import asyncpg                       # noqa: E402
import demographics as D             # noqa: E402

CAPTURE_DIR = os.environ.get("NM_CAPTURE_DIR", "/captures")


async def main() -> None:
    analyzer = D._Analyzer()
    if not analyzer.load():
        print("MODEL LOAD FAILED — aborting")
        return
    conn = await asyncpg.connect(
        host=os.environ["POSTGRES_HOST"], port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )
    crops = glob.glob(f"{CAPTURE_DIR}/*/faces/*.jpg")
    print(f"crops on disk: {len(crops)}", flush=True)
    updated = no_face = 0
    age = collections.Counter()
    emo = collections.Counter()
    loop = asyncio.get_event_loop()
    for i, path in enumerate(crops):
        rel = path.split(f"{CAPTURE_DIR}/", 1)[1]      # <cam>/faces/<file>
        result = await loop.run_in_executor(None, analyzer.analyze, path)
        if not result:
            no_face += 1
            continue
        res = await conn.execute(
            "UPDATE demographic_records SET age_group=$1, gender=$2, emotion=$3 "
            "WHERE image_path=$4 AND NOT synthetic",
            result["age_group"], result["gender"], result["emotion"], rel,
        )
        updated += int(res.split()[-1])
        age[result["age_group"]] += 1
        emo[result["emotion"]] += 1
        if i % 300 == 0:
            print(f"  {i}/{len(crops)} rows_updated={updated}", flush=True)
    await conn.close()
    print(f"DONE rows_updated={updated} no_face={no_face}")
    print("AGE :", dict(age))
    print("EMO :", dict(emo))


if __name__ == "__main__":
    asyncio.run(main())
