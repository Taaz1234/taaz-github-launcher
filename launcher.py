"""Taaz GitHub Launcher: small, private Docker deployment service."""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LAUNCHER_DATA', ROOT / 'data')).resolve()
BIND = os.environ.get('LAUNCHER_BIND', '127.0.0.1')
PORT = int(os.environ.get('LAUNCHER_PORT', '8070'))
APP_BIND = os.environ.get('LAUNCHER_APP_BIND', BIND)
PUBLIC_HOST = os.environ.get('LAUNCHER_PUBLIC_HOST', BIND)
STATE_LOCK = threading.RLock()
OP_LOCK = threading.Lock()
SESSIONS = {}
ATTEMPTS = {}
STATE = {'apps': {}, 'jobs': []}


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    os.chmod(temp, 0o600)
    temp.replace(path)


def save():
    with STATE_LOCK:
        atomic_json(DATA / 'state.json', STATE)


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    if (DATA / 'state.json').exists():
        STATE.update(json.loads((DATA / 'state.json').read_text(encoding='utf-8')))
    for job in STATE['jobs']:
        if job['status'] in ('queued', 'running'):
            job.update(status='interrupted', error='El servicio se reinició durante la operación. Revisa el estado antes de reintentar.')
    save()


def validate_request(value):
    name = str(value.get('name', '')).strip()
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,39}', name):
        raise ValueError('Nombre: entre 2 y 40 caracteres, minúsculas, números y guiones.')
    repo = str(value.get('repo', '')).strip().rstrip('/')
    if repo.endswith('.git'):
        repo = repo[:-4]
    if not re.fullmatch(r'https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', repo):
        raise ValueError('Introduce la URL HTTPS de un repositorio público de GitHub.')
    if repo.rsplit('/', 1)[1] in ('.', '..'):
        raise ValueError('Repositorio no válido.')
    ref = str(value.get('ref', 'HEAD')).strip() or 'HEAD'
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]{0,149}', ref) or '..' in ref:
        raise ValueError('Rama o etiqueta no válida.')
    try:
        port = int(value.get('container_port', 8000))
    except (ValueError, TypeError):
        raise ValueError('Puerto interno no válido.')
    if not 1 <= port <= 65535:
        raise ValueError('Puerto interno fuera de rango.')
    path = str(value.get('health_path', '/')).strip()
    if not re.fullmatch(r'/[A-Za-z0-9_./-]*', path):
        raise ValueError('La ruta de comprobación debe ser una ruta HTTP, por ejemplo /health.')
    env = value.get('env', {})
    if not isinstance(env, dict) or len(env) > 50:
        raise ValueError('Máximo 50 variables de entorno.')
    for key, val in env.items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,99}', key) or not isinstance(val, str) or len(val) > 4096 or '\x00' in val:
            raise ValueError('Variable de entorno no válida.')
    return dict(name=name, repo=repo, ref=ref, container_port=port, health_path=path, env=env)


def log(job, text):
    with STATE_LOCK:
        job['log'] = (job.get('log', '') + text + '\n')[-16000:]
        save()


