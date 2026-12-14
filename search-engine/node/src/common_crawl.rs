use anyhow::{Context, Result, anyhow, bail};
use rusqlite::{Connection, OptionalExtension, params};
use sha2::{Digest, Sha256};
use std::{fs, fs::OpenOptions, io::BufRead, path::Path};

const MAX_MANIFEST_BYTES: u64 = 64 * 1024 * 1024;
const MAX_ROW_BYTES: usize = 8 * 1024;
const MAX_BATCH: usize = 1_000;

#[derive(Debug, Clone, PartialEq, Eq)]
struct Record { url: String, filename: String, offset: u64, length: u64 }

fn parse_csv_record(line: &str) -> Result<Vec<String>> {
    let mut fields = Vec::new();
    let mut field = String::new();
    let mut quoted = false;
    let mut after_quote = false;
    let mut chars = line.chars().peekable();
    while let Some(ch) = chars.next() {
        if quoted {
            if ch == '"' {
                if chars.peek() == Some(&'"') {
                    chars.next();
                    field.push('"');
                } else {
                    quoted = false;
                    after_quote = true;
                }
            } else {
                field.push(ch);
            }
        } else if after_quote {
            if ch == ',' {
                fields.push(std::mem::take(&mut field));
                after_quote = false;
            } else if !matches!(ch, ' ' | '\t' | '\r') {
                bail!("unexpected character after quoted CSV field");
            }
        } else {
            match ch {
                ',' => fields.push(std::mem::take(&mut field)),
                '"' if field.is_empty() => quoted = true,
                '"' => bail!("quote inside unquoted CSV field"),
                _ => field.push(ch),
            }
        }
    }
    if quoted { bail!("unterminated quoted CSV field"); }
    fields.push(field);
    Ok(fields)
}

fn parse_record(line:&str)->Result<Record>{
    let f=parse_csv_record(line)?;
    if f.len()!=4 { bail!("expected exactly URL, WARC filename, offset and length"); }
    let raw_url=f[0].trim();
    let parsed=crate::url_safety::validate_crawl_url(raw_url).context("manifest URL failed URL safety validation")?;
    // Normalize CDX URLs with the same URL parser used by the archive validator.
    // This avoids discarding otherwise valid captures solely because the index
    // retained host casing, a fragment, or another harmless URL spelling.
    let url=parsed.to_string();
    let filename=f[1].trim().to_owned();
    if filename.len()>2048 || !filename.starts_with("crawl-data/") || !filename.ends_with(".warc.gz")
        || filename.contains("..") || filename.contains('\\') || filename.contains('%')
        || filename.contains('?') || filename.contains('#')
        || filename.bytes().any(|x|x.is_ascii_control()) || filename.split('/').any(str::is_empty) {
        bail!("invalid Common Crawl WARC filename");
    }
    let offset=f[2].trim().parse::<u64>().context("invalid WARC offset")?;
    let length=f[3].trim().parse::<u64>().context("invalid WARC length")?;
    if length==0 || length>12*1024*1024 { bail!("WARC range length outside 12 MiB limit"); }
    offset.checked_add(length-1).ok_or_else(||anyhow!("WARC range overflows"))?;
    Ok(Record{url,filename,offset,length})
}

fn read_manifest_snapshot(path:&Path)->Result<(String,Vec<u8>)>{
    use std::io::Read;

    let file=fs::File::open(path).context("open Common Crawl manifest")?;
    let mut bytes=Vec::new();
    file.take(MAX_MANIFEST_BYTES+1)
        .read_to_end(&mut bytes)
        .context("read bounded Common Crawl manifest")?;
    if bytes.len() as u64>MAX_MANIFEST_BYTES {
        bail!("records.csv exceeds 64 MiB");
    }
    let hash=format!("{:x}",Sha256::digest(&bytes));
    Ok((hash,bytes))
}

