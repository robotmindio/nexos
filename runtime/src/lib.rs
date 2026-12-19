use std::fmt;
use std::io::{Read, Write};

use anyhow::{Result, bail};
use chrono::{DateTime, SecondsFormat, Utc};
use serde::de::{Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

pub const VERSION: &str = "0.1.0";
pub const MAX_FRAME: usize = 1024 * 1024;
pub const MAX_TEXT_BYTES: usize = 16 * 1024;

pub fn now() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true)
}

pub fn timestamp(value: &Value) -> Result<DateTime<Utc>> {
    let s = value
        .as_str()
        .ok_or_else(|| anyhow::anyhow!("expected UTC timestamp"))?;
    if !s.ends_with('Z') {
        bail!("timestamp must use UTC");
    }
    Ok(DateTime::parse_from_rfc3339(s)?.with_timezone(&Utc))
}

pub fn id(kind: &str) -> String {
    format!("urn:nexos:{kind}:{}", uuid::Uuid::new_v4().simple())
}

pub fn digest(data: &[u8]) -> String {
    format!("sha256:{:x}", Sha256::digest(data))
}

pub fn action_digest(canonical: &[u8]) -> String {
    let mut sha = Sha256::new();
    sha.update(b"nexos.action.v0\0");
    sha.update(canonical);
    format!("sha256:{:x}", sha.finalize())
}

// JSON Value's default map decoder overwrites repeated keys. Reject them at every
// nesting level before any record is admitted or canonicalized.
struct UniqueValue(Value);

impl<'de> Deserialize<'de> for UniqueValue {
    fn deserialize<D: Deserializer<'de>>(decoder: D) -> std::result::Result<Self, D::Error> {
        struct Unique;
        impl<'de> Visitor<'de> for Unique {
            type Value = UniqueValue;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a JSON value with unique object keys")
            }
            fn visit_bool<E: serde::de::Error>(
                self,
                v: bool,
            ) -> std::result::Result<Self::Value, E> {
                Ok(UniqueValue(v.into()))
            }
            fn visit_i64<E: serde::de::Error>(self, v: i64) -> std::result::Result<Self::Value, E> {
                Ok(UniqueValue(v.into()))
            }
            fn visit_u64<E: serde::de::Error>(self, v: u64) -> std::result::Result<Self::Value, E> {
                Ok(UniqueValue(v.into()))
            }
            fn visit_f64<E: serde::de::Error>(self, v: f64) -> std::result::Result<Self::Value, E> {
                let number = serde_json::Number::from_f64(v)
                    .ok_or_else(|| E::custom("non-finite number"))?;
                Ok(UniqueValue(Value::Number(number)))
            }
            fn visit_str<E: serde::de::Error>(
                self,
                v: &str,
            ) -> std::result::Result<Self::Value, E> {
                Ok(UniqueValue(v.into()))
            }
            fn visit_unit<E: serde::de::Error>(self) -> std::result::Result<Self::Value, E> {
                Ok(UniqueValue(Value::Null))
            }
            fn visit_seq<A: SeqAccess<'de>>(
                self,
                mut seq: A,
            ) -> std::result::Result<Self::Value, A::Error> {
                let mut result = Vec::new();
                while let Some(UniqueValue(v)) = seq.next_element()? {
                    result.push(v);
                }
                Ok(UniqueValue(Value::Array(result)))
            }
            fn visit_map<A: MapAccess<'de>>(
                self,
                mut pairs: A,
            ) -> std::result::Result<Self::Value, A::Error> {
                let mut result = Map::new();
                while let Some((key, UniqueValue(value))) =
                    pairs.next_entry::<String, UniqueValue>()?
                {
                    if result.insert(key, value).is_some() {
                        return Err(serde::de::Error::custom("duplicate JSON object key"));
                    }
                }
                Ok(UniqueValue(Value::Object(result)))
            }
        }
        decoder.deserialize_any(Unique)
    }
}

pub fn read_frame(mut stream: impl Read) -> Result<Value> {
    let mut header = [0; 4];
    stream.read_exact(&mut header)?;
    let size = u32::from_be_bytes(header) as usize;
    if size == 0 || size > MAX_FRAME {
        bail!("invalid JSON frame length");
    }
    let mut bytes = vec![0; size];
    stream.read_exact(&mut bytes)?;
    Ok(serde_json::from_slice::<UniqueValue>(&bytes)?.0)
}

pub fn write_frame(mut stream: impl Write, value: &Value) -> Result<()> {
    let bytes = serde_json::to_vec(value)?;
    if bytes.len() > MAX_FRAME {
        bail!("JSON frame exceeds 1 MiB");
    }
    stream.write_all(&(bytes.len() as u32).to_be_bytes())?;
    stream.write_all(&bytes)?;
    Ok(())
}

pub fn valid_id(value: &Value, kind: &str) -> bool {
    let prefix = format!("urn:nexos:{kind}:");
    value
        .as_str()
        .and_then(|s| s.strip_prefix(&prefix))
        .is_some_and(|tail| {
            (1..=128).contains(&tail.len())
                && tail.as_bytes()[0].is_ascii_alphanumeric()
                && tail
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
}
