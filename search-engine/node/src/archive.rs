use anyhow::{Context, Result, anyhow};
use flate2::{Compression, write::GzEncoder};
use std::{
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Read, Seek, Write},
    path::Path,
};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use uuid::Uuid;

const MAX_RESPONSE_BODY_BYTES: usize = 10 * 1024 * 1024;
const MAX_HTTP_HEADER_BYTES: usize = 64 * 1024;
const MAX_TARGET_URL_BYTES: usize = 2_048;
const MAX_STATUS_LINE_BYTES: usize = 128;

const MAX_WARC_MEMBER_BYTES: usize = MAX_RESPONSE_BODY_BYTES + MAX_HTTP_HEADER_BYTES + 16 * 1024;


/// Acquire a stable sidecar lock. Locking the archive inode itself is unsafe here:
/// recovery truncates and append may replace file contents while other handles exist.
fn lock_archive(archive_path: &Path) -> Result<File> {
    use fs2::FileExt;

    if let Some(parent) = archive_path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("create WARC directory {}", parent.display()))?;
    }
    let mut lock_name = archive_path.as_os_str().to_os_string();
    lock_name.push(".lock");
    let lock_path = Path::new(&lock_name);
    let file = OpenOptions::new().create(true).read(true).write(true).open(lock_path)
        .with_context(|| format!("open WARC lock file {}", lock_path.display()))?;
    file.lock_exclusive()
        .with_context(|| format!("lock WARC archive {}", archive_path.display()))?;
    Ok(file)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RecoveryReport {
    pub complete_members: u64,
    pub valid_bytes: u64,
    pub truncated_bytes: u64,
}

