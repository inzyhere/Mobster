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
    routing::{delete, get},
};
use deadpool_postgres::{Config as PgPoolConfig, Pool, Runtime};
use ed25519_dalek::VerifyingKey;
use postgres_native_tls::MakeTlsConnector;
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashMap, VecDeque},
    env,
    net::SocketAddr,
    sync::Arc,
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
    pool: Pool,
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

fn now_unix() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        .min(i64::MAX as u64) as i64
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

async fn health(State(state): State<AppState>) -> impl IntoResponse {
    match state.pool.get().await {
        Ok(client) => match client.simple_query("SELECT 1").await {
            Ok(_) => (StatusCode::OK, "ok"),
            Err(_) => (StatusCode::SERVICE_UNAVAILABLE, "database unavailable"),
        },
        Err(_) => (StatusCode::SERVICE_UNAVAILABLE, "database unavailable"),
    }
}

async fn list_peers(
    State(state): State<AppState>,
    Query(query): Query<ListParams>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let limit = query.limit.unwrap_or(MAX_PAGE_SIZE).clamp(1, MAX_PAGE_SIZE);
    let now = now_unix();
    let client = state.pool.get().await
        .map_err(|error| (StatusCode::SERVICE_UNAVAILABLE, error.to_string()))?;
    client.execute(
        "DELETE FROM mobster_directory.peers WHERE expires_at <= $1",
        &[&now],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;

    let (after_id, snapshot_max_id, generated_at) = match query.cursor.as_deref() {
        None | Some("") => {
            let row = client.query_one(
                "SELECT COALESCE(MAX(id), 0)::BIGINT FROM mobster_directory.peers",
                &[],
            ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
            (0i64, row.get::<_, i64>(0), now)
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

    let rows = client.query(
        "SELECT id, advertisement_json FROM mobster_directory.peers
         WHERE expires_at > $1 AND id > $2 AND id <= $3
         ORDER BY id LIMIT $4",
        &[&now, &after_id, &snapshot_max_id, &((limit + 1) as i64)],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;

    let mut entries = Vec::new();
    for row in rows {
        let row_id: i64 = row.get(0);
        let json: String = row.get(1);
        match serde_json::from_str::<SignedAdvertisement>(&json) {
            Ok(advertisement) => entries.push((row_id, advertisement)),
            Err(error) => warn!(%error, "corrupt directory advertisement skipped"),
        }
    }
    let has_more = entries.len() > limit;
    entries.truncate(limit);
    let next_cursor = if has_more {
        entries.last().map(|(row_id, _)| format!("{row_id}:{snapshot_max_id}:{generated_at}"))
    } else {
        None
    };
    let snapshot = Snapshot {
        protocol_version: 1,
        generated_at,
        next_cursor,
        advertisements: entries.into_iter().map(|(_, advertisement)| advertisement).collect(),
    };
    let mut response = Json(snapshot).into_response();
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("public, max-age=30"),
    );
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
    let node_id = &advertisement.payload.node_id;
    if !allow_rate(&state, format!("publish:{node_id}"), now, PUBLISHES_PER_MINUTE).await {
        return Err((StatusCode::TOO_MANY_REQUESTS, "publication rate limit exceeded".into()));
    }
    let payload = &advertisement.payload;
    let serialized = String::from_utf8(bytes)
        .map_err(|error| (StatusCode::BAD_REQUEST, error.to_string()))?;
    let client = state.pool.get().await
        .map_err(|error| (StatusCode::SERVICE_UNAVAILABLE, error.to_string()))?;

    let existing = client.query_opt(
        "SELECT public_key FROM mobster_directory.peers WHERE node_id = $1",
        &[&payload.node_id],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if let Some(row) = existing {
        let key: String = row.get(0);
        if key != payload.public_key {
            return Err((StatusCode::CONFLICT, "node ID is bound to another public key".into()));
        }
    }
    let endpoint_owner = client.query_opt(
        "SELECT node_id FROM mobster_directory.peers WHERE base_url = $1 AND node_id <> $2",
        &[&payload.base_url, &payload.node_id],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if endpoint_owner.is_some() {
        return Err((StatusCode::CONFLICT, "endpoint is already listed under another node identity".into()));
    }

    let result = client.execute(
        "INSERT INTO mobster_directory.peers
           (node_id, public_key, base_url, advertisement_json, expires_at, updated_at)
         VALUES ($1, $2, $3, $4, $5, $6)
         ON CONFLICT (node_id) DO UPDATE SET
           public_key = EXCLUDED.public_key,
           base_url = EXCLUDED.base_url,
           advertisement_json = EXCLUDED.advertisement_json,
           expires_at = EXCLUDED.expires_at,
           updated_at = EXCLUDED.updated_at",
        &[&payload.node_id, &payload.public_key, &payload.base_url, &serialized,
          &payload.expires_at, &now],
    ).await;
    if let Err(error) = result {
        return Err((StatusCode::CONFLICT, error.to_string()));
    }
    Ok((StatusCode::CREATED, "advertisement published"))
}

fn decode_hex<const N: usize>(value: &str) -> Result<[u8; N]> {
    if value.len() != N * 2
        || !value.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    {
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
            || now.saturating_sub(self.issued_at) > 120
        {
            bail!("withdrawal identity or timestamp is invalid");
        }
        let public_key = decode_hex::<32>(&self.public_key)?;
        let signature = decode_hex::<64>(&self.signature)?;
        if !identity::NodeIdentity::verify_node_id(&public_key, &self.node_id) {
            bail!("withdrawal node ID does not match public key");
        }
        let nonce = decode_hex::<32>(&self.nonce)?;
        let timestamp = self.issued_at.to_string();
        let bytes = [
            WITHDRAWAL_DOMAIN, self.node_id.as_bytes(), b"\0",
            self.public_key.as_bytes(), b"\0", timestamp.as_bytes(), b"\0", &nonce,
        ].concat();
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
    let mut client = state.pool.get().await
        .map_err(|error| (StatusCode::SERVICE_UNAVAILABLE, error.to_string()))?;
    let transaction = client.transaction().await
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;

    let owner = transaction.query_opt(
        "SELECT public_key FROM mobster_directory.peers WHERE node_id = $1 FOR UPDATE",
        &[&node_id],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    let owner_key = owner.map(|row| row.get::<_, String>(0));
    if owner_key.as_deref() != Some(request.public_key.as_str()) {
        return Err((StatusCode::FORBIDDEN, "withdrawal key does not own this listing".into()));
    }

    transaction.execute(
        "DELETE FROM mobster_directory.withdrawal_nonces WHERE expires_at <= $1",
        &[&now],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if let Err(_) = transaction.execute(
        "INSERT INTO mobster_directory.withdrawal_nonces(node_id, nonce, expires_at)
         VALUES ($1, $2, $3)",
        &[&node_id, &request.nonce, &now.saturating_add(120)],
    ).await {
        return Err((StatusCode::CONFLICT, "withdrawal request nonce was already used".into()));
    }

    let removed = transaction.execute(
        "DELETE FROM mobster_directory.peers WHERE node_id = $1",
        &[&node_id],
    ).await.map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    if removed != 1 {
        return Err((StatusCode::NOT_FOUND, "listing not found".into()));
    }
    transaction.commit().await
        .map_err(|error| (StatusCode::INTERNAL_SERVER_ERROR, error.to_string()))?;
    Ok((StatusCode::OK, "listing withdrawn"))
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info".into()),
        )
        .with_target(false)
        .init();

    let database_url = env::var("DATABASE_URL")
        .context("DATABASE_URL environment variable is required")?;
    let mut pg_config = PgPoolConfig::new();
    pg_config.url = Some(database_url);
    let tls = MakeTlsConnector::new(
        native_tls::TlsConnector::builder().build()
            .context("initialize PostgreSQL TLS connector")?,
    );
    let pool = pg_config.create_pool(Some(Runtime::Tokio1), tls)
        .context("create PostgreSQL connection pool")?;
    {
        let client = pool.get().await.context("connect to PostgreSQL")?;
        client.simple_query("SELECT 1").await.context("verify PostgreSQL connection")?;
    }

    let port = env::var("PORT").unwrap_or_else(|_| "8788".into())
        .parse::<u16>().context("PORT must be a valid TCP port")?;
    let bind = SocketAddr::from(([0, 0, 0, 0], port));
    let state = AppState { pool, rates: Arc::new(Mutex::new(HashMap::new())) };
    let app = Router::new()
        .route("/healthz", get(health))
        .route("/v1/directory/peers", get(list_peers).post(publish)
            .layer(DefaultBodyLimit::max(MAX_AD_BYTES)))
        .route("/v1/directory/peers/{node_id}", delete(withdraw)
            .layer(DefaultBodyLimit::max(4 * 1024)))
        .with_state(state);
    let listener = TcpListener::bind(bind).await.context("bind directory service")?;
    info!(%bind, "Mobster seed directory listening with PostgreSQL storage");
    axum::serve(listener, app).await.context("serve directory API")?;
    Ok(())
}
