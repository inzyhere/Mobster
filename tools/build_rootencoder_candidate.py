"""Build the pinned hardened RootEncoder libraries, never an APK."""
import argparse
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from tools.prepare_rootencoder_candidate import UPSTREAM, prepare

MODULES = ("common", "rtmp", "encoder", "rtsp", "srt", "udp", "whip", "library")
VERSION = "2.8.2-mobster-1"


def verify_test_reports(checkout):
    """Fail closed on missing, skipped-only or unsuccessful encoder suites."""
    totals = {}
    for module in ("common", "rtmp"):
        reports = sorted((checkout / module / "build" / "test-results").rglob("TEST-*.xml"))
        executed = failed = 0
        for report in reports:
            suite = ET.parse(report).getroot()
            if suite.tag != "testsuite":
                raise ValueError(f"{module}: unexpected test report")
            executed += int(suite.get("tests", "0")) - int(suite.get("skipped", "0"))
            failed += int(suite.get("failures", "0")) + int(suite.get("errors", "0"))
        if executed <= 0 or failed:
            raise ValueError(f"{module}: missing executed tests or failed tests ({executed=}, {failed=})")
        totals[module] = executed
    return totals


def build(checkout, maven):
    if subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip() != UPSTREAM:
        raise ValueError("exact pinned upstream checkout required")
    if maven.exists() and any(maven.iterdir()):
        raise ValueError("fresh isolated Maven repository required")
    maven.mkdir(parents=True, exist_ok=True)
    prepare(checkout)
    subprocess.run(["git", "-C", str(checkout), "diff", "--check"], check=True)
    # The pinned project's own .github/workflows/android.yml invokes ./gradlew test.
    # Do not guess variant-specific task names; AGP changes those across releases.
    subprocess.run(["./gradlew", "--no-daemon", "--stacktrace", "--console=plain",
                    f"-Dmaven.repo.local={maven}", "test",
                    *(f":{name}:publishToMavenLocal" for name in MODULES)],
                   cwd=checkout, check=True)
    print("Encoder executed tests:", verify_test_reports(checkout))
    for module in MODULES:
        prefix = maven / "com" / "github" / "pedroSG94" / module / VERSION / f"{module}-{VERSION}"
        for kind in ("aar", "pom"):
            path = Path(f"{prefix}.{kind}")
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"missing {module} {kind} publication")
    print("All pinned encoder Maven artifacts verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("maven", type=Path)
    args = parser.parse_args()
    build(args.checkout.resolve(), args.maven.resolve())