#[derive(Debug)]
pub struct ArchivedResponse {
    pub target_url: String,
    pub status_line: String,
    pub headers: Vec<(String, String)>,
    /// Unix timestamp from the immutable WARC-Date written at fetch time.
    pub fetched_at: u64,
    pub body: Vec<u8>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ReplayReport {
    pub visited: u64,
    /// Byte offset immediately after the last completely replayed gzip member.
    pub end_offset: u64,
}

/// Visit every complete response record after repairing an invalid archive tail.
pub fn for_each_response<F>(archive_path: &Path, visit: F) -> Result<u64>
where
    F: FnMut(ArchivedResponse) -> Result<()>,
{
    Ok(for_each_response_from(archive_path, 0, visit)?.visited)
}

/// Replay complete independent gzip members beginning at a previously returned
/// member-boundary offset. This supports durable incremental indexing.
pub fn for_each_response_from<F>(
    archive_path: &Path,
    start_offset: u64,
    mut visit: F,
) -> Result<ReplayReport>
where
    F: FnMut(ArchivedResponse) -> Result<()>,
{
    use flate2::bufread::GzDecoder;
    use std::io::SeekFrom;

    let _lock = lock_archive(archive_path)?;
    recover_for_append_or_replay(archive_path)?;
    let file = OpenOptions::new().read(true).open(archive_path)
        .with_context(|| format!("open WARC archive {} for replay", archive_path.display()))?;
    let archive_len = file.metadata()?.len();
    if start_offset > archive_len {
        return Err(anyhow!("WARC replay offset exceeds the recovered archive length"));
    }
    let mut reader = BufReader::new(file);
    reader.seek(SeekFrom::Start(start_offset))?;
    if start_offset < archive_len {
        let prefix = reader.fill_buf()?;
        if prefix.len() < 2 || prefix[0] != 0x1f || prefix[1] != 0x8b {
            return Err(anyhow!("WARC replay offset is not at a gzip-member boundary"));
        }
    }
    let mut visited = 0u64;
    let mut end_offset = start_offset;

    loop {
        if reader.fill_buf()?.is_empty() { break; }
        let mut decoded = Vec::new();
        {
            let decoder = GzDecoder::new(&mut reader);
            let mut bounded = decoder.take((MAX_WARC_MEMBER_BYTES + 1) as u64);
            bounded.read_to_end(&mut decoded)
                .context("decompress WARC member during replay")?;
        }
        if decoded.len() > MAX_WARC_MEMBER_BYTES || !validate_warc_member(&decoded) {
            return Err(anyhow!("archive changed or became invalid during replay"));
        }

        let header_end = decoded.windows(4).position(|window| window == b"\r\n\r\n")
            .ok_or_else(|| anyhow!("WARC header terminator missing"))?;
        let warc_header = std::str::from_utf8(&decoded[..header_end])
            .context("WARC header is not UTF-8")?;
        let target_url = warc_header.lines()
            .find_map(|line| line.strip_prefix("WARC-Target-URI: "))
            .ok_or_else(|| anyhow!("WARC target URI missing"))?
            .to_owned();
        let fetched_at = warc_header.lines()
            .find_map(|line| line.strip_prefix("WARC-Date: "))
            .and_then(|value| OffsetDateTime::parse(value, &Rfc3339).ok())
            .map(|date| date.unix_timestamp().max(0) as u64)
            .unwrap_or(0);
        let content_length = warc_header.lines()
            .find_map(|line| line.strip_prefix("Content-Length: "))
            .ok_or_else(|| anyhow!("WARC content length missing"))?
            .parse::<usize>()
            .context("invalid WARC content length")?;
        let block_start = header_end + 4;
        let block = &decoded[block_start..block_start + content_length];
        let http_header_end = block.windows(4).position(|window| window == b"\r\n\r\n")
            .ok_or_else(|| anyhow!("embedded HTTP header terminator missing"))?;
        let http_header = std::str::from_utf8(&block[..http_header_end])
            .context("embedded HTTP headers are not UTF-8")?;
        let mut lines = http_header.split("\r\n");
        let status_line = lines.next().ok_or_else(|| anyhow!("HTTP status line missing"))?.to_owned();
        let mut headers = Vec::new();
        for line in lines {
            let (name, value) = line.split_once(':')
                .ok_or_else(|| anyhow!("malformed embedded HTTP header"))?;
            headers.push((name.to_owned(), value.trim_start().to_owned()));
        }
        let body = block[http_header_end + 4..].to_vec();
        visit(ArchivedResponse { target_url, status_line, headers, fetched_at, body })?;
        visited = visited.saturating_add(1);
        end_offset = reader.stream_position()?;
    }
    Ok(ReplayReport { visited, end_offset })
}

fn valid_header_name(name: &str) -> bool {
    !name.is_empty()
        && name.bytes().all(|byte| byte.is_ascii_alphanumeric()
            || matches!(byte, b'!' | b'#' | b'$' | b'%' | b'&' | b'\'' | b'*'
                | b'+' | b'-' | b'.' | b'^' | b'_' | b'`' | b'|' | b'~'))
}

fn valid_header_value(value: &str) -> bool {
    value.bytes().all(|byte| (byte >= 0x20 && byte != 0x7f) || byte == b'\t')
}

fn validate_http_block(block: &[u8]) -> bool {
    let Some(header_end) = block.windows(4).position(|window| window == b"\r\n\r\n") else {
        return false;
    };
    let Ok(header) = std::str::from_utf8(&block[..header_end]) else {
        return false;
    };
    let mut lines = header.split("\r\n");
    let Some(status_line) = lines.next() else { return false };
    let status = status_line.as_bytes();
    let valid_protocol = status_line.starts_with("HTTP/1.0 ")
        || status_line.starts_with("HTTP/1.1 ");
    let valid_code = status.get(9..12)
        .is_some_and(|code| code.iter().all(u8::is_ascii_digit));
    let valid_separator = status.get(12).is_none_or(|byte| *byte == b' ');
    if status.len() > MAX_STATUS_LINE_BYTES || !valid_protocol || !valid_code
        || !valid_separator || status.iter().any(|byte| *byte < 0x20 || *byte == 0x7f) {
        return false;
    }
    for line in lines {
        let Some((name, value)) = line.split_once(':') else { return false };
        if !valid_header_name(name) || !valid_header_value(value.trim_start_matches([' ', '\t'])) {
            return false;
        }
    }
    true
}

fn validate_warc_member(bytes: &[u8]) -> bool {
    let Some(header_end) = bytes.windows(4).position(|window| window == b"\r\n\r\n") else {
        return false;
    };
    let header = &bytes[..header_end];
    if !header.starts_with(b"WARC/1.1\r\n") {
        return false;
    }
    let Ok(header_text) = std::str::from_utf8(header) else {
        return false;
    };
    let mut content_length = None;
    let mut target_url = None;
    let mut response_record = false;
    for line in header_text.split("\r\n").skip(1) {
        let Some((name, value)) = line.split_once(':') else { return false };
        let value = value.trim_start_matches([' ', '\t']);
        if !valid_header_name(name) || !valid_header_value(value) {
            return false;
        }
        if name.eq_ignore_ascii_case("Content-Length") {
            if content_length.is_some() { return false; }
            content_length = value.parse::<usize>().ok();
        }
        if name.eq_ignore_ascii_case("WARC-Target-URI") {
            if target_url.is_some() || value.is_empty() || value.len() > MAX_TARGET_URL_BYTES {
                return false;
            }
            target_url = Some(value);
        }
        if name.eq_ignore_ascii_case("WARC-Type") {
            if response_record || !value.eq_ignore_ascii_case("response") { return false; }
            response_record = true;
        }
    }
    let Some(content_length) = content_length else { return false; };
    let Some(_) = target_url else { return false; };
    let block_start = header_end + 4;
    let Some(block_end) = block_start.checked_add(content_length) else { return false };
    if block_end.checked_add(4) != Some(bytes.len()) || &bytes[block_end..] != b"\r\n\r\n" {
        return false;
    }
    response_record && validate_http_block(&bytes[block_start..block_end])
}

/// Retain only complete, CRC-valid gzip members with a valid WARC response envelope.
pub fn recover_archive(archive_path: &Path) -> Result<RecoveryReport> {
    let _lock = lock_archive(archive_path)?;
    recover_archive_locked(archive_path)
}

// Process-local memo only: never trust a persisted offset after a restart.
// All callers hold the existing sidecar lock. Metadata changes (including
// same-length rewrites) invalidate the memo and trigger complete validation.
#[cfg(unix)]
type ArchiveStamp = (u64,u64,u64,i64,i64,i64,i64);
#[cfg(unix)]
static VERIFIED_ARCHIVE: std::sync::Mutex<Option<(ArchiveStamp,u64)>> =
    std::sync::Mutex::new(None);

#[cfg(unix)]
fn archive_stamp(path: &Path) -> std::io::Result<ArchiveStamp> {
    use std::os::unix::fs::MetadataExt;
    let m=fs::metadata(path)?;
    Ok((m.dev(),m.ino(),m.len(),m.mtime(),m.mtime_nsec(),m.ctime(),m.ctime_nsec()))
}

fn remember_verified_archive(path: &Path, count: u64) {
    #[cfg(unix)]
    if let Ok(mut cache)=VERIFIED_ARCHIVE.lock() {
        *cache=archive_stamp(path).ok().map(|stamp|(stamp,count));
    }
    #[cfg(not(unix))]
    let _=(path,count);
}

fn recover_for_append_or_replay(archive_path: &Path) -> Result<RecoveryReport> {
    #[cfg(unix)]
    if let Ok(stamp)=archive_stamp(archive_path) {
        if let Ok(cache)=VERIFIED_ARCHIVE.lock() {
            if let Some((previous,count))=*cache {
                if previous==stamp {
                    return Ok(RecoveryReport {complete_members:count,valid_bytes:stamp.2,truncated_bytes:0});
                }
            }
        }
    }
    let report=recover_archive_locked(archive_path)?;
    remember_verified_archive(archive_path,report.complete_members);
    Ok(report)
}

fn recover_archive_locked(archive_path: &Path) -> Result<RecoveryReport> {
    use flate2::bufread::GzDecoder;

    if let Some(parent) = archive_path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("create WARC directory {}", parent.display()))?;
    }
    let file = OpenOptions::new().create(true).read(true).write(true).open(archive_path)
        .with_context(|| format!("open WARC archive {} for recovery", archive_path.display()))?;
    let original_len = file.metadata()?.len();
    let mut reader = BufReader::new(file);
    let mut complete_members = 0u64;
    let mut valid_bytes = 0u64;

    loop {
        if reader.fill_buf()?.is_empty() { break; }
        let mut decoded = Vec::new();
        let member_valid;
        {
            let decoder = GzDecoder::new(&mut reader);
            let mut bounded = decoder.take((MAX_WARC_MEMBER_BYTES + 1) as u64);
            member_valid = match bounded.read_to_end(&mut decoded) {
                Ok(_) if decoded.len() <= MAX_WARC_MEMBER_BYTES => validate_warc_member(&decoded),
                Ok(_) => false,
                Err(error) if matches!(
                    error.kind(),
                    std::io::ErrorKind::InvalidData | std::io::ErrorKind::InvalidInput | std::io::ErrorKind::UnexpectedEof
                ) => false,
                Err(error) => return Err(error).context("read WARC archive member"),
            };
        }
        if !member_valid { break; }
        complete_members = complete_members.saturating_add(1);
        valid_bytes = reader.stream_position()?;
    }

    let truncated_bytes = original_len.saturating_sub(valid_bytes);
    if truncated_bytes > 0 {
        reader.get_ref().set_len(valid_bytes).context("truncate invalid WARC tail")?;
        reader.get_ref().sync_all().context("sync recovered WARC archive")?;
    }
    Ok(RecoveryReport { complete_members, valid_bytes, truncated_bytes })
}


