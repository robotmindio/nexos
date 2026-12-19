use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, FileTypeExt, MetadataExt, OpenOptionsExt};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail, ensure};
use chrono::{TimeDelta, Utc};
use clap::{Parser, Subcommand, ValueEnum};
use fs2::FileExt;
use nexos_local_runtime::{
    MAX_TEXT_BYTES, VERSION, action_digest, digest, id, now, read_frame, timestamp, valid_id,
    write_frame,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde::Deserialize;
use serde_json::{Value, json};

const WRITE: &str = "urn:nexos:capability:write-note";
const RECONCILE: &str = "urn:nexos:capability:inspect-note";
const PROVIDER: &str = "urn:nexos:provider:managed-files";
const PROFILE: &str = "local-workspace-candidate";
const WORKSPACE_LIMIT: i64 = 256 * 1024;
const INVOCATION_LIMIT: i64 = 64;

#[derive(Clone, Copy, PartialEq, ValueEnum)]
enum Fault {
    #[value(name = "after-admission")]
    Admission,
    #[value(name = "after-dispatch")]
    Dispatch,
    #[value(name = "after-worker-write")]
    WorkerWrite,
    #[value(name = "after-publish")]
    Publication,
}

#[derive(Parser)]
#[command(about = "Run the NexOS local managed-workspace candidate")]
struct Args {
    #[arg(long)]
    state: PathBuf,
    #[command(subcommand)]
    command: Start,
}

#[derive(Subcommand)]
enum Start {
    Init {
        workspace: String,
        #[arg(long)]
        without_write_grant: bool,
    },
    Serve {
        #[arg(long)]
        disposable: bool,
        #[arg(long, value_enum)]
        checkpoint_exit: Option<Fault>,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    protocol_version: String,
    request_id: String,
    method: String,
    params: Value,
}

struct Rejection {
    code: &'static str,
    message: &'static str,
}

type Reply<T> = std::result::Result<T, Rejection>;

fn invalid(message: &'static str) -> Rejection {
    Rejection {
        code: "invalid_request",
        message,
    }
}

fn unavailable(err: anyhow::Error) -> Rejection {
    eprintln!("nexosd: {err:#}");
    Rejection {
        code: "provider_unavailable",
        message: "the local journal or artifact operation failed",
    }
}

impl From<rusqlite::Error> for Rejection {
    fn from(error: rusqlite::Error) -> Self {
        unavailable(error.into())
    }
}

struct Workspace {
    id: String,
    name: String,
    uid: u32,
    grant: Option<String>,
    expires: String,
}

impl Workspace {
    fn principal(&self) -> String {
        format!("urn:nexos:principal:linux-uid-{}", self.uid)
    }
    fn resource(&self) -> String {
        self.id.replace(":workspace:", ":resource:")
    }
    fn budget(&self) -> String {
        self.id.replace(":workspace:", ":budget:")
    }
    fn suffix(&self) -> &str {
        self.id.strip_prefix("urn:nexos:workspace:").unwrap()
    }
}

struct Broker {
    state: PathBuf,
    db: Connection,
    _lock: File,
    incarnation: String,
    build: String,
    exec: PathBuf,
    uid: u32,
    manifest: Value,
    manifest_digest: String,
    inspect_manifest: Value,
    fault: Option<Fault>,
}

fn mkdir_owned(path: &Path, uid: u32) -> Result<()> {
    match DirBuilder::new().mode(0o700).create(path) {
        Ok(()) => (),
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
        Err(e) => return Err(e.into()),
    }
    let m = fs::symlink_metadata(path)?;
    ensure!(
        m.is_dir() && m.uid() == uid && m.mode() & 0o077 == 0,
        "state directories must be owned by the caller and private"
    );
    Ok(())
}

fn private_file(path: &Path) -> Result<File> {
    Ok(OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)?)
}

fn sync_dir(path: &Path) -> Result<()> {
    Ok(File::open(path)?.sync_all()?)
}

fn canonical(value: &Value) -> Result<Vec<u8>> {
    Ok(serde_json_canonicalizer::to_vec(value)?)
}

fn capability(build: &str, inspect: bool, reconciliation: Value) -> Value {
    json!({
        "schema_version": VERSION, "kind": "capability",
        "id": if inspect {RECONCILE} else {WRITE},
        "version": VERSION, "provider_id": PROVIDER, "provider_build_digest": build,
        "title": if inspect {"Inspect a managed note"} else {"Write a managed note"},
        "input_schema": if inspect {
            json!({"type":"object","properties":{"invocation_id":{"type":"string"}},"additionalProperties":false,"required":["invocation_id"]})
        } else {
            json!({"type":"object","properties":{"text":{"type":"string","minLength":1,"maxLength":MAX_TEXT_BYTES}},"additionalProperties":false,"required":["text"]})
        },
        "output_schema": {"type":"object"},
        "effects": {
            "mutation": if inspect {"none"} else {"managed_data"}, "disclosure": "local_only",
            "reversibility": if inspect {"not_applicable"} else {"irreversible"},
            "idempotency": "intrinsic", "reconciliation": if inspect {"unsupported"} else {"supported"},
            "cost": "enforced_limit"
        },
        "required_operation": if inspect {"managed.read"} else {"managed.write"},
        "requested_profiles":[PROFILE], "idempotency_window_ms":null,
        "reconciliation_capability":reconciliation, "recovery_contract":null
    })
}

impl Broker {
    fn open(state: PathBuf, fault: Option<Fault>) -> Result<Self> {
        let uid = unsafe { libc::geteuid() };
        ensure!(uid != 0, "the local broker must run unprivileged");
        mkdir_owned(&state, uid)?;
        mkdir_owned(&state.join("artifacts"), uid)?;
        let lock = private_file(&state.join("broker.lock"))?;
        ensure!(
            lock.metadata()?.is_file(),
            "broker lock must be a regular file"
        );
        FileExt::try_lock_exclusive(&lock)
            .context("another broker or bootstrap command owns this state")?;
        let staging = state.join("staging");
        mkdir_owned(&staging, uid)?;
        // Only the active broker can publish a staging file. An interrupted
        // worker may still hold its descriptor, so unlink by staging name.
        for entry in fs::read_dir(&staging)? {
            let entry = entry?;
            let metadata = fs::symlink_metadata(entry.path())?;
            ensure!(
                entry
                    .file_name()
                    .as_encoded_bytes()
                    .starts_with(b".pending-")
                    && metadata.is_file()
                    && metadata.uid() == uid,
                "unexpected file in the broker staging directory"
            );
            fs::remove_file(entry.path())?;
        }
        sync_dir(&staging)?;
        let db_path = state.join("local.sqlite");
        let db_file = private_file(&db_path)?;
        let m = db_file.metadata()?;
        ensure!(
            m.is_file() && m.uid() == uid && m.mode() & 0o077 == 0,
            "metadata must be a private regular file"
        );
        let mut db = Connection::open(&db_path)?;
        let mode: String = db.query_row("PRAGMA journal_mode=WAL", [], |r| r.get(0))?;
        db.execute_batch("PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;")?;
        let synchronous: i64 = db.query_row("PRAGMA synchronous", [], |r| r.get(0))?;
        ensure!(
            mode == "wal" && synchronous == 2,
            "SQLite WAL with synchronous=FULL is required"
        );
        let version: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        if version == 0 {
            let migration = db.transaction()?;
            migration.execute_batch("
                CREATE TABLE authority (incarnation TEXT NOT NULL);
                CREATE TABLE workspace (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
                    uid INTEGER NOT NULL, write_grant TEXT, expires TEXT NOT NULL);
                CREATE TABLE action (id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL,
                    value BLOB NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE invocation (id TEXT PRIMARY KEY, workspace TEXT NOT NULL REFERENCES workspace(id),
                    key TEXT NOT NULL, action_id TEXT NOT NULL REFERENCES action(id), reserved INTEGER NOT NULL,
                    state TEXT NOT NULL, UNIQUE(workspace,key));
                CREATE TABLE dispatch (id TEXT PRIMARY KEY, invocation TEXT NOT NULL REFERENCES invocation(id),
                    record TEXT NOT NULL);
                CREATE TABLE receipt (id TEXT PRIMARY KEY, invocation TEXT NOT NULL REFERENCES invocation(id),
                    record TEXT NOT NULL);
                CREATE TABLE usage (id TEXT PRIMARY KEY, record TEXT NOT NULL);
                PRAGMA user_version=1;
            ")?;
            migration.execute("INSERT INTO authority VALUES (?)", [id("authority")])?;
            migration.commit()?;
            sync_dir(&state)?;
        } else {
            ensure!(version == 1, "unsupported local metadata version");
        }
        let incarnation = db.query_row("SELECT incarnation FROM authority", [], |r| r.get(0))?;
        let exec = std::env::current_exe()?;
        let build = digest(&fs::read(&exec)?);
        let inspect_manifest = capability(&build, true, Value::Null);
        let manifest = capability(
            &build,
            false,
            json!({
                "id":RECONCILE, "version":VERSION, "manifest_digest":digest(&canonical(&inspect_manifest)?)
            }),
        );
        let manifest_digest = digest(&canonical(&manifest)?);
        Ok(Self {
            state,
            db,
            _lock: lock,
            incarnation,
            build,
            exec,
            uid,
            manifest,
            manifest_digest,
            inspect_manifest,
            fault,
        })
    }

    fn init(&self, name: &str, with_grant: bool) -> Result<Value> {
        ensure!(
            !name.is_empty()
                && name.len() <= 64
                && name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b)),
            "workspace name must contain 1 to 64 letters, digits, dashes or underscores"
        );
        if self.find_workspace(name)?.is_some() {
            bail!("workspace name already exists");
        }
        let workspace = Workspace {
            id: id("workspace"),
            name: name.to_owned(),
            uid: self.uid,
            grant: with_grant.then(|| id("grant")),
            expires: (Utc::now() + TimeDelta::days(7))
                .to_rfc3339_opts(chrono::SecondsFormat::Millis, true),
        };
        let artifacts = self.artifacts(&workspace);
        mkdir_owned(&artifacts, self.uid)?;
        sync_dir(&self.state.join("artifacts"))?;
        self.db.execute(
            "INSERT INTO workspace VALUES (?,?,?,?,?)",
            params![
                workspace.id,
                workspace.name,
                workspace.uid,
                workspace.grant,
                workspace.expires
            ],
        )?;
        Ok(self.workspace_json(&workspace))
    }

    fn artifacts(&self, w: &Workspace) -> PathBuf {
        self.state.join("artifacts").join(w.suffix())
    }

    fn find_workspace(&self, key: &str) -> Result<Option<Workspace>> {
        Ok(self
            .db
            .query_row(
                "SELECT id,name,uid,write_grant,expires FROM workspace WHERE id=?1 OR name=?1",
                [key],
                |r| {
                    Ok(Workspace {
                        id: r.get(0)?,
                        name: r.get(1)?,
                        uid: r.get(2)?,
                        grant: r.get(3)?,
                        expires: r.get(4)?,
                    })
                },
            )
            .optional()?)
    }

    fn workspace(&self, value: &Value, uid: u32) -> Reply<Workspace> {
        let key = value
            .as_str()
            .ok_or_else(|| invalid("workspace identifier is required"))?;
        self.find_workspace(key)
            .map_err(unavailable)?
            .filter(|w| w.uid == uid)
            .ok_or(Rejection {
                code: "permission_denied",
                message: "workspace does not belong to the authenticated peer",
            })
    }

    fn binding(&self) -> Value {
        json!({"id":WRITE,"version":VERSION,"manifest_digest":self.manifest_digest})
    }

    fn workspace_json(&self, w: &Workspace) -> Value {
        json!({
            "id": w.id, "name": w.name, "principal_id": w.principal(),
            "grant_id": w.grant, "grant_expires_at":w.expires, "authority_incarnation_id":self.incarnation,
            "authority_epoch":0, "resource_id":w.resource(), "resource_revision":0,
            "managed_artifacts":self.artifacts(w), "profile":PROFILE
        })
    }

    fn authorize(&self, req: &Value, w: &Workspace) -> Reply<()> {
        if req["workspace_id"] != w.id
            || req["principal_id"] != w.principal()
            || w.grant.is_none()
            || req["grant_id"].as_str() != w.grant.as_deref()
            || req["authority_incarnation_id"] != self.incarnation
            || req["authority_epoch"] != 0
        {
            return Err(Rejection {
                code: "permission_denied",
                message: "an active write grant and matching authenticated workspace are required",
            });
        }
        if timestamp(&json!(w.expires)).map_err(unavailable)? <= Utc::now() {
            return Err(Rejection {
                code: "grant_expired",
                message: "workspace write grant expired",
            });
        }
        Ok(())
    }

    fn call(&mut self, req: Envelope, uid: u32) -> Reply<Value> {
        if req.protocol_version != VERSION {
            return Err(Rejection {
                code: "unsupported_version",
                message: "supported protocol is 0.1.0",
            });
        }
        let input = req.params;
        match req.method.as_str() {
            "session.hello" => {
                exact_fields(&input, &[])?;
                Ok(
                    json!({"profile":PROFILE,"production":false,"principal_id":format!("urn:nexos:principal:linux-uid-{uid}")}),
                )
            }
            "workspaces.get" => {
                exact_fields(&input, &["workspace_id"])?;
                Ok(self.workspace_json(&self.workspace(&input["workspace_id"], uid)?))
            }
            "capabilities.list" => {
                exact_fields(&input, &["workspace_id"])?;
                let w = self.workspace(&input["workspace_id"], uid)?;
                let mut descriptors = vec![self.inspect_manifest.clone()];
                if w.grant.is_some()
                    && timestamp(&json!(w.expires)).map_err(unavailable)? > Utc::now()
                {
                    descriptors.push(self.manifest.clone());
                }
                Ok(json!({"capabilities":descriptors,"next_cursor":null}))
            }
            "invocations.prepare" => self.prepare(&input, uid),
            "invocations.commit" => self.commit(&input, uid),
            "invocations.get" | "receipts.list" | "resources.inspect" => {
                exact_fields(&input, &["workspace_id", "invocation_id"])?;
                let workspace = self.workspace(&input["workspace_id"], uid)?;
                let invocation = input["invocation_id"]
                    .as_str()
                    .ok_or_else(|| invalid("invocation identifier is required"))?;
                self.status(&workspace, invocation)
            }
            _ => Err(invalid("method unavailable in the local candidate")),
        }
    }

    fn prepare(&self, req: &Value, uid: u32) -> Reply<Value> {
        exact_fields(
            req,
            &[
                "schema_version",
                "kind",
                "workspace_id",
                "task_id",
                "principal_id",
                "grant_id",
                "authority_incarnation_id",
                "authority_epoch",
                "branch_id",
                "capability",
                "input",
                "expected_preconditions",
                "deadline",
            ],
        )?;
        let workspace = self.workspace(&req["workspace_id"], uid)?;
        self.authorize(req, &workspace)?;
        if req["schema_version"] != VERSION
            || req["kind"] != "preparation_request"
            || !valid_id(&req["task_id"], "task")
            || !req["branch_id"].is_null()
        {
            return Err(invalid("unsupported preparation shape"));
        }
        if req["capability"] != self.binding() {
            return Err(Rejection {
                code: "unsupported_version",
                message: "capability version or manifest does not match",
            });
        }
        exact_fields(&req["input"], &["text"])?;
        let content = req["input"]["text"]
            .as_str()
            .ok_or_else(|| invalid("note text must be UTF-8 text"))?;
        if content.is_empty() || content.len() > MAX_TEXT_BYTES {
            return Err(invalid("note text must contain 1 to 16384 UTF-8 bytes"));
        }
        let preconditions = json!([{"resource_id":workspace.resource(),"expected_revision":0}]);
        if req["expected_preconditions"] != preconditions {
            return Err(Rejection {
                code: "precondition_conflict",
                message: "resource or revision differs from the workspace's managed scope",
            });
        }
        let deadline =
            timestamp(&req["deadline"]).map_err(|_| invalid("valid UTC deadline required"))?;
        let current = Utc::now();
        if deadline <= current || deadline > current + TimeDelta::hours(1) {
            return Err(invalid("deadline must be in the next hour"));
        }
        let mut identity = req.clone();
        identity.as_object_mut().unwrap().remove("deadline");
        let identity = digest(&canonical(&identity).map_err(unavailable)?);
        let found: Option<(Vec<u8>, String)> = self
            .db
            .query_row(
                "SELECT value,digest FROM action WHERE identity=?",
                [identity.as_str()],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        if let Some((bytes, digest)) = found {
            let action: Value =
                serde_json::from_slice(&bytes).map_err(|e| unavailable(e.into()))?;
            return Ok(json!({"prepared_action":action,"action_digest":digest}));
        }
        let w = workspace;
        let action = json!({
            "schema_version":VERSION, "kind":"prepared_action", "id":id("action"),
            "workspace_id":w.id, "task_id":req["task_id"], "principal_id":req["principal_id"], "grant_id":req["grant_id"],
            "authority_incarnation_id":self.incarnation,"authority_epoch":0,"branch_id":null,
            "capability":self.binding(),"provider_build_digest":self.build,"input":req["input"],
            "preconditions":preconditions,"target_operations":[{"resource_id":w.resource(),"operation":"managed.write"}],
            "effects":self.manifest["effects"],"disclosure_target_ids":[],
            "budget_allocations":[{"budget_id":w.budget(),"unit":"bytes","ceiling":content.len(),
                "enforcement":"hard","currency":null,"minor_unit_exponent":null}],
            "policy_revision":0,"qualification_profile":PROFILE,"prepared_at":now(),
            "expires_at":req["deadline"],"deadline":req["deadline"]
        });
        let bytes = canonical(&action).map_err(unavailable)?;
        let digest = action_digest(&bytes);
        self.db.execute(
            "INSERT INTO action VALUES (?,?,?,?)",
            params![action["id"].as_str(), identity, bytes, digest],
        )?;
        Ok(json!({"prepared_action":action,"action_digest":digest}))
    }

    fn action(&self, id: &str) -> Reply<(Value, String)> {
        let (bytes, digest): (Vec<u8>, String) = self
            .db
            .query_row("SELECT value,digest FROM action WHERE id=?", [id], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })
            .optional()?
            .ok_or(Rejection {
                code: "precondition_conflict",
                message: "prepared action does not exist",
            })?;
        if action_digest(&bytes) != digest {
            return Err(Rejection {
                code: "precondition_conflict",
                message: "stored action integrity check failed",
            });
        }
        Ok((
            serde_json::from_slice(&bytes).map_err(|e| unavailable(e.into()))?,
            digest,
        ))
    }

    fn commit(&mut self, req: &Value, uid: u32) -> Reply<Value> {
        exact_fields(
            req,
            &[
                "schema_version",
                "kind",
                "id",
                "workspace_id",
                "task_id",
                "principal_id",
                "grant_id",
                "authority_epoch",
                "action_digest",
                "approval_receipt_id",
                "idempotency_key",
                "deadline",
                "authority_incarnation_id",
                "prepared_action_id",
            ],
        )?;
        let w = self.workspace(&req["workspace_id"], uid)?;
        self.authorize(req, &w)?;
        if req["schema_version"] != VERSION
            || req["kind"] != "invocation"
            || !valid_id(&req["id"], "invocation")
            || !req["approval_receipt_id"].is_null()
        {
            return Err(invalid("unsupported invocation shape"));
        }
        let key = req["idempotency_key"]
            .as_str()
            .filter(|k| !k.is_empty() && k.len() <= 128)
            .ok_or_else(|| invalid("idempotency key must have 1 to 128 bytes"))?;
        let invocation_id = req["id"].as_str().unwrap();
        let action_id = req["prepared_action_id"]
            .as_str()
            .ok_or_else(|| invalid("prepared action identifier is required"))?;
        let (action, digest) = self.action(action_id)?;
        if action["workspace_id"] != w.id
            || action["principal_id"] != w.principal()
            || action["grant_id"] != req["grant_id"]
        {
            return Err(Rejection {
                code: "permission_denied",
                message: "prepared action is outside the authenticated workspace grant",
            });
        }
        if req["action_digest"] != digest
            || [
                "task_id",
                "deadline",
                "authority_incarnation_id",
                "authority_epoch",
            ]
            .iter()
            .any(|field| req[*field] != action[*field])
        {
            return Err(Rejection {
                code: "precondition_conflict",
                message: "invocation differs from its prepared action",
            });
        }
        let existing: Vec<(String, String, String, String, String)> = {
            let mut query = self.db.prepare("SELECT id,key,action_id,state,workspace FROM invocation WHERE id=?1 OR (workspace=?2 AND key=?3)")?;
            query
                .query_map(params![invocation_id, w.id, key], |r| {
                    Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?))
                })?
                .collect::<rusqlite::Result<_>>()?
        };
        let resume = match existing.as_slice() {
            [] => false,
            [(previous_id, previous_key, previous_action, phase, workspace)]
                if previous_id == invocation_id
                    && previous_key == key
                    && previous_action == action_id
                    && workspace == &w.id =>
            {
                if !matches!(phase.as_str(), "admitted" | "awaiting_retry") {
                    return self.status(&w, invocation_id);
                }
                true
            }
            _ => {
                return Err(Rejection {
                    code: "idempotency_conflict",
                    message: "invocation identity or key already binds a different action",
                });
            }
        };
        if action["capability"] != self.binding()
            || action["provider_build_digest"] != self.build
            || timestamp(&action["deadline"]).map_err(unavailable)? <= Utc::now()
        {
            return Err(Rejection {
                code: "precondition_conflict",
                message: "prepared action expired or no longer matches the provider build",
            });
        }
        if !resume {
            let bytes = action["input"]["text"]
                .as_str()
                .ok_or_else(|| invalid("stored content is invalid"))?
                .len() as i64;
            let count = self.db.execute(
                "INSERT INTO invocation
                 SELECT ?1,?2,?3,?4,?5,'admitted'
                 WHERE (SELECT COALESCE(SUM(reserved),0) FROM invocation WHERE workspace=?2) + ?5 <= ?6
                   AND (SELECT COUNT(*) FROM invocation WHERE workspace=?2) < ?7",
                params![invocation_id,w.id,key,action_id,bytes,WORKSPACE_LIMIT,INVOCATION_LIMIT])?;
            if count == 0 {
                return Err(Rejection {
                    code: "budget_exhausted",
                    message: "workspace artifact or invocation limit reached",
                });
            }
        }
        self.checkpoint(Fault::Admission);
        self.authorize(req, &w)?;
        if timestamp(&action["deadline"]).map_err(unavailable)? <= Utc::now() {
            return Err(Rejection {
                code: "precondition_conflict",
                message: "prepared action expired before dispatch",
            });
        }
        let dispatch = json!({
            "schema_version":VERSION,"kind":"dispatch_record","id":id("dispatch"),"invocation_id":invocation_id,
            "attempt_id":id("attempt"),"prepared_action_id":action_id,"action_digest":digest,
            "authority_incarnation_id":self.incarnation,"authority_epoch":0,
            "provider_id":PROVIDER,"provider_build_digest":self.build,
            "targets":[{"resource_id":w.resource(),"operation":"managed.write","enforcement":"bounded_dispatch",
                "fencing_token":null,"lease_id":null,"exposure_policy_id":"urn:nexos:policy:single-local-dispatch","max_inflight":1}],
            "dispatch_intent_at":now(),"provider_idempotency_key":null
        });
        let tx = self.db.transaction()?;
        tx.execute(
            "INSERT INTO dispatch VALUES (?,?,?)",
            params![dispatch["id"].as_str(), invocation_id, dispatch.to_string()],
        )?;
        tx.execute(
            "UPDATE invocation SET state='dispatching' WHERE id=?",
            [invocation_id],
        )?;
        tx.commit()?;
        self.checkpoint(Fault::Dispatch);
        let content = action["input"]["text"].as_str().unwrap();
        let artifact = self.artifact_path(&w, invocation_id).map_err(unavailable)?;
        if let Err(e) = self.publish(&artifact, content.as_bytes()) {
            eprintln!("nexosd: provider publication: {e:#}");
            let phase = self
                .reconcile(&w, &dispatch, &action)
                .map_err(unavailable)?;
            if phase == "awaiting_retry" {
                return Err(Rejection {
                    code: "provider_unavailable",
                    message: "worker did not publish the artifact; the exact invocation can be retried",
                });
            }
            return self.status(&w, invocation_id);
        }
        self.checkpoint(Fault::Publication);
        self.reconcile(&w, &dispatch, &action)
            .map_err(unavailable)?;
        self.status(&w, invocation_id)
    }

    fn artifact_path(&self, w: &Workspace, invocation_id: &str) -> Result<PathBuf> {
        ensure!(
            valid_id(&json!(invocation_id), "invocation"),
            "invalid stored invocation identifier"
        );
        let tail = invocation_id.strip_prefix("urn:nexos:invocation:").unwrap();
        let dir = self.artifacts(w);
        let m = fs::symlink_metadata(&dir)?;
        ensure!(
            m.is_dir() && m.uid() == self.uid && m.mode() & 0o077 == 0,
            "workspace artifact parent must be private"
        );
        Ok(dir.join(format!("{tail}.txt")))
    }

    fn publish(&self, path: &Path, bytes: &[u8]) -> Result<()> {
        let dir = path.parent().context("missing artifact directory")?;
        let staging = self.state.join("staging");
        let tmp = tempfile::Builder::new()
            .prefix(".pending-")
            .tempfile_in(&staging)?;
        let mut worker = Command::new(&self.exec)
            .arg("--write-note-worker")
            .stdin(Stdio::piped())
            .stdout(Stdio::from(tmp.reopen()?))
            .stderr(Stdio::null())
            .env_clear()
            .current_dir(dir)
            .spawn()?;
        let result = worker
            .stdin
            .take()
            .context("worker input pipe missing")?
            .write_all(bytes);
        let status = worker.wait()?;
        result?;
        ensure!(
            status.success(),
            "trusted note provider exited with {status}"
        );
        tmp.as_file().sync_all()?;
        self.checkpoint(Fault::WorkerWrite);
        tmp.persist_noclobber(path).map_err(|e| e.error)?;
        sync_dir(dir)?;
        sync_dir(&staging)
    }

    fn reconcile(
        &mut self,
        w: &Workspace,
        dispatch: &Value,
        action: &Value,
    ) -> Result<&'static str> {
        let invocation_id = dispatch["invocation_id"]
            .as_str()
            .context("stored dispatch has no invocation")?;
        let content = action["input"]["text"]
            .as_str()
            .context("stored action has no text")?
            .as_bytes();
        let expected = digest(content);
        let artifact = self.artifact_path(w, invocation_id)?;
        let (phase, outcome, measured) = match artifact_bytes(&artifact) {
            Ok(Some(bytes)) if digest(&bytes) == expected => {
                sync_dir(artifact.parent().unwrap())?;
                ("applied", "applied", Some(bytes.len()))
            }
            Ok(None) => ("awaiting_retry", "not_applied", Some(0)),
            _ => ("needs_reconciliation", "unknown", None),
        };
        let usage_id = id("usage");
        let usage = json!({
            "schema_version":VERSION,"kind":"usage_record","id":usage_id,"invocation_id":invocation_id,
            "reservation_id":dispatch["attempt_id"].as_str().unwrap().replace(":attempt:",":reservation:"),
            "budget_id":w.budget(),"unit":"bytes","amount":measured,
            "measurement":if measured.is_some() {"measured"} else {"unknown"},
            "settlement":if measured.is_some() {"settled"} else {"unsettled"},
            "currency":null,"minor_unit_exponent":null,"provider_evidence":null,"observed_at":now()
        });
        let artifacts = if outcome == "applied" {
            vec![
                json!({"id":invocation_id.replace(":invocation:",":artifact:"),"digest":expected,"media_type":"text/plain"}),
            ]
        } else {
            vec![]
        };
        let receipt = json!({
            "schema_version":VERSION,"kind":"effect_receipt","id":id("receipt"),"invocation_id":invocation_id,
            "attempt_id":dispatch["attempt_id"],"effect_index":0,"principal_id":action["principal_id"],"grant_id":action["grant_id"],
            "provider_id":dispatch["provider_id"],"provider_build_digest":dispatch["provider_build_digest"],
            "authority_incarnation_id":dispatch["authority_incarnation_id"],"authority_epoch":dispatch["authority_epoch"],
            "action_digest":dispatch["action_digest"],"dispatch_record_id":dispatch["id"],"observed_at":now(),
            "outcome":outcome,"result_artifacts":artifacts,"evidence_artifacts":[],
            "reconciliation_required":outcome == "unknown","related_receipt_ids":[],"usage_record_ids":[usage_id]
        });
        let tx = self.db.transaction()?;
        tx.execute(
            "INSERT INTO usage VALUES (?,?)",
            params![usage_id, usage.to_string()],
        )?;
        tx.execute(
            "INSERT INTO receipt VALUES (?,?,?)",
            params![receipt["id"].as_str(), invocation_id, receipt.to_string()],
        )?;
        tx.execute(
            "UPDATE invocation SET state=? WHERE id=?",
            params![phase, invocation_id],
        )?;
        tx.commit()?;
        Ok(phase)
    }

    fn recover(&mut self) -> Result<()> {
        let pending: Vec<(String, String, String)> = {
            let mut query = self.db.prepare(
                "SELECT i.workspace,i.action_id,d.record FROM invocation AS i JOIN dispatch AS d
                 ON d.rowid=(SELECT MAX(rowid) FROM dispatch WHERE invocation=i.id) WHERE i.state='dispatching'")?;
            query
                .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?
                .collect::<rusqlite::Result<_>>()?
        };
        for (workspace, action, dispatch) in pending {
            let w = self
                .find_workspace(&workspace)?
                .context("stored workspace is missing")?;
            let (action, _) = self.action(&action).map_err(|e| anyhow!("{}", e.message))?;
            self.reconcile(&w, &serde_json::from_str(&dispatch)?, &action)?;
        }
        Ok(())
    }

    fn status(&self, w: &Workspace, invocation: &str) -> Reply<Value> {
        let phase: String = self
            .db
            .query_row(
                "SELECT state FROM invocation WHERE workspace=? AND id=?",
                params![w.id, invocation],
                |r| r.get(0),
            )
            .optional()?
            .ok_or(Rejection {
                code: "result_withheld",
                message: "invocation is unavailable to this workspace",
            })?;
        let mut query = self
            .db
            .prepare("SELECT record FROM receipt WHERE invocation=? ORDER BY rowid")?;
        let receipts = query
            .query_map([invocation], |r| r.get::<_, String>(0))?
            .collect::<rusqlite::Result<Vec<_>>>()?
            .into_iter()
            .map(|raw| serde_json::from_str::<Value>(&raw))
            .collect::<serde_json::Result<Vec<_>>>()
            .map_err(|e| unavailable(e.into()))?;
        let artifact_path = if phase == "applied" {
            let path = self.artifact_path(w, invocation).map_err(unavailable)?;
            let now = artifact_bytes(&path)
                .map_err(unavailable)?
                .map(|b| digest(&b));
            let recorded = receipts
                .last()
                .and_then(|r| r["result_artifacts"][0]["digest"].as_str());
            if now.as_deref() != recorded || now.is_none() {
                return Err(Rejection {
                    code: "precondition_conflict",
                    message: "the artifact no longer matches the recorded effect",
                });
            }
            Some(path)
        } else {
            None
        };
        Ok(
            json!({"invocation_id":invocation,"state":phase,"receipts":receipts,"artifact_path":artifact_path}),
        )
    }

    fn checkpoint(&self, point: Fault) {
        if self.fault == Some(point) {
            std::process::exit(86);
        }
    }
}

