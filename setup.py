"""Generate private authentication data without printing the password."""
import hashlib
import os
import secrets
from launcher import DATA, atomic_json

if __name__ == '__main__':
    DATA.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    if (DATA / 'auth.json').exists():
        raise SystemExit('La autenticación ya existe; no se ha cambiado.')
    password = secrets.token_urlsafe(24)
    salt = secrets.token_bytes(16)
    atomic_json(DATA / 'auth.json', {'salt': salt.hex(), 'hash': hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()})
    path = DATA / 'initial-password.txt'
    path.write_text(password + '\n')
    os.chmod(path, 0o600)
    print('Contraseña creada en data/initial-password.txt (permisos 600).')
