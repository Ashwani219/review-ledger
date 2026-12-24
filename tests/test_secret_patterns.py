"""Credential formats that the secret filter refuses before sending and redacts from output.

Every value here is fake and built from repeated characters at run time, so this file itself
passes the filter (see ``test_tracked_files_raise_nothing``).
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import time
from pathlib import Path

import pytest

from review_ledger import brief
from review_ledger._security import SecretFilter
from review_ledger.providers import PROVIDERS, BriefError

MARK = "[REDACTED]"
ROOT = Path(__file__).resolve().parents[1]


def fake(prefix: str, body: str, times: int) -> str:
    """A fake credential: a known prefix and a repeated body."""
    return prefix + body * times


ANTHROPIC = fake("sk-" + "ant-", "Ab1-", 10)
OPENAI = fake("sk-" + "proj-", "Ab1_", 12)
OPENAI_LEGACY = fake("sk-", "Ab1", 16)
SLACK = "xox" + "b-" + "1" * 11 + "-" + "2" * 12 + "-" + "Ab" * 12
SLACK_HOOK = "https://hooks.slack" + ".com/services/T" + "A1" * 4 + "/B" + "B2" * 4 + "/" + "Cd" * 12
STRIPE = fake("sk" + "_live_", "Ab1", 10)
STRIPE_WEBHOOK = fake("wh" + "sec_", "Ab1", 10)
GITLAB = fake("gl" + "pat-", "Ab1", 8)
HUGGINGFACE = fake("hf" + "_", "Ab", 17)
PYPI = fake("pypi-" + "AgE", "Ab1", 20)
NPM = fake("npm" + "_", "Ab1", 12)
GOOGLE_OAUTH = fake("GOC" + "SPX-", "Ab1", 10)
JWT = ".".join(["ey" + "J" + "hb" * 8, "ey" + "J" + "zd" * 8, "Ab1" * 8])
AWS_SECRET = "Ab1/" * 10
DOTENV_VALUE = "Ab1" * 10
AWS_TEMPORARY = "AS" + "IA" + "A1" * 8
SLACK_APP = "xa" + "pp-1-" + "A1" * 5 + "-" + "1" * 12 + "-" + "Ab1" * 8
SENDGRID = "S" + "G." + "Ab1" * 8 + "." + "Cd2" * 15


@pytest.mark.parametrize(
    ("line", "secret", "rule"),
    [
        (f"ANTHROPIC_API_KEY={ANTHROPIC}", ANTHROPIC, "Anthropic key pattern"),
        (f"key: {OPENAI}", OPENAI, "OpenAI key pattern"),
        (f"client = OpenAI({OPENAI_LEGACY!r})", OPENAI_LEGACY, "OpenAI key pattern"),
        (f"SLACK_BOT={SLACK}", SLACK, "Slack token pattern"),
        (f"webhook: {SLACK_HOOK}", SLACK_HOOK, "Slack token pattern"),
        (f"stripe.api = {STRIPE}", STRIPE, "Stripe key pattern"),
        (f"endpoint_secret = '{STRIPE_WEBHOOK}'", STRIPE_WEBHOOK, "Stripe key pattern"),
        (f"git clone https://oauth2:{GITLAB}@gitlab.example/repo.git", GITLAB, "GitLab token pattern"),
        (f"huggingface-cli login --token {HUGGINGFACE}", HUGGINGFACE, "Hugging Face token pattern"),
        (f"[pypi]\nusername = __token__\npassword = {PYPI}\n", PYPI, "PyPI token pattern"),
        (f"//registry.npmjs.org/:_authToken={NPM}", NPM, "npm token pattern"),
        (f'"client_secret_x": "{GOOGLE_OAUTH}"', GOOGLE_OAUTH, "Google OAuth client secret pattern"),
        (f"Cookie: session={JWT}; Path=/", JWT, "JSON Web Token pattern"),
        (f"curl -H 'Authorization: Bearer {DOTENV_VALUE}'", DOTENV_VALUE, "authorization header"),
        (f"aws_secret_access_key = {AWS_SECRET}", AWS_SECRET, "credential assignment"),
        (f"export API_KEY={DOTENV_VALUE}", DOTENV_VALUE, "credential assignment"),
        (f"DATABASE_PASSWORD={DOTENV_VALUE}  # prod", DOTENV_VALUE, "credential assignment"),
        (f"service:\n  api_key: {DOTENV_VALUE}\n", DOTENV_VALUE, "credential assignment"),
        (f"auth:\n  token: {DOTENV_VALUE}\n", DOTENV_VALUE, "credential assignment"),
        (f"GET /v1/rates?api_key={DOTENV_VALUE}&format=json", DOTENV_VALUE, "credential assignment"),
        ("DATABASE_URL=postgres://app:" + "Zq9" * 4 + "@db.internal/app", "Zq9" * 4, "password in a URL"),
        ("redis://default:" + "s3cr" * 3 + "@cache:6379/0", "s3cr" * 3, "password in a URL"),
        ("redis://:" + "s3cr" * 3 + "@cache:6379/0", "s3cr" * 3, "password in a URL"),
        ("postgres://app:%21" + "Zq9" * 3 + "@db/x", "%21" + "Zq9" * 3, "password in a URL"),
        # Quoted values under the generic names (JSON, TOML, Django settings, .env with quotes).
        (f'{{"password": "{DOTENV_VALUE}"}}', DOTENV_VALUE, "credential assignment"),
        (f"token: '{DOTENV_VALUE}'", DOTENV_VALUE, "credential assignment"),
        (f'SECRET_KEY = "{DOTENV_VALUE}"', DOTENV_VALUE, "credential assignment"),
        (f"DB_PASSWORD='{DOTENV_VALUE}'", DOTENV_VALUE, "credential assignment"),
        (f'[db]\npassword = "{DOTENV_VALUE}"\n', DOTENV_VALUE, "credential assignment"),
        (f"GPG_PASSPHRASE={DOTENV_VALUE}", DOTENV_VALUE, "credential assignment"),
        # Base64 keys can start with "/"; only a path whose parts are all names is allowed.
        ("AWS_SECRET_ACCESS_KEY=/" + "Ab1+" * 9 + "x", "/" + "Ab1+" * 9 + "x", "credential assignment"),
        ("password=/Ab1/Cd2/" + "Ef3" * 6, "/Ab1/Cd2/" + "Ef3" * 6, "credential assignment"),
        (f"AWS_ACCESS_KEY_ID={AWS_TEMPORARY}", AWS_TEMPORARY, "AWS access key pattern"),
        (f"SLACK_APP_TOKEN={SLACK_APP}", SLACK_APP, "Slack token pattern"),
        (f"sendgrid.api = {SENDGRID}", SENDGRID, "SendGrid key pattern"),
    ],
)
def test_common_formats_are_refused_and_redacted(line, secret, rule):
    secrets = SecretFilter({})
    with pytest.raises(BriefError, match=re.escape(f"({rule})")) as exc:
        secrets.check(line, source="config/settings.env")
    assert secret not in str(exc.value)
    cleaned = secrets.text(line)
    assert MARK in cleaned
    assert secret not in cleaned
    assert secrets.clean({"note": [line]}) == {"note": [cleaned]}


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        (f"export API_KEY={DOTENV_VALUE}", "export API_KEY="),
        ("postgres://app:" + "Zq9" * 4 + "@db.internal/app", "postgres://app:"),
    ],
)
def test_name_and_host_stay_readable_when_the_value_is_redacted(line, kept):
    cleaned = SecretFilter({}).text(line)
    assert cleaned.startswith(kept + MARK)
    assert "db.internal" in cleaned or "API_KEY" in cleaned


@pytest.mark.parametrize(
    "line",
    [
        # Code that names a credential without holding one.
        'api_key = os.environ["OPENAI_API_KEY"]',
        "api_key = settings.provider_api_key_value2",
        "token = self.fetch_access_token_from_cache()",
        "password: ${{ secrets.PYPI_PASSWORD }}",
        "PASSWORD=${DATABASE_PASSWORD_FROM_THE_VAULT}",
        "next_page_token = response.next_page_token",
        "max_tokens = 100000000000000000000",
        'headers = {"Authorization": f"Bearer {key}"}',
        "Authorization: Bearer <token>",
        # Placeholders and prose.
        'OPENAI_API_KEY="sk-..."',
        "sk-loading-spinner-container-wrapper-element",
        "the class task-runner-sk-alignment-helper-function",
        "hf_hub_download_and_cache_everything",
        "secret: see the vault entry named payments",
        "postgres://user:password@localhost/db",
        "https://username:password@example.com/",
        "mysql://root:${MYSQL_ROOT_PASSWORD}@db/app",
        "postgres://app:%s@db/app",
        "postgres://app:%(password)s@db/app",
        "password=/run/secrets/db_password_v2",
        "password=/run/secrets/DB_PASSWORD_2",
        'SECRET_KEY = "/run/secrets/django_secret_key_v2"',
        '"password": "settings.database_password_value2"',
        "token: 'response.next_page_token_v2'",
        "postgres://app:...@db/app",
        "amqp://guest:guest@localhost//",
        "redis://:password@localhost:6379",
        "smtp://mail:<password>@smtp.example.com",
        "ssh://git@github.com:22/org/repo.git",
        "git@github.com:org/repo.git",
        "http://localhost:8080/health",
        "http://[::1]:8080/",
        "xoxb-not-a-token",
        "eyJ.eyJ.sig",
        "npm_config_cache=/tmp/npm-cache",
    ],
)
def test_look_alikes_are_left_alone(line):
    secrets = SecretFilter({})
    secrets.check(line)
    assert secrets.text(line) == line


@pytest.mark.parametrize(
    "line",
    [
        "password=/" + "0/" * 20000 + "!",
        "password=/" + "0/" * 20000 + "Ab1+",
        "password=/" + "a_" * 50000 + "A",
        # Every name starts inside the value of the one before it.
        "password=" * 30000 + "!",
        "token=" * 40000 + "!",
        "xpassword=" * 30000 + "!",
        # The same, with a run that ends where a value may end.
        "password=" * 30000,
        "password=" * 30000 + "1",
        "token=" * 40000 + "\n",
        "/token=" * 40000 + "1",
        "a_b/token=" * 30000 + " ",
    ],
)
def test_long_path_like_values_are_checked_in_linear_time(line):
    started = time.monotonic()
    secrets = SecretFilter({})
    with contextlib.suppress(BriefError):
        secrets.check(line)
    secrets.text(line)
    assert time.monotonic() - started < 5


def test_a_name_inside_a_value_that_does_not_count_is_still_checked():
    # The first value is a name path and does not count; the second name lies inside it.
    line = "token=settings.a_b_capi_key :" + DOTENV_VALUE
    secrets = SecretFilter({})
    with pytest.raises(BriefError, match=re.escape("(credential assignment)")):
        secrets.check(line)
    assert secrets.text(line) == "token=settings.a_b_capi_key :" + MARK


def test_a_real_token_after_a_name_that_does_not_count_is_still_caught():
    # The bare assignment does not count (no digit), but the GitHub token inside it does.
    line = "password = gh" + "p_" + "a" * 36
    secrets = SecretFilter({})
    with pytest.raises(BriefError, match=re.escape("(GitHub token pattern)")):
        secrets.check(line)
    assert secrets.text(line) == "password = " + MARK


@pytest.mark.parametrize("name", sorted(PROVIDERS))
def test_every_registered_provider_key_is_redacted_from_errors(name, capsys):
    env_name = PROVIDERS[name].api_key_env
    key = "q" * 40
    brief.report_error(f"provider said: bad key {key}", environ={env_name: key})
    err = capsys.readouterr().err
    assert key not in err
    assert MARK in err


def test_tracked_files_raise_nothing():
    """The new patterns must not refuse this repository's own sources, examples or records."""
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=False
    )
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    secrets = SecretFilter({})
    # The changelog quotes a long placeholder on purpose, to show that it is refused.
    allowed = {("CHANGELOG.md", "credential assignment")}
    hits = set()
    for rel in filter(None, listed.stdout.decode().split("\0")):
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            try:
                secrets.check(line)
            except BriefError as exc:
                hits.add((rel, str(exc).rsplit("(", 1)[-1].rstrip(")")))
    assert hits <= allowed
