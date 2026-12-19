use std::fs::File;
use std::io::{self, Read};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::time::Duration;

use anyhow::{Result, bail, ensure};
use chrono::{SecondsFormat, TimeDelta, Utc};
use clap::{Parser, Subcommand};
use nexos_local_runtime::{MAX_TEXT_BYTES, VERSION, digest, id, read_frame, write_frame};
use serde_json::{Value, json};

#[derive(Parser)]
#[command(about = "Use the NexOS local managed-workspace candidate")]
struct Args {
    #[arg(long)]
    state: PathBuf,
    #[command(subcommand)]
    command: Operation,
}

#[derive(Subcommand)]
enum Operation {
    Workspace {
        workspace: String,
    },
    Capabilities {
        workspace: String,
    },
    Write {
        workspace: String,
        key: String,
        input: PathBuf,
    },
    Status {
        workspace: String,
        /// The invocation URN, or the key originally passed to write
        invocation: String,
    },
}

struct Client(PathBuf);

impl Client {
    fn call(&self, method: &str, params: Value) -> Result<Value> {
        let id = id("request");
        let stream = UnixStream::connect(self.0.join("broker.sock"))?;
        stream.set_read_timeout(Some(Duration::from_secs(15)))?;
        stream.set_write_timeout(Some(Duration::from_secs(3)))?;
        write_frame(
            &stream,
            &json!({"protocol_version":VERSION,"request_id":id,"method":method,"params":params}),
        )?;
        let response = read_frame(&stream)?;
        ensure!(
            response["request_id"] == id && response["protocol_version"] == VERSION,
            "correlation or protocol mismatch"
        );
        if let Some(err) = response.get("error") {
            bail!(
                "{}: {}",
                err["code"].as_str().unwrap_or("error"),
                err["message"].as_str().unwrap_or("broker rejected request")
            );
        }
        response
            .get("result")
            .cloned()
            .ok_or_else(|| anyhow::anyhow!("response is missing its result"))
    }

    fn workspace(&self, name: &str) -> Result<Value> {
        self.call("workspaces.get", json!({"workspace_id":name}))
    }

    fn write_note(&self, name: &str, key: &str, input: &Path) -> Result<Value> {
        let mut bytes = Vec::new();
        let reader: Box<dyn Read> = if input == Path::new("-") {
            Box::new(io::stdin().lock())
        } else {
            Box::new(File::open(input)?)
        };
        reader
            .take((MAX_TEXT_BYTES + 1) as u64)
            .read_to_end(&mut bytes)?;
        ensure!(
            (1..=MAX_TEXT_BYTES).contains(&bytes.len()),
            "note must contain 1 to 16384 bytes"
        );
        let text = String::from_utf8(bytes)?;
        let w = self.workspace(name)?;
        let manifests = self.call("capabilities.list", json!({"workspace_id":w["id"]}))?;
        let manifest = manifests["capabilities"]
            .as_array()
            .and_then(|caps| {
                caps.iter()
                    .find(|c| c["id"] == "urn:nexos:capability:write-note")
            })
            .ok_or_else(|| {
                anyhow::anyhow!("permission_denied: no current workspace write grant")
            })?;
        let deadline =
            (Utc::now() + TimeDelta::minutes(30)).to_rfc3339_opts(SecondsFormat::Millis, true);
        let task = scoped_key(&w["id"], key);
        let prep = self.call("invocations.prepare",json!({
            "schema_version":VERSION,"kind":"preparation_request","workspace_id":w["id"],"task_id":format!("urn:nexos:task:{task}"),
            "principal_id":w["principal_id"],"grant_id":w["grant_id"],"authority_incarnation_id":w["authority_incarnation_id"],
            "authority_epoch":w["authority_epoch"],"branch_id":null,
            "capability":{"id":manifest["id"],"version":manifest["version"],
                "manifest_digest":digest(&serde_json_canonicalizer::to_vec(manifest)?)},
            "input":{"text":text},"expected_preconditions":[{"resource_id":w["resource_id"],"expected_revision":w["resource_revision"]}],
            "deadline":deadline
        }))?;
        let action = &prep["prepared_action"];
        self.call("invocations.commit",json!({
            "schema_version":VERSION,"kind":"invocation","id":format!("urn:nexos:invocation:{task}"),"workspace_id":w["id"],
            "task_id":action["task_id"],"principal_id":w["principal_id"],"grant_id":w["grant_id"],"authority_incarnation_id":w["authority_incarnation_id"],
            "authority_epoch":w["authority_epoch"],"action_digest":prep["action_digest"],"approval_receipt_id":null,
            "idempotency_key":key,"deadline":action["deadline"],"prepared_action_id":action["id"]
        }))
    }
}

fn scoped_key(workspace: &Value, key: &str) -> String {
    let workspace = workspace
        .as_str()
        .expect("broker supplies a workspace identifier");
    digest(format!("{workspace}\0{key}").as_bytes()).replace("sha256:", "")
}

fn main() -> Result<()> {
    let args = Args::parse();
    let client = Client(args.state);
    let result = match args.command {
        Operation::Workspace { workspace } => client.workspace(&workspace)?,
        Operation::Capabilities { workspace } => client.call(
            "capabilities.list",
            json!({"workspace_id":client.workspace(&workspace)?["id"]}),
        )?,
        Operation::Write {
            workspace,
            key,
            input,
        } => client.write_note(&workspace, &key, &input)?,
        Operation::Status {
            workspace,
            invocation,
        } => {
            let w = client.workspace(&workspace)?;
            let id = if invocation.starts_with("urn:nexos:invocation:") {
                invocation
            } else {
                format!("urn:nexos:invocation:{}", scoped_key(&w["id"], &invocation))
            };
            client.call(
                "invocations.get",
                json!({"workspace_id":w["id"],"invocation_id":id}),
            )?
        }
    };
    println!("{}", serde_json::to_string_pretty(&result)?);
    if result["state"] == "needs_reconciliation" {
        bail!("outcome_unknown: the recorded dispatch requires reconciliation");
    }
    Ok(())
}
