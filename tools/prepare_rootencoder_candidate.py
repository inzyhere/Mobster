"""Prepare a reviewed-source RootEncoder candidate, without fetching or building.

Run only against a clean detached checkout of the exact upstream commit.
This is not a certification of the resulting library or an Android integration.
"""
import argparse
from pathlib import Path
import subprocess

UPSTREAM = "dffd9570d20233a84170b9a3e0baee4525b71752"
ROOT = "rtmp/src/main/java/com/pedro/rtmp/rtmp/"
SOCKET = "common/src/main/java/com/pedro/common/socket/java/TcpStreamSocketJava.kt"


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("upstream source differs; review before patching")
    return source.replace(old,new,1)


def redact_command_logs(source):
    # Upstream direct Log calls in these three pinned files are single-line
    # statements. Remove the statements, not protocol serialization.
    lines=source.splitlines(keepends=True)
    result=[]
    count=0
    for line in lines:
        if line.lstrip().startswith(("Log.i(", "Log.e(", "Log.d(", "Log.w(", "Log.v(")):
            if not line.rstrip().endswith(")"):
                raise ValueError("unexpected multiline log; review source")
            count+=1
            continue
        result.append(line)
    if count==0:
        raise ValueError("expected upstream log statements missing")
    return "".join(result)


def harden_socket(source):
    source=replace_once(source,
        'if (hostVerification && socket is SSLSocket && Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {',
        '''if (socket is SSLSocket) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N || !hostVerification) {
                socket.close()
                throw IOException("Verified TLS hostname required")
            }''')
    return replace_once(source,'            socket.startHandshake()',
        '''            try {
                socket.startHandshake()
            } catch (error: IOException) {
                runCatching { socket.close() }
                throw IOException("TLS peer verification failed")
            }''')


def harden_demo_version(source):
    # The demo app is configured even for library publication tasks. Preserve
    # its numeric Android code while keeping the reviewed private Maven suffix.
    return replace_once(source,
        'versionCode = project.version.toString().replace(".", "").toInt()',
        'versionCode = project.version.toString().substringBefore("-").replace(".", "").toInt()')


def prepare(root):
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
    if git("rev-parse","HEAD")!=UPSTREAM or git("status","--porcelain"):
        raise ValueError("clean pinned upstream checkout required")
    edits={}
    for name in ("RtmpClient.kt","CommandsManager.kt","CommandsManagerImp.kt"):
        path=root/ROOT/name
        source=path.read_text(encoding="utf-8")
        source=redact_command_logs(source)
        if name=="RtmpClient.kt":
            source=replace_once(source,"var tlsHostVerification = false","var tlsHostVerification = true")
        edits[path]=source
    path=root/SOCKET
    edits[path]=harden_socket(path.read_text(encoding="utf-8"))
    path=root/ROOT/"message/Command.kt"
    edits[path]=replace_once(path.read_text(encoding="utf-8"),", data=$data, bodySize=$bodySize",", bodySize=$bodySize")
    path=root/"build.gradle.kts"
    edits[path]=replace_once(path.read_text(encoding="utf-8"), 'version = "2.8.2"', 'version = "2.8.2-mobster-1"')
    # The demo app is configured even when only library publication tasks run.
    # Its numeric Android version code must exclude the private Maven suffix.
    path=root/"app/build.gradle.kts"
    edits[path]=harden_demo_version(path.read_text(encoding="utf-8"))
    # Validate every replacement before writing any file.
    for path,source in edits.items():
        path.write_text(source,encoding="utf-8")
    return len(edits)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout",type=Path)
    args=parser.parse_args()
    print("Prepared source candidate; modified files:",prepare(args.checkout.resolve()))
