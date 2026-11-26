"""Bounded lossless reporting serialization; no production result storage policy."""
import gzip
import io
import os
from pathlib import Path
import queue
import threading
from contextlib import contextmanager
import uuid


@contextmanager
def atomic_export_path(path):
    """Publish a report only after its writer has closed successfully."""
    path = Path(path)
    temporary = path.with_name('.'+path.stem+'.'+uuid.uuid4().hex+'.tmp'+path.suffix)
    if os.name == 'nt' and max(len(str(path.resolve())), len(str(temporary.resolve()))) >= 240:
        # Atomic names add a UUID to otherwise valid Windows report paths.
        def extended(value):
            absolute = str(value.resolve())
            if absolute.startswith('\\\\?\\'):
                return Path(absolute)
            return Path('\\\\?\\UNC\\' + absolute[2:] if absolute.startswith('\\\\') else '\\\\?\\' + absolute)
        path, temporary = extended(path), extended(temporary)
    try:
        yield temporary
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


class GzipCSVWriter(io.TextIOBase):
    """Overlap CSV formatting with gzip I/O, preserving exact ordered UTF-8 bytes.

    Only the consumer owns gzip state. Queue+producer buffer are bounded;
    errors propagate to the caller and close joins the reporting-only thread.
    No multiprocessing/fork assumption or optimizer state is involved.
    """
    def __init__(self, path, compresslevel=3, block_size=256*1024):
        super().__init__()
        self.path=Path(path)
        self.compresslevel=compresslevel
        self.block_size=block_size
        self.pending=[]
        self.pending_bytes=0
        self.queue=queue.Queue(maxsize=2)
        self.error=None
        self.thread=threading.Thread(target=self._consume,name='analytics-gzip',daemon=True)
        self.thread.start()

    @property
    def encoding(self):return 'utf-8'

    def writable(self):return True

    def _consume(self):
        try:
            with gzip.open(self.path,'wb',compresslevel=self.compresslevel) as handle:
                while True:
                    block=self.queue.get()
                    if block is None:break
                    handle.write(block)
        except BaseException as error:
            self.error=error

    def _put(self, value):
        while True:
            if self.error:raise self.error
            try:
                self.queue.put(value,timeout=.1)
                return
            except queue.Full:
                if not self.thread.is_alive():
                    raise self.error or OSError('Analytics gzip writer stopped unexpectedly')

    def write(self, text):
        if self.closed:raise ValueError('write to closed analytics stream')
        if self.error:raise self.error
        self.pending.append(text)
        self.pending_bytes+=len(text)
        if self.pending_bytes>=self.block_size:self.flush()
        return len(text)

    def flush(self):
        if self.pending:
            data=''.join(self.pending).encode('utf-8')
            self.pending=[];self.pending_bytes=0
            self._put(data)
        elif self.error:raise self.error

    def close(self):
        if self.closed:return
        sent = False
        try:
            self.flush()
            self._put(None)
            sent = True
        finally:
            # On producer interruption discard unsent work and let the consumer
            # finish its bounded queue. A failed consumer never blocks join.
            if not sent and self.thread.is_alive():
                while self.thread.is_alive():
                    try:self.queue.put(None,timeout=.1);break
                    except queue.Full:pass
            self.thread.join()
            self.pending=[];self.pending_bytes=0
            # TextIOBase.close invokes flush; do not mask the original error.
            error=self.error;self.error=None
            super().close()
            self.error=error
        if self.error:raise self.error


def export_gzip_csv(frame, path, progress=None, chunk_rows=2000):
    """Replace only a successfully completed reporting export."""
    with atomic_export_path(path) as temporary:
        with GzipCSVWriter(temporary) as writer:
            for start in range(0, max(1,len(frame)),chunk_rows):
                stop=min(start+chunk_rows,len(frame))
                frame.iloc[start:stop].to_csv(writer,index=False,header=start==0)
                if progress:
                    progress.progress('Serializing archive rows',stop,len(frame),force=stop==len(frame))
