import socket, sys, threading, time
sys.path.insert(0, '/home/mike/git/ThinSOS')
from thinsos import core
srv = socket.socket(); srv.bind(('127.0.0.1', 0)); srv.listen(10)
port, conns = srv.getsockname()[1], []
def accept():
    while True:
        c, _ = srv.accept(); conns.append(c)  # accept, never answer
threading.Thread(target=accept, daemon=True).start()
t0 = time.time()
try:
    core.session(timeout=1).request('get', f'http://127.0.0.1:{port}/')
except Exception as e:
    print(type(e).__name__)
print('connections accepted', len(conns), 'elapsed', round(time.time() - t0, 1), 's at timeout=1 s')
