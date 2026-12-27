"""Fiona 本机 MySQL 连接和登记表读写。"""

import json
from configparser import ConfigParser

import pymysql


def connect(path):
    config = ConfigParser(interpolation=None)
    with path.open() as stream:
        config.read_file(stream)
    client = config["client"]
    return pymysql.connect(
        unix_socket=client["socket"],
        user=client["user"],
        password=client["password"],
        database="fiona",
        charset="utf8mb4",
    )


def load_rows(path):
    with connect(path) as db, db.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute("SELECT * FROM papers ORDER BY doc_id")
        rows = cur.fetchall()
        for row in rows:
            if row["authors"] is not None:
                row["authors"] = json.loads(row["authors"])
        return rows


def save_rows(path, rows, original):
    with connect(path) as db, db.cursor() as cur:
        for row in rows:
            key = row["doc_id"]
            if row == original.get(key):
                continue
            data = dict(row)
            if data["authors"] is not None:
                data["authors"] = json.dumps(data["authors"])
            fields = ", ".join(f"`{k}`=%({k})s" for k in data)
            if key in original:
                data["previous"] = original[key]["state"]
                cur.execute(
                    f"UPDATE papers SET {fields} WHERE doc_id=%(doc_id)s AND state=%(previous)s",
                    data,
                )
                if cur.rowcount != 1:
                    raise RuntimeError(f"{key} 登记状态已变化，请重新加载")
            else:
                cur.execute(f"INSERT INTO papers SET {fields}", data)
        db.commit()