pub struct ImportReport { pub imported:usize,pub skipped:usize,pub failed:usize,pub resumed_after_line:u64,pub complete:bool }

pub async fn import_records_csv(manifest:&Path,data_dir:&Path,max_records:usize)->Result<ImportReport>{
    import_records_csv_bounded(manifest,data_dir,max_records,3,|record| async move {
        crate::fetch::fetch_common_crawl_warc_range(&record.filename,record.offset,record.length).await
    },||Ok(())).await
}

async fn import_records_csv_with<F,Fut>(
    manifest:&Path,
    data_dir:&Path,
    max_records:usize,
    fetch:F,
)->Result<ImportReport>
where
    F: Fn(Record)->Fut,
    Fut: std::future::Future<Output=Result<Vec<u8>>>,
{
    import_records_csv_with_hook(manifest,data_dir,max_records,fetch,||Ok(())).await
}

// The hook models a process interruption after the archive is durable but before
// the SQLite checkpoint advances. Production callers use the no-op wrapper above.
async fn import_records_csv_with_hook<F,Fut,H>(
    manifest:&Path,
    data_dir:&Path,
    max_records:usize,
    fetch:F,
    after_append:H,
)->Result<ImportReport>
where
    F: Fn(Record)->Fut,
    Fut: std::future::Future<Output=Result<Vec<u8>>>,
    H: FnMut()->Result<()>,
{
    import_records_csv_bounded(manifest,data_dir,max_records,1,fetch,after_append).await
}