fn artifact_bytes(path: &Path) -> Result<Option<Vec<u8>>> {
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
    {
        Ok(file) => file,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    let metadata = file.metadata()?;
    ensure!(
        metadata.is_file() && metadata.nlink() == 1,
        "artifact must be a regular file with one link"
    );
    let mut bytes = Vec::new();
    file.take((MAX_TEXT_BYTES + 1) as u64)
        .read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= MAX_TEXT_BYTES, "artifact exceeds read limit");
    Ok(Some(bytes))
}

fn exact_fields(input: &Value, fields: &[&str]) -> Reply<()> {
    let object = input
        .as_object()
        .ok_or_else(|| invalid("parameters must be an object"))?;
    if object.len() == fields.len() && fields.iter().all(|field| object.contains_key(*field)) {
        Ok(())
    } else {
        Err(invalid("missing or unknown parameters"))
    }
}

fn peer_uid(stream: &UnixStream) -> Result<u32> {
    let mut creds = libc::ucred {
        pid: 0,
        uid: 0,
        gid: 0,
    };
    let mut length = std::mem::size_of_val(&creds) as libc::socklen_t;
    let result = unsafe {
        libc::getsockopt(
            stream.as_raw_fd(),
            libc::SOL_SOCKET,
            libc::SO_PEERCRED,
            (&mut creds as *mut libc::ucred).cast(),
            &mut length,
        )
    };
    if result != 0 {
        return Err(io::Error::last_os_error().into());
    }
    ensure!(
        length == std::mem::size_of_val(&creds) as libc::socklen_t,
        "incomplete Unix peer credentials"
    );
    Ok(creds.uid)
}

