"""Operator-only, same-schema code release and automatic code-only rollback.

No database migration, restore, production credential export, registry pull,
or cloud provisioning. Refuse unverified compatibility, stale backup,
changed compose configuration or changed migration ledger.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
DIGEST = re.compile(r"[0-9a-f]{64}")


class ReleaseGuardError(RuntimeError):
    pass


def verified_receipt(path, previous, candidate):
    """Explicit operator evidence, not a generated compatibility assertion."""
    p = Path(path)
    if not p.is_absolute():
        raise ReleaseGuardError("compatibility receipt must be absolute")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 8192):
            raise ReleaseGuardError("compatibility receipt must be a private operator-owned file")
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ReleaseGuardError("oversized compatibility receipt")
    receipt = json.loads(raw)
    if (not isinstance(receipt, dict) or set(receipt) != {
            "previous_image", "candidate_image", "migration_fingerprint",
            "isolated_contract_verified", "backward_compatible_writes"}
            or receipt["previous_image"] != previous or receipt["candidate_image"] != candidate
            or receipt["isolated_contract_verified"] is not True
            or receipt["backward_compatible_writes"] is not True
            or not isinstance(receipt["migration_fingerprint"], str)
            or not DIGEST.fullmatch(receipt["migration_fingerprint"])):
        raise ReleaseGuardError("missing exact same-schema read/write compatibility evidence")
    return receipt["migration_fingerprint"]


def release(host, previous, candidate, expected_fingerprint):
    """One bounded candidate attempt and one compatible rollback attempt."""
    if not IMAGE.fullmatch(previous) or not IMAGE.fullmatch(candidate) or previous == candidate:
        raise ReleaseGuardError("expected two distinct exact local image IDs")
    if not DIGEST.fullmatch(expected_fingerprint):
        raise ReleaseGuardError("invalid migration fingerprint")
    host.preflight(previous, candidate, expected_fingerprint)
    baseline = host.ledger()
    if not DIGEST.fullmatch(baseline):
        raise ReleaseGuardError("migration ledger fingerprint unavailable")
    if not host.health(previous):
        raise ReleaseGuardError("running version is not ready; refusing release")
    try:
        host.switch(candidate)
        healthy = host.health(candidate)
    except Exception:
        healthy = False
    # A changed or unreadable schema forbids automatic rollback. Never apply or
    # reverse migrations, and never present a changed-ledger release as success.
    try:
        current_ledger = host.ledger()
    except Exception:
        raise ReleaseGuardError("migration ledger unreadable; automatic rollback forbidden; operator recovery required") from None
    if current_ledger != baseline:
        raise ReleaseGuardError("migration ledger changed; automatic rollback forbidden; operator recovery required")
    if healthy:
        return "candidate_ready"
    try:
        host.switch(previous)
        restored = host.health(previous)
        unchanged = host.ledger() == baseline
    except Exception:
        raise ReleaseGuardError("previous version could not be verified after rollback; operator recovery required") from None
    if not restored or not unchanged:
        raise ReleaseGuardError("previous version/ledger not ready after rollback; operator recovery required")
    return "previous_restored"


_FINGERPRINT_PROGRAM = """import hashlib,json,pathlib
base=pathlib.Path('/app/backend')
items=[]
for folder in ('migrations','optional_schema'):
 for p in sorted((base/folder).glob('*.sql')):
  items.append([folder+'/'+p.name,hashlib.sha256(p.read_bytes()).hexdigest()])
