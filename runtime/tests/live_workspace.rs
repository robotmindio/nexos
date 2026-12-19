use std::fs;
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::process::{Child, Command, Output, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use nexos_local_runtime::{VERSION, digest, read_frame, write_frame};
use serde_json::{Value, json};
use tempfile::TempDir;

const DAEMON: &str = env!("CARGO_BIN_EXE_nexosd");
const CLIENT: &str = env!("CARGO_BIN_EXE_nexosctl");

struct Fixture {
    dir: TempDir,
    daemon: Option<Child>,
}

impl Fixture {
    fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        fs::write(
            dir.path().join("input.txt"),
            "real note in a managed workspace\n",
        )
        .unwrap();
        fs::write(dir.path().join("changed.txt"), "another request\n").unwrap();
        let f = Self { dir, daemon: None };
        passed(f.broker(&["init", "project"]));
        passed(f.broker(&["init", "read-only", "--without-write-grant"]));
        f
    }

    fn broker(&self, args: &[&str]) -> Output {
        Command::new(DAEMON)
            .arg("--state")
            .arg(self.dir.path().join("state"))
            .args(args)
            .output()
            .unwrap()
    }

    fn client(&self, args: &[&str]) -> Output {
        Command::new(CLIENT)
            .arg("--state")
            .arg(self.dir.path().join("state"))
            .current_dir(self.dir.path())
            .args(args)
            .output()
            .unwrap()
    }

    fn boot(&mut self, fault: Option<&str>) {
        assert!(self.daemon.is_none());
        let mut process = Command::new(DAEMON);
        process
            .arg("--state")
            .arg(self.dir.path().join("state"))
            .args(["serve", "--disposable"]);
        if let Some(fault) = fault {
            process.args(["--checkpoint-exit", fault]);
        }
        self.daemon = Some(
            process
                .stdout(Stdio::null())
                .stderr(Stdio::inherit())
                .spawn()
                .unwrap(),
        );
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            if self.client(&["workspace", "project"]).status.success() {
                break;
            }
            assert!(
                self.daemon.as_mut().unwrap().try_wait().unwrap().is_none(),
                "broker exited during startup"
            );
            assert!(
                Instant::now() < deadline,
                "broker did not accept a workspace query"
            );
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn socket(&self) -> UnixStream {
        let s = UnixStream::connect(self.dir.path().join("state/broker.sock")).unwrap();
        s.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
        s
    }

    fn request(&self, version: &str, method: &str, params: Value) -> Value {
        let stream = self.socket();
        write_frame(&stream,&json!({"protocol_version":version,"request_id":"test","method":method,"params":params})).unwrap();
        read_frame(&stream).unwrap()
    }

    fn stop(&mut self) {
        if let Some(mut p) = self.daemon.take() {
            let _ = p.kill();
            let _ = p.wait();
        }
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        self.stop();
    }
}

fn passed(output: Output) -> Value {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

fn check_artifact(out: &Value) {
    assert_eq!(out["state"], "applied");
    let artifact = fs::read(out["artifact_path"].as_str().unwrap()).unwrap();
    assert_eq!(artifact, b"real note in a managed workspace\n");
    let receipt = out["receipts"].as_array().unwrap().last().unwrap();
    assert_eq!(receipt["outcome"], "applied");
    assert_eq!(receipt["result_artifacts"][0]["digest"], digest(&artifact));
    assert!(!receipt["usage_record_ids"].as_array().unwrap().is_empty());
}

#[test]
fn bounded_note_retry_rejects_changes_and_survives_restart() {
    let mut f = Fixture::new();
    f.boot(None);
    let first = passed(f.client(&["write", "project", "test", "input.txt"]));
    check_artifact(&first);
    let retry = passed(f.client(&["write", "project", "test", "input.txt"]));
    assert_eq!(first, retry);
    let changed = f.client(&["write", "project", "test", "changed.txt"]);
    assert!(!changed.status.success());
    assert!(String::from_utf8_lossy(&changed.stderr).contains("idempotency_conflict"));
    let denied = f.client(&["write", "read-only", "test", "input.txt"]);
    assert!(!denied.status.success());
    assert!(String::from_utf8_lossy(&denied.stderr).contains("permission_denied"));
    let denied = f.client(&[
        "status",
        "read-only",
        first["invocation_id"].as_str().unwrap(),
    ]);
    assert!(!denied.status.success());
    assert!(String::from_utf8_lossy(&denied.stderr).contains("result_withheld"));
    f.stop();
    f.boot(None);
    assert_eq!(first, passed(f.client(&["status", "project", "test"])));
    check_artifact(&first);
}

#[test]
fn restart_reconciles_each_durable_interruption_boundary() {
    for (fault, expected_state, prior_outcome) in [
        ("after-admission", "admitted", None),
        ("after-dispatch", "awaiting_retry", Some("not_applied")),
        ("after-worker-write", "awaiting_retry", Some("not_applied")),
        ("after-publish", "applied", Some("applied")),
    ] {
        let mut f = Fixture::new();
        f.boot(Some(fault));
        assert!(
            !f.client(&["write", "project", "interruption", "input.txt"])
                .status
                .success()
        );
        assert_eq!(f.daemon.take().unwrap().wait().unwrap().code(), Some(86));
        f.boot(None);
        assert_eq!(
            fs::read_dir(f.dir.path().join("state/staging"))
                .unwrap()
                .count(),
            0
        );
        let recovered = passed(f.client(&["status", "project", "interruption"]));
        assert_eq!(recovered["state"], expected_state);
        assert_eq!(recovered["receipts"][0]["outcome"].as_str(), prior_outcome);
        let finished = passed(f.client(&["write", "project", "interruption", "input.txt"]));
        check_artifact(&finished);
        if expected_state == "applied" {
            assert_eq!(finished, recovered);
        }
    }
}

#[test]
fn restart_preserves_an_unknown_outcome_when_published_bytes_differ() {
    let mut f = Fixture::new();
    f.boot(Some("after-publish"));
    let workspace = passed(f.client(&["workspace", "project"]));
    let dir = workspace["managed_artifacts"].as_str().unwrap();
    let interrupted = f.client(&["write", "project", "changed-artifact", "input.txt"]);
    assert!(!interrupted.status.success());
    assert_eq!(f.daemon.take().unwrap().wait().unwrap().code(), Some(86));
    let path = fs::read_dir(dir).unwrap().next().unwrap().unwrap().path();
    fs::write(&path, "a manual edit in the disposable test workspace").unwrap();

    f.boot(None);
    for args in [
        vec!["status", "project", "changed-artifact"],
        vec!["write", "project", "changed-artifact", "input.txt"],
    ] {
        let result = f.client(&args);
        assert!(!result.status.success());
        let output: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(output["state"], "needs_reconciliation");
        assert_eq!(output["receipts"][0]["outcome"], "unknown");
        assert_eq!(output["receipts"][0]["reconciliation_required"], true);
        assert_eq!(output["receipts"][0]["result_artifacts"], json!([]));
    }
    assert_eq!(
        fs::read_to_string(path).unwrap(),
        "a manual edit in the disposable test workspace"
    );
}

#[test]
fn real_socket_rejects_invalid_contract_and_duplicate_keys() {
    let mut f = Fixture::new();
    f.boot(None);
    let unsupported = f.request("9.9.9", "session.hello", json!({}));
    assert_eq!(unsupported["error"]["code"], "unsupported_version");
    let workspace = passed(f.client(&["workspace", "project"]));
    let caps = passed(f.client(&["capabilities", "project"]));
    let manifest = caps["capabilities"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["id"] == "urn:nexos:capability:write-note")
        .unwrap();
    let mut prep = json!({
        "schema_version":VERSION,"kind":"preparation_request","workspace_id":workspace["id"],"task_id":"urn:nexos:task:invalid",
        "principal_id":"urn:nexos:principal:claimed","grant_id":workspace["grant_id"],
        "authority_incarnation_id":workspace["authority_incarnation_id"],"authority_epoch":0,"branch_id":null,
        "capability":{"id":manifest["id"],"version":VERSION,"manifest_digest":digest(&serde_json_canonicalizer::to_vec(manifest).unwrap())},
        "input":{"text":"no mutation expected"},"expected_preconditions":[{"resource_id":workspace["resource_id"],"expected_revision":37}],
        "deadline":(chrono::Utc::now()+chrono::TimeDelta::minutes(5)).to_rfc3339_opts(chrono::SecondsFormat::Millis,true)
    });
    assert_eq!(
        f.request(VERSION, "invocations.prepare", prep.clone())["error"]["code"],
        "permission_denied"
    );
    prep["principal_id"] = workspace["principal_id"].clone();
    assert_eq!(
        f.request(VERSION, "invocations.prepare", prep)["error"]["code"],
        "precondition_conflict"
    );
    let malformed = br#"{"protocol_version":"0.1.0","request_id":"test","method":"session.hello","params":{"a":1,"a":2}}"#;
    let mut stream = f.socket();
    stream
        .write_all(&(malformed.len() as u32).to_be_bytes())
        .unwrap();
    stream.write_all(malformed).unwrap();
    assert_eq!(stream.read(&mut [0; 1]).unwrap(), 0);
    assert_eq!(
        f.request(VERSION, "session.hello", json!({}))["result"]["profile"],
        "local-workspace-candidate"
    );
    let path = workspace["managed_artifacts"].as_str().unwrap();
    assert_eq!(fs::read_dir(path).unwrap().count(), 0);
}
