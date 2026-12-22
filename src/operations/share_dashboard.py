"""Share the local dashboard on demand through Cloudflare or a fixed ngrok URL."""
import argparse
from contextlib import contextmanager
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import requests

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def locked(root):
    folder = Path(root) / '.local_share'
    folder.mkdir(exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    with (folder / 'control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def read_json(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def write_private(path, value):
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
    tmp.chmod(0o600)
    tmp.replace(path)


def load(folder):
    return read_json(folder / 'state.json')


def save(folder, state):
    write_private(folder / 'state.json', state)


def matches(item):
    if not item or not isinstance(item.get('pid'), int) or item['pid'] <= 0:
        return False
    result = subprocess.run(['ps', '-p', str(item['pid']), '-o', 'command='],
                            capture_output=True, text=True, check=False)
    try:
        return (result.returncode == 0 and item['marker'] in result.stdout
                and os.getpgid(item['pid']) == item['pid'])
    except ProcessLookupError:
        return False


def healthy(url):
    try:
        return requests.get(url + '/_stcore/health', timeout=2).status_code == 200
    except requests.RequestException:
        return False


def spawn(command, log, marker):
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        child = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
    return {'pid': child.pid, 'marker': marker}


def terminate(item):
    if matches(item):
        try:
            os.killpg(item['pid'], signal.SIGTERM)
        except ProcessLookupError:
            pass


def setup_ngrok(root=ROOT, *, token):
    """Store the token locally; never place it in arguments, output or shared state."""
    token = token.strip()
    if not token or any(c.isspace() for c in token):
        raise ValueError('Authtoken vuoto o non valido')
    root = Path(root)
    binary = root / '.tools/ngrok'
    if not binary.is_file():
        raise ValueError('ngrok mancante: consultare SHARING.md')
    with locked(root) as folder:
        config = folder / 'ngrok.yml'
        previous = read_json(config) if config.exists() else None
        value = {'version': '3', 'agent': {
            'authtoken': token, 'web_addr': 'false', 'inspect_db_size': -1,
            'remote_management': False, 'update_check': False}}
        # JSON is a YAML subset accepted by ngrok, avoiding a new dependency.
        write_private(config, value)
        check = subprocess.run([str(binary), 'config', 'check', '--config', str(config)],
                               capture_output=True, text=True, timeout=15)
        if check.returncode:
            if previous is None:
                config.unlink()
            else:
                write_private(config, previous)
            raise ValueError('Configurazione ngrok non valida; nessun dato riservato stampato')
        settings = read_json(folder / 'settings.json')
        settings['provider'] = 'ngrok'
        write_private(folder / 'settings.json', settings)


def tunnel_command(root, folder, local, provider, emails):
    binary = root / '.tools' / ('ngrok' if provider == 'ngrok' else 'cloudflared')
    if not binary.is_file():
        raise ValueError(f'{binary.name} mancante: consultare SHARING.md')
    if provider == 'ngrok':
        config = folder / 'ngrok.yml'
        if not config.is_file():
            raise ValueError('Collega prima l’account: python -m src.operations.share_dashboard setup-ngrok')
        command = [str(binary), 'http', local, '--config', str(config),
                   '--inspect=false', '--log=stdout', '--log-format=json']
    else:
        command = [str(binary), 'tunnel', '--no-autoupdate', '--url', local]
        for email in emails:
            command.extend(['--allowed-mail', email])
    return command, str(binary)


def ready_url(provider, log):
    if provider == 'cloudflare':
        found = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log)
        return found.group(0) if found and 'Registered tunnel connection' in log else None
    for line in log.splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        url = entry.get('url', '')
        if (entry.get('msg') in ('started tunnel', 'started endpoint')
                and isinstance(url, str)
                and re.fullmatch(r'https://[a-z0-9-]+\.ngrok-free\.(?:app|dev)', url)):
            return url
    return None


def start(root=ROOT, port=8513, *, emails=(), public=False, provider=None):
    emails = sorted(set(e.strip().lower() for e in emails))
    if public and emails:
        raise ValueError('Scegliere accesso pubblico oppure email autorizzate')
    if (not public and not emails) or any(not re.fullmatch(
            r'[A-Za-z0-9.!#$%&+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', e) for e in emails):
        raise ValueError('Scegliere --public oppure indirizzi email validi')
    root = Path(root)
    with locked(root) as folder:
        settings = read_json(folder / 'settings.json')
        provider = provider or settings.get('provider', 'cloudflare')
        if provider not in ('cloudflare', 'ngrok'):
            raise ValueError('Servizio di condivisione non valido')
        if provider == 'ngrok' and not public:
            raise ValueError('ngrok richiede --public; per i codici email usare --provider cloudflare')
        local = f'http://127.0.0.1:{port}'
        # Check prerequisites before interrupting an already running share.
        command, marker = tunnel_command(root, folder, local, provider, emails)
        state = load(folder)
        if (state.get('local_url') == local and matches(state.get('tunnel')) and healthy(local)
                and state.get('allowed_emails') == emails and state.get('public', False) == public
                and state.get('provider', 'cloudflare') == provider):
            return state
        terminate(state.get('tunnel'))
        owned = state.get('app') if matches(state.get('app')) else None
        state = {'local_url': local, 'app': owned, 'tunnel': None, 'url': None,
                 'allowed_emails': emails, 'public': public, 'provider': provider}
        save(folder, state)
        created_app = False
        try:
            if not healthy(local):
                app = str(root / 'app.py')
                state['app'] = spawn([sys.executable, '-m', 'streamlit', 'run', app,
                    '--server.address', '127.0.0.1', '--server.port', str(port),
                    '--server.headless', 'true', '--browser.gatherUsageStats', 'false'], folder / 'app.log', app)
                created_app = True
                save(folder, state)
                for _ in range(60):
                    if healthy(local):
                        break
                    if not matches(state['app']):
                        raise RuntimeError('Avvio del sito fallito: vedere .local_share/app.log')
                    time.sleep(.25)
                if not healthy(local):
                    raise RuntimeError('Il sito locale non risponde')
            state['tunnel'] = spawn(command, folder / 'tunnel.log', marker)
            save(folder, state)
            for _ in range(180):
                log = (folder / 'tunnel.log').read_text(errors='replace')
                if not matches(state['tunnel']):
                    codes = sorted(set(re.findall(r'ERR_NGROK_\d+', log)))
                    suffix = ' (' + ', '.join(codes) + ')' if codes else ''
                    raise RuntimeError('Tunnel non avviato' + suffix + ': vedere .local_share/tunnel.log')
                url = ready_url(provider, log)
                if url:
                    if provider == 'ngrok':
                        expected = settings.get('ngrok_url')
                        if expected and expected != url:
                            raise RuntimeError('L’account ngrok restituisce un indirizzo diverso da quello salvato. Verificare l’account prima di condividere.')
                        settings.update(provider='ngrok', ngrok_url=url)
                        write_private(folder / 'settings.json', settings)
                    state['url'] = url
                    save(folder, state)
                    return state
                time.sleep(.25)
            raise RuntimeError('Collegamento esterno non pronto: vedere .local_share/tunnel.log')
        except BaseException:
            terminate(state.get('tunnel'))
            if created_app:
                terminate(state.get('app'))
                state['app'] = None
            state.update(tunnel=None, url=None)
            save(folder, state)
            raise


def stop(root=ROOT):
    with locked(root) as folder:
        state = load(folder)
        terminate(state.get('tunnel'))
        terminate(state.get('app'))
        save(folder, {})
        # settings.json retains the fixed URL and provider for the next start.


def status(root=ROOT):
    with locked(root) as folder:
        state = load(folder)
        active = bool(matches(state.get('tunnel')) and state.get('url') and healthy(state['local_url']))
        settings = read_json(folder / 'settings.json')
        return {**state, 'active': active, 'fixed_url': settings.get('ngrok_url')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'stop', 'status', 'setup-ngrok'))
    access = parser.add_mutually_exclusive_group()
    access.add_argument('--email', action='append')
    access.add_argument('--public', action='store_true', help='Accessibile a chiunque abbia il link')
    parser.add_argument('--provider', choices=('cloudflare', 'ngrok'))
    args = parser.parse_args()
    if args.action == 'start' and not (args.email or args.public):
        parser.error('Per avviare scegliere --email oppure esplicitamente --public')
    try:
        if args.action == 'setup-ngrok':
            if not sys.stdin.isatty():
                raise ValueError('Esegui setup-ngrok nel tuo terminale per inserire il token in modo riservato')
            setup_ngrok(token=getpass.getpass('Incolla il tuo authtoken ngrok (non sarà visibile): '))
            print('Account configurato localmente. Avvia con: python -m src.operations.share_dashboard start --public')
            return 0
        if args.action == 'stop':
            stop()
            print('Condivisione spenta. L’indirizzo fisso ngrok rimane salvato.')
            return 0
        state = start(emails=args.email or (), public=args.public, provider=args.provider) if args.action == 'start' else status()
        if state.get('url') and (args.action == 'start' or state.get('active')):
            label = 'Link fisso:' if state.get('provider') == 'ngrok' else 'Link temporaneo:'
            print(label, state['url'])
            print('Accesso pubblico: chiunque abbia il link può aprire il sito.' if state.get('public') else 'Accesso protetto tramite codice email Cloudflare.')
            print('Il Mac deve restare acceso e connesso, senza sospensione.')
        else:
            print('Condivisione non attiva.')
            if state.get('fixed_url'):
                print('Indirizzo fisso da riattivare:', state['fixed_url'])
        return 0
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