fn server(mut broker: Broker) -> Result<()> {
    broker.recover()?;
    let path = broker.state.join("broker.sock");
    match fs::symlink_metadata(&path) {
        Ok(m) if m.file_type().is_socket() && m.uid() == broker.uid => fs::remove_file(&path)?,
        Ok(_) => bail!("refusing to replace an unexpected socket path"),
        Err(e) if e.kind() == io::ErrorKind::NotFound => (),
        Err(e) => return Err(e.into()),
    }
    let listener = UnixListener::bind(&path)?;
    for stream in listener.incoming() {
        let stream = stream?;
        if let Err(e) = serve_one(&mut broker, &stream) {
            eprintln!("nexosd: closed one request: {e:#}");
        }
    }
    Ok(())
}

fn serve_one(broker: &mut Broker, stream: &UnixStream) -> Result<()> {
    let uid = peer_uid(stream)?;
    ensure!(uid == broker.uid, "unauthenticated connection");
    stream.set_read_timeout(Some(Duration::from_secs(3)))?;
    stream.set_write_timeout(Some(Duration::from_secs(3)))?;
    let incoming = read_frame(stream)?;
    let request_id = incoming["request_id"]
        .as_str()
        .filter(|s| (1..=128).contains(&s.len()))
        .unwrap_or("invalid")
        .to_owned();
    let outcome = serde_json::from_value::<Envelope>(incoming)
        .map_err(|_| invalid("malformed request envelope"))
        .and_then(|req| {
            if req.request_id != request_id {
                return Err(invalid("invalid request id"));
            }
            broker.call(req, uid)
        });
    let response = match outcome {
        Ok(value) => json!({"protocol_version":VERSION,"request_id":request_id,"result":value}),
        Err(error) => json!({"protocol_version":VERSION,"request_id":request_id,
            "error":{"code":error.code,"message":error.message,"invocation_id":null}}),
    };
    write_frame(stream, &response)
}

fn artifact_worker() -> Result<()> {
    let mut bytes = Vec::new();
    io::stdin()
        .take((MAX_TEXT_BYTES + 1) as u64)
        .read_to_end(&mut bytes)?;
    ensure!(
        !bytes.is_empty() && bytes.len() <= MAX_TEXT_BYTES,
        "bounded note size exceeded"
    );
    std::str::from_utf8(&bytes)?;
    io::stdout().write_all(&bytes)?;
    io::stdout().flush()?;
    Ok(())
}

fn main() -> Result<()> {
    if std::env::args().len() == 2
        && std::env::args().nth(1).as_deref() == Some("--write-note-worker")
    {
        return artifact_worker();
    }
    let args = Args::parse();
    match args.command {
        Start::Init {
            workspace,
            without_write_grant,
        } => {
            let broker = Broker::open(args.state, None)?;
            println!(
                "{}",
                serde_json::to_string_pretty(&broker.init(&workspace, !without_write_grant)?)?
            );
        }
        Start::Serve {
            disposable,
            checkpoint_exit,
        } => {
            ensure!(
                disposable,
                "the candidate provider requires an explicitly disposable local state directory"
            );
            server(Broker::open(args.state, checkpoint_exit)?)?;
        }
    }
    Ok(())
}
