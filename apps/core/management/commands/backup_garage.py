"""Non-destructive database backup; schedule separately via a server timer."""
import os
import sqlite3
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings

class Command(BaseCommand):
    help="Veritabanını belirtilen güvenli dizine yedekler (medya dosyaları hariç)."
    def add_arguments(self,parser):
        parser.add_argument("--directory",required=True)
    def handle(self,*args,**opts):
        target=Path(opts["directory"]).resolve()
        target.mkdir(mode=0o700,parents=True,exist_ok=True)
        db=settings.DATABASES["default"]
        now=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        pg="postgres" in db["ENGINE"]
        output=target/f"ceylan_{now}.{ 'dump' if pg else 'sqlite3'}"
        try:
            fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.close(fd)
            if pg:
                env=os.environ.copy()
                if db.get("PASSWORD"):env["PGPASSWORD"]=db["PASSWORD"]
                cmd=["pg_dump","--format=custom","--no-password","--file",str(output)]
                for key,flag in (("HOST","--host"),("PORT","--port"),("USER","--username")):
                    if db.get(key):cmd.extend([flag,str(db[key])])
                cmd.extend(["--dbname",str(db["NAME"])])
                subprocess.run(cmd,env=env,check=True)
            elif "sqlite" in db["ENGINE"]:
                with sqlite3.connect(str(db["NAME"])) as src,sqlite3.connect(output) as dest:
                    src.backup(dest)
                    if dest.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                        raise RuntimeError("SQLite bütünlük kontrolü başarısız.")
            else:
                raise RuntimeError("Desteklenmeyen veritabanı motoru.")
            if not output.stat().st_size:
                raise RuntimeError("Boş yedek oluşturuldu.")
        except Exception as exc:
            output.unlink(missing_ok=True)
            raise CommandError(f"Yedekleme başarısız: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Yedek oluşturuldu: {output}"))
