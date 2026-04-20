# -*- coding: utf-8 -*-
"""Export/restore openGauss / PostgreSQL-compatible databases.

Two backends:
  * tools: gs_dump+gsql (openGauss) or pg_dump+psql (PostgreSQL) on PATH
  * python: psycopg2-binary only — no database CLI clients required

Optional JSON config (see dbtool.json, fc_dbtool.json), e.g.
  python dbtool.py --config dbtool.json export -o out.sql
Put --config before the subcommand (export / restore).

Bundle two exports into one tar:
  python dbtool.py pack --date 20250420 --tar fc_20250420.tar

Requires Python 3.7+.
"""
from __future__ import print_function

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime


KIND_OPENGAUSS = "opengauss"
KIND_POSTGRES = "postgres"

EXPORT_MARKER = "-- dbtool-python-export-v1"


def _split_comma_tables(s):
    if not s or not str(s).strip():
        return []
    out = []
    for p in str(s).split(","):
        p = p.strip()
        if p:
            out.append(p)
    return out


# mysqldump: CREATE TABLE `name` ( ...  — also allow IF NOT EXISTS
_RE_MYSQL_CREATE = re.compile(
    r"^CREATE TABLE (?:IF NOT EXISTS )?`([^`]+)`\s*\(",
    re.MULTILINE | re.IGNORECASE,
)


