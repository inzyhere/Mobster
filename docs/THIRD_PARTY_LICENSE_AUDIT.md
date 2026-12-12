# Third-party license audit — 2026-12-13

Scope: canonical revision ee177dc9488273cfa75844526d6798d7e4d47945. Manifest and upstream source inspection only; not legal clearance, resolved SBOM, or an APK inspection.

## Verified findings

- FFmpegKit: declared dev.ffmpegkit-maintained:ffmpeg-kit-full:8.1.9 (LGPL-3.0, not full-gpl). Upstream source mapping identifies commit 469e560 and FFmpeg n8.1.3. Exact resolved AAR/native hashes, configure flags, bundled licenses (including GPL text referenced by LGPLv3), complete corresponding source and replacement/relink instructions still required. Existing notice has been corrected to avoid an unconditional proprietary-compatibility claim.
- yt-dlp: version 2026.10.26, upstream core Unlicense. The exact tagged pyproject lists mutagen in its default extra alongside brotli, certifi, pycryptodomex, requests, urllib3, websockets and yt-dlp-ejs. Mutagen is GPL-2.0-or-later. The Python 3.11 Gradle profile installs the default extra; Python 3.14 debug profile installs the core package only. Do not distribute a restrictive-license APK with this unresolved combination. Proposed resolution: explicitly select needed compatible extras without Mutagen, verify optional audio/thumbnail metadata behavior and inspect the resulting package; alternatively obtain legal compatibility review. No dependency removal or runtime change made here.
- QuickJS: upstream MIT; build helper downloads libqjs.so from yausername/youtubedl-android at d725d5c9a18c3a99a13ee0308bf78275dc310760. Verify actual binary hash, exact upstream source/build provenance and complete notices. Existing MIT notice is not sufficient evidence of binary provenance.
- libtorrent4j: declared org.libtorrent4j:libtorrent4j-android-arm64:2.1.0-39; native dependency chain and exact release notices still to verify. Do not infer every native dependency's license from the wrapper.
- Optional encoder fork: com.github.pedroSG94:library:2.8.2-mobster-1; debug-only, source/provenance not cleared.
- Android/Firebase/Media3/Cronet/Compose/Chaquopy, backend Python, Node Firebase functions and Rust search: collect resolved direct/transitive licenses for each distributed target; no blanket clearance. Backend and Rust manifests are not a complete lock/SBOM.
- Provider source provenance: see docs/PROVIDER_REPOSITORY_AUDIT.md. GPL software rights and rights to underlying media are distinct.

## Existing release exposure

Seven GitHub releases still contain app-debug.apk assets (126–142 MB each). Public visibility would expose existing assets. Do not delete releases, rewrite history, or change visibility without owner approval. Inspect assets or remove them with approval before publication; deleting assets does not revoke previously downloaded copies or existing license obligations.

## Outstanding release gates

1. Resolve Mutagen/default extras, verify Python 3.11 production packaging and license compliance. Preserve developer local changes; no automatic overwrite.
2. Obtain actual resolved dependency inventory, license texts and version-matched native source/relocation or replacement materials.
3. Verify historical APKs and repository refs, third-party ownership, production Firebase rules and credential revocation.
4. Confirm legal owner and adopt reviewed license and CLA; confirm branch protections effective after publication and prevent fork PRs receiving production secrets.

References:
- https://central.sonatype.com/artifact/dev.ffmpegkit-maintained/ffmpeg-kit-full/8.1.9
- https://github.com/ffmpegkit-maintained/ffmpeg/blob/main/docs/CORRESPONDING-SOURCE.md
- https://github.com/yt-dlp/yt-dlp/blob/2026.10.26/pyproject.toml
- https://pypi.org/project/mutagen/
- https://bellard.org/quickjs/quickjs.html
- https://central.sonatype.com/artifact/org.libtorrent4j/libtorrent4j-android-arm64/2.1.0-39

## Remediation update

The Android Gradle configuration now installs the pinned yt-dlp core and, for Python 3.11, explicitly lists the previous default dependencies other than Mutagen. The existing requests pin satisfies the upstream requests range; CPython uses brotli rather than brotlicffi. Python 3.14 retains its existing core-only profile. Inspection of all seven tracked Android Python modules found no direct Mutagen import or thumbnail-embedding postprocessor configuration. Upstream documents Mutagen as optional for thumbnail embedding in certain formats.

This removes the direct default-extra dependency on Mutagen, not proof of absence from a resolved or distributed APK. Check resolved Python distributions and actual APK contents; verify playback, audio downloads, metadata, thumbnails and the production build before distributing. No build or runtime verification was performed for this change. Existing release APKs are unchanged. EJS bundles code under Unlicense, MIT and ISC; preserve relevant license texts. Other unresolved compliance obligations remain.

References: https://github.com/yt-dlp/yt-dlp/blob/2026.10.26/pyproject.toml and https://github.com/yt-dlp/ejs.
