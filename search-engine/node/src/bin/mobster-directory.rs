#[path = "../identity.rs"]
mod identity;
#[path = "../url_safety.rs"]
mod url_safety;
#[path = "../advertisement.rs"]
mod advertisement;

use advertisement::SignedAdvertisement;
use anyhow::{Context, Result, bail};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Path, Query, State},
    http::{HeaderValue, StatusCode, header},
    response::IntoResponse,
    routing::{delete, get, post},
};
use ed25519_dalek::VerifyingKey;
use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashMap, VecDeque},
    env,
    net::SocketAddr,
    path::{Path as FsPath, PathBuf},
    sync::Arc,
    time::Duration,
};
use tokio::{net::TcpListener, sync::Mutex};
use tracing::{info, warn};

const MAX_AD_BYTES: usize = 16 * 1024;
const MAX_PAGE_SIZE: usize = 50;
const MAX_CURSOR_BYTES: usize = 512;
const MAX_RATE_IDENTITIES: usize = 4096;
const PUBLISHES_PER_MINUTE: usize = 10;
const WITHDRAWALS_PER_MINUTE: usize = 10;
const WITHDRAWAL_DOMAIN: &[u8] = b"mobster-directory-withdrawal-v1\0";

#[derive(Clone)]
struct AppState {
    database: PathBuf,
    rates: Arc<Mutex<HashMap<String, VecDeque<i64>>>>,
}

#[derive(Debug, Deserialize)]
struct ListParams {
    limit: Option<usize>,
    cursor: Option<String>,
}

#[derive(Debug, Serialize)]
struct Snapshot {
    protocol_version: u16,
    generated_at: i64,
    next_cursor: Option<String>,
    advertisements: Vec<SignedAdvertisement>,
}

#[derive(Debug, Deserialize)]
struct WithdrawalRequest {
    node_id: String,
    public_key: String,
    issued_at: i64,
    nonce: String,
    signature: String,
}

fn open_database(path: &FsPath) -> Result<Connection> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .with_context(|| format!("create directory database folder {}", parent.display()))?;
    }
    let connection = Connection::open(path).context("open directory database")?;
    connection.busy_timeout(Duration::from_secs(5))?;
    connection.execute_batch(
        "PRAGMA journal_mode=WAL;
         PRAGMA synchronous=FULL;
         CREATE TABLE IF NOT EXISTS directory_peers (
           node_id TEXT PRIMARY KEY NOT NULL,
           public_key TEXT NOT NULL,
           base_url TEXT NOT NULL UNIQUE,
           advertisement_json TEXT NOT NULL,
           expires_at INTEGER NOT NULL,
           updated_at INTEGER NOT NULL
         );
         CREATE INDEX IF NOT EXISTS directory_expiry_idx
           ON directory_peers(expires_at, node_id);
         CREATE TABLE IF NOT EXISTS directory_withdrawal_nonces (
           node_id TEXT NOT NULL,
           nonce TEXT NOT NULL,
           expires_at INTEGER NOT NULL,
           PRIMARY KEY(node_id, nonce)
         );"
    ).context("initialize directory database")?;
    Ok(connection)
}

fn now_unix() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default().as_secs().min(i64::MAX as u64) as i64
}

async fn allow_rate(state: &AppState, key: String, now: i64, limit: usize) -> bool {
    let mut rates = state.rates.lock().await;
    rates.retain(|_, entries| {
        while entries.front().is_some_and(|timestamp| now.saturating_sub(*timestamp) >= 60) {
            entries.pop_front();
        }
        !entries.is_empty()
    });
    if !rates.contains_key(&key) && rates.len() >= MAX_RATE_IDENTITIES {
        return false;
    }
    let entries = rates.entry(key).or_default();
    if entries.len() >= limit {
        return false;
    }
    entries.push_back(now);
    true
}

async fn health() -> impl IntoResponse {
    (StatusCode::OK, "ok")
}

