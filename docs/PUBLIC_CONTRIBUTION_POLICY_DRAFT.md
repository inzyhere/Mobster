# Proposed public contribution policy (owner review required)

Status: Historical policy draft. Owner adopted the operative root LICENSE and CLA.md on 2026-12-13, subject to third-party licensing obligations. Repository remains private; external intake is closed. This historical policy does not independently grant permission.

## Intended licensing model

- Source-available, not OSI open source.
- For original Mobster code owned by the licensor, allow source inspection, local development, testing and changes for contribution to the canonical project.
- Reserve independent production deployment, external redistribution and commercial exploitation of Mobster-owned code, except under separate written permission, applicable law and GitHub's terms.
- Reserve branding/trademark rights separately. Do not imply ownership of upstream software, media or third-party content.
- Preserve every applicable third-party license, notice and mandatory permission. No restriction in a Mobster license may override those rights.
- GitHub public repositories can be viewed and forked under GitHub terms; a license cannot prevent copying technically.

## Contributor agreement design

Before merging external code, obtain an affirmative, recorded agreement from the actual rights holder. Proposed model: contributors retain copyright and grant the identified Mobster licensor a perpetual, worldwide, nonexclusive, royalty-free license to use, modify, distribute, sublicense and commercially license their original contributions, including an appropriate patent grant for claims necessarily infringed by those contributions. Require authority to submit and disclosure of third-party material and its terms. Do not request assignment of rights the contributor does not own. No retrospective assumption of consent. A PR checkbox alone is not proof of authority or agreement.

Owner must confirm legal licensor identity and have the proposed license and CLA reviewed for the applicable jurisdiction before adoption. Do not accept outside contributions before the operative terms and assent process are in place.

## Release gates

- Verify ownership and provenance of all original and incorporated code, including historical contributions.
- Record complete resolved dependencies, native binaries, optional extras, and license obligations for Android, backend, functions and Rust search.
- FFmpegKit full 8.1.9 is published as LGPL-3.0, not the full-gpl artifact. Existing bundled notices are not a complete compliance verification. Verify exact AAR/build flags, corresponding source, notices, and LGPL-compliant library replacement/relinking. Correct the source URL to the verified matching upstream version before release.
- Verify yt-dlp extras, QuickJS pinned binary/source, libtorrent4j, optional encoder fork, and provider provenance. Do not incorporate code without adequate license permission; do not assume content rights follow software licenses.
- Verify legacy release APKs, remaining branches/tags and GitHub PR/archive exposure before visibility change.
- Configure owner-only merging/deployment and ensure fork PRs never receive production secrets.
- Keep publication private until explicit owner approval.

References:
- https://docs.github.com/en/site-policy/github-terms/github-terms-of-service
- https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository
- https://central.sonatype.com/artifact/dev.ffmpegkit-maintained/ffmpeg-kit-full/8.1.9
- https://github.com/ffmpegkit-maintained/ffmpeg
- https://www.gnu.org/licenses/lgpl-3.0.html