def _parse_mysqldump_table_names(path):
    """Ordered unique table names from a MySQL mysqldump .sql/.dmp file."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    found = _RE_MYSQL_CREATE.findall(text)
    seen = set()
    ordered = []
    skipped = []
    for n in found:
        if n in seen:
            continue
        seen.add(n)
        if _valid_sql_identifier(n):
            ordered.append(n)
        else:
            skipped.append(n)
    if skipped:
        sys.stderr.write(
            "warning: skipped %d table name(s) from dump (not simple identifiers): %s\n"
            % (len(skipped), ", ".join(skipped[:15]) + (" ..." if len(skipped) > 15 else ""))
        )
    if not ordered:
        raise RuntimeError("no CREATE TABLE `...` entries found in %r" % (path,))
    return ordered


def _valid_sql_identifier(name):
    return bool(re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name))


def _find_dump_tool():
    for name in ("gs_dump", "gs_dump.exe"):
        p = shutil.which(name)
        if p:
            return p, KIND_OPENGAUSS
    for name in ("pg_dump", "pg_dump.exe"):
        p = shutil.which(name)
        if p:
            return p, KIND_POSTGRES
    return None, None


def _pick_dump_tool():
    exe, kind = _find_dump_tool()
    if not exe:
        raise RuntimeError(
            "neither gs_dump nor pg_dump found on PATH; install client tools "
            "or use: pip install -r requirements.txt && python dbtool.py export --backend python ..."
        )
    return exe, kind


def _find_sql_client():
    for name in ("gsql", "gsql.exe"):
        p = shutil.which(name)
        if p:
            return p, KIND_OPENGAUSS
    for name in ("psql", "psql.exe"):
        p = shutil.which(name)
        if p:
            return p, KIND_POSTGRES
    return None, None


def _pick_sql_client():
    exe, kind = _find_sql_client()
    if not exe:
        raise RuntimeError(
            "neither gsql nor psql found on PATH; install client tools "
            "or restore a file created by --backend python with: "
            "python dbtool.py restore --backend python -f backup.sql"
        )
    return exe, kind


def _dump_env(password):
    env = os.environ.copy()
    if password:
        env["PGPASSWORD"] = password
    return env


def _resolve_password(args):
    if getattr(args, "password", None):
        return args.password
    return os.environ.get("PGPASSWORD") or ""


# argv scan: if user passed this flag on CLI, config must not override it.
_ARG_FLAGS = {
    "host": ["--host"],
    "port": ["--port"],
    "user": ["--user"],
    "database": ["--database"],
    "password": ["--password"],
    "schema": ["--schema"],
    "backend": ["--backend"],
    "tables": ["--tables"],
    "tables_from_mysqldump": ["--tables-from-mysqldump"],
    "output": ["-o", "--output"],
    "input_file": ["-f", "--file"],
    "include_owner": ["--include-owner"],
    "include_privileges": ["--include-privileges"],
    "truncate_first": ["--truncate-first"],
    "config": ["--config"],
}


def _argv_flag_present(argv, dest):
    flags = _ARG_FLAGS.get(dest)
    if not flags:
        return False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            return True
        for fl in flags:
            if a.startswith(fl + "="):
                return True
        i += 1
    return False


def _load_json_config(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return json.load(f)


def _merge_config_into_args(args, argv):
    """Apply JSON config for any option not explicitly set on the CLI."""
    cfg_path = getattr(args, "config", None)
    if not (cfg_path or "").strip():
        return
    cfg_path = os.path.normpath(cfg_path)
    if not os.path.isfile(cfg_path):
        sys.stderr.write("config file not found: %s\n" % cfg_path)
        sys.exit(1)
    try:
        cfg = _load_json_config(cfg_path)
    except Exception as e:
        sys.stderr.write("invalid JSON in %s: %s\n" % (cfg_path, e))
        sys.exit(1)
    if not isinstance(cfg, dict):
        sys.stderr.write("config root must be a JSON object\n")
        sys.exit(1)

    for raw_key, val in cfg.items():
        if raw_key.startswith("_"):
            continue
        if raw_key == "restore_file":
            key = "input_file"
        else:
            key = raw_key
        if key not in _ARG_FLAGS:
            continue
        if _argv_flag_present(argv, key):
            continue
        if val is None or val == "":
            continue
        if key == "tables" and isinstance(val, list):
            val = ",".join(str(x).strip() for x in val if str(x).strip())
        setattr(args, key, val)


def cmd_gen_config(ns):
    path = os.path.normpath(ns.from_dump)
    if not os.path.isfile(path):
        sys.stderr.write("file not found: %s\n" % path)
        sys.exit(1)
    names = _parse_mysqldump_table_names(path)
    cfg = {
        "_comment": "dbtool defaults; CLI overrides same-name flags. Prefer PGPASSWORD for password.",
        "host": "127.0.0.1",
        "port": "5432",
        "user": "envision",
        "database": "envision",
        "password": "",
        "schema": "prjdb",
        "backend": "auto",
        "_source_mysqldump": os.path.basename(path),
        "tables": names,
    }
    outp = os.path.normpath(ns.gen_output)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    print("wrote %s (%d tables)" % (outp, len(names)))


def _export_namespace_from_cfg_dict(cfg, output_sql):
    """Build argparse.Namespace for cmd_export from a config dict."""
    ns = argparse.Namespace(
        output=output_sql,
        host="127.0.0.1",
        port="5432",
        user="envision",
        database="envision",
        password="",
        schema="prjdb",
        backend="auto",
        tables="",
        tables_from_mysqldump="",
        include_owner=False,
        include_privileges=False,
        truncate_first=False,
    )
    for k, v in cfg.items():
        if str(k).startswith("_"):
            continue
        if k == "restore_file":
            continue
        if k == "tables" and isinstance(v, list):
            v = ",".join(str(x).strip() for x in v if str(x).strip())
        setattr(ns, k, v)
    ns.output = output_sql
    return ns


def _export_namespace_from_json_file(cfg_path, output_sql):
    return _export_namespace_from_cfg_dict(_load_json_config(cfg_path), output_sql)


def cmd_pack(ns):
    """Run export twice (ts_cfg + fc_site configs) and add both SQL files to fc_YYYYMMDD.tar."""
    date_str = (getattr(ns, "pack_date", None) or "").strip()
    if not date_str:
        date_str = datetime.now().strftime("%Y%m%d")
    if not re.match(r"^\d{8}$", date_str):
        sys.stderr.write("--date must be YYYYMMDD (8 digits)\n")
        sys.exit(1)

    tar_path = (getattr(ns, "pack_output", None) or "").strip()
    if not tar_path:
        tar_path = os.path.join(os.getcwd(), "fc_%s.tar" % date_str)

    cfg_ts = os.path.normpath(ns.config_ts)
    cfg_fc = os.path.normpath(ns.config_fc)
    for p in (cfg_ts, cfg_fc):
        if not os.path.isfile(p):
            sys.stderr.write("config not found: %s\n" % p)
            sys.exit(1)

    arc_ts = "ts_cfg_%s.sql" % date_str
    arc_fc = "fc_site_%s.sql" % date_str
    td = tempfile.mkdtemp(prefix="dbtool_pack_")
    try:
        sql_ts = os.path.join(td, arc_ts)
        sql_fc = os.path.join(td, arc_fc)
        cmd_export(_export_namespace_from_json_file(cfg_ts, sql_ts))
        cmd_export(_export_namespace_from_json_file(cfg_fc, sql_fc))
        tar_path = os.path.normpath(tar_path)
        with tarfile.open(tar_path, "w") as tar:
            tar.add(sql_ts, arcname=arc_ts)
            tar.add(sql_fc, arcname=arc_fc)
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("packed %s (contains %s, %s)" % (tar_path, arc_ts, arc_fc))


def _build_dump_args(dump_exe, args, out_path, omit_owner, omit_privileges):
    cmd = [
        dump_exe,
        "-h", args.host,
        "-p", args.port,
        "-U", args.user,
        "-d", args.database,
        "-F", "p",
        "-f", out_path,
    ]
    tables = _split_comma_tables(args.tables)
    if tables:
        for t in tables:
            cmd.extend(["-t", args.schema + "." + t])
    elif args.schema:
        cmd.extend(["-n", args.schema])
    if omit_owner:
        cmd.append("--no-owner")
    if omit_privileges:
        cmd.append("--no-privileges")
    return cmd


def _build_restore_args(sql_tool, kind, args, in_path):
    if kind == KIND_OPENGAUSS:
        return [
            sql_tool,
            "-h", args.host,
            "-p", args.port,
            "-U", args.user,
            "-d", args.database,
            "-f", in_path,
        ]
    return [
        sql_tool,
        "-h", args.host,
        "-p", args.port,
        "-U", args.user,
        "-d", args.database,
        "-v", "ON_ERROR_STOP=1",
        "--single-transaction",
        "-f", in_path,
    ]


def _add_conn_flags(p):
    p.add_argument("--host", default="127.0.0.1", help="server host")
    p.add_argument("--port", default="5432", help="server port")
    p.add_argument("--user", default="envision", help="database user")
    p.add_argument("--database", default="envision", help="database name")
    p.add_argument(
        "--password",
        default="",
        help="password; if empty, uses env PGPASSWORD",
    )
    p.add_argument(
        "--schema",
        default="prjdb",
        help="schema to dump (-n) unless --tables is set",
    )
    p.add_argument(
        "--tables",
        default="",
        help="optional comma-separated table names under --schema (repeated -t)",
    )
    p.add_argument(
        "--backend",
        choices=("auto", "tools", "python"),
        default="auto",
        help="auto: use CLI tools if found, else python+psycopg2; tools|python forces one path",
    )


def _psycopg2_connect(args):
    try:
        import psycopg2
    except ImportError:
        raise RuntimeError(
            "psycopg2 is not installed. On the server run: pip install psycopg2-binary"
        )
    pw = _resolve_password(args)
    return psycopg2.connect(
        host=args.host,
        port=int(args.port),
        dbname=args.database,
        user=args.user,
        password=pw or None,
        connect_timeout=60,
    )


def _list_tables(conn, schema, only_tables):
    cur = conn.cursor()
    cur.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename",
        (schema,),
    )
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    if not only_tables:
        return rows
    # Match dump names to actual catalog names (case-insensitive).
    by_lower = {}
    for t in rows:
        k = t.lower()
        if k not in by_lower:
            by_lower[k] = t
    ordered = []
    seen_actual = set()
    missing = []
    for w in only_tables:
        act = by_lower.get(w.lower())
        if act is None:
            missing.append(w)
        elif act not in seen_actual:
            ordered.append(act)
            seen_actual.add(act)
    if missing:
        sys.stderr.write(
            "warning: not in schema %r (skipped): %s\n"
            % (schema, ", ".join(missing[:40]) + (" ..." if len(missing) > 40 else ""))
        )
    if not ordered:
        raise RuntimeError("no tables left to export for schema %r after name matching" % (schema,))
    return ordered


def _table_columns(conn, schema, table):
    cur = conn.cursor()
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema, table),
    )
    cols = [r[0] for r in cur.fetchall()]
    cur.close()
    if not cols:
        raise RuntimeError("no columns for %s.%s" % (schema, table))
    return cols


def _try_fetch_table_ddl(conn, schema, table):
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT pg_get_tabledef(%s::regclass)",
            ('"%s"."%s"' % (schema.replace('"', ""), table.replace('"', "")),),
        )
        row = cur.fetchone()
        if row and row[0]:
            ddl = row[0]
            if isinstance(ddl, bytes):
                ddl = ddl.decode("utf-8", errors="replace")
            return ddl.strip()
    except Exception:
        return None
    finally:
        cur.close()
    return None


def export_python(args, out_path):
    import psycopg2
    from psycopg2 import sql

    schema = (args.schema or "").strip()
    if not schema or not _valid_sql_identifier(schema):
        raise RuntimeError("python export needs a safe --schema name (letters, digits, underscore)")

    only = _split_comma_tables(args.tables)
    for t in only:
        if not _valid_sql_identifier(t):
            raise RuntimeError("invalid table name in --tables: %r" % (t,))

    conn = _psycopg2_connect(args)
    conn.autocommit = False
    try:
        tables = _list_tables(conn, schema, only)
        cur = conn.cursor()
        with open(out_path, "w", encoding="utf-8", newline="\n") as out:
            out.write(EXPORT_MARKER + "\n")
            out.write("BEGIN;\n")
            for table in tables:
                if not _valid_sql_identifier(table):
                    continue
                ddl = _try_fetch_table_ddl(conn, schema, table)
                if ddl:
                    one = " ".join(ddl.splitlines())
                    out.write(one.rstrip(";") + ";\n")
                if getattr(args, "truncate_first", False):
                    tr = sql.SQL("TRUNCATE TABLE {}.{} RESTART IDENTITY CASCADE;").format(
                        sql.Identifier(schema),
                        sql.Identifier(table),
                    )
                    out.write(cur.mogrify(tr).decode("utf-8", errors="replace") + "\n")

                cols = _table_columns(conn, schema, table)
                for c in cols:
                    if not _valid_sql_identifier(c):
                        raise RuntimeError("unsupported column name %r (please rename or use tools dump)" % (c,))

                sel = sql.SQL("SELECT * FROM {}.{}").format(
                    sql.Identifier(schema),
                    sql.Identifier(table),
                )
                ins = sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
                    sql.Identifier(schema),
                    sql.Identifier(table),
                    sql.SQL(", ").join(sql.Identifier(c) for c in cols),
                    sql.SQL(", ").join(sql.Placeholder() for _ in cols),
                )

                scroll = conn.cursor(name="dbtool_e_" + table[:40])
                scroll.itersize = 1000
                scroll.execute(sel)
                for row in scroll:
                    line = cur.mogrify(ins, row)
                    out.write(line.decode("utf-8", errors="replace") + "\n")
                scroll.close()

            out.write("COMMIT;\n")
        cur.close()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print("export finished: %s (python)" % (out_path,))


def restore_python(args, in_path):
    import psycopg2

    conn = _psycopg2_connect(args)
    conn.autocommit = False
    cur = conn.cursor()
    try:
        with open(in_path, "r", encoding="utf-8", errors="replace") as f:
            first = f.readline()
            if EXPORT_MARKER not in first:
                raise RuntimeError(
                    "file does not look like a dbtool python export (missing marker line). "
                    "For gs_dump/psql SQL, install gsql/psql or use --backend tools."
                )
            for line in f:
                line = line.strip()
                if not line or line.startswith("--"):
                    continue
                up = line.upper().rstrip(";")
                if up in ("BEGIN", "COMMIT"):
                    continue
                cur.execute(line)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
    print("restore finished: %s (python)" % (in_path,))


def _apply_tables_from_mysqldump(ns):
    path = (getattr(ns, "tables_from_mysqldump", None) or "").strip()
    if not path:
        return
    path = os.path.normpath(path)
    if not os.path.isfile(path):
        sys.stderr.write("--tables-from-mysqldump: file not found: %s\n" % path)
        sys.exit(1)
    if _split_comma_tables(ns.tables):
        sys.stderr.write("note: --tables-from-mysqldump replaces --tables\n")
    names = _parse_mysqldump_table_names(path)
    ns.tables = ",".join(names)


def cmd_export(ns):
    if not ns.output:
        sys.stderr.write("export requires -o / --output <file.sql>\n")
        sys.exit(1)
    _apply_tables_from_mysqldump(ns)
    if _split_comma_tables(ns.tables) and not (ns.schema or "").strip():
        sys.stderr.write("export with --tables / --tables-from-mysqldump requires --schema\n")
        sys.exit(1)

    out_path = os.path.normpath(ns.output)
    omit_owner = not ns.include_owner
    omit_privileges = not ns.include_privileges
    pw = _resolve_password(ns)

    if ns.backend == "python":
        export_python(ns, out_path)
        return

    if ns.backend == "tools":
        dump_exe, kind = _pick_dump_tool()
        cmd = _build_dump_args(dump_exe, ns, out_path, omit_owner, omit_privileges)
        try:
            subprocess.check_call(cmd, env=_dump_env(pw), timeout=7200)
        except subprocess.CalledProcessError as e:
            sys.stderr.write("%s failed with exit code %s\n" % (dump_exe, e.returncode))
            sys.exit(e.returncode)
        print("export finished: %s (%s)" % (out_path, kind))
        return

    # auto
    dump_exe, kind = _find_dump_tool()
    if dump_exe:
        cmd = _build_dump_args(dump_exe, ns, out_path, omit_owner, omit_privileges)
        try:
            subprocess.check_call(cmd, env=_dump_env(pw), timeout=7200)
        except subprocess.CalledProcessError as e:
            sys.stderr.write("%s failed with exit code %s\n" % (dump_exe, e.returncode))
            sys.exit(e.returncode)
        print("export finished: %s (%s)" % (out_path, kind))
        return

    sys.stderr.write("No gs_dump/pg_dump on PATH; using python backend.\n")
    export_python(ns, out_path)


def _file_is_python_export(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(256)
        return EXPORT_MARKER in head
    except Exception:
        return False


def cmd_restore(ns):
    if not ns.input_file:
        sys.stderr.write("restore requires -f / --file <input.sql>\n")
        sys.exit(1)
    in_path = os.path.normpath(ns.input_file)
    if not os.path.isfile(in_path):
        sys.stderr.write("input file not found: %s\n" % in_path)
        sys.exit(1)

    pw = _resolve_password(ns)

    if ns.backend == "python":
        restore_python(ns, in_path)
        return

    if ns.backend == "tools":
        sql_tool, kind = _pick_sql_client()
        cmd = _build_restore_args(sql_tool, kind, ns, in_path)
        try:
            subprocess.check_call(cmd, env=_dump_env(pw), timeout=7200)
        except subprocess.CalledProcessError as e:
            sys.stderr.write("%s failed with exit code %s\n" % (sql_tool, e.returncode))
            sys.exit(e.returncode)
        print("restore finished: %s (%s)" % (in_path, kind))
        return

    # auto
    sql_tool, kind = _find_sql_client()
    if sql_tool:
        cmd = _build_restore_args(sql_tool, kind, ns, in_path)
        try:
            subprocess.check_call(cmd, env=_dump_env(pw), timeout=7200)
        except subprocess.CalledProcessError as e:
            sys.stderr.write("%s failed with exit code %s\n" % (sql_tool, e.returncode))
            sys.exit(e.returncode)
        print("restore finished: %s (%s)" % (in_path, kind))
        return

    if _file_is_python_export(in_path):
        sys.stderr.write("No gsql/psql on PATH; using python backend.\n")
        restore_python(ns, in_path)
        return

    sys.stderr.write(
        "No gsql/psql on PATH, and the SQL file is not a dbtool python export.\n"
        "Install openGauss/PostgreSQL client tools, or restore a backup created with:\n"
        "  python dbtool.py export --backend python -o backup.sql\n"
    )
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="Export or restore openGauss/PostgreSQL DB (CLI tools and/or psycopg2).",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="FILE",
        help="JSON defaults (place before subcommand). CLI flags override config when both are set.",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p_gen = sub.add_parser(
        "gen-config",
        help="write a JSON config from a MySQL mysqldump (CREATE TABLE list)",
    )
    p_gen.add_argument(
        "--from-mysqldump",
        dest="from_dump",
        required=True,
        metavar="FILE",
        help="mysqldump .sql/.dmp path",
    )
    p_gen.add_argument(
        "-o",
        "--output",
        dest="gen_output",
        default="dbtool.json",
        help="output JSON path (default: dbtool.json)",
    )
    p_gen.set_defaults(func=cmd_gen_config)

    p_pack = sub.add_parser(
        "pack",
        help="export SQL from two JSON configs (ts_cfg + fc_site), then write fc_YYYYMMDD.tar",
    )
    p_pack.add_argument(
        "--config-ts",
        dest="config_ts",
        default="dbtool.json",
        metavar="FILE",
        help="JSON built from ts_cfg mysqldump (default: dbtool.json)",
    )
    p_pack.add_argument(
        "--config-fc",
        dest="config_fc",
        default="fc_dbtool.json",
        metavar="FILE",
        help="JSON built from fc-site mysqldump (default: fc_dbtool.json)",
    )
    p_pack.add_argument(
        "--date",
        dest="pack_date",
        default="",
        metavar="YYYYMMDD",
        help="date tag in SQL names and default tar name (default: today local)",
    )
    p_pack.add_argument(
        "--tar",
        dest="pack_output",
        default="",
        metavar="FILE",
        help="output .tar path (default: ./fc_YYYYMMDD.tar)",
    )
    p_pack.set_defaults(func=cmd_pack)

    p_export = sub.add_parser("export", help="logical dump to plain SQL")
    _add_conn_flags(p_export)
    p_export.add_argument("-o", "--output", dest="output", help="output SQL file (required)")
    p_export.add_argument(
        "--include-owner",
        action="store_true",
        help="tools backend only: include object ownership (disables --no-owner)",
    )
    p_export.add_argument(
        "--include-privileges",
        action="store_true",
        help="tools backend only: include GRANT/REVOKE (disables --no-privileges)",
    )
    p_export.add_argument(
        "--truncate-first",
        action="store_true",
        help="python backend only: emit TRUNCATE ... CASCADE before each table's INSERTs",
    )
    p_export.add_argument(
        "--tables-from-mysqldump",
        default="",
        metavar="FILE",
        help="read CREATE TABLE `name` from a MySQL mysqldump (.sql/.dmp); export only those "
        "tables (order as in dump; names matched case-insensitively to DB; missing tables warned)",
    )
    p_export.set_defaults(
        func=cmd_export,
        include_owner=False,
        include_privileges=False,
        truncate_first=False,
        tables_from_mysqldump="",
    )

    p_restore = sub.add_parser("restore", help="run SQL with gsql/psql or python driver")
    _add_conn_flags(p_restore)
    p_restore.add_argument("-f", "--file", dest="input_file", help="input SQL file (required)")
    p_restore.set_defaults(func=cmd_restore)

    argv = sys.argv[1:]
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        sys.exit(2)
    if args.command not in ("gen-config", "pack"):
        _merge_config_into_args(args, argv)
    args.func(args)


if __name__ == "__main__":
    main()
