"""Verify a trusted, offline Tutor dump in a disposable local PostgreSQL cluster."""
import argparse
import json
import os
import socket
import secrets
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import UUID


def drill(archive, school, expected):
    metrics = ("student_enrollments", "fee_invoices", "school_records", "tutor_access_log")
    if set(expected) != set(metrics) or any(type(n) is not int or n < 0 for n in expected.values()):
        raise ValueError("Supply nonnegative counts for "+", ".join(metrics))
    started = time.monotonic()
    # Do not inherit PGHOST, service files or credentials pointing at live databases.
    with tempfile.TemporaryDirectory(prefix="tutor-drill-", dir="/tmp") as directory:
        cluster = str(Path(directory)/"data")
        with socket.socket() as binding:
            binding.bind(("127.0.0.1",0))
            port = str(binding.getsockname()[1])
        password = secrets.token_urlsafe(32)
        password_file = Path(directory,"password")
        password_file.write_text(password+"\n")
        env = dict(PATH=os.environ["PATH"], PGHOST="127.0.0.1", PGDATABASE="postgres",
                   PGUSER="drill_owner", PGPORT=port, PGPASSWORD=password, LC_ALL="C")

        def run(*args):
            return subprocess.run(args, env=env, stdout=subprocess.PIPE,
                                  check=True, text=True).stdout.strip()

        def query(sql):
            return run("psql","-XAtq","-v","ON_ERROR_STOP=1","-c",sql)

        run("initdb","-D",cluster,"-U","drill_owner","-A","scram-sha-256",
            "--pwfile",str(password_file),"-E","UTF8","--no-locale")
        password_file.unlink()
        run("pg_ctl","-D",cluster,"-l",directory+"/postgres.log","-o",
            f"-h 127.0.0.1 -p {port} -k ''","-w","start")
        try:
            run("pg_restore","--no-owner","--no-privileges","--exit-on-error","-d","postgres",str(archive))
            if query(f"SELECT count(*) FROM schools WHERE id='{school}'")!="1":
                raise ValueError("School absent from restored archive")
            query("CREATE ROLE drill_reader NOLOGIN NOSUPERUSER NOBYPASSRLS; "
                  "GRANT USAGE ON SCHEMA public TO drill_reader; "
                  "GRANT SELECT ON ALL TABLES IN SCHEMA public TO drill_reader")
            for table in metrics:
                count = query(f"SELECT count(*) FROM {table} WHERE school_id='{school}'")
                if int(count)!=expected[table]:
                    raise ValueError("Restored count differs for "+table)
            for table in ("school_records","tutor_access_log"):
                if query(f"SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='{table}'::regclass")!="t":
                    raise ValueError("Missing forced isolation on "+table)
                if query(f"SET ROLE drill_reader; SELECT count(*) FROM {table}")!="0":
                    raise ValueError("Unscoped rows visible in "+table)
                scoped = query(f"SET ROLE drill_reader; SET app.tutor_school_id='{school}'; "
                               f"SELECT count(*),count(*) FILTER(WHERE school_id<>'{school}') FROM {table}")
                if scoped!=f"{expected[table]}|0":
                    raise ValueError("School isolation failed on "+table)
            print(json.dumps(dict(result="passed", school=str(school), counts=expected,
                                  elapsed_seconds=round(time.monotonic()-started,2))))
        finally:
            run("pg_ctl","-D",cluster,"-m","fast","-w","stop")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("school",type=UUID)
    parser.add_argument("counts",type=Path,help="JSON source counts at the backup snapshot")
    args = parser.parse_args()
    drill(args.archive,args.school,json.loads(args.counts.read_text()))