def run(args, job, timeout=600, cwd=None):
    # No shell, no inherited Git credentials, no interactive prompts.
    env = os.environ.copy()
    env.update(GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
    try:
        result = subprocess.run(args, cwd=cwd, env=env, text=True, errors='replace',
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError('La operación superó el tiempo máximo.')
    # Build/application output can contain secrets: keep it out of the web history.
    if result.returncode:
        raise RuntimeError(f'{args[0]} {args[1]} terminó con código {result.returncode}. Comprueba Dockerfile, rama y conectividad.')
    return result.stdout.strip()


def allocate_port():
    used = {app['host_port'] for app in STATE['apps'].values()}
    for port in range(18000, 19000):
        if port in used:
            continue
        with socket.socket() as sock:
            try:
                sock.bind((APP_BIND, port))
                return port
            except OSError:
                pass
    raise RuntimeError('No quedan puertos libres entre 18000 y 18999.')


def compose_path(app, release):
    return DATA / 'apps' / app['name'] / 'releases' / release['id'] / 'compose.json'


def compose(app, release, args, job):
    return run(['docker', 'compose', '-p', 'tgl-' + app['name'], '-f', str(compose_path(app, release))] + args, job)


def create_compose(app, release):
    service = {
        'image': release['image'], 'pull_policy': 'never', 'restart': 'unless-stopped',
        'ports': [f"{APP_BIND}:{app['host_port']}:{app['container_port']}"],
        'environment': {k: v.replace('$', '$$') for k, v in app['env'].items()},
        'volumes': ['app-data:/data'], 'security_opt': ['no-new-privileges:true'],
        'cap_drop': ['ALL'], 'pids_limit': 256, 'mem_limit': '1g', 'cpus': 2.0,
        'logging': {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}},
        'labels': {'com.centurylinklabs.watchtower.enable': 'false', 'taaz.launcher': 'true'},
    }
    atomic_json(compose_path(app, release), {'services': {'app': service}, 'volumes': {'app-data': {'name': 'tgl-' + app['name'] + '-data'}}})


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_ok(app):
    try:
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(f"http://{APP_BIND}:{app['host_port']}{app['health_path']}", timeout=3) as response:
            return 200 <= response.status < 300
    except Exception:
        return False


def wait_healthy(app, release, job, seconds=90):
    deadline = time.monotonic() + seconds
    good = 0
    while time.monotonic() < deadline:
        good = good + 1 if http_ok(app) else 0
        if good >= 3:
            ids = compose(app, release, ['ps', '-q', '--status', 'running'], job)
            if ids:
                return
        time.sleep(2)
    raise RuntimeError('La aplicación no ha respondido correctamente a tres comprobaciones HTTP consecutivas.')


def deploy(app, job):
    release_id = time.strftime('%Y%m%d%H%M%S', time.gmtime()) + '-' + secrets.token_hex(3)
    directory = DATA / 'apps' / app['name'] / 'releases' / release_id
    source = directory / 'source'
    directory.mkdir(parents=True)
    log(job, 'Descargando el repositorio público de GitHub…')
    run(['git', 'init', '-q', str(source)], job)
    run(['git', '-C', str(source), '-c', 'http.followRedirects=false', 'fetch', '--depth=1', app['repo'] + '.git', app['ref']], job, timeout=180)
    commit = run(['git', '-C', str(source), 'rev-parse', 'FETCH_HEAD'], job)
    run(['git', '-C', str(source), 'checkout', '--detach', 'FETCH_HEAD'], job)
    dockerfile = source / 'Dockerfile'
    if not dockerfile.is_file() or dockerfile.is_symlink():
        raise RuntimeError('El repositorio necesita un Dockerfile normal en su raíz. Consulta la plantilla incluida.')
    release = {'id': release_id, 'commit': commit, 'created': now(), 'image': f"taaz-launcher/{app['name']}:{release_id}"}
    log(job, 'Construyendo imagen para el commit ' + commit[:12] + '…')
    run(['docker', 'build', '--label', 'taaz.launcher=true', '-t', release['image'], str(source)], job, timeout=900)
    create_compose(app, release)
    previous = app.get('current')
    log(job, 'Arrancando con Docker Compose y comprobando HTTP…')
    try:
        compose(app, release, ['up', '-d', '--no-build', '--pull', 'never', '--remove-orphans'], job)
        wait_healthy(app, release, job)
    except Exception as original:
        log(job, 'El despliegue no ha superado la comprobación.')
        if previous:
            log(job, 'Recuperando la imagen anterior…')
            try:
                compose(app, previous, ['up', '-d', '--no-build', '--pull', 'never', '--remove-orphans'], job)
                wait_healthy(app, previous, job)
                log(job, 'Versión anterior recuperada y comprobada.')
            except Exception as restore:
                raise RuntimeError('Falló el despliegue y también la recuperación. Revisa la aplicación en Docker.') from restore
        else:
            compose(app, release, ['down'], job)
        raise original
    with STATE_LOCK:
        app['previous'] = previous
        app['current'] = release
        app['releases'] = (app.get('releases', []) + [release])[-30:]
        save()
    log(job, 'Despliegue verificado. Datos persistentes en el volumen ' + 'tgl-' + app['name'] + '-data.')


def rollback(app, job):
    previous, current = app.get('previous'), app.get('current')
    if not previous or not current:
        raise ValueError('Todavía no hay una versión anterior.')
    log(job, 'Recuperando versión ' + previous['commit'][:12] + '…')
    try:
        compose(app, previous, ['up', '-d', '--no-build', '--pull', 'never'], job)
        wait_healthy(app, previous, job)
    except Exception:
        compose(app, current, ['up', '-d', '--no-build', '--pull', 'never'], job)
        wait_healthy(app, current, job)
        raise RuntimeError('La versión anterior falló; se ha recuperado la versión de partida.')
    with STATE_LOCK:
        app['current'], app['previous'] = previous, current
        save()
    log(job, 'Versión anterior verificada. El volumen de datos se conserva.')


def worker(app, job, action):
    try:
        job['status'] = 'running'
        save()
        (rollback if action == 'rollback' else deploy)(app, job)
        job['status'] = 'success'
    except Exception as error:
        job.update(status='failed', error=str(error))
        log(job, str(error))
    finally:
        job['finished'] = now()
        save()
        OP_LOCK.release()


def submit(action, payload):
    if not OP_LOCK.acquire(blocking=False):
        raise ValueError('Ya hay una operación en curso. Espera a que termine.')
    try:
        with STATE_LOCK:
            if action == 'deploy':
                app = validate_request(payload)
                if app['name'] in STATE['apps']:
                    raise ValueError('Ese nombre ya existe. Usa Actualizar en su tarjeta.')
                app.update(host_port=allocate_port(), created=now(), current=None, previous=None, releases=[])
                STATE['apps'][app['name']] = app
            else:
                app = STATE['apps'].get(payload.get('name'))
                if not app:
                    raise ValueError('Aplicación no encontrada.')
                if action == 'rollback' and not app.get('previous'):
                    raise ValueError('No existe una versión anterior.')
            job = {'id': secrets.token_hex(8), 'name': app['name'], 'action': action, 'created': now(), 'status': 'queued', 'log': ''}
            STATE['jobs'] = (STATE['jobs'] + [job])[-50:]
            save()
        threading.Thread(target=worker, args=(app, job, action), daemon=True).start()
        return job['id']
    except Exception:
        OP_LOCK.release()
        raise


def snapshot():
    with STATE_LOCK:
        state = json.loads(json.dumps(STATE))
    for app in state['apps'].values():
        app.pop('env', None)
        app['url'] = f"http://{PUBLIC_HOST}:{app['host_port']}"
        app['healthy'] = http_ok(app) if app.get('current') else False
    state['busy'] = OP_LOCK.locked()
    state['disk_free_gb'] = round(shutil.disk_usage(DATA).free / 1024**3, 1)
    return state


def password_matches(password):
    config = json.loads((DATA / 'auth.json').read_text())
    calculated = hashlib.scrypt(password.encode(), salt=bytes.fromhex(config['salt']), n=16384, r=8, p=1).hex()
    return hmac.compare_digest(calculated, config['hash'])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def reply(self, status, value, content_type='application/json', cookie=None):
        body = json.dumps(value, ensure_ascii=False).encode() if content_type == 'application/json' else value
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(body)

    def trusted_host(self):
        return self.headers.get('Host', '') in {f'{host}:{PORT}' for host in (BIND, PUBLIC_HOST, '127.0.0.1', 'localhost')}

    def session(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
            token = cookie['session'].value
        except Exception:
            return None
        with STATE_LOCK:
            item = SESSIONS.get(token)
            if item and item['expires'] > time.time():
                return item
        return None

    def do_GET(self):
        if not self.trusted_host():
            return self.reply(403, {'error': 'Host no permitido.'})
        path = urlsplit(self.path).path
        assets = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8')}
        if path in assets:
            file, mime = assets[path]
            return self.reply(200, (ROOT / 'static' / file).read_bytes(), mime)
        if path == '/health':
            return self.reply(200, {'status': 'ok'})
        session = self.session()
        if not session:
            return self.reply(401, {'error': 'Inicia sesión.'})
        if path == '/api/state':
            return self.reply(200, dict(snapshot(), csrf=session['csrf']))
        return self.reply(404, {'error': 'No encontrado.'})

    def do_POST(self):
        origin = self.headers.get('Origin', '')
        if not self.trusted_host() or origin != 'http://' + self.headers.get('Host', ''):
            return self.reply(403, {'error': 'Origen no permitido.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 32768:
                raise ValueError('Petición demasiado grande o vacía.')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('Se esperaba un objeto JSON.')
            if self.path == '/api/login':
                key = self.client_address[0]
                with STATE_LOCK:
                    ATTEMPTS[key] = [t for t in ATTEMPTS.get(key, []) if t > time.time() - 300]
                    if len(ATTEMPTS[key]) >= 10:
                        return self.reply(429, {'error': 'Demasiados intentos. Espera cinco minutos.'})
                    ATTEMPTS[key].append(time.time())
                password = payload.get('password', '')
                if not isinstance(password, str) or len(password) > 1024 or not password_matches(password):
                    return self.reply(401, {'error': 'Contraseña incorrecta.'})
                token = secrets.token_urlsafe(32)
                with STATE_LOCK:
                    for old in list(SESSIONS):
                        if SESSIONS[old]['expires'] <= time.time():
                            del SESSIONS[old]
                    SESSIONS[token] = {'expires': time.time() + 28800, 'csrf': secrets.token_urlsafe(24)}
                    ATTEMPTS.pop(key, None)
                return self.reply(200, {'ok': True}, cookie=f'session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800')
            session = self.session()
            if not session:
                return self.reply(401, {'error': 'Inicia sesión.'})
            if not hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), session['csrf']):
                return self.reply(403, {'error': 'Sesión caducada. Recarga la página.'})
            if self.path == '/api/logout':
                with STATE_LOCK:
                    for token, value in list(SESSIONS.items()):
                        if value is session:
                            del SESSIONS[token]
                return self.reply(200, {'ok': True}, cookie='session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
            action = self.path.removeprefix('/api/')
            if action not in ('deploy', 'update', 'rollback'):
                return self.reply(404, {'error': 'Acción desconocida.'})
            return self.reply(202, {'job': submit(action, payload)})
        except (ValueError, TypeError) as error:
            return self.reply(400, {'error': str(error)})
        except Exception:
            return self.reply(500, {'error': 'Error interno. Consulta el servicio github-launcher.'})


def main():
    ipaddress.ip_address(BIND)
    ipaddress.ip_address(APP_BIND)
    init()
    if not (DATA / 'auth.json').is_file():
        raise SystemExit('Ejecuta primero setup.py para crear la contraseña.')
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    print(f'GitHub Launcher escuchando en {BIND}:{PORT}', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