/// Validate and import one compressed Common Crawl WARC response member into
/// Mobster's own archive format. The caller must obtain bytes through the
/// fixed-origin, bounded range fetcher; this function independently validates
/// the gzip envelope, WARC framing, embedded HTTP headers, target URL and sizes.
pub fn append_common_crawl_warc_gzip_member(
    archive_path: &Path,
    compressed_member: &[u8],
    expected_target_url: &str,
) -> Result<()> {
    append_common_crawl_warc_gzip_member_inner(archive_path, compressed_member, expected_target_url, None).map(|_| ())
}

/// Import a manifest row idempotently. The key is stored in the native WARC
/// record and checked while holding the archive lock, closing the append /
/// checkpoint crash window.
pub fn append_common_crawl_warc_gzip_member_idempotent(
    archive_path: &Path,
    compressed_member: &[u8],
    expected_target_url: &str,
    import_key: &str,
) -> Result<bool> {
    append_common_crawl_warc_gzip_member_inner(archive_path, compressed_member, expected_target_url, Some(import_key))
}

fn append_common_crawl_warc_gzip_member_inner(
    archive_path: &Path,
    compressed_member: &[u8],
    expected_target_url: &str,
    import_key: Option<&str>,
) -> Result<bool> {
    use flate2::bufread::GzDecoder;
    use std::io::Cursor;

    const MAX_COMPRESSED_MEMBER_BYTES: usize = 12 * 1024 * 1024;
    if compressed_member.is_empty() || compressed_member.len() > MAX_COMPRESSED_MEMBER_BYTES {
        return Err(anyhow!("Common Crawl gzip member is empty or exceeds the 12 MiB limit"));
    }

    let cursor = Cursor::new(compressed_member);
    let mut decoder = GzDecoder::new(BufReader::new(cursor));
    let mut decoded = Vec::new();
    decoder.by_ref().take((MAX_WARC_MEMBER_BYTES + 1) as u64)
        .read_to_end(&mut decoded)
        .context("decompress Common Crawl WARC gzip member")?;
    if decoded.len() > MAX_WARC_MEMBER_BYTES {
        return Err(anyhow!("decompressed Common Crawl WARC record exceeds the archive member limit"));
    }
    let mut compressed_reader = decoder.into_inner();
    if !compressed_reader.fill_buf()?.is_empty() {
        return Err(anyhow!("Common Crawl range contains trailing bytes or multiple gzip members"));
    }

    let header_end = decoded.windows(4).position(|window| window == b"\r\n\r\n")
        .ok_or_else(|| anyhow!("Common Crawl WARC header terminator missing"))?;
    let header_text = std::str::from_utf8(&decoded[..header_end])
        .context("Common Crawl WARC header is not UTF-8")?;
    let mut lines = header_text.split("\r\n");
    let version = lines.next().unwrap_or("");
    if version != "WARC/1.0" && version != "WARC/1.1" {
        return Err(anyhow!("unsupported Common Crawl WARC version"));
    }

    let mut record_type = None;
    let mut target_url = None;
    let mut content_length = None;
    let mut seen = std::collections::HashSet::new();
    for line in lines {
        let (name, value) = line.split_once(':')
            .ok_or_else(|| anyhow!("malformed Common Crawl WARC header"))?;
        let value = value.trim_start_matches([' ', '\t']);
        if !valid_header_name(name) || !valid_header_value(value) {
            return Err(anyhow!("invalid Common Crawl WARC header field"));
        }
        let normalized = name.to_ascii_lowercase();
        if !seen.insert(normalized.clone())
            && matches!(normalized.as_str(), "warc-type" | "warc-target-uri" | "content-length")
        {
            return Err(anyhow!("duplicate critical Common Crawl WARC header"));
        }
        match normalized.as_str() {
            "warc-type" => record_type = Some(value),
            "warc-target-uri" => target_url = Some(value),
            "content-length" => {
                content_length = Some(value.parse::<usize>()
                    .context("invalid Common Crawl WARC Content-Length")?);
            }
            _ => {}
        }
    }
    if record_type != Some("response") {
        return Err(anyhow!("Common Crawl WARC record is not a response"));
    }
    let target_url = target_url.ok_or_else(|| anyhow!("Common Crawl WARC target URI missing"))?;
    let expected = crate::url_safety::validate_crawl_url(expected_target_url)
        .context("invalid manifest target URL")?;
    let actual = crate::url_safety::validate_crawl_url(target_url)
        .context("invalid Common Crawl WARC target URL")?;
    if actual != expected {
        return Err(anyhow!("WARC target URL does not match the records.csv URL"));
    }
    if target_url.len() > MAX_TARGET_URL_BYTES {
        return Err(anyhow!("Common Crawl WARC target URI exceeds the URL limit"));
    }
    let content_length = content_length.ok_or_else(|| anyhow!("Common Crawl WARC Content-Length missing"))?;
    let block_start = header_end + 4;
    let block_end = block_start.checked_add(content_length)
        .ok_or_else(|| anyhow!("Common Crawl WARC block length overflow"))?;
    if block_end.checked_add(4) != Some(decoded.len()) || &decoded[block_end..] != b"\r\n\r\n" {
        return Err(anyhow!("Common Crawl WARC block length or record terminator is invalid"));
    }
    let block = &decoded[block_start..block_end];
    let http_header_end = block.windows(4).position(|window| window == b"\r\n\r\n")
        .ok_or_else(|| anyhow!("Common Crawl embedded HTTP header terminator missing"))?;
    if http_header_end > MAX_HTTP_HEADER_BYTES {
        return Err(anyhow!("Common Crawl embedded HTTP headers exceed the 64 KiB limit"));
    }
    let http_header = std::str::from_utf8(&block[..http_header_end])
        .context("Common Crawl embedded HTTP headers are not UTF-8")?;
    let mut http_lines = http_header.split("\r\n");
    let status_line = http_lines.next()
        .ok_or_else(|| anyhow!("Common Crawl embedded HTTP status line missing"))?;
    let mut headers = Vec::new();
    let mut header_bytes = 0usize;
    for line in http_lines {
        let (name, value) = line.split_once(':')
            .ok_or_else(|| anyhow!("malformed Common Crawl embedded HTTP header"))?;
        let value = value.trim_start_matches([' ', '\t']);
        if !valid_header_name(name) || !valid_header_value(value) {
            return Err(anyhow!("invalid Common Crawl embedded HTTP header"));
        }
        header_bytes = header_bytes.saturating_add(name.len()).saturating_add(value.len()).saturating_add(4);
        if header_bytes > MAX_HTTP_HEADER_BYTES {
            return Err(anyhow!("Common Crawl embedded HTTP headers exceed the 64 KiB limit"));
        }
        if name.eq_ignore_ascii_case("transfer-encoding")
            && !value.eq_ignore_ascii_case("identity")
        {
            return Err(anyhow!("transfer-encoded Common Crawl responses are not imported"));
        }
        headers.push((name.to_owned(), value.to_owned()));
    }
    let body = &block[http_header_end + 4..];
    if body.len() > MAX_RESPONSE_BODY_BYTES {
        return Err(anyhow!("Common Crawl response body exceeds the 10 MiB archive limit"));
    }

    append_response_internal(archive_path, target_url, status_line, &headers, body, import_key)
}

