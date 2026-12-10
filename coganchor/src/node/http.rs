//! Serving one edge: an HTTP/2 connection whose requests go to gRPC or to S3.
//!
//! Every node-to-node edge is a single HTTP/2 connection (h2c on a trusted carrier, inside
//! TLS-PSK on tcp, inside the data channel on p2p). A request whose `content-type` is
//! `application/grpc` (or one of its `+proto`-style variants) goes to the gRPC service; any
//! other request is S3, for file content.
//!
//! An edge many turns share serves each request from the scope its authority names
//! ([`serve_scoped`]): the turn's own exports, which no other turn's requests reach.

use std::collections::HashMap;
use std::convert::Infallible;
use std::sync::{Arc, Mutex};

use bytes::Bytes;
use http::{Request, Response, header};
use http_body_util::BodyExt;
use http_body_util::combinators::UnsyncBoxBody;
use hyper::body::{Body, Incoming};
use hyper::server::conn::http2;
use hyper::service::service_fn;
use hyper_util::rt::{TokioExecutor, TokioIo};
use tokio::io::{AsyncRead, AsyncWrite};
use tower::{Service, ServiceExt};

use crate::anchor::ExportTable;

/// What any service on an edge may fail with.
pub type BoxError = Box<dyn std::error::Error + Send + Sync>;

/// The body every response on an edge is sent with.
pub type EdgeBody = UnsyncBoxBody<Bytes, BoxError>;

/// Whether `request` is gRPC, by its `content-type`.
pub fn is_grpc<B>(request: &Request<B>) -> bool {
    request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .is_some_and(|v| v.starts_with("application/grpc"))
}

/// Serves HTTP/2 on `io` until the peer closes it, sending gRPC requests to `grpc` and every
/// other request to `s3`. Each stream is served on a task of its own.
pub async fn serve_h2<C, G, GB, S, SB>(io: C, grpc: G, s3: S) -> Result<(), hyper::Error>
where
    C: AsyncRead + AsyncWrite + Unpin + Send + 'static,
    G: Service<Request<Incoming>, Response = Response<GB>> + Clone + Send + 'static,
    G::Future: Send + 'static,
    G::Error: Into<BoxError>,
    GB: Body<Data = Bytes> + Send + 'static,
    GB::Error: Into<BoxError>,
    S: Service<Request<Incoming>, Response = Response<SB>> + Clone + Send + 'static,
    S::Future: Send + 'static,
    S::Error: Into<BoxError>,
    SB: Body<Data = Bytes> + Send + 'static,
    SB::Error: Into<BoxError>,
{
    let route = service_fn(move |request: Request<Incoming>| {
        let grpc = grpc.clone();
        let s3 = s3.clone();
        async move {
            let response = if is_grpc(&request) {
                grpc.oneshot(request)
                    .await
                    .map(|r| r.map(|b| b.map_err(Into::into).boxed_unsync()))
                    .map_err(Into::into)
            } else {
                s3.oneshot(request)
                    .await
                    .map(|r| r.map(|b| b.map_err(Into::into).boxed_unsync()))
                    .map_err(Into::into)
            };
            Ok::<_, Infallible>(response.unwrap_or_else(failed))
        }
    });
    http2::Builder::new(TokioExecutor::new())
        .serve_connection(TokioIo::new(io), route)
        .await
}

/// The services one scope of an edge is served by: gRPC, and S3 where it has any.
pub type Scoped<G, S> = (G, Option<S>);

