"""最小 Python 网关：鉴权 → 解析请求体 → 改写模型名 → 转发 → 逐个分片解析用量并转发。
运行：uvicorn gw:app --port 9001 --loop uvloop --http httptools --no-access-log
"""
import os
import httpx
import orjson

UPSTREAM = os.environ.get("UPSTREAM", "http://127.0.0.1:9000")
KEYS = {"Bearer sk-bench": "team-bench"}
ROUTES = {"bench": "mock-model"}
client = httpx.AsyncClient(base_url=UPSTREAM, timeout=120,
                           limits=httpx.Limits(max_connections=None, max_keepalive_connections=1000))
usage_total = {"in": 0, "out": 0}


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    headers = dict(scope["headers"])
    if KEYS.get(headers.get(b"authorization", b"").decode()) is None:
        await send({"type": "http.response.start", "status": 401, "headers": []})
        await send({"type": "http.response.body", "body": b""})
        return
    body = b""
    while True:
        m = await receive()
        body += m.get("body", b"")
        if not m.get("more_body"):
            break
    req = orjson.loads(body)
    req["model"] = ROUTES[req["model"]]
    up = client.build_request("POST", "/v1/chat/completions", content=orjson.dumps(req),
                              headers={"content-type": "application/json"})
    r = await client.send(up, stream=True)
    ctype = "text/event-stream" if req.get("stream") else "application/json"
    await send({"type": "http.response.start", "status": r.status_code,
                "headers": [(b"content-type", ctype.encode())]})
    if req.get("stream"):
        async for line in r.aiter_lines():
            if line.startswith("data: {"):
                chunk = orjson.loads(line[6:])
                if chunk.get("usage"):
                    usage_total["in"] += chunk["usage"]["prompt_tokens"]
                    usage_total["out"] += chunk["usage"]["completion_tokens"]
            if line:
                await send({"type": "http.response.body", "body": (line + "\n\n").encode(), "more_body": True})
        await send({"type": "http.response.body", "body": b""})
    else:
        data = await r.aread()
        u = orjson.loads(data)["usage"]
        usage_total["in"] += u["prompt_tokens"]
        usage_total["out"] += u["completion_tokens"]
        await send({"type": "http.response.body", "body": data})
    await r.aclose()
