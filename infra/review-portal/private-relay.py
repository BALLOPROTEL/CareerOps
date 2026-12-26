"""One fixed UNIX -> isolated loopback relay. No public listener or user-selected target."""
import os
import select
import socket
import socketserver
import stat
import sys
import time
from pathlib import Path

SOCKET = Path('/run/careerops-review/socket/portal.sock')
TARGET = ('127.0.0.1',8766)


def forward(client, upstream, timeout=100, maximum=8*1024*1024):
    """Bound the lifetime and total bytes, propagate half-close, never log data."""
    deadline=time.monotonic()+timeout
    left={client:upstream,upstream:client}
    seen=0
    for s in left:s.settimeout(10)
    while left and time.monotonic()<deadline:
        ready,_,_=select.select(tuple(left),[],[],min(10,max(0,deadline-time.monotonic())))
        for source in ready:
            if source not in left:continue
            target=left[source]
            data=source.recv(65536)
            if not data:
                left.pop(source)
                try:target.shutdown(socket.SHUT_WR)
                except OSError:pass
                continue
            seen+=len(data)
            if seen>maximum:return
            target.sendall(data)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with socket.create_connection(TARGET,timeout=5) as upstream:
                forward(self.request,upstream)
        except (OSError,ValueError):pass


class Server(socketserver.UnixStreamServer):
    request_queue_size=8
    def handle_error(self,*_):pass


def main():
    if len(sys.argv)!=2 or Path(sys.argv[1])!=SOCKET or os.geteuid()!=10004 or os.getegid()==0:
        raise PermissionError('Fixed non-root relay only')
    if {n for _,n in socket.if_nameindex()}!={'lo'}:
        raise PermissionError('Isolated namespace required')
    d=SOCKET.parent.lstat()
    if not stat.S_ISDIR(d.st_mode) or d.st_uid!=os.geteuid() or d.st_gid!=os.getegid() or stat.S_IMODE(d.st_mode)!=0o750:
        raise PermissionError('Private socket directory required')
    os.umask(0o117)
    if SOCKET.exists() or SOCKET.is_symlink():raise FileExistsError('Refuse existing socket')
    with Server(str(SOCKET),Handler) as server:
        os.chmod(SOCKET,0o660)
        server.serve_forever(poll_interval=0.5)

if __name__=='__main__':main()