/// Serves HTTP/2 on `io` until the peer closes it, each request by the services `make` makes
/// of the exports of the scope of `scopes` its authority names (made once a scope, while it is
/// open): gRPC requests to the first, any other to the second. A request naming no open scope
/// is answered as unavailable: gRPC `UNAVAILABLE`, or HTTP 503. The scope closing ends every
/// answer of it still being sent, as a failed stream: a command or tunnel its call started
/// ends with it.
pub async fn serve_scoped<C, G, GB, S, SB, M>(
    io: C,
    scopes: crate::node::edges::Scopes,
    make: M,
) -> Result<(), hyper::Error>
where
    C: AsyncRead + AsyncWrite + Unpin + Send + 'static,
    G: Service<Request<Incoming>, Response = Response<GB>> + Clone + Send + 'static,
    G::Future: Send + 'static,
    G::Error: Into<BoxError>,
    GB: Body<Data = Bytes> + Send + 'static,
    GB::Error: Into<BoxError>,
    S: Service<Request<Incoming>, Response = Response<SB>> + Clone + Send + 'static,
    S::Future: Send + 'static,
    S::Error: Into<BoxError>,
    SB: Body<Data = Bytes> + Send + 'static,
    SB::Error: Into<BoxError>,
    M: Fn(Option<Arc<ExportTable>>) -> Scoped<G, S> + Send + Sync + 'static,
{
    type Made<G, S> = HashMap<String, (Option<Arc<ExportTable>>, Scoped<G, S>)>;
    let made: Arc<Mutex<Made<G, S>>> = Arc::default();
    let make = Arc::new(make);
    let route = service_fn(move |request: Request<Incoming>| {
        let scope = request.uri().host().map(str::to_owned).unwrap_or_default();
        let closing = scopes.closing(&scope);
        let services = scopes.get(&scope).map(|exports| {
            let mut made = made.lock().unwrap_or_else(|e| e.into_inner());
            made.retain(|named, _| scopes.get(named).is_some());
            let same = |had: &Option<Arc<ExportTable>>| match (had, &exports) {
                (Some(had), Some(now)) => Arc::ptr_eq(had, now),
                (None, None) => true,
                _ => false,
            };
            match made.get(&scope) {
                Some((had, services)) if same(had) => services.clone(),
                _ => {
                    let services = make(exports.clone());
                    made.insert(scope.clone(), (exports, services.clone()));
                    services
                }
            }
        });
        async move {
            let grpc = is_grpc(&request);
            let response = match services {
                None => Ok(unscoped(grpc, &scope)),
                Some((g, _)) if grpc => g
                    .oneshot(request)
                    .await
                    .map(|r| r.map(|b| b.map_err(Into::into).boxed_unsync()))
                    .map_err(Into::into),
                Some((_, Some(s3))) => s3
                    .oneshot(request)
                    .await
                    .map(|r| r.map(|b| b.map_err(Into::into).boxed_unsync()))
                    .map_err(Into::into),
                Some((_, None)) => Ok(bare(http::StatusCode::NOT_FOUND)),
            };
            let response = response.unwrap_or_else(failed);
            Ok::<_, Infallible>(match closing {
                Some(closing) => response.map(|body| {
                    Until {
                        body: Some(body),
                        closing,
                    }
                    .boxed_unsync()
                }),
                None => response,
            })
        }
    });
    http2::Builder::new(TokioExecutor::new())
        .serve_connection(TokioIo::new(io), route)
        .await
}

/// An answer's body until its scope closes, which fails it.
struct Until {
    body: Option<EdgeBody>,
    closing: crate::node::edges::BoxFuture<()>,
}

impl Body for Until {
    type Data = Bytes;
    type Error = BoxError;

    fn poll_frame(
        mut self: std::pin::Pin<&mut Self>,
        cx: &mut std::task::Context<'_>,
    ) -> std::task::Poll<Option<Result<hyper::body::Frame<Bytes>, BoxError>>> {
        use std::task::Poll;
        if self.body.is_some() && self.closing.as_mut().poll(cx).is_ready() {
            // Dropped, which ends whatever was answering it.
            self.body = None;
            return Poll::Ready(Some(Err("the scope was closed".into())));
        }
        match self.body.as_mut() {
            Some(body) => std::pin::Pin::new(body).poll_frame(cx),
            None => Poll::Ready(None),
        }
    }

    fn is_end_stream(&self) -> bool {
        self.body.as_ref().is_none_or(Body::is_end_stream)
    }
}

/// What a request naming no open scope is answered.
fn unscoped(grpc: bool, scope: &str) -> Response<EdgeBody> {
    if !grpc {
        return bare(http::StatusCode::SERVICE_UNAVAILABLE);
    }
    tonic::Status::unavailable(format!("There is no scope {scope:?} here.")).into_http::<EdgeBody>()
}

/// A response of `status` and no body.
fn bare(status: http::StatusCode) -> Response<EdgeBody> {
    let mut response = Response::new(
        http_body_util::Empty::new()
            .map_err(|never| match never {})
            .boxed_unsync(),
    );
    *response.status_mut() = status;
    response
}

/// A service that failed outright: a bare 500, so the connection itself carries on.
fn failed(error: BoxError) -> Response<EdgeBody> {
    tracing::warn!("edge request failed: {error}");
    bare(http::StatusCode::INTERNAL_SERVER_ERROR)
}
