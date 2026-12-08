"""One process per run library, so retention never touches another active instance."""
import os
from pathlib import Path

class LibraryLock:
    def __init__(self,directory):
        directory=Path(directory)
        directory.mkdir(parents=True,exist_ok=True)
        self.file=(directory/".app.lock").open("a+b")
        self.file.seek(0,2)
        if self.file.tell()==0:
            self.file.write(b"0");self.file.flush()
        self.file.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise RuntimeError("This run library is already open in another app instance. Close it first or choose a different --data-dir.") from exc
    def close(self):
        if self.file.closed:return
        if os.name=="nt":
            import msvcrt
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1)
        self.file.close()
