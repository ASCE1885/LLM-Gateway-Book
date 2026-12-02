// 最小 Rust 网关：与 Python / Go 版本做完全相同的工作。
use axum::serve::ListenerExt;
use axum::{body::Body, extract::State, http::{HeaderMap, StatusCode}, response::Response, routing::post, Router};
use bytes::Bytes;
use futures_util::StreamExt;
use serde::Deserialize;
use std::sync::{atomic::{AtomicI64, Ordering}, Arc};

#[derive(Deserialize)]
struct Usage { prompt_tokens: i64, completion_tokens: i64 }
#[derive(Deserialize)]
struct Chunk { usage: Option<Usage> }

struct App { cl: reqwest::Client, upstream: String, in_tok: AtomicI64, out_tok: AtomicI64 }

async fn handle(State(app): State<Arc<App>>, headers: HeaderMap, body: Bytes) -> Response {
    if headers.get("authorization").and_then(|v| v.to_str().ok()) != Some("Bearer sk-bench") {
        return Response::builder().status(401).body(Body::empty()).unwrap();
    }
    let mut req: serde_json::Value = match serde_json::from_slice(&body) {
        Ok(v) => v, Err(_) => return Response::builder().status(400).body(Body::empty()).unwrap(),
    };
    if req["model"] == "bench" { req["model"] = "mock-model".into(); }
    let stream = req["stream"].as_bool().unwrap_or(false);
    let resp = match app.cl.post(format!("{}/v1/chat/completions", app.upstream))
        .header("content-type", "application/json").body(serde_json::to_vec(&req).unwrap()).send().await {
        Ok(r) => r, Err(_) => return Response::builder().status(502).body(Body::empty()).unwrap(),
    };
    let status = StatusCode::from_u16(resp.status().as_u16()).unwrap();
    if !stream {
        let data = resp.bytes().await.unwrap_or_default();
        if let Ok(c) = serde_json::from_slice::<Chunk>(&data) {
            if let Some(u) = c.usage { app.in_tok.fetch_add(u.prompt_tokens, Ordering::Relaxed); app.out_tok.fetch_add(u.completion_tokens, Ordering::Relaxed); }
        }
        return Response::builder().status(status).header("content-type", "application/json").body(Body::from(data)).unwrap();
    }
    let app2 = app.clone();
    let mut up = resp.bytes_stream();
    let s = async_stream::stream! {
        let mut buf: Vec<u8> = Vec::new();
        while let Some(Ok(b)) = up.next().await {
            buf.extend_from_slice(&b);
            while let Some(pos) = buf.windows(2).position(|w| w == b"\n\n") {
                let ev: Vec<u8> = buf.drain(..pos + 2).collect();
                let line = &ev[..ev.len() - 2];
                if line.starts_with(b"data: {") {
                    if let Ok(c) = serde_json::from_slice::<Chunk>(&line[6..]) {
                        if let Some(u) = c.usage { app2.in_tok.fetch_add(u.prompt_tokens, Ordering::Relaxed); app2.out_tok.fetch_add(u.completion_tokens, Ordering::Relaxed); }
                    }
                }
                yield Ok::<Bytes, std::io::Error>(Bytes::from(ev));
            }
        }
    };
    Response::builder().status(status).header("content-type", "text/event-stream").body(Body::from_stream(s)).unwrap()
}

#[tokio::main]
async fn main() {
    let app = Arc::new(App {
        cl: reqwest::Client::builder().pool_max_idle_per_host(1000).build().unwrap(),
        upstream: std::env::var("UPSTREAM").unwrap(), in_tok: AtomicI64::new(0), out_tok: AtomicI64::new(0),
    });
    let r = Router::new().route("/v1/chat/completions", post(handle)).with_state(app);
    let port = std::env::var("PORT").unwrap();
    let l = tokio::net::TcpListener::bind(format!("0.0.0.0:{port}")).await.unwrap();
    let l = l.tap_io(|tcp| { let _ = tcp.set_nodelay(true); });
    axum::serve(l, r).await.unwrap();
}
