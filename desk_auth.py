"""Account login and signed session tokens for the Editorial Desk API.

Environment variables:
    DESK_USERNAME       Single account username (or use DESK_USERS)
    DESK_PASSWORD       Single account password (plain text) or
    DESK_PASSWORD_HASH  PBKDF2 hash from: python desk_auth.py hash "your-password"
    DESK_USERS          Optional JSON map of username to password or PBKDF2 hash
    SESSION_SECRET      Random secret that signs login tokens (required)
    SESSION_TTL_HOURS   Token lifetime in hours (default 12)

The api/desk.py Vercel function has a self-contained copy of this logic.
Use this script to make a password hash:
    python desk_auth.py hash "your-password"
"""
import base64, hashlib, hmac, json, os, sys, time

HASH_PREFIX = 'pbkdf2_sha256'
DEFAULT_ITERATIONS = 210000

# Demo account is disabled by default. ALLOW_DEMO_LOGIN=1 enables it for local testing only.
DEMO_USERNAME = 'facilitysupport@assetworks.com'
DEMO_PASSWORD = 'admin'


class AuthError(Exception):
    pass


# --- Encoding helpers ---

def b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def unb64u(text):
    padding = '=' * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


# --- Password hashing ---

def hash_password(password, iterations=DEFAULT_ITERATIONS, salt=None):
    password = str(password or '')
    if not password:
        raise ValueError('Password must not be empty.')
    salt = os.urandom(16) if salt is None else salt
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf8'), salt, int(iterations))
    return '%s$%d$%s$%s' % (HASH_PREFIX, int(iterations), b64u(salt), b64u(digest))


def verify_password(secret, password):
    secret = str(secret or '')
    password = str(password or '')
    if secret.startswith(HASH_PREFIX + '$'):
        try:
            _, iterations, salt_text, digest_text = secret.split('$', 3)
            salt = unb64u(salt_text)
            expected_digest = unb64u(digest_text)
            actual_digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf8'), salt, int(iterations))
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(actual_digest, expected_digest)
    return hmac.compare_digest(password.encode('utf8'), secret.encode('utf8'))


# --- Accounts ---

def load_env_users():
    """Return accounts from environment variables only."""
    users = {}
    raw = os.getenv('DESK_USERS', '').strip()
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            for name, secret in parsed.items():
                name = str(name).strip()
                if name and isinstance(secret, str) and secret.strip():
                    users[name] = secret.strip()
    single_user = os.getenv('DESK_USERNAME', '').strip()
    single_secret = os.getenv('DESK_PASSWORD_HASH', '').strip() or os.getenv('DESK_PASSWORD', '').strip()
    if single_user and single_secret:
        users.setdefault(single_user, single_secret)
    return users


def demo_login_active():
    """The demo account needs ALLOW_DEMO_LOGIN=1 and no real account configured."""
    return os.getenv('ALLOW_DEMO_LOGIN', '').strip() == '1' and not bool(load_env_users())


def load_users():
    """Return {username: secret}. Includes the demo account when no env account is set."""
    users = load_env_users()
    if not users and demo_login_active():
        users[DEMO_USERNAME] = DEMO_PASSWORD
    return users


def auth_configured():
    return bool(load_users())


def verify_login(username, password):
    users = load_users()
    username = str(username or '').strip()
    password = str(password or '')
    if not users or not username or not password:
        return False
    secret = users.get(username)
    if secret is None:
        # Do the same work for a missing user so timing does not show which names exist.
        verify_password(hash_password('not-a-real-password', salt=b'0123456789abcdef'), password)
        return False
    return verify_password(secret, password)


# --- Session tokens ---

def signing_key():
    secret = os.getenv('SESSION_SECRET', '').strip()
    if not secret:
        raise AuthError('SESSION_SECRET must be configured to sign sessions.')
    return hashlib.sha256(secret.encode('utf8')).digest()


def ttl_seconds():
    try:
        hours = float(os.getenv('SESSION_TTL_HOURS', '12') or '12')
    except ValueError:
        hours = 12
    hours = max(0.1, min(hours, 168))
    return int(hours * 3600)


def make_token(username, now=None):
    issued_at = int(time.time() if now is None else now)
    payload = {'sub': str(username), 'iat': issued_at, 'exp': issued_at + ttl_seconds()}
    encoded_payload = b64u(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf8'))
    signature = b64u(hmac.new(signing_key(), encoded_payload.encode('ascii'), hashlib.sha256).digest())
    return encoded_payload + '.' + signature


def verify_token(token, now=None):
    token = str(token or '').strip()
    if not token or '.' not in token:
        raise AuthError('Sign in to use the desk.')
    encoded_payload, signature = token.split('.', 1)
    expected_signature = b64u(hmac.new(signing_key(), encoded_payload.encode('ascii'), hashlib.sha256).digest())
    if not hmac.compare_digest(signature.encode('ascii'), expected_signature.encode('ascii')):
        raise AuthError('Your session is not valid. Sign in again.')
    try:
        payload = json.loads(unb64u(encoded_payload).decode('utf8'))
    except (ValueError, TypeError):
        raise AuthError('Your session is not valid. Sign in again.')
    if not isinstance(payload, dict) or not payload.get('sub'):
        raise AuthError('Your session is not valid. Sign in again.')
    current_time = int(time.time() if now is None else now)
    try:
        expires_at = int(payload.get('exp') or 0)
    except (TypeError, ValueError):
        expires_at = 0
    if expires_at <= current_time:
        raise AuthError('Your session expired. Sign in again.')
    # Calls: desk_auth.py:load_users (line 94)
    if str(payload['sub']) not in load_users():
        raise AuthError('This account is no longer active. Sign in again.')
    return str(payload['sub'])


def authenticate(header):
    """Read an Authorization header and return the signed-in username."""
    value = str(header or '').strip()
    if not value:
        raise AuthError('Sign in to use the desk.')
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        raise AuthError('Sign in to use the desk.')
    return verify_token(parts[1])


# --- CLI ---

def main():
    if len(sys.argv) >= 3 and sys.argv[1] == 'hash':
        print(hash_password(sys.argv[2]))
        return
    print('Usage: python desk_auth.py hash "your-password"')


if __name__ == '__main__':
    main()
