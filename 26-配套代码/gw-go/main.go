// 最小 Go 网关：与 Python / Rust 版本做完全相同的工作。
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"strings"
	"sync/atomic"
	"time"
)

var keys = map[string]string{"Bearer sk-bench": "team-bench"}
var routes = map[string]string{"bench": "mock-model"}
var inTok, outTok atomic.Int64

type usage struct {
	Prompt     int64 `json:"prompt_tokens"`
	Completion int64 `json:"completion_tokens"`
}
type chunk struct {
	Usage *usage `json:"usage"`
}

func main() {
	upstream := os.Getenv("UPSTREAM")
	cl := &http.Client{Timeout: 120 * time.Second, Transport: &http.Transport{MaxIdleConnsPerHost: 1000}}
	http.HandleFunc("/v1/chat/completions", func(w http.ResponseWriter, r *http.Request) {
		if _, ok := keys[r.Header.Get("Authorization")]; !ok {
			w.WriteHeader(401)
			return
		}
		var req map[string]any
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			w.WriteHeader(400)
			return
		}
		req["model"] = routes[req["model"].(string)]
		b, _ := json.Marshal(req)
		resp, err := cl.Post(upstream+"/v1/chat/completions", "application/json", bytes.NewReader(b))
		if err != nil {
			w.WriteHeader(502)
			return
		}
		defer resp.Body.Close()
		if s, _ := req["stream"].(bool); s {
			w.Header().Set("Content-Type", "text/event-stream")
			w.WriteHeader(resp.StatusCode)
			fl := w.(http.Flusher)
			sc := bufio.NewScanner(resp.Body)
			sc.Buffer(make([]byte, 64*1024), 1<<20)
			for sc.Scan() {
				line := sc.Text()
				if strings.HasPrefix(line, "data: {") {
					var c chunk
					if json.Unmarshal([]byte(line[6:]), &c) == nil && c.Usage != nil {
						inTok.Add(c.Usage.Prompt)
						outTok.Add(c.Usage.Completion)
					}
				}
				if line != "" {
					io.WriteString(w, line+"\n\n")
					fl.Flush()
				}
			}
			return
		}
		data, _ := io.ReadAll(resp.Body)
		var c chunk
		if json.Unmarshal(data, &c) == nil && c.Usage != nil {
			inTok.Add(c.Usage.Prompt)
			outTok.Add(c.Usage.Completion)
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write(data)
	})
	http.ListenAndServe(":"+os.Getenv("PORT"), nil)
}
