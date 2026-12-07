use anyhow::{Context, Result, anyhow};
use flate2::{Compression, write::GzEncoder};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::Path,
};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use uuid::Uuid;

const MAX_RESPONSE_BODY_BYTES: usize = 10 * 1024 * 1024;
const MAX_HTTP_HEADER_BYTES: usize = 64 * 1024;
const MAX_TARGET_URL_BYTES: usize = 2_048;
const MAX_STATUS_LINE_BYTES: usize = 128;

/// Append one complete WARC response record as its own gzip member.
/// Multiple calls can append members to the same .warc.gz file.
pub fn append_response(
    archive_path: &Path,
    target_url: &str,
    status_line: &str,
    headers: &[(String, String)],
    body: &[u8],
) -> Result<()> {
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
        if name.is_empty()
            || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
            || value.bytes().any(|byte| (byte < 0x20 && byte != b'\t') || byte == 0x7f)
        {
            return Err(anyhow!("invalid HTTP header"));
        }
        http_message.extend_from_slice(name.as_bytes());
        http_message.extend_from_slice(b": ");
        http_message.extend_from_slice(value.as_bytes());
        http_message.extend_from_slice(b"\r\n");
    }
    http_message.extend_from_slice(b"\r\n");
    http_message.extend_from_slice(body);

    let date = OffsetDateTime::now_utc().format(&Rfc3339)?;
    let record_id = Uuid::new_v4();
    let warc_header = format!(
        "WARC/1.1\r\nWARC-Type: response\r\nWARC-Record-ID: <urn:uuid:{record_id}>\r\nWARC-Date: {date}\r\nWARC-Target-URI: {}\r\nWARC-Content-Type: application/http; msgtype=response\r\nContent-Length: {}\r\n\r\n",
        parsed,
        http_message.len()
    );

    if let Some(parent) = archive_path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("create WARC directory {}", parent.display()))?;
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
    encoder.finish().context("finish WARC gzip member")?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::read::MultiGzDecoder;
    use std::io::Read;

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
