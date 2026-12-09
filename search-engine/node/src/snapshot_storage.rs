use anyhow::{Context, Result, anyhow, bail};
use reqwest::{Client, redirect::Policy};
use rusty_s3::{Bucket, Credentials, S3Action, UrlStyle};
use std::{
    env,
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::{
    fs::{self, File, OpenOptions},
    io::AsyncWriteExt,
};
use tokio_util::io::ReaderStream;

const SIGNED_URL_TTL: Duration = Duration::from_secs(15 * 60);
const MAX_OBJECT_BYTES: u64 = 50 * 1024 * 1024 * 1024;

/// Private S3-compatible object storage used for durable search-node snapshots.
/// Credentials are read only from the process environment and are never logged.
pub struct SnapshotStorage {
    bucket: Bucket,
    credentials: Credentials,
    client: Client,
}

impl SnapshotStorage {
    /// Build a client from MOBSTER_STORAGE_* or the existing AWS_* environment.
    /// The endpoint must be HTTPS; redirects and ambient proxies are disabled.
    pub fn from_env() -> Result<Self> {
        let endpoint = required_env(&["MOBSTER_STORAGE_ENDPOINT", "AWS_ENDPOINT_URL_S3"])
            .context("snapshot storage endpoint is not configured")?;
        let region = required_env(&["MOBSTER_STORAGE_REGION", "AWS_REGION"])
            .context("snapshot storage region is not configured")?;
        let bucket_name = required_env(&["MOBSTER_STORAGE_BUCKET"])
            .context("MOBSTER_STORAGE_BUCKET is not configured")?;
        let access_key = required_env(&["MOBSTER_STORAGE_ACCESS_KEY_ID", "AWS_ACCESS_KEY_ID"])
            .context("snapshot storage access key is not configured")?;
        let secret_key = required_env(&["MOBSTER_STORAGE_SECRET_ACCESS_KEY", "AWS_SECRET_ACCESS_KEY"])
            .context("snapshot storage secret key is not configured")?;

        let mut endpoint_url = url::Url::parse(&endpoint)
            .context("snapshot storage endpoint is not a valid URL")?;
        if endpoint_url.scheme() != "https"
            || endpoint_url.host_str().is_none()
            || !endpoint_url.username().is_empty()
            || endpoint_url.password().is_some()
            || endpoint_url.query().is_some()
            || endpoint_url.fragment().is_some()
        {
            bail!("snapshot storage endpoint must be a clean HTTPS URL");
        }
        if !endpoint_url.path().ends_with('/') {
            let path = format!("{}/", endpoint_url.path());
            endpoint_url.set_path(&path);
        }

        let bucket = Bucket::new(endpoint_url, UrlStyle::Path, bucket_name, region)
            .context("configure private snapshot bucket")?;
        let credentials = Credentials::new(access_key, secret_key);
        let client = Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .connect_timeout(Duration::from_secs(8))
            .timeout(Duration::from_secs(30 * 60))
            .build()
            .context("create snapshot HTTP client")?;

        Ok(Self { bucket, credentials, client })
    }

    /// Stream a local file to the private bucket without buffering it in RAM.
    pub async fn upload_file(&self, object_key: &str, source: &Path) -> Result<()> {
        validate_object_key(object_key)?;
        let metadata = fs::metadata(source).await
            .with_context(|| format!("inspect snapshot source {}", source.display()))?;
        if !metadata.is_file() || metadata.len() > MAX_OBJECT_BYTES {
            bail!("snapshot object is not a regular file or exceeds the 50 GiB limit");
        }
        let file = File::open(source).await
            .with_context(|| format!("open snapshot source {}", source.display()))?;
        let action = self.bucket.put_object(Some(&self.credentials), object_key);
        let url = action.sign(SIGNED_URL_TTL);
        let response = self.client
            .put(url)
            .header(reqwest::header::CONTENT_LENGTH, metadata.len().to_string())
            .body(reqwest::Body::wrap_stream(ReaderStream::new(file)))
            .send().await
            .context("upload snapshot object")?;
        if !response.status().is_success() {
            bail!("snapshot upload failed with HTTP {}", response.status());
        }
        Ok(())
    }

    /// Download an object to a sibling temporary file, then atomically publish it.
    /// The response is consumed in bounded chunks; partial files are removed on error.
    pub async fn download_file(&self, object_key: &str, destination: &Path) -> Result<()> {
        validate_object_key(object_key)?;
        let action = self.bucket.get_object(Some(&self.credentials), object_key);
        let url = action.sign(SIGNED_URL_TTL);
        let response = self.client.get(url).send().await
            .context("download snapshot object")?;
        if !response.status().is_success() {
            bail!("snapshot download failed with HTTP {}", response.status());
        }
        if response.content_length().is_some_and(|length| length > MAX_OBJECT_BYTES) {
            bail!("snapshot object exceeds the 50 GiB limit");
        }

        let parent = destination.parent().unwrap_or_else(|| Path::new("."));
        fs::create_dir_all(parent).await
            .with_context(|| format!("create restore directory {}", parent.display()))?;
        let file_name = destination.file_name().and_then(|name| name.to_str())
            .ok_or_else(|| anyhow!("snapshot destination must have a valid file name"))?;
        let temporary: PathBuf = parent.join(format!(".{file_name}.{}.download", uuid::Uuid::new_v4()));
        let result = async {
            let mut output = OpenOptions::new().write(true).create_new(true).open(&temporary).await
                .with_context(|| format!("create temporary restore file {}", temporary.display()))?;
            let mut response = response;
            let mut total = 0u64;
            while let Some(chunk) = response.chunk().await.context("read snapshot response chunk")? {
                total = total.checked_add(chunk.len() as u64)
                    .ok_or_else(|| anyhow!("snapshot download size overflow"))?;
                if total > MAX_OBJECT_BYTES {
                    bail!("snapshot object exceeds the 50 GiB limit");
                }
                output.write_all(&chunk).await.context("write snapshot restore chunk")?;
            }
            output.sync_all().await.context("sync restored snapshot file")?;
            drop(output);
            fs::rename(&temporary, destination).await
                .with_context(|| format!("publish restored file {}", destination.display()))?;
            Ok::<(), anyhow::Error>(())
        }.await;
        if result.is_err() {
            let _ = fs::remove_file(&temporary).await;
        }
        result
    }
}

fn required_env(names: &[&str]) -> Result<String> {
    for name in names {
        if let Ok(value) = env::var(name) {
            let value = value.trim();
            if !value.is_empty() {
                return Ok(value.to_owned());
            }
        }
    }
    bail!("required environment variable is missing")
}

fn validate_object_key(key: &str) -> Result<()> {
    if key.is_empty()
        || key.len() > 1024
        || key.starts_with('/')
        || key.ends_with('/')
        || key.contains(char::from(92))
        || key.bytes().any(|byte| byte.is_ascii_control())
        || key.split('/').any(|part| part.is_empty() || part == "." || part == "..")
    {
        bail!("invalid snapshot object key");
    }
    Ok(())
}