assert items
print(hashlib.sha256(json.dumps(items,separators=(',',':')).encode()).hexdigest())
"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class LocalDockerReleaseHost:
    def __init__(self, project, *, topic_cache=False, read_budget=False):
        if not PROJECT.fullmatch(project):
            raise ReleaseGuardError("invalid Compose project")
        self.project = project
        self.docker = ["docker", "--host", "unix:///var/run/docker.sock"]
        self.files = [ROOT / "deploy/selfhost/compose.yaml",
                      ROOT / "deploy/selfhost/compose.postgres.yaml"]
        if topic_cache:
            self.files.append(ROOT / "deploy/selfhost/compose.topic-cache.yaml")
        if read_budget:
            self.files.append(ROOT / "deploy/selfhost/compose.read-budget.yaml")
        self.release_file = ROOT / "deploy/selfhost/compose.release.yaml"
        self.search_id = None
        self.previous = None
        self.current_overlay = False
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def _run(self, args, *, env=None, timeout=20):
        try:
            result = subprocess.run(args, check=True, text=True, capture_output=True,
                                    env=env, timeout=timeout)
            return result.stdout.strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            # Do not print stderr, environment, configuration or secrets.
            raise ReleaseGuardError("bounded local release command failed") from None

    @staticmethod
    def _tag(image, role):
        return "mobster-" + role + ":release-" + image[7:]

    def compose(self, image=None):
        args = self.docker + ["compose", "--project-directory", str(ROOT), "-p", self.project]
        for path in self.files:
            args += ["-f", str(path)]
        env = os.environ.copy()
        if image is not None:
            args += ["-f", str(self.release_file)]
            env["MOBSTER_RELEASE_API_IMAGE"] = self._tag(image, "api")
            env["MOBSTER_RELEASE_SEARCH_IMAGE"] = self._tag(self.search_id, "search")
        return args, env

    def _compose(self, *args, image=None, timeout=20):
        cmd, env = self.compose(image)
        return self._run(cmd + list(args), env=env, timeout=timeout)

    def _container(self, service):
        cid = self._compose("ps", "-q", service)
        if not re.fullmatch(r"[0-9a-f]{12,64}", cid):
            raise ReleaseGuardError("expected exactly one existing service container")
        return cid

    def _inspect(self, cid, template):
        return self._run(self.docker + ["inspect", "--format", template, cid])

    def _image_id(self, image):
        return self._run(self.docker + ["image", "inspect", "--format", "{{.Id}}", image])

    def _fingerprint(self, image):
        return self._run(self.docker + ["run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--entrypoint", "python", image, "-c", _FINGERPRINT_PROGRAM], timeout=30)

    def preflight(self, previous, candidate, fingerprint):
        self.previous = previous
        api = self._container("api")
        search = self._container("search")
        if self._inspect(api, "{{.Image}}") != previous:
            raise ReleaseGuardError("current API image is not the approved previous image")
        self.search_id = self._inspect(search, "{{.Image}}")
        if not IMAGE.fullmatch(self.search_id):
            raise ReleaseGuardError("could not verify current search sidecar")
        for image in (previous, candidate, self.search_id):
            if self._image_id(image) != image:
                raise ReleaseGuardError("approved image is not locally available")
        if self._fingerprint(previous) != fingerprint or self._fingerprint(candidate) != fingerprint:
            raise ReleaseGuardError("migration files differ or do not match compatibility receipt")
        # Pin tags to content IDs for Compose; never pull or rebuild.
        for image, role in ((previous, "api"), (candidate, "api"), (self.search_id, "search")):
            self._run(self.docker + ["image", "tag", image, self._tag(image, role)])
        # Require the same existing Compose file set and configuration hash.
        expected = ",".join(str(p) for p in self.files)
        found = self._inspect(api, '{{index .Config.Labels "com.docker.compose.project.config_files"}}')
        if found not in (expected, expected + "," + str(self.release_file)):
            raise ReleaseGuardError("current deployment uses a different Compose file set")
        self.current_overlay = found != expected
        image = previous if self.current_overlay else None
        hashes = dict(line.split() for line in self._compose("config", "--hash", "api", "search",
                                                           image=image).splitlines() if len(line.split()) == 2)
        for name, cid in (("api", api), ("search", search)):
            current_hash = self._inspect(cid, '{{index .Config.Labels "com.docker.compose.config-hash"}}')
            if not current_hash or hashes.get(name) != current_hash:
                raise ReleaseGuardError("running service configuration changed; refusing code-only rollout")
        self._run(["bash", str(ROOT / "deploy/selfhost/backup-health.sh"),
                   "/mnt/mobster-backup", "30"], timeout=900)
        # Read-only readiness verifies exact migrations/restricted runtime on the
        # current image and configured database before the switch.
        self._run(self.docker + ["exec", api, "python", "-m", "mobster.portable_db", "check-api"], timeout=30)

    def ledger(self):
        # Fixed service, database and metadata query; no application data read.
        output = self._compose("exec", "-T", "postgres", "psql", "-X", "-qAt",
            "-h", "/var/run/postgresql", "-p", "5432", "-U", "postgres", "-d", "mobster",
            "-c", "BEGIN READ ONLY; SELECT version || ':' || COALESCE(trim(checksum),'') FROM public.fluxhub_schema_migration ORDER BY version; COMMIT")
        if not output or not all(re.fullmatch(r"[0-9]+:[0-9a-f]{64}", line) for line in output.splitlines()):
            raise ReleaseGuardError("invalid or incomplete migration ledger")
        return hashlib.sha256(output.encode()).hexdigest()

    def switch(self, image):
        if self._image_id(self._tag(image, "api")) != image or self._image_id(
                self._tag(self.search_id, "search")) != self.search_id:
            raise ReleaseGuardError("local release tag no longer matches its verified image")
        # Recreate the same search sidecar image to rejoin the API network
        # namespace. Existing index bind mount is retained; never touch DB.
        self._compose("up", "-d", "--no-deps", "--no-build", "--pull", "never",
                      "--force-recreate", "api", "search", image=image, timeout=120)

    def health(self, image):
        consecutive = 0
        for _ in range(12):
            try:
                api, search = self._container("api"), self._container("search")
                if self._inspect(api, "{{.Image}}") != image or self._inspect(search, "{{.Image}}") != self.search_id:
                    raise ReleaseGuardError("unexpected active image")
                with self.opener.open("http://127.0.0.1:8080/ready", timeout=4) as response:
                    body = response.read(65537)
                    payload = json.loads(body) if len(body) <= 65536 else {}
                    required = ("database", "schema", "passkeyConfiguration", "objectStorage", "restrictedRuntime")
                    if response.status != 200 or payload.get("status") != "ready" or not all(
                            payload.get("dependencies", {}).get(key) is True for key in required):
                        raise ReleaseGuardError("API not ready")
                self._run(self.docker + ["exec", search, "curl", "--fail", "--silent",
                          "--max-time", "3", "http://127.0.0.1:8787/healthz"], timeout=5)
                consecutive += 1
                if consecutive >= 2:
                    return True
            except Exception:
                consecutive = 0
            time.sleep(2)
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--previous", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--topic-cache", action="store_true")
    parser.add_argument("--read-budget", action="store_true")
    args = parser.parse_args()
    try:
        if not PROJECT.fullmatch(args.project) or not IMAGE.fullmatch(args.previous) or not IMAGE.fullmatch(args.candidate):
            raise ReleaseGuardError("invalid project or exact image ID")
        fingerprint = verified_receipt(args.receipt, args.previous, args.candidate)
        # Lock applies to the entire preflight/release/rollback sequence.
        fd = os.open("/run/lock/mobster-release-" + args.project + ".lock",
                     os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ReleaseGuardError("invalid operator release lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = release(LocalDockerReleaseHost(args.project, topic_cache=args.topic_cache,
                                                   read_budget=args.read_budget),
                             args.previous, args.candidate, fingerprint)
            print(result)
            return 0 if result == "candidate_ready" else 2
        finally:
            os.close(fd)
    except ReleaseGuardError as exc:
        print("release blocked:", exc)
        return 1
    except Exception:
        print("release blocked: operator prerequisite, local lock or verification failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