async fn list_peers(
    State(state): State<AppState>,
    Query(query): Query<ListParams>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let limit = query.limit.unwrap_or(MAX_PAGE_SIZE).clamp(1, MAX_PAGE_SIZE);
    let now = now_unix();
    let connection = open_database(&state.database)
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    connection.execute("DELETE FROM directory_peers WHERE expires_at <= ?1", params![now])
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;

    let (after_id, snapshot_max_id, generated_at) = match query.cursor.as_deref() {
        None | Some("") => {
            let max_id = connection.query_row(
                "SELECT COALESCE(MAX(rowid), 0) FROM directory_peers",
                [],
                |row| row.get::<_, i64>(0)
            ).map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
            (0i64, max_id, now)
        }
        Some(cursor) if cursor.len() <= MAX_CURSOR_BYTES => {
            let parts = cursor.split(':').collect::<Vec<_>>();
            if parts.len() != 3 {
                return Err((StatusCode::BAD_REQUEST, "invalid cursor".into()));
            }
            let after = parts[0].parse::<i64>().ok().filter(|value| *value >= 0)
                .ok_or((StatusCode::BAD_REQUEST, "invalid cursor".into()))?;
            let max_id = parts[1].parse::<i64>().ok().filter(|value| *value >= after)
                .ok_or((StatusCode::BAD_REQUEST, "invalid cursor".into()))?;
            let issued = parts[2].parse::<i64>().ok()
                .ok_or((StatusCode::BAD_REQUEST, "invalid cursor".into()))?;
            if issued > now.saturating_add(60) || now.saturating_sub(issued) > 600 {
                return Err((StatusCode::BAD_REQUEST, "cursor expired; restart directory sync".into()));
            }
            (after, max_id, issued)
        }
        Some(_) => return Err((StatusCode::BAD_REQUEST, "cursor too long".into())),
    };

    let mut statement = connection.prepare(
        "SELECT rowid, node_id, advertisement_json FROM directory_peers
         WHERE expires_at > ?1 AND rowid > ?2 AND rowid <= ?3
         ORDER BY rowid LIMIT ?4"
    ).map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let rows = statement.query_map(params![now, after_id, snapshot_max_id, (limit + 1) as i64], |row| {
        Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?, row.get::<_, String>(2)?))
    }).map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let mut entries = Vec::new();
    for row in rows {
        let (row_id, _node_id, json) = row.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
        match serde_json::from_str::<SignedAdvertisement>(&json) {
            Ok(advertisement) => entries.push((row_id, advertisement)),
            Err(error) => warn!(%error, "corrupt directory advertisement skipped"),
        }
    }
    let has_more = entries.len() > limit;
    entries.truncate(limit);
    let next_cursor = if has_more {
        entries.last().map(|(row_id, _)| format!("{row_id}:{snapshot_max_id}:{generated_at}"))
    } else { None };
    let snapshot = Snapshot {
        protocol_version: 1,
        generated_at,
        next_cursor,
        advertisements: entries.into_iter().map(|(_, advertisement)| advertisement).collect(),
    };
    let mut response = Json(snapshot).into_response();
    response.headers_mut().insert(header::CACHE_CONTROL, HeaderValue::from_static("public, max-age=30"));
    Ok(response)
}

async fn publish(
    State(state): State<AppState>,
    Json(advertisement): Json<SignedAdvertisement>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let now = now_unix();
    let bytes = serde_json::to_vec(&advertisement)
        .map_err(|error| (StatusCode::BAD_REQUEST, error.to_string()))?;
    if bytes.len() > MAX_AD_BYTES {
        return Err((StatusCode::PAYLOAD_TOO_LARGE, "advertisement exceeds 16 KiB".into()));
    }
    advertisement.verify(now)
        .map_err(|error| (StatusCode::UNPROCESSABLE_ENTITY, error.to_string()))?;
    if !allow_rate(&state, format!("publish:{}", advertisement.payload.node_id), now, PUBLISHES_PER_MINUTE).await {
        return Err((StatusCode::TOO_MANY_REQUESTS, "publication rate limit exceeded".into()));
    }
    let payload = &advertisement.payload;
    let serialized = String::from_utf8(bytes)
        .map_err(|error| (StatusCode::BAD_REQUEST, error.to_string()))?;
    let connection = open_database(&state.database)
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let existing: Option<(String, String)> = connection.query_row(
        "SELECT public_key, base_url FROM directory_peers WHERE node_id=?1",
        params![payload.node_id],
        |row| Ok((row.get(0)?, row.get(1)?))
    ).optional().map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if let Some((key, _)) = existing {
        if key != payload.public_key {
            return Err((StatusCode::CONFLICT, "node ID is bound to another public key".into()));
        }
    }
    let endpoint_owner: Option<String> = connection.query_row(
        "SELECT node_id FROM directory_peers WHERE base_url=?1 AND node_id != ?2",
        params![payload.base_url, payload.node_id],
        |row| row.get(0)
    ).optional().map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if endpoint_owner.is_some() {
        return Err((StatusCode::CONFLICT, "endpoint is already listed under another node identity".into()));
    }
    connection.execute(
        "INSERT INTO directory_peers(node_id, public_key, base_url, advertisement_json, expires_at, updated_at)
         VALUES(?1, ?2, ?3, ?4, ?5, ?6)
         ON CONFLICT(node_id) DO UPDATE SET
           public_key=excluded.public_key, base_url=excluded.base_url,
           advertisement_json=excluded.advertisement_json,
           expires_at=excluded.expires_at, updated_at=excluded.updated_at",
        params![payload.node_id, payload.public_key, payload.base_url, serialized, payload.expires_at, now]
    ).map_err(|error| (StatusCode::CONFLICT, error.to_string()))?;
    Ok((StatusCode::CREATED, "advertisement published"))
}

