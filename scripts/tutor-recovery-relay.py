"""Run on the Tutor host every minute. Never log mail or store reset URLs on disk."""
import subprocess as sp

with sp.Popen(["docker", "exec", "-i", "ithute-tutor-api", "python", "-m", "scripts.recovery_mail"],
              stdin=sp.PIPE, stdout=sp.PIPE) as worker:
    worker.stdin.write(b"relay\n")
    worker.stdin.flush()
    while header := worker.stdout.readline():
        size = int(header)
        if not 0 < size <= 512 * 1024:
            raise RuntimeError("Unexpected message length")
        data = worker.stdout.read(size)
        if len(data) != size:
            raise RuntimeError("Incomplete message")
        sp.run(["docker", "exec", "-i", "ithute-mail", "/usr/sbin/sendmail",
                "-i", "-f", "tutor@ithute.co.ls", "-t"],
               input=data, check=True, timeout=15, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        worker.stdin.write(b"accepted\n")
        worker.stdin.flush()
if worker.returncode:
    raise SystemExit(1)
