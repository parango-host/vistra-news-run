# -*- coding: utf-8 -*-
"""Sube el sitio del News Run al hosting de Vistra por SFTP, FTPS o FTP.

Uso:
  python deploy.py --site SITE_DIR --all              # sube todo el sitio (primera vez)
  python deploy.py --site SITE_DIR FILE [FILE ...]    # sube solo los archivos indicados (rutas relativas)
  python newsrun.py ... | python deploy.py --site SITE_DIR --stdin

Variables de entorno (se guardan como secretos, nunca en el código):
  DEPLOY_PROTOCOL  sftp | ftps | ftp   (por defecto ftps)
  DEPLOY_HOST, DEPLOY_PORT (opcional), DEPLOY_USER
  DEPLOY_PASSWORD  o, para SFTP, DEPLOY_KEY (llave privada en texto)
  DEPLOY_DIR       carpeta del sitio en el servidor, p. ej. public_html/newsrun
"""
import argparse, io, os, posixpath, re, socket, sys

SKIP_DIRS = {'.git', '.github', 'engine', 'config', '__pycache__', 'node_modules'}
SKIP_FILES = {'README.md', 'LEERME.md', '.gitignore', 'changed.txt', 'run-report.json', 'CNAME', '.nojekyll'}

def publishable(rel):
    parts = rel.split('/')
    if parts[0] in SKIP_DIRS or rel in SKIP_FILES:
        return False
    if rel.startswith('admin/private/') and rel != 'admin/private/.htaccess':
        return False  # usuarios, claves y configuración viven solo en el servidor
    return True

def all_files(site):
    out = []
    for root, dirs, files in os.walk(site):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), site).replace(os.sep, '/')
            if publishable(rel):
                out.append(rel)
    return sorted(out)

class SFTP:
    def __init__(self, host, port, user, pw, key):
        import paramiko
        self.t = paramiko.Transport((host, int(port or 22)))
        pkey = None
        if key:
            for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
                try:
                    pkey = cls.from_private_key(io.StringIO(key)); break
                except Exception:
                    pass
        self.t.connect(username=user, password=None if pkey else pw, pkey=pkey)
        self.c = paramiko.SFTPClient.from_transport(self.t)
    def mkdirs(self, d):
        parts, cur = [p for p in d.split('/') if p], ''
        for p in parts:
            cur = cur + '/' + p if cur else p
            try:
                self.c.stat(cur)
            except IOError:
                self.c.mkdir(cur)
    def put(self, local, remote):
        self.mkdirs(posixpath.dirname(remote))
        tmp = remote + '.uploading'
        self.c.put(local, tmp)
        try:
            self.c.posix_rename(tmp, remote)
        except IOError:
            try: self.c.remove(remote)
            except IOError: pass
            self.c.rename(tmp, remote)
    def close(self):
        self.c.close(); self.t.close()

class FTP:
    def __init__(self, host, port, user, pw, tls):
        import ftplib
        self.f = ftplib.FTP_TLS() if tls else ftplib.FTP()
        self.f.connect(host, int(port or 21), timeout=60)
        self.f.login(user, pw)
        if tls:
            self.f.prot_p()
        self.made = set()
    def mkdirs(self, d):
        cur = ''
        for p in [p for p in d.split('/') if p]:
            cur = cur + '/' + p if cur else p
            if cur in self.made:
                continue
            try:
                self.f.mkd(cur)
            except Exception:
                pass
            self.made.add(cur)
    def put(self, local, remote):
        self.mkdirs(posixpath.dirname(remote))
        with open(local, 'rb') as fh:
            self.f.storbinary('STOR ' + remote, fh)
    def close(self):
        try: self.f.quit()
        except Exception: self.f.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--site', required=True)
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--stdin', action='store_true')
    ap.add_argument('files', nargs='*')
    ap.add_argument('--extra', nargs='*', default=[], help='archivos privados que sí se suben (solo en la instalación)')
    a = ap.parse_args()
    files = all_files(a.site) if a.all else list(a.files)
    if a.stdin:
        files += [l.strip() for l in sys.stdin if l.strip() and not l.startswith('docx ')]
    files = [f for f in files if publishable(f) and os.path.isfile(os.path.join(a.site, f))]
    extra = [f for f in a.extra if os.path.isfile(os.path.join(a.site, f))]
    files += extra
    if not files:
        print('Nada que subir.'); return
    # index.json al final: así el sitio nunca apunta a una edición que aún no subió
    files = sorted(set(files), key=lambda f: (f == 'data/index.json', f))
    proto = os.environ.get('DEPLOY_PROTOCOL', 'ftps').lower()
    host, port, user = os.environ['DEPLOY_HOST'], os.environ.get('DEPLOY_PORT'), os.environ['DEPLOY_USER']
    # tolera valores pegados con espacios, "ftp://" o "/" final
    host = re.sub(r'^[a-z]+://', '', host.strip(), flags=re.I).split('/')[0].strip()
    port, user = (port or '').strip() or None, user.strip()
    if proto != 'sftp' and os.environ.get('DEPLOY_REQUIRE_AT') and '@' not in user:
        # cPanel: las cuentas FTP son usuario@dominio; sin @ fallaría el inicio de sesión
        # y varios intentos fallidos bloquean la cuenta, así que no se intenta.
        sys.exit('DEPLOY_USER no tiene @: debe ser el usuario FTP completo, por ejemplo newsrun@vistraadvisors.com')
    fallback = os.environ.get('DEPLOY_HOST_FALLBACK', '').strip()
    if fallback:
        try:
            socket.getaddrinfo(host, None)
        except socket.gaierror:
            print('El servidor FTP no tiene DNS; uso la IP del hosting.')
            host = fallback
    pw, key, base = os.environ.get('DEPLOY_PASSWORD'), os.environ.get('DEPLOY_KEY'), os.environ.get('DEPLOY_DIR', '').strip('/')
    conn = SFTP(host, port, user, pw, key) if proto == 'sftp' else FTP(host, port, user, pw, tls=(proto == 'ftps'))
    try:
        for f in files:
            conn.put(os.path.join(a.site, f), posixpath.join(base, f) if base else f)
            print('subido', f)
    finally:
        conn.close()

if __name__ == '__main__':
    main()