/// Append one complete WARC response record as its own gzip member.
/// Multiple calls can append members to the same .warc.gz file.
pub fn append_response(
    archive_path: &Path,
    target_url: &str,
    status_line: &str,
    headers: &[(String, String)],
    body: &[u8],
) -> Result<()> {
    append_response_internal(archive_path, target_url, status_line, headers, body, None).map(|_| ())
}

fn append_response_internal(
    archive_path: &Path,
    target_url: &str,
    status_line: &str,
    headers: &[(String, String)],
    body: &[u8],
    import_key: Option<&str>,
) -> Result<bool> {
    if body.len() > MAX_RESPONSE_BODY_BYTES {
        return Err(anyhow!("WARC response body exceeds the 10 MiB archive limit"));
    }
    let header_bytes = headers.iter().fold(0usize, |total, (name, value)| {
        total.saturating_add(name.len()).saturating_add(value.len()).saturating_add(4)
    });
    if header_bytes > MAX_HTTP_HEADER_BYTES {
        return Err(anyhow!("WARC HTTP headers exceed the 64 KiB archive limit"));
    }

    if target_url.len() > MAX_TARGET_URL_BYTES {
        return Err(anyhow!("WARC target URL exceeds the 2 KiB limit"));
    }
    let parsed = crate::url_safety::validate_crawl_url(target_url)
        .context("invalid or unsafe WARC target URL")?;

    let status = status_line.as_bytes();
    let valid_protocol = status_line.starts_with("HTTP/1.0 ")
        || status_line.starts_with("HTTP/1.1 ");
    let valid_code = status.get(9..12)
        .is_some_and(|code| code.iter().all(u8::is_ascii_digit));
    let valid_separator = status.get(12).is_none_or(|byte| *byte == b' ');
    if status.len() > MAX_STATUS_LINE_BYTES
        || !valid_protocol
        || !valid_code
        || !valid_separator
        || status.iter().any(|byte| *byte < 0x20 || *byte == 0x7f)
    {
        return Err(anyhow!("invalid or oversized HTTP status line"));
    }

    let mut http_message = Vec::with_capacity(body.len().saturating_add(512));
    http_message.extend_from_slice(status_line.as_bytes());
    http_message.extend_from_slice(b"\r\n");
    for (name, value) in headers {
        if !valid_header_name(name) || !valid_header_value(value) {
            return Err(anyhow!("invalid HTTP header"));
        }
        http_message.extend_from_slice(name.as_bytes());
        http_message.extend_from_slice(b": ");
        http_message.extend_from_slice(value.as_bytes());
        http_message.extend_from_slice(b"\r\n");
    }
    http_message.extend_from_slice(b"\r\n");
    http_message.extend_from_slice(body);

    if let Some(key) = import_key {
        if key.len() > 128 || !key.bytes().all(|b| b.is_ascii_hexdigit() || b == b':') {
            return Err(anyhow!("invalid Common Crawl import idempotency key"));
        }
    }
    let date = OffsetDateTime::now_utc().format(&Rfc3339)?;
    let record_id = Uuid::new_v4();
    let import_header = import_key.map(|key| format!("WARC-Mobster-Import-Key: {key}\r\n")).unwrap_or_default();
    let warc_header = format!(
        "WARC/1.1\r\nWARC-Type: response\r\nWARC-Record-ID: <urn:uuid:{record_id}>\r\nWARC-Date: {date}\r\nWARC-Target-URI: {}\r\n{import_header}WARC-Content-Type: application/http; msgtype=response\r\nContent-Length: {}\r\n\r\n",
        parsed,
        http_message.len()
    );

    if let Some(parent) = archive_path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("create WARC directory {}", parent.display()))?;
    }
    // A stable sidecar lock serializes recovery and append across processes.
    let _lock = lock_archive(archive_path)?;
    let recovered=recover_for_append_or_replay(archive_path)?;
    if let Some(key) = import_key {
        if archive_contains_import_key_locked(archive_path, key)? {
            return Ok(false);
        }
    }

    let file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(archive_path)
        .with_context(|| format!("open WARC archive {}", archive_path.display()))?;
    let mut encoder = GzEncoder::new(file, Compression::default());
    encoder.write_all(warc_header.as_bytes())?;
    encoder.write_all(&http_message)?;
    encoder.write_all(b"\r\n\r\n")?;
    let file = encoder.finish().context("finish WARC gzip member")?;
    file.sync_all().context("sync completed WARC gzip member")?;
    // Persist a newly created archive directory entry before the caller can
    // mark its frontier job complete. File sync alone does not guarantee that
    // the filename survives a sudden power loss.
    let parent = archive_path.parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    File::open(parent)
        .with_context(|| format!("open WARC parent directory {}", parent.display()))?
        .sync_all()
        .context("sync WARC parent directory after append")?;
    remember_verified_archive(archive_path,recovered.complete_members.saturating_add(1));
    Ok(true)
}

