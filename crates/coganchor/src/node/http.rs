//! Serving one edge: an HTTP/2 connection whose requests go to gRPC or to S3.
//!
//! Every node-to-node edge is a single HTTP/2 connection (h2c on a trusted carrier, inside
//! TLS-PSK on tcp, inside the data channel on p2p). A request whose `content-type` is
//! `application/grpc` (or one of its `+proto`-style variants) goes to the gRPC service; any
//! other request is S3, for file content.

use std::convert::Infallible;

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

/// A service that failed outright: a bare 500, so the connection itself carries on.
fn failed(error: BoxError) -> Response<EdgeBody> {
    tracing::warn!("edge request failed: {error}");
    let mut response = Response::new(
        http_body_util::Empty::new()
            .map_err(|never| match never {})
            .boxed_unsync(),
    );
    *response.status_mut() = http::StatusCode::INTERNAL_SERVER_ERROR;
    response
}
