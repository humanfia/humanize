//! What a worker asks of the blobs that carry what no line does.

use crate::wire::Fault;
use crate::wire::flow::{
    BlobCloseParams, BlobCreateParams, BlobReadParams, BlobWriteParams, ErrorKind, PIECE, method,
};
use serde_json::{Value, json};

use super::rpc::read;
use super::talk::Talk;

impl Talk {
    pub fn of_blobs(&self, method: &str, params: Value) -> Result<Value, Fault> {
        match method {
            method::BLOB_CREATE => {
                let said: BlobCreateParams = read(params)?;
                let id = self.blobs.create(said.size, &said.sha256)?;
                Ok(json!({ "id": id }))
            }
            method::BLOB_WRITE => {
                let said: BlobWriteParams = read(params)?;
                self.blobs.write(&said.blob, said.offset, &said.data.0)?;
                Ok(json!({}))
            }
            method::BLOB_READ => {
                let said: BlobReadParams = read(params)?;
                if !(1..=PIECE).contains(&said.length) {
                    let why = format!("A piece is 1 to {PIECE} bytes, not {}.", said.length);
                    return Err(ErrorKind::InvalidParams.fault(why));
                }
                let data = self.blobs.read(&said.blob, said.offset, said.length)?;
                Ok(json!({ "data": data }))
            }
            method::BLOB_CLOSE => {
                let said: BlobCloseParams = read(params)?;
                self.blobs.close(&said.blob);
                self.unread.read(&said.blob);
                Ok(json!({}))
            }
            _ => Err(ErrorKind::MethodNotFound.fault(format!("There is no method {method}."))),
        }
    }
}
