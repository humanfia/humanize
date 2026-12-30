//! One edge to another node: a single HTTP/2 connection over whatever carries it, shared by
//! the `coganchor.v1` gRPC clients and the S3 client ([`super::s3::Objects`]).
//!
//! Everything here is async and must run inside a tokio runtime; [`super::RemoteClient`] is
//! the blocking face the cog's threads use.

use std::future::Future;
use std::io;
use std::pin::Pin;
use std::task::{Context, Poll};

use hyper::client::conn::http2;
use hyper_util::rt::{TokioExecutor, TokioIo};
use tokio::io::{AsyncRead, AsyncWrite};
use tonic::body::Body;
use tonic::{Code, Status};

use crate::pb::exec_client::ExecClient;
use crate::pb::fs_client::FsClient;
use crate::pb::node_client::NodeClient;
use crate::pb::tunnel_client::TunnelClient;
use crate::proto::RemoteError;

/// What an edge's HTTP/2 connection runs over: any byte stream both ways (a child's pipes, a
/// socket, a TLS session, a data channel).
pub trait Carrier: AsyncRead + AsyncWrite + Send + Unpin + 'static {}

impl<T: AsyncRead + AsyncWrite + Send + Unpin + 'static> Carrier for T {}

/// The authority a request on an edge names where it is of no scope: the carrier, not a host,
/// says where it goes. A request of a scope names the scope instead ([`Edge::scoped`]).
pub(crate) const ORIGIN: &str = "http://node";

/// The sending half of the edge's HTTP/2 connection, as the service tonic's clients call.
#[derive(Clone)]
pub struct H2(http2::SendRequest<Body>);

type Answer = http::Response<hyper::body::Incoming>;

impl tower_service::Service<http::Request<Body>> for H2 {
    type Response = Answer;
    type Error = hyper::Error;
    type Future = Pin<Box<dyn Future<Output = Result<Answer, hyper::Error>> + Send>>;

    fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), hyper::Error>> {
        self.0.poll_ready(cx)
    }

    fn call(&mut self, request: http::Request<Body>) -> Self::Future {
        Box::pin(self.0.send_request(request))
    }
}

impl H2 {
    /// Sends one request once the connection can take it.
    pub(crate) async fn send(&self, request: http::Request<Body>) -> Result<Answer, RemoteError> {
        let mut sender = self.0.clone();
        sender.ready().await.map_err(|error| lost(&error))?;
        sender
            .send_request(request)
            .await
            .map_err(|error| lost(&error))
    }
}

/// A connection that failed under a request: the target is gone, as a broken pipe is.
fn lost(error: &dyn std::fmt::Display) -> RemoteError {
    RemoteError::new(
        libc::EPIPE,
        format!("the connection to the target is lost: {error}"),
    )
}

/// One HTTP/2 connection to another node.
#[derive(Clone)]
pub struct Edge {
    h2: H2,
    origin: http::Uri,
}

impl Edge {
    /// Shakes hands with HTTP/2 over `carrier` and keeps the connection driven by a task of
    /// the current runtime until either end closes it.
    pub async fn connect(carrier: impl Carrier) -> io::Result<Edge> {
        Edge::watched(carrier).await.map(|(edge, _)| edge)
    }

    /// [`Edge::connect`], with the task driving the connection, which ends when it does.
    pub async fn watched(carrier: impl Carrier) -> io::Result<(Edge, tokio::task::JoinHandle<()>)> {
        let (sender, connection) = http2::handshake(TokioExecutor::new(), TokioIo::new(carrier))
            .await
            .map_err(io::Error::other)?;
        let driving = tokio::spawn(async move {
            if let Err(error) = connection.await {
                tracing::debug!("the edge's connection ended: {error}");
            }
        });
        let edge = Edge {
            h2: H2(sender),
            origin: http::Uri::from_static(ORIGIN),
        };
        Ok((edge, driving))
    }

    /// Whether the connection has closed: nothing more can be sent on it.
    pub fn is_closed(&self) -> bool {
        self.h2.0.is_closed()
    }

    /// The connection, for the S3 client sharing it.
    pub fn h2(&self) -> &H2 {
        &self.h2
    }

    /// The scheme and authority every request of this edge names.
    pub fn origin(&self) -> &http::Uri {
        &self.origin
    }

    /// The same connection, every request on it naming `scope` as its authority: what one
    /// turn of many sharing the edge calls over, served from that scope's exports alone.
    pub fn scoped(&self, scope: &str) -> Edge {
        let origin = format!("http://{scope}")
            .parse()
            .unwrap_or_else(|_| http::Uri::from_static(ORIGIN));
        Edge {
            h2: self.h2.clone(),
            origin,
        }
    }

    pub fn node(&self) -> NodeClient<H2> {
        NodeClient::with_origin(self.h2.clone(), self.origin.clone())
    }

    pub fn fs(&self) -> FsClient<H2> {
        FsClient::with_origin(self.h2.clone(), self.origin.clone())
    }

    pub fn exec(&self) -> ExecClient<H2> {
        ExecClient::with_origin(self.h2.clone(), self.origin.clone())
    }

    pub fn tunnel(&self) -> TunnelClient<H2> {
        TunnelClient::with_origin(self.h2.clone(), self.origin.clone())
    }
}

/// The error a failed call carries: the serving machine's errno from `x-errno` verbatim, with
/// the status message as its description; a status without one (the connection's own
/// failures, or a peer that does not say) is given the errno its code means.
pub fn status_error(status: &Status) -> RemoteError {
    let said = |key: &str| {
        status
            .metadata()
            .get(key)
            .and_then(|value| value.to_str().ok())
            .map(str::to_owned)
    };
    let errno = said("x-errno").and_then(|errno| errno.trim().parse::<i32>().ok());
    let message = status.message();
    let errno = errno.unwrap_or(match status.code() {
        Code::NotFound => libc::ENOENT,
        Code::PermissionDenied | Code::Unauthenticated => libc::EACCES,
        Code::InvalidArgument | Code::OutOfRange => libc::EINVAL,
        Code::AlreadyExists => libc::EEXIST,
        Code::Unimplemented => libc::ENOSYS,
        Code::DeadlineExceeded => libc::ETIMEDOUT,
        Code::Unavailable | Code::Cancelled | Code::Aborted => libc::EPIPE,
        _ => libc::EIO,
    });
    let filename = status
        .metadata()
        .get_bin("x-filename-bin")
        .and_then(|value| value.to_bytes().ok())
        .map(|bytes| {
            use std::os::unix::ffi::OsStrExt;
            crate::proto::json::from_os(std::ffi::OsStr::from_bytes(&bytes))
        });
    RemoteError {
        errno,
        strerror: if message.is_empty() {
            "remote error".into()
        } else {
            message.to_owned()
        },
        filename,
    }
}