async fn import_records_csv_bounded<F,Fut,H>(
    manifest:&Path,data_dir:&Path,max_records:usize,workers:usize,fetch:F,mut after_append:H,
)->Result<ImportReport>
where
    F: Fn(Record)->Fut,
    Fut: std::future::Future<Output=Result<Vec<u8>>>,
    H: FnMut()->Result<()>,
{
    if !(1..=3).contains(&workers) { bail!("invalid archive worker count"); }
    if !(1..=MAX_BATCH).contains(&max_records){bail!("max-records must be 1..={MAX_BATCH}");}
    // Hash and parse the same immutable in-memory snapshot. Reopening the
    // path after hashing could otherwise import different bytes under this key.
    let (hash,manifest_bytes)=read_manifest_snapshot(manifest)?;
    fs::create_dir_all(data_dir)?;
    // Serialize importers for the same manifest across processes. The archive
    // itself has its own lock; this lock protects checkpoint read/append/update.
    use fs2::FileExt;
    let lock_path = data_dir.join(format!("common-crawl-{hash}.lock"));
    let import_lock = OpenOptions::new().create(true).read(true).write(true).open(&lock_path)
        .with_context(|| format!("open importer lock {}", lock_path.display()))?;
    import_lock.lock_exclusive().context("lock Common Crawl manifest importer")?;
    let db=Connection::open(data_dir.join("common-crawl-import.sqlite"))?;
    db.busy_timeout(std::time::Duration::from_secs(5))?;
    db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS import_checkpoint(
       manifest_sha256 TEXT PRIMARY KEY NOT NULL,last_line INTEGER NOT NULL CHECK(last_line>=0),
       completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN(0,1)));")?;
    let (checkpoint,done):(u64,bool)=db.query_row(
      "SELECT last_line,completed FROM import_checkpoint WHERE manifest_sha256=?1",
      params![hash],|r|Ok((r.get(0)?,r.get::<_,i64>(1)?!=0))).optional()?.unwrap_or((0,false));
    if done{return Ok(ImportReport{imported:0,skipped:0,failed:0,resumed_after_line:checkpoint,complete:true});}

    let mut reader=std::io::BufReader::new(std::io::Cursor::new(manifest_bytes));
    let mut line=String::new(); let mut n=0u64; let mut processed=0usize;
    let(mut imported,mut skipped,mut failed)=(0,0,0);
    let archive=data_dir.join("crawl.warc.gz");
    // Prefetch at most three ranges concurrently, but append and checkpoint
    // strictly in manifest order. A failed row cannot advance the checkpoint.
    // No detached requests: all three futures are joined before any append.
    let mut eof=false;
    'batches: while processed<max_records && !eof {
      let mut batch=Vec::new();
      while batch.len()<workers.min(max_records-processed) {
        line.clear();
        if reader.read_line(&mut line)?==0 { eof=true; break; }
        n+=1;
        if n<=checkpoint { continue; }
        let raw=line.trim_end_matches(['\r','\n']).trim();
        let record=if line.len()>MAX_ROW_BYTES {
          Some(Err(anyhow!("manifest row exceeds size limit")))
        } else if raw.is_empty() || (n==1 && raw.to_ascii_lowercase().starts_with("url,")) {
          None
        } else { Some(parse_record(raw)) };
        batch.push((n,record));
      }
      if batch.is_empty() { break; }
      let fetch_at=|i:usize| {
        let record=batch.get(i).and_then(|(_,r)|r.as_ref()).and_then(|r|r.as_ref().ok()).cloned();
        let fetch=&fetch;
        async move {
          match record { Some(r)=>Some(fetch(r).await), None=>None }
        }
      };
      let (first,second,third)=tokio::join!(fetch_at(0),fetch_at(1),fetch_at(2));
      for ((line_number,record),download) in batch.into_iter().zip([first,second,third]) {
        match record {
          None=>{},
          Some(Err(e))=>{skipped+=1;tracing::warn!(line=line_number,error=%e,"skipping invalid Common Crawl row");}
          Some(Ok(record))=>{
            let compressed=match download {
              Some(Ok(v))=>v,
              Some(Err(e))=>{failed+=1;tracing::warn!(line=line_number,error=%e,"Common Crawl fetch failed; row remains pending");break 'batches;}
              None=>return Err(anyhow!("missing archive fetch result")),
            };
            let import_key=format!("{hash}:{line_number}");
            match crate::archive::append_common_crawl_warc_gzip_member_idempotent(
              &archive,&compressed,&record.url,&import_key
            ) {
              Ok(true)=>imported+=1,
              Ok(false)=>skipped+=1,
              Err(e)=>{failed+=1;tracing::warn!(line=line_number,error=%e,"WARC rejected; row remains pending");break 'batches;}
            }
            after_append().context("simulated interruption after archive append")?;
          }
        }
        db.execute("INSERT INTO import_checkpoint(manifest_sha256,last_line,completed) VALUES(?1,?2,0)
          ON CONFLICT(manifest_sha256) DO UPDATE SET last_line=excluded.last_line",params![hash,line_number])?;
        processed+=1;
      }
    }
    let complete=failed==0 && processed<max_records;
    if complete {db.execute("INSERT INTO import_checkpoint(manifest_sha256,last_line,completed) VALUES(?1,?2,1)
      ON CONFLICT(manifest_sha256) DO UPDATE SET last_line=excluded.last_line,completed=1",params![hash,n])?;}
    Ok(ImportReport{imported,skipped,failed,resumed_after_line:checkpoint,complete})
}

#[cfg(test)]
mod tests{
 use super::*;
 #[test]
 fn manifest_records_reject_unsafe_warc_paths_and_invalid_ranges() {
   let valid = "https://example.org/page,crawl-data/CC-MAIN-2026-47/segment.warc.gz,0,10";
   assert!(parse_record(valid).is_ok());

   for filename in [
     "../escape.warc.gz",
     "crawl-data/../escape.warc.gz",
     "crawl-data/%2e%2e/escape.warc.gz",
     "crawl-data//segment.warc.gz",
     "crawl-data/segment.warc.gz?query",
     "crawl-data/segment.warc.gz#fragment",
     "/crawl-data/segment.warc.gz",
   ] {
     let row = format!("https://example.org/page,{filename},0,10");
     assert!(parse_record(&row).is_err(), "accepted unsafe filename: {filename}");
   }

   for (offset, length) in [
     ("0", "0"),
     ("0", "12582913"),
     ("18446744073709551615", "2"),
   ] {
     let row = format!("https://example.org/page,crawl-data/segment.warc.gz,{offset},{length}");
     assert!(parse_record(&row).is_err(), "accepted invalid range: {offset}+{length}");
   }

   let max_allowed = "https://example.org/page,crawl-data/segment.warc.gz,0,12582912";
   assert!(parse_record(max_allowed).is_ok());
 }
 #[test]
 fn manifest_snapshot_is_bounded_and_hashes_exact_bytes() {
   let temp=tempfile::tempdir().unwrap();
   let path=temp.path().join("records.csv");
   let bytes=b"https://example.org/,crawl-data/x.warc.gz,0,10\\n";
   std::fs::write(&path,bytes).unwrap();

   let (hash,snapshot)=read_manifest_snapshot(&path).unwrap();
   assert_eq!(snapshot,bytes);
   assert_eq!(hash,format!("{:x}",Sha256::digest(bytes)));

   std::fs::write(&path,vec![b'x';MAX_MANIFEST_BYTES as usize+1]).unwrap();
   assert!(read_manifest_snapshot(&path).is_err());
 }
 #[test] fn quoted_csv_fields(){assert_eq!(parse_csv_record(r#""https://example.org/a,b","crawl-data/x.warc.gz",12,34"#).unwrap(),
 vec!["https://example.org/a,b","crawl-data/x.warc.gz","12","34"]);}
 #[test] fn malformed_csv_is_rejected(){
   assert!(parse_csv_record(r#""broken,x"#).is_err());
   assert!(parse_csv_record(r#"bad"quote,x"#).is_err());
   assert!(parse_record("https://example.org/,crawl-data/x.warc.gz,0,10,unexpected").is_err());
   assert!(parse_record("https://example.org/,crawl-data/x.warc.gz,0").is_err());
 }
 #[tokio::test]
 async fn importer_checkpoints_and_resumes_without_reprocessing_prior_rows(){
   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("records.csv");
   std::fs::write(&manifest,
     "not-a-url,crawl-data/a.warc.gz,0,10\nnot-a-url,crawl-data/b.warc.gz,0,10\nnot-a-url,crawl-data/c.warc.gz,0,10\n"
   ).unwrap();
   let data=temp.path().join("data");

   let first=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(first.skipped,1);
   assert_eq!(first.failed,0);
   assert_eq!(first.resumed_after_line,0);
   assert!(!first.complete);

   let second=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(second.skipped,1);
   assert_eq!(second.resumed_after_line,1);
   assert!(!second.complete);

   let third=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(third.skipped,1);
   assert_eq!(third.resumed_after_line,2);
   assert!(!third.complete);

   let finished=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(finished.skipped,0);
   assert_eq!(finished.resumed_after_line,3);
   assert!(finished.complete);

   let repeated=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(repeated.skipped,0);
   assert!(repeated.complete);
 }

 #[tokio::test]
 async fn failed_fetch_does_not_advance_checkpoint_and_can_resume(){
   use flate2::{write::GzEncoder,Compression};
   use std::io::Write;

   fn warc_fixture(target:&str)->Vec<u8>{
     let http=b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\nretry fixture";
     let header=format!(
       "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: {target}\r\nContent-Length: {}\r\n\r\n",
       http.len()
     );
     let mut encoder=GzEncoder::new(Vec::new(),Compression::default());
     encoder.write_all(header.as_bytes()).unwrap();
     encoder.write_all(http).unwrap();
     encoder.write_all(b"\r\n\r\n").unwrap();
     encoder.finish().unwrap()
   }

   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("retry-records.csv");
   let data=temp.path().join("data");
   let first_url="https://example.org/first";
   let second_url="https://example.org/second";
   let first=warc_fixture(first_url);
   let second=warc_fixture(second_url);
   std::fs::write(&manifest,format!(
     "{first_url},crawl-data/first.warc.gz,0,{}\n{second_url},crawl-data/second.warc.gz,0,{}\n",
     first.len(),second.len()
   )).unwrap();

   let first_bytes=first.clone();
   let failed=import_records_csv_with(&manifest,&data,10,move |record|{
     let bytes=first_bytes.clone();
     async move {
       if record.url==first_url {
         Ok(bytes)
       } else {
         Err(anyhow!("simulated temporary range-fetch failure"))
       }
     }
   }).await.unwrap();
   assert_eq!(failed.imported,1);
   assert_eq!(failed.failed,1);
   assert!(!failed.complete);
   assert_eq!(failed.resumed_after_line,0);

   let second_bytes=second.clone();
   let retried=import_records_csv_with(&manifest,&data,10,move |record|{
     assert_eq!(record.url,second_url,"successful first row must not be fetched again");
     let bytes=second_bytes.clone();
     async move { Ok(bytes) }
   }).await.unwrap();
   assert_eq!(retried.imported,1);
   assert_eq!(retried.failed,0);
   assert!(retried.complete);
   assert_eq!(retried.resumed_after_line,1);

   let mut targets=Vec::new();
   assert_eq!(crate::archive::for_each_response(&data.join("crawl.warc.gz"),|response|{
     targets.push(response.target_url);
     Ok(())
   }).unwrap(),2);
   assert_eq!(targets,vec![first_url.to_owned(),second_url.to_owned()]);
 }

 #[tokio::test]
 async fn failed_archive_append_does_not_advance_checkpoint_and_can_resume(){
   use flate2::{write::GzEncoder,Compression};
   use std::io::Write;

   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("append-failure-records.csv");
   let data=temp.path().join("data");
   let target="https://example.org/archive-retry";
   let http=b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\narchive retry fixture";
   let warc=format!(
     "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: {target}\r\nContent-Length: {}\r\n\r\n",
     http.len()
   );
   let mut encoder=GzEncoder::new(Vec::new(),Compression::default());
   encoder.write_all(warc.as_bytes()).unwrap();
   encoder.write_all(http).unwrap();
   encoder.write_all(b"\r\n\r\n").unwrap();
   let compressed=encoder.finish().unwrap();
   std::fs::write(&manifest,format!(
     "{target},crawl-data/retry.warc.gz,0,{}\n",compressed.len()
   )).unwrap();

   std::fs::create_dir_all(&data).unwrap();
   // Occupy the archive filename with a directory so archive creation fails
   // after the fetch succeeds but before the manifest checkpoint can advance.
   let archive=data.join("crawl.warc.gz");
   std::fs::create_dir(&archive).unwrap();

   let fetch_count=std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
   let count=fetch_count.clone();
   let fixture=compressed.clone();
   let failed=import_records_csv_with(&manifest,&data,10,move |_|{
     count.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
     let bytes=fixture.clone();
     async move { Ok(bytes) }
   }).await.unwrap();

   assert_eq!(failed.imported,0);
   assert_eq!(failed.failed,1);
   assert!(!failed.complete);
   assert_eq!(failed.resumed_after_line,0);
   assert_eq!(fetch_count.load(std::sync::atomic::Ordering::SeqCst),1);

   std::fs::remove_dir(&archive).unwrap();
   let count=fetch_count.clone();
   let fixture=compressed.clone();
   let retried=import_records_csv_with(&manifest,&data,10,move |_|{
     count.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
     let bytes=fixture.clone();
     async move { Ok(bytes) }
   }).await.unwrap();

   assert_eq!(retried.imported,1);
   assert_eq!(retried.failed,0);
   assert!(retried.complete);
   assert_eq!(retried.resumed_after_line,0);
   assert_eq!(fetch_count.load(std::sync::atomic::Ordering::SeqCst),2);

   let mut targets=Vec::new();
   assert_eq!(crate::archive::for_each_response(&archive,|response|{
     targets.push(response.target_url);
     Ok(())
   }).unwrap(),1);
   assert_eq!(targets,vec![target.to_owned()]);

   let repeated=import_records_csv_with(&manifest,&data,10,|_| async {
     panic!("completed manifest must not fetch again");
     #[allow(unreachable_code)]
     Ok(Vec::new())
   }).await.unwrap();
   assert!(repeated.complete);
   assert_eq!(repeated.imported,0);
   assert_eq!(fetch_count.load(std::sync::atomic::Ordering::SeqCst),2);
 }

 #[tokio::test]
 async fn crash_after_archive_append_before_checkpoint_is_idempotent_on_retry(){
   use flate2::{write::GzEncoder,Compression};
   use std::io::Write;

   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("crash-window-records.csv");
   let data=temp.path().join("data");
   let target="https://example.org/crash-window";
   let http=b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\ncrash window fixture";
   let warc=format!(
     "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: {target}\r\nContent-Length: {}\r\n\r\n",
     http.len()
   );
   let mut encoder=GzEncoder::new(Vec::new(),Compression::default());
   encoder.write_all(warc.as_bytes()).unwrap();
   encoder.write_all(http).unwrap();
   encoder.write_all(b"\r\n\r\n").unwrap();
   let compressed=encoder.finish().unwrap();
   std::fs::write(&manifest,format!(
     "{target},crawl-data/crash-window.warc.gz,0,{}\n",compressed.len()
   )).unwrap();

   let fetch_count=std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
   let count=fetch_count.clone();
   let fixture=compressed.clone();
   let interrupted=import_records_csv_with_hook(
     &manifest,&data,10,
     move |_|{
       count.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
       let bytes=fixture.clone();
       async move {Ok(bytes)}
     },
     ||Err(anyhow!("simulated process crash before checkpoint commit")),
   ).await;
   assert!(interrupted.is_err());
   assert_eq!(fetch_count.load(std::sync::atomic::Ordering::SeqCst),1);

   // The first archive append survived, while no manifest checkpoint did.
   let db=Connection::open(data.join("common-crawl-import.sqlite")).unwrap();
   let checkpoint:Option<u64>=db.query_row(
     "SELECT last_line FROM import_checkpoint LIMIT 1",[],|row|row.get(0)
   ).optional().unwrap();
   assert_eq!(checkpoint,None);
   assert_eq!(crate::archive::for_each_response(&data.join("crawl.warc.gz"),|_|Ok(())).unwrap(),1);

   let count=fetch_count.clone();
   let fixture=compressed.clone();
   let retried=import_records_csv_with(&manifest,&data,10,move |_|{
     count.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
     let bytes=fixture.clone();
     async move {Ok(bytes)}
   }).await.unwrap();
   assert_eq!(retried.imported,0);
   assert_eq!(retried.skipped,1,"retry must detect the already archived import key");
   assert_eq!(retried.failed,0);
   assert!(retried.complete);
   assert_eq!(retried.resumed_after_line,0);
   assert_eq!(fetch_count.load(std::sync::atomic::Ordering::SeqCst),2);

   let mut targets=Vec::new();
   assert_eq!(crate::archive::for_each_response(&data.join("crawl.warc.gz"),|response|{
     targets.push(response.target_url);
     Ok(())
   }).unwrap(),1);
   assert_eq!(targets,vec![target.to_owned()]);
 }

 #[tokio::test]
 async fn importer_fetches_and_appends_a_valid_manifest_capture(){
   use flate2::{write::GzEncoder,Compression};
   use std::io::Write;

   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("valid-records.csv");
   let data=temp.path().join("data");
   let target="https://example.org/from-common-crawl";
   let http=b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<title>Common Crawl Fixture</title>";
   let warc=format!(
     "WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: {target}\r\nContent-Length: {}\r\n\r\n",
     http.len()
   );
   let mut encoder=GzEncoder::new(Vec::new(),Compression::default());
   encoder.write_all(warc.as_bytes()).unwrap();
   encoder.write_all(http).unwrap();
   encoder.write_all(b"\r\n\r\n").unwrap();
   let compressed=encoder.finish().unwrap();
   std::fs::write(&manifest,format!("{target},crawl-data/test.warc.gz,0,{}\n",compressed.len())).unwrap();

   let fetched=std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
   let fetched_in_call=fetched.clone();
   let fixture=compressed.clone();
   let report=import_records_csv_with(&manifest,&data,10,move |record| {
     assert_eq!(record.filename,"crawl-data/test.warc.gz");
     assert_eq!(record.offset,0);
     assert_eq!(record.length,fixture.len() as u64);
     fetched_in_call.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
     let bytes=fixture.clone();
     async move { Ok(bytes) }
   }).await.unwrap();

   assert_eq!(report.imported,1);
   assert_eq!(report.skipped,0);
   assert_eq!(report.failed,0);
   assert!(report.complete);
   assert_eq!(fetched.load(std::sync::atomic::Ordering::SeqCst),1);

   let mut imported=Vec::new();
   assert_eq!(crate::archive::for_each_response(&data.join("crawl.warc.gz"),|response|{
     imported.push(response);
     Ok(())
   }).unwrap(),1);
   assert_eq!(imported[0].target_url,target);
   assert_eq!(imported[0].body,b"<title>Common Crawl Fixture</title>");

   let repeated=import_records_csv_with(&manifest,&data,10,|_| async {
     panic!("completed manifest must not fetch again");
     #[allow(unreachable_code)]
     Ok(Vec::new())
   }).await.unwrap();
   assert!(repeated.complete);
   assert_eq!(repeated.imported,0);
 }

 #[tokio::test]
 async fn changed_manifest_content_gets_an_independent_checkpoint(){
   let temp=tempfile::tempdir().unwrap();
   let manifest=temp.path().join("mutable-records.csv");
   let data=temp.path().join("data");

   std::fs::write(&manifest,
     "not-a-url,crawl-data/old-a.warc.gz,0,10\nnot-a-url,crawl-data/old-b.warc.gz,0,10\n"
   ).unwrap();
   let first=import_records_csv(&manifest,&data,1).await.unwrap();
   assert_eq!(first.skipped,1);
   assert_eq!(first.resumed_after_line,0);
   assert!(!first.complete);

   // Same path, different bytes: the content hash must prevent reuse of the old cursor.
   std::fs::write(&manifest,
     "not-a-url,crawl-data/new-only.warc.gz,0,10\n"
   ).unwrap();
   let changed=import_records_csv(&manifest,&data,10).await.unwrap();
   assert_eq!(changed.skipped,1);
   assert_eq!(changed.failed,0);
   assert_eq!(changed.resumed_after_line,0);
   assert!(changed.complete);

   let db=Connection::open(data.join("common-crawl-import.sqlite")).unwrap();
   let checkpoints:i64=db.query_row(
     "SELECT COUNT(*) FROM import_checkpoint",[],|row|row.get(0)
   ).unwrap();
   assert_eq!(checkpoints,2,"each distinct manifest hash needs its own checkpoint");
 }

 #[test] fn record_limits_and_url_policy(){assert!(parse_record("https://example.org/,crawl-data/x.warc.gz,0,10").is_ok());
 let normalized=parse_record("HTTPS://EXAMPLE.ORG/page#section,crawl-data/x.warc.gz,0,10").unwrap();
 assert_eq!(normalized.url,"https://example.org/page");
 assert!(parse_record("http://127.0.0.1/,crawl-data/x.warc.gz,0,10").is_err());
 assert!(parse_record("https://example.org/,../x.warc.gz,0,10").is_err());
 assert!(parse_record("https://example.org/,crawl-data/x.warc.gz,0,0").is_err());}
}