/// Caller must hold the archive sidecar lock and have recovered the archive.
fn archive_contains_import_key_locked(archive_path: &Path, key: &str) -> Result<bool> {
    use flate2::bufread::GzDecoder;
        let file = match File::open(archive_path) {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error.into()),
    };
    let mut reader = BufReader::new(file);
    loop {
        if reader.fill_buf()?.is_empty() { return Ok(false); }
        let mut decoded = Vec::new();
        {
            let decoder = GzDecoder::new(&mut reader);
            let mut bounded = decoder.take((MAX_WARC_MEMBER_BYTES + 1) as u64);
            bounded.read_to_end(&mut decoded).context("scan WARC import keys")?;
        }
        if decoded.len() > MAX_WARC_MEMBER_BYTES || !validate_warc_member(&decoded) {
            return Err(anyhow!("invalid WARC member while checking import idempotency"));
        }
        let header_end = decoded.windows(4).position(|w| w == b"\r\n\r\n")
            .ok_or_else(|| anyhow!("WARC header terminator missing during import scan"))?;
        let header = std::str::from_utf8(&decoded[..header_end])?;
        if header.lines().any(|line| line.strip_prefix("WARC-Mobster-Import-Key: ") == Some(key)) {
            return Ok(true);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;
    use flate2::read::MultiGzDecoder;
    use std::io::Read;

    #[test]
    fn imports_valid_common_crawl_warc_gzip_member_into_native_archive() {
        let temp = tempfile::tempdir().unwrap();
        let archive = temp.path().join("mobster.warc.gz");
        let http = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<title>Imported</title>";
        let warc = format!(
            "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: https://example.org/imported\r\nContent-Length: {}\r\n\r\n",
            http.len()
        );
        let mut encoder = GzEncoder::new(Vec::new(), Compression::default());
        encoder.write_all(warc.as_bytes()).unwrap();
        encoder.write_all(http).unwrap();
        encoder.write_all(b"\r\n\r\n").unwrap();
        let compressed = encoder.finish().unwrap();

        append_common_crawl_warc_gzip_member(&archive, &compressed, "https://example.org/imported").unwrap();
        let mut imported = Vec::new();
        assert_eq!(for_each_response(&archive, |record| {
            imported.push(record);
            Ok(())
        }).unwrap(), 1);
        assert_eq!(imported[0].target_url, "https://example.org/imported");
        assert_eq!(imported[0].body, b"<title>Imported</title>");
    }

    #[test]
    fn common_crawl_import_append_is_idempotent_across_retries() {
        let temp = tempfile::tempdir().unwrap();
        let archive = temp.path().join("mobster.warc.gz");
        let http = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<title>Imported</title>";
        let warc = format!(
            "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: https://example.org/imported\r\nContent-Length: {}\r\n\r\n",
            http.len()
        );
        let mut encoder = GzEncoder::new(Vec::new(), Compression::default());
        encoder.write_all(warc.as_bytes()).unwrap();
        encoder.write_all(http).unwrap();
        encoder.write_all(b"\r\n\r\n").unwrap();
        let compressed = encoder.finish().unwrap();

        assert!(append_common_crawl_warc_gzip_member_idempotent(
            &archive, &compressed, "https://example.org/imported", "abc123:42"
        ).unwrap());
        assert!(!append_common_crawl_warc_gzip_member_idempotent(
            &archive, &compressed, "https://example.org/imported", "abc123:42"
        ).unwrap());
        assert_eq!(for_each_response(&archive, |_| Ok(())).unwrap(), 1);
        assert!(append_common_crawl_warc_gzip_member_idempotent(
            &archive, &compressed, "https://example.org/imported", "abc123:43"
        ).unwrap());
        assert_eq!(for_each_response(&archive, |_| Ok(())).unwrap(), 2);
    }

    #[test]
    fn rejects_non_response_and_unsafe_common_crawl_warc_records() {
        let temp = tempfile::tempdir().unwrap();
        for (record_type, target) in [
            ("request", "https://example.org/"),
            ("response", "http://127.0.0.1/private"),
        ] {
            let http = b"HTTP/1.1 200 OK\r\n\r\nbody";
            let warc = format!(
                "WARC/1.0\r\nWARC-Type: {record_type}\r\nWARC-Target-URI: {target}\r\nContent-Length: {}\r\n\r\n",
                http.len()
            );
            let mut encoder = GzEncoder::new(Vec::new(), Compression::default());
            encoder.write_all(warc.as_bytes()).unwrap();
            encoder.write_all(http).unwrap();
            encoder.write_all(b"\r\n\r\n").unwrap();
            let compressed = encoder.finish().unwrap();
            assert!(append_common_crawl_warc_gzip_member(
                &temp.path().join("reject.warc.gz"),
                &compressed,
                target,
            ).is_err());
        }
    }

    #[test]
    fn append_recovery_memo_invalidates_on_external_tail_change() {
        let dir=tempdir().unwrap();
        let path=dir.path().join("memo.warc.gz");
        append_response(&path,"https://example.org/one","HTTP/1.1 200 OK",&[],b"one").unwrap();
        OpenOptions::new().append(true).open(&path).unwrap().write_all(b"partial").unwrap();
        append_response(&path,"https://example.org/two","HTTP/1.1 200 OK",&[],b"two").unwrap();
        assert_eq!(for_each_response(&path, |_| Ok(())).unwrap(),2);
        assert_eq!(recover_archive(&path).unwrap().complete_members,2);
    }

    #[test]
    fn appends_independent_warc_gzip_members() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("crawl.warc.gz");
        append_response(
            &path,
            "https://example.org/",
            "HTTP/1.1 200 OK",
            &[("Content-Type".into(), "text/html".into())],
            b"<title>Example</title>",
        ).unwrap();
        append_response(
            &path,
            "https://example.org/about",
            "HTTP/1.1 200 OK",
            &[("Content-Type".into(), "text/html".into())],
            b"<title>About</title>",
        ).unwrap();

        let file = std::fs::File::open(path).unwrap();
        let mut decoder = MultiGzDecoder::new(file);
        let mut contents = String::new();
        decoder.read_to_string(&mut contents).unwrap();
        assert!(contents.contains("WARC/1.1"));
        assert!(contents.contains("https://example.org/"));
        assert!(contents.contains("https://example.org/about"));
        assert!(contents.contains("<title>About</title>"));
    }

    #[test]
    fn replay_parses_warc_and_embedded_http_crlf_framing() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("replay.warc.gz");
        append_response(
            &path,
            "https://example.org/replay",
            "HTTP/1.1 200 OK",
            &[
                ("Content-Type".into(), "text/plain; charset=utf-8".into()),
                ("X-Check".into(), "header-value".into()),
            ],
            b"replay-body",
        ).unwrap();

        let mut records = Vec::new();
        let visited = for_each_response(&path, |response| {
            records.push(response);
            Ok(())
        }).unwrap();

        assert_eq!(visited, 1);
        assert_eq!(records.len(), 1);
        assert_eq!(records[0].target_url, "https://example.org/replay");
        assert_eq!(records[0].status_line, "HTTP/1.1 200 OK");
        assert!(records[0].headers.iter().any(|(name, value)|
            name == "Content-Type" && value == "text/plain; charset=utf-8"));
        assert!(records[0].headers.iter().any(|(name, value)|
            name == "X-Check" && value == "header-value"));
        assert_eq!(records[0].body, b"replay-body");
    }

    #[test]
    fn replay_from_offset_visits_only_new_complete_members() {
        let temp = tempdir().unwrap();
        let path = temp.path().join("incremental.warc.gz");
        append_response(&path, "https://example.org/one", "HTTP/1.1 200 OK", &[], b"one").unwrap();
        let first = for_each_response_from(&path, 0, |_| Ok(())).unwrap();
        assert_eq!(first.visited, 1);
        let first_offset = first.end_offset;

        append_response(&path, "https://example.org/two", "HTTP/1.1 200 OK", &[], b"two").unwrap();
        let mut targets = Vec::new();
        let second = for_each_response_from(&path, first_offset, |response| {
            targets.push(response.target_url);
            Ok(())
        }).unwrap();
        assert_eq!(second.visited, 1);
        assert_eq!(targets, vec!["https://example.org/two".to_owned()]);
        assert_eq!(second.end_offset, std::fs::metadata(&path).unwrap().len());
    }

    #[test]
    fn replay_from_offset_rejects_non_member_boundary() {
        let temp = tempdir().unwrap();
        let path = temp.path().join("bad-offset.warc.gz");
        append_response(&path, "https://example.org/one", "HTTP/1.1 200 OK", &[], b"one").unwrap();
        assert!(for_each_response_from(&path, 1, |_| Ok(())).is_err());
    }

    #[test]
    fn recovery_preserves_complete_members_and_truncates_incomplete_tail() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("recover.warc.gz");
        append_response(&path, "https://example.org/one", "HTTP/1.1 200 OK", &[], b"one").unwrap();
        append_response(&path, "https://example.org/two", "HTTP/1.1 200 OK", &[], b"two").unwrap();
        let valid_len = std::fs::metadata(&path).unwrap().len();
        let damaged_tail = b"\x1f\x8b\x08\0partial-member";
        let mut file = OpenOptions::new().append(true).open(&path).unwrap();
        file.write_all(damaged_tail).unwrap();
        file.sync_all().unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 2);
        assert_eq!(report.valid_bytes, valid_len);
        assert_eq!(report.truncated_bytes, damaged_tail.len() as u64);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), valid_len);
        let again = recover_archive(&path).unwrap();
        assert_eq!(again.truncated_bytes, 0);
        assert_eq!(again.complete_members, 2);
    }

    #[test]
    fn recovery_discards_corrupt_member_but_keeps_valid_prefix() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("corrupt.warc.gz");
        append_response(&path, "https://example.org/good", "HTTP/1.1 200 OK", &[], b"good").unwrap();
        let valid_len = std::fs::metadata(&path).unwrap().len();
        append_response(&path, "https://example.org/bad", "HTTP/1.1 200 OK", &[], b"bad").unwrap();
        let mut bytes = std::fs::read(&path).unwrap();
        *bytes.last_mut().unwrap() ^= 0xff;
        std::fs::write(&path, bytes).unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 1);
        assert_eq!(report.valid_bytes, valid_len);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), valid_len);
    }

    #[test]
    fn recovery_rejects_valid_gzip_with_invalid_warc_payload() {
        use flate2::write::GzEncoder;

        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("invalid-record.warc.gz");
        append_response(&path, "https://example.org/good", "HTTP/1.1 200 OK", &[], b"good").unwrap();
        let valid_len = std::fs::metadata(&path).unwrap().len();

        let file = OpenOptions::new().append(true).open(&path).unwrap();
        let mut encoder = GzEncoder::new(file, Compression::default());
        encoder.write_all(b"this is gzip-valid but not a WARC response").unwrap();
        encoder.finish().unwrap().sync_all().unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 1);
        assert_eq!(report.valid_bytes, valid_len);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), valid_len);
    }

    #[test]
    fn recovery_rejects_warc_with_malformed_embedded_http_headers() {
        use flate2::write::GzEncoder;

        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("malformed-http.warc.gz");
        let block = b"HTTP/1.1 200 OK\r\nBad Header: value\r\n\r\nbody";
        let record = format!(
            "WARC/1.1\r\nWARC-Type: response\r\nWARC-Target-URI: https://example.org/\r\nContent-Length: {}\r\n\r\n",
            block.len()
        );
        let file = OpenOptions::new().create(true).append(true).open(&path).unwrap();
        let mut encoder = GzEncoder::new(file, Compression::default());
        encoder.write_all(record.as_bytes()).unwrap();
        encoder.write_all(block).unwrap();
        encoder.write_all(b"\r\n\r\n").unwrap();
        encoder.finish().unwrap().sync_all().unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 0);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), 0);
    }

    #[test]
    fn recovery_rejects_duplicate_warc_target_and_content_length_fields() {
        use flate2::write::GzEncoder;

        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("duplicate-warc-fields.warc.gz");
        let block = b"HTTP/1.1 200 OK\r\n\r\nbody";
        let record = format!(
            "WARC/1.1\r\nWARC-Type: response\r\nWARC-Target-URI: https://example.org/\r\nWARC-Target-URI: https://attacker.example/\r\nContent-Length: {}\r\nContent-Length: {}\r\n\r\n",
            block.len(), block.len()
        );
        let file = OpenOptions::new().create(true).append(true).open(&path).unwrap();
        let mut encoder = GzEncoder::new(file, Compression::default());
        encoder.write_all(record.as_bytes()).unwrap();
        encoder.write_all(block).unwrap();
        encoder.write_all(b"\r\n\r\n").unwrap();
        encoder.finish().unwrap().sync_all().unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 0);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), 0);
    }

    #[test]
    fn recovery_truncates_non_gzip_tail() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("junk.warc.gz");
        append_response(&path, "https://example.org/good", "HTTP/1.1 200 OK", &[], b"good").unwrap();
        let valid_len = std::fs::metadata(&path).unwrap().len();
        OpenOptions::new().append(true).open(&path).unwrap()
            .write_all(b"not-a-gzip-member").unwrap();

        let report = recover_archive(&path).unwrap();
        assert_eq!(report.complete_members, 1);
        assert_eq!(report.valid_bytes, valid_len);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), valid_len);
    }


    #[test]
    fn append_recovers_a_damaged_tail_before_writing_the_next_member() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("append-after-crash.warc.gz");
        append_response(&path, "https://example.org/before", "HTTP/1.1 200 OK", &[], b"before").unwrap();

        let valid_prefix_len = std::fs::metadata(&path).unwrap().len();
        let damaged_tail = b"\x1f\x8b\x08\0interrupted-gzip-member";
        OpenOptions::new().append(true).open(&path).unwrap()
            .write_all(damaged_tail).unwrap();

        // The next writer must repair the interrupted tail before appending.
        append_response(&path, "https://example.org/after", "HTTP/1.1 200 OK", &[], b"after").unwrap();

        let mut targets = Vec::new();
        let count = for_each_response(&path, |response| {
            targets.push(response.target_url);
            Ok(())
        }).unwrap();
        assert_eq!(count, 2);
        assert_eq!(targets, vec![
            "https://example.org/before".to_owned(),
            "https://example.org/after".to_owned(),
        ]);
        assert!(std::fs::metadata(&path).unwrap().len() > valid_prefix_len);
        assert_eq!(recover_archive(&path).unwrap().complete_members, 2);
    }

    #[test]
    fn replay_repairs_a_damaged_tail_before_visiting_records() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("replay-after-crash.warc.gz");
        append_response(&path, "https://example.org/complete", "HTTP/1.1 200 OK", &[], b"complete").unwrap();
        let valid_len = std::fs::metadata(&path).unwrap().len();
        OpenOptions::new().append(true).open(&path).unwrap()
            .write_all(b"partial-member-after-process-crash").unwrap();

        let mut visited_targets = Vec::new();
        assert_eq!(for_each_response(&path, |response| {
            visited_targets.push(response.target_url);
            Ok(())
        }).unwrap(), 1);

        assert_eq!(visited_targets, vec!["https://example.org/complete".to_owned()]);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), valid_len);
    }

    #[test]
    fn rejects_oversized_response_and_headers() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("oversized.warc.gz");
        let huge_body = vec![b'x'; MAX_RESPONSE_BODY_BYTES + 1];
        assert!(append_response(
            &path, "https://example.org/", "HTTP/1.1 200 OK", &[], &huge_body
        ).is_err());

        let huge_value = "x".repeat(MAX_HTTP_HEADER_BYTES + 1);
        assert!(append_response(
            &path,
            "https://example.org/",
            "HTTP/1.1 200 OK",
            &[( "X-Large".into(), huge_value )],
            b"small",
        ).is_err());
    }

    #[test]
    fn concurrent_appends_preserve_every_complete_warc_member() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("concurrent.warc.gz");
        let mut workers = Vec::new();

        for worker in 0..6 {
            let worker_path = path.clone();
            workers.push(std::thread::spawn(move || {
                for record in 0..5 {
                    let target = format!("https://example.org/{worker}/{record}");
                    append_response(
                        &worker_path,
                        &target,
                        "HTTP/1.1 200 OK",
                        &[("Content-Type".into(), "text/plain".into())],
                        b"concurrent append",
                    ).unwrap();
                }
            }));
        }

        for worker in workers {
            worker.join().expect("append worker panicked");
        }

        let visited = for_each_response(&path, |_| Ok(())).unwrap();
        assert_eq!(visited, 30);
        assert_eq!(recover_archive(&path).unwrap().complete_members, 30);
    }

    #[test]
    fn rejects_non_http_targets_and_header_injection() {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("bad.warc.gz");
        assert!(append_response(&path, "file:///etc/passwd", "HTTP/1.1 200 OK", &[], b"x").is_err());
        assert!(append_response(&path, "http://127.0.0.1/private", "HTTP/1.1 200 OK", &[], b"x").is_err());
        assert!(append_response(&path, "https://example.org/", "NOT-HTTP 200 OK", &[], b"x").is_err());
        assert!(append_response(&path, "https://example.org/", &format!("HTTP/1.1 200 {}", "x".repeat(MAX_STATUS_LINE_BYTES)), &[], b"x").is_err());
        assert!(append_response(&path, &format!("https://example.org/{}", "x".repeat(MAX_TARGET_URL_BYTES)), "HTTP/1.1 200 OK", &[], b"x").is_err());
        assert!(append_response(
            &path,
            "https://example.org/",
            "HTTP/1.1 200 OK",
            &[("X-Test".into(), "ok\r\nInjected: yes".into())],
            b"x",
        ).is_err());
    }
}
