"""Deterministic catalog shared by API tests and the local demo generator.

Run only in a disposable KEEPSTACK_DATA_DIR: python -m tests.catalog_data.
"""
import io
from PIL import Image

from keepstack import ingest
from keepstack.db import get_conn, init_db


def create_catalog(count=37):
    init_db()
    conn = get_conn()
    cid = conn.execute(
        "INSERT INTO collections(uuid,name,created_at) VALUES (?,?,?)",
        ("quiz-collection", "Harbor campaign", "2026-01-01T00:00:00Z"),
    ).lastrowid
    assets = []
    for i in range(count + 6):
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), (i * 3 % 256, 90, 150)).save(buf, format="PNG")
        # Last six rows each violate one of the combined filters.
        title = 'Harbor 港口, "宣传"\n素材 ' + str(i)
        if i == count:
            title = "Mountain"
        a = ingest.ingest_stream(io.BytesIO(buf.getvalue()), f"asset-{i}.png",
                                 title=title, run_ai=False)
        aid = a["id"]
        tags = ["approved", "campaign", '中文, "标签"']
        if i == count + 1:
            tags.remove("campaign")
        if i == count + 2:
            tags.append("internal")
        ingest._set_tags(conn, aid, [(t, 1.0) for t in tags], "manual")
        if i != count + 3:
            conn.execute("INSERT INTO collection_assets(collection_id,asset_id) VALUES (?,?)", (cid, aid))
        conn.execute(
            "UPDATE assets SET description=?, created_at=?, status=?, media_type=? WHERE id=?",
            ('中文说明, "quoted"\nsecond line', f"2026-01-{1 + i // 10:02d}T00:00:00Z",
             "deleted" if i == count + 4 else "active",
             "document" if i == count + 5 else "image", aid),
        )
        conn.commit()
        ingest.reindex_fts(aid)
        assets.append(dict(conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()))
    return cid, assets


if __name__ == "__main__":
    from keepstack.app import _startup
    _startup()
    cid, assets = create_catalog()
    print(f"Created {len(assets)} assets, collection {cid}; 37 match harbor + approved + campaign - internal + image.")
