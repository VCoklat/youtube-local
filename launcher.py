'''Entry point for the Windows .exe (PyInstaller) build.

- Runs from the folder that contains the .exe, so a settings.txt placed next
  to the .exe turns on portable mode (settings + data kept in that folder).
- Prints the addresses other devices (LAN / Tailscale / ZeroTier) can use.
- Opens the browser on this PC once the server is up (--no-browser to skip).
'''
import os
import sys

import shutil


def make_portable(app_dir):
    '''The .exe always runs portable: everything lives next to it.
    On the first run, data from the old non-portable location
    (~/.youtube-local) is copied over once; the old folder is left untouched.'''
    if os.path.isfile(os.path.join(app_dir, 'settings.txt')):
        return
    old_dir = os.path.join(os.path.expanduser('~'), '.youtube-local')
    if os.path.isdir(old_dir):
        print('Memindahkan data lama dari', old_dir, '...')
        for name in ('settings.txt', 'data', 'filebrowser-data', 'files'):
            src, dst = os.path.join(old_dir, name), os.path.join(app_dir, name)
            if not os.path.exists(src) or os.path.exists(dst):
                continue
            try:
                if os.path.isdir(src):
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
            except OSError as e:
                print('  gagal menyalin', name + ':', e)
        # FileBrowser config holds absolute paths to the old folder
        config = os.path.join(app_dir, 'filebrowser-data', 'config.yaml')
        if os.path.isfile(config):
            with open(config, encoding='utf-8') as f:
                text = f.read()
            for old, new in ((old_dir, app_dir),
                             (old_dir.replace('\\', '\\\\'),
                              app_dir.replace('\\', '\\\\'))):
                text = text.replace(old, new)
            with open(config, 'w', encoding='utf-8') as f:
                f.write(text)
        print('Selesai. Folder lama boleh dihapus:', old_dir)
    if not os.path.isfile(os.path.join(app_dir, 'settings.txt')):
        open(os.path.join(app_dir, 'settings.txt'), 'a').close()


if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    os.chdir(APP_DIR)
    make_portable(APP_DIR)

from gevent import monkey
monkey.patch_all()

import socket
import threading
import webbrowser

import server
import settings
from youtube import fileserver
from gevent.pywsgi import WSGIServer


def local_addresses():
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            addrs.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for the default route
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))
        addrs.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    addrs.discard('127.0.0.1')
    return sorted(addrs)


def main():
    port = settings.port_number
    host = '0.0.0.0' if settings.allow_foreign_addresses else '127.0.0.1'
    httpd = WSGIServer((host, port), server.site_dispatch,
                       log=server.FilteredRequestLog())
    httpd.start()
    if os.name != 'nt':
        import signal
        import gevent

        def _shutdown():
            fileserver.stop()
            os._exit(0)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            gevent.signal_handler(sig, _shutdown)
    fileserver_status = fileserver.start()

    print()
    print('=' * 56)
    print('  Server berjalan.  Buka di PC ini:  http://localhost:%d' % port)
    if settings.allow_foreign_addresses:
        for addr in local_addresses():
            print('  Perangkat lain:                    http://%s:%d'
                  % (addr, port))
    else:
        print('  Akses dari perangkat lain mati. Aktifkan "Allow foreign')
        print('  addresses" di Settings lalu jalankan ulang.')
    print('  ' + fileserver_status)
    print('  Tutup jendela ini untuk menghentikan server.')
    print('=' * 56)
    print()

    if '--no-browser' not in sys.argv:
        threading.Timer(0.5, webbrowser.open,
                        ('http://localhost:%d' % port,)).start()
    try:
        httpd.serve_forever()
    finally:
        fileserver.stop()


if __name__ == '__main__':
    try:
        main()
    except OSError as e:
        print('Gagal memulai server:', e)
        if getattr(e, 'errno', None) in (98, 10048):   # address in use
            print('Port %d sudah dipakai program lain.'
                  % settings.port_number)
        if getattr(sys, 'frozen', False):
            try:
                input('Tekan Enter untuk keluar...')
            except EOFError:
                pass