fn decode_hex<const N: usize>(value: &str) -> Result<[u8; N]> {
    if value.len() != N * 2 || !value.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
        bail!("invalid lowercase hexadecimal value");
    }
    let mut output = [0u8; N];
    for (index, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16).context("invalid hex digit")? as u8;
        let low = (pair[1] as char).to_digit(16).context("invalid hex digit")? as u8;
        output[index] = (high << 4) | low;
    }
    Ok(output)
}

impl WithdrawalRequest {
    fn verify(&self, path_node_id: &str, now: i64) -> Result<()> {
        if self.node_id != path_node_id || self.issued_at < 0
            || self.issued_at > now.saturating_add(120)
            || now.saturating_sub(self.issued_at) > 120 {
            bail!("withdrawal identity or timestamp is invalid");
        }
        let public_key = decode_hex::<32>(&self.public_key)?;
        let signature = decode_hex::<64>(&self.signature)?;
        if !identity::NodeIdentity::verify_node_id(&public_key, &self.node_id) {
            bail!("withdrawal node ID does not match public key");
        }
        let nonce = decode_hex::<32>(&self.nonce)?;
        let timestamp = self.issued_at.to_string();
        let bytes = [WITHDRAWAL_DOMAIN, self.node_id.as_bytes(), b"\0",
            self.public_key.as_bytes(), b"\0", timestamp.as_bytes(), b"\0", &nonce].concat();
        let key = VerifyingKey::from_bytes(&public_key).context("invalid withdrawal public key")?;
        key.verify_strict(&bytes, &ed25519_dalek::Signature::from_bytes(&signature))
            .context("withdrawal signature verification failed")?;
        Ok(())
    }
}

async fn withdraw(
    State(state): State<AppState>,
    Path(node_id): Path<String>,
    Json(request): Json<WithdrawalRequest>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let now = now_unix();
    request.verify(&node_id, now)
        .map_err(|error| (StatusCode::UNAUTHORIZED, error.to_string()))?;
    if !allow_rate(&state, format!("withdraw:{node_id}"), now, WITHDRAWALS_PER_MINUTE).await {
        return Err((StatusCode::TOO_MANY_REQUESTS, "withdrawal rate limit exceeded".into()));
    }
    let mut connection = open_database(&state.database)
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let transaction = connection.transaction()
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let owner_key: Option<String> = transaction.query_row(
        "SELECT public_key FROM directory_peers WHERE node_id=?1",
        params![node_id],
        |row| row.get(0)
    ).optional().map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if owner_key.as_deref() != Some(request.public_key.as_str()) {
        return Err((StatusCode::FORBIDDEN, "withdrawal key does not own this listing".into()));
    }
    transaction.execute("DELETE FROM directory_withdrawal_nonces WHERE expires_at <= ?1", params![now])
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    transaction.execute(
        "INSERT INTO directory_withdrawal_nonces(node_id, nonce, expires_at) VALUES(?1, ?2, ?3)",
        params![node_id, request.nonce, now.saturating_add(120)]
    ).map_err(|_| (StatusCode::CONFLICT, "withdrawal request nonce was already used".into()))?;
    let removed = transaction.execute("DELETE FROM directory_peers WHERE node_id=?1", params![node_id])
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if removed != 1 {
        return Err((StatusCode::NOT_FOUND, "listing not found".into()));
    }
    transaction.commit().map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    Ok((StatusCode::OK, "listing withdrawn"))
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "info".into()))
        .with_target(false)
        .init();
    let mut args = env::args().skip(1);
    let data_dir = PathBuf::from(args.next().unwrap_or_else(|| "./mobster-directory-data".into()));
    let bind: SocketAddr = args.next().unwrap_or_else(|| "127.0.0.1:8788".into())
        .parse().context("invalid directory bind address")?;
    if !bind.ip().is_loopback() {
        bail!("directory service binds to loopback only; place an authenticated, rate-limited HTTPS reverse proxy in front of it");
    }
    let database = data_dir.join("directory.sqlite");
    open_database(&database)?;
    let state = AppState { database, rates: Arc::new(Mutex::new(HashMap::new())) };
    let app = Router::new()
        .route("/healthz", get(health))
        .route("/v1/directory/peers", get(list_peers).post(publish)
            .layer(DefaultBodyLimit::max(MAX_AD_BYTES)))
        .route("/v1/directory/peers/{node_id}", delete(withdraw)
            .layer(DefaultBodyLimit::max(4 * 1024)))
        .with_state(state);
    let listener = TcpListener::bind(bind).await.context("bind directory service")?;
    info!(%bind, "Mobster seed directory listening (loopback only; TLS proxy required)");
    axum::serve(listener, app).await.context("serve directory API")?;
    Ok(())
}
